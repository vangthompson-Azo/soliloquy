"""Iteration 7 — Phase 1 fix verification.

Covers:
- /billing/me topup_discount per tier (free/pro/studio)
- Auth end-to-end (register -> /auth/me -> /personas with >=6 starters)
"""
import os
import uuid
import requests
import pytest

BASE = os.environ.get("REACT_APP_BACKEND_URL")
if not BASE:
    # Fallback to backend .env for sub-process test scenarios
    from dotenv import dotenv_values
    BASE = dotenv_values("/app/frontend/.env").get("REACT_APP_BACKEND_URL")
BASE = BASE.rstrip("/")
API = f"{BASE}/api"

SEED_EMAIL = "cookietest-001@soliloquy.io"
SEED_PASS = "REPLACE_WITH_TEST_PASSWORD"


# ---------- Auth helpers ----------
def _session_login(email, password):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=15)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return s


# ---------- Billing topup_discount tests ----------
class TestBillingTopupDiscount:
    def test_free_tier_topup_discount_zero(self):
        s = _session_login(SEED_EMAIL, SEED_PASS)
        r = s.get(f"{API}/billing/me", timeout=15)
        assert r.status_code == 200
        data = r.json()
        # tier verification
        assert data["tier"] in ("free", "pro", "studio")
        # seeded test user is free
        assert data["tier"] == "free", f"expected free, got {data['tier']}"
        # the critical assertion — discount must be 0.0 for free
        assert data["limits"]["topup_discount"] == 0.0

    def test_tier_limits_constants(self):
        """Direct import — guards against drift between code & test."""
        import sys
        sys.path.insert(0, "/app/backend")
        from sl_core import TIER_LIMITS
        assert TIER_LIMITS["free"]["topup_discount"] == 0.0
        assert TIER_LIMITS["pro"]["topup_discount"] == 0.0
        assert TIER_LIMITS["studio"]["topup_discount"] == 0.10


# ---------- Auth + personas ----------
class TestAuthAndPersonas:
    def test_register_me_personas_flow(self):
        email = f"TEST_phase1_{uuid.uuid4().hex[:8]}@soliloquy.io"
        s = requests.Session()
        reg = s.post(
            f"{API}/auth/register",
            json={"email": email, "password": "Hannah-Test-1", "display_name": "Phase1 Tester"},
            timeout=15,
        )
        assert reg.status_code == 200, f"register failed: {reg.status_code} {reg.text}"
        body = reg.json()
        assert "user" in body and body["user"]["email"].lower() == email.lower()

        me = s.get(f"{API}/auth/me", timeout=15)
        assert me.status_code == 200
        me_data = me.json()
        assert me_data["email"].lower() == email.lower()
        assert "id" in me_data

        personas = s.get(f"{API}/personas", timeout=15)
        assert personas.status_code == 200
        plist = personas.json()
        assert isinstance(plist, list)
        starters = [p for p in plist if p.get("is_starter")]
        assert len(starters) >= 6, f"expected >=6 starter personas, got {len(starters)}"

    def test_seed_user_login_and_personas(self):
        s = _session_login(SEED_EMAIL, SEED_PASS)
        # /auth/me should resolve user
        me = s.get(f"{API}/auth/me", timeout=15)
        assert me.status_code == 200
        # personas must contain >=6 starters
        r = s.get(f"{API}/personas", timeout=15)
        assert r.status_code == 200
        plist = r.json()
        starter_ids = [p["id"] for p in plist if p.get("is_starter")]
        assert len(starter_ids) >= 6


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
