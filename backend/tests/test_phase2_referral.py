"""Phase 2 — Refer-a-Friend backend tests.

Covers:
- GET /api/account/referral lazy-backfill + shape
- Register WITHOUT referral_code (regression)
- Register with INVALID referral_code (silent ignore, no 400)
- Register with VALID referral_code → friend gets +30 topup_turns, referrer count+earned grow
- Case-insensitive referral codes
- TIER_LIMITS topup_discount regression for free tier
"""
import os
import re
import uuid
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"

# Pre-seeded preview-DB account — see /app/backend/tests/conftest.py docstring.
from conftest import (  # noqa: E402
    SEEDED_EMAIL as REFERRER_EMAIL,
    SEEDED_PASSWORD as REFERRER_PASSWORD,
)


def _fresh_email() -> str:
    return f"TEST_phase2_{uuid.uuid4().hex[:10]}@soliloquy.io"


def _login(session: requests.Session, email: str, password: str):
    r = session.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return r.json()


@pytest.fixture
def referrer_session():
    s = requests.Session()
    _login(s, REFERRER_EMAIL, REFERRER_PASSWORD)
    return s


# ---------- /account/referral ----------
class TestReferralStatus:
    def test_referral_status_shape_and_lazy_backfill(self, referrer_session):
        r = referrer_session.get(f"{API}/account/referral", timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        # Shape
        for k in ("code", "share_url", "referrals_count", "bonus_turns_per_signup", "total_bonus_earned"):
            assert k in data, f"missing key {k} in {data}"
        # 8-char A-Z0-9
        assert re.fullmatch(r"[A-Z0-9]{8}", data["code"]), f"bad code: {data['code']}"
        # share_url contains code
        assert data["code"] in data["share_url"]
        assert data["share_url"].startswith("http")
        assert "ref=" in data["share_url"]
        # Numbers + constant
        assert isinstance(data["referrals_count"], int)
        assert data["bonus_turns_per_signup"] == 30
        assert isinstance(data["total_bonus_earned"], int)

    def test_referral_status_requires_auth(self):
        r = requests.get(f"{API}/account/referral", timeout=10)
        assert r.status_code == 401


# ---------- Register: no referral / invalid referral ----------
class TestRegisterRegression:
    def test_register_without_referral_code_works(self):
        s = requests.Session()
        email = _fresh_email()
        r = s.post(f"{API}/auth/register", json={
            "email": email,
            "password": "Test-Pass-1",
            "display_name": "Phase2 NoRef",
        }, timeout=20)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["user"]["email"] == email.lower()
        # /billing/me should reflect free tier with 0 topup_turns
        bm = s.get(f"{API}/billing/me", timeout=15)
        assert bm.status_code == 200, bm.text
        bd = bm.json()
        assert bd.get("topup_turns", 0) == 0

    def test_register_with_invalid_referral_silently_ignored(self):
        s = requests.Session()
        email = _fresh_email()
        r = s.post(f"{API}/auth/register", json={
            "email": email,
            "password": "Test-Pass-1",
            "display_name": "Phase2 BadRef",
            "referral_code": "INVALID999",
        }, timeout=20)
        assert r.status_code == 200, f"expected 200 even on bad ref, got {r.status_code}: {r.text}"
        # No bonus topup turns should be awarded
        bm = s.get(f"{API}/billing/me", timeout=15)
        assert bm.status_code == 200
        assert bm.json().get("topup_turns", 0) == 0


# ---------- Register: VALID referral code linking ----------
class TestReferralLinking:
    def test_valid_referral_links_and_awards_both(self, referrer_session):
        # Snapshot referrer state
        before = referrer_session.get(f"{API}/account/referral", timeout=15).json()
        ref_code = before["code"]
        before_count = before["referrals_count"]
        before_earned = before["total_bonus_earned"]

        # Register friend
        friend = requests.Session()
        friend_email = _fresh_email()
        r = friend.post(f"{API}/auth/register", json={
            "email": friend_email,
            "password": "Test-Pass-1",
            "display_name": "Phase2 Friend",
            "referral_code": ref_code,
        }, timeout=20)
        assert r.status_code == 200, r.text

        # Friend's topup_turns should start at 30
        bm = friend.get(f"{API}/billing/me", timeout=15)
        assert bm.status_code == 200, bm.text
        assert bm.json().get("topup_turns", 0) == 30, f"friend topup_turns: {bm.json()}"

        # Referrer's counts should have grown by 1 and earned by 30
        after = referrer_session.get(f"{API}/account/referral", timeout=15).json()
        assert after["referrals_count"] == before_count + 1, f"count {before_count}->{after['referrals_count']}"
        assert after["total_bonus_earned"] == before_earned + 30, f"earned {before_earned}->{after['total_bonus_earned']}"

    def test_referral_code_case_insensitive(self, referrer_session):
        before = referrer_session.get(f"{API}/account/referral", timeout=15).json()
        ref_code = before["code"]
        before_count = before["referrals_count"]

        friend = requests.Session()
        r = friend.post(f"{API}/auth/register", json={
            "email": _fresh_email(),
            "password": "Test-Pass-1",
            "display_name": "Phase2 LowerRef",
            "referral_code": ref_code.lower(),  # lowercase
        }, timeout=20)
        assert r.status_code == 200, r.text

        bm = friend.get(f"{API}/billing/me", timeout=15)
        assert bm.status_code == 200
        assert bm.json().get("topup_turns", 0) == 30, "lowercase code should still link"

        after = referrer_session.get(f"{API}/account/referral", timeout=15).json()
        assert after["referrals_count"] == before_count + 1


# ---------- TIER_LIMITS regression ----------
class TestTierLimitsRegression:
    def test_free_tier_topup_discount_is_zero(self, referrer_session):
        """Phase 1 regression — free user's /billing/me should reflect topup_discount=0.0."""
        bm = referrer_session.get(f"{API}/billing/me", timeout=15)
        assert bm.status_code == 200, bm.text
        data = bm.json()
        # Could be exposed as topup_discount or nested in limits
        td = data.get("topup_discount")
        if td is None and "limits" in data:
            td = data["limits"].get("topup_discount")
        if td is None and "tier_limits" in data:
            td = data["tier_limits"].get("topup_discount")
        assert td == 0.0, f"free tier topup_discount expected 0.0, /billing/me => {data}"
