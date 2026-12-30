"""Iter 11 backend regression: avatar materialisation, mixer fields, admin layer."""
from __future__ import annotations
import os
import time
import uuid
import base64
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://adaptive-dialogue.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

# After Phase 1b, `materialise_avatar` prefers Emergent Object Storage and
# only falls back to the legacy local-disk mount. Assertions accept either
# canonical served URL.
MATERIALISED_PREFIXES = ("/api/uploads/avatars/", "/api/avatars/obj/")

# Pre-seeded preview-DB account + 1x1 PNG fixture — see conftest.py docstring.
from conftest import (  # noqa: E402
    SEEDED_EMAIL as SUPERADMIN_EMAIL,
    SEEDED_PASSWORD as SUPERADMIN_PASSWORD,
    TINY_PNG_B64,
    TINY_PNG_DATA_URL,
)


# ---------- fixtures ----------
@pytest.fixture(scope="module")
def super_session():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": SUPERADMIN_EMAIL, "password": SUPERADMIN_PASSWORD})
    assert r.status_code == 200, f"superadmin login failed: {r.status_code} {r.text}"
    assert r.json()["user"]["role"] == "superadmin"
    return s


def _register(email_prefix="user"):
    s = requests.Session()
    email = f"TEST_iter11_{email_prefix}_{uuid.uuid4().hex[:8]}@soliloquy.io"
    pw = "TestPass-1234"
    r = s.post(f"{API}/auth/register", json={
        "email": email, "password": pw, "display_name": f"Iter11 {email_prefix}"
    })
    assert r.status_code == 200, f"register failed: {r.status_code} {r.text}"
    return s, email, pw, r.json()["user"]["id"]


@pytest.fixture
def fresh_user():
    return _register("u")


# ---------- 1. Avatar materialisation ----------
class TestAvatarMaterialisation:
    def test_persona_create_materialises_data_url(self, fresh_user):
        s, email, pw, uid = fresh_user
        payload = {
            "name": "Avatar Mat Test",
            "archetype": "Test",
            "objective": "validate avatar materialisation",
            "avatar_url": TINY_PNG_DATA_URL,
        }
        r = s.post(f"{API}/personas", json=payload)
        assert r.status_code == 200, r.text
        data = r.json()
        av = data["avatar_url"]
        assert av.startswith(MATERIALISED_PREFIXES), f"expected materialised URL, got: {av[:80]}"
        assert not av.startswith("data:"), "avatar still a data: URL"
        # Fetch served file
        r2 = requests.get(f"{BASE_URL}{av}")
        assert r2.status_code == 200, f"served avatar 404: {r2.status_code}"
        assert "image/png" in r2.headers.get("content-type", ""), r2.headers
        assert len(r2.content) > 0

    def test_personas_list_is_small(self, fresh_user):
        s, *_ = fresh_user
        # Create 3 personas with data URLs
        for i in range(3):
            r = s.post(f"{API}/personas", json={
                "name": f"P{i}", "archetype": "T", "objective": "test",
                "avatar_url": TINY_PNG_DATA_URL,
            })
            assert r.status_code == 200
        r = s.get(f"{API}/personas")
        assert r.status_code == 200
        size_kb = len(r.content) / 1024
        assert size_kb < 50, f"personas list too large: {size_kb:.1f} KB"
        # None of the returned avatar_urls should be data: URLs
        for p in r.json():
            assert not (p.get("avatar_url") or "").startswith("data:"), "data: URL leaked into list response"

    def test_persona_update_materialises(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/personas", json={
            "name": "UpdAv", "archetype": "T", "objective": "test",
        })
        pid = r.json()["id"]
        r2 = s.put(f"{API}/personas/{pid}", json={
            "name": "UpdAv", "archetype": "T", "objective": "test",
            "avatar_url": TINY_PNG_DATA_URL,
        })
        assert r2.status_code == 200, r2.text
        assert r2.json()["avatar_url"].startswith(MATERIALISED_PREFIXES)

    def test_account_avatar_materialises(self, fresh_user):
        s, *_ = fresh_user
        r = s.put(f"{API}/account/avatar", json={"avatar_url": TINY_PNG_DATA_URL})
        assert r.status_code == 200, r.text
        body = r.json()
        # Accept either {avatar_url:..} or full user
        av = body.get("avatar_url") or body.get("user", {}).get("avatar_url", "")
        assert av.startswith(MATERIALISED_PREFIXES), f"got: {av}"


# ---------- 2. Mixer fields ----------
class TestMixerFields:
    def test_mixer_round_trip(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/personas", json={
            "name": "MixerTest", "archetype": "T", "objective": "test",
            "mixer_pitch": 3.5, "mixer_reverb": 0.4, "mixer_volume": 1.2,
        })
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["mixer_pitch"] == 3.5
        assert d["mixer_reverb"] == 0.4
        assert d["mixer_volume"] == 1.2
        # GET back
        r2 = s.get(f"{API}/personas/{d['id']}")
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["mixer_pitch"] == 3.5
        assert d2["mixer_reverb"] == 0.4
        assert d2["mixer_volume"] == 1.2

    def test_mixer_pitch_range_validation(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/personas", json={
            "name": "Bad", "archetype": "T", "objective": "test", "mixer_pitch": 20,
        })
        assert r.status_code == 422, f"expected 422, got {r.status_code}"

    def test_mixer_reverb_range(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/personas", json={
            "name": "Bad", "archetype": "T", "objective": "test", "mixer_reverb": 1.5,
        })
        assert r.status_code == 422

    def test_mixer_volume_range(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/personas", json={
            "name": "Bad", "archetype": "T", "objective": "test", "mixer_volume": 3.0,
        })
        assert r.status_code == 422


# ---------- 3. Admin gating ----------
class TestAdminGating:
    def test_anon_returns_401(self):
        s = requests.Session()
        r = s.get(f"{API}/admin/metrics")
        assert r.status_code == 401
        r = s.get(f"{API}/admin/users")
        assert r.status_code == 401

    def test_regular_user_returns_403(self, fresh_user):
        s, *_ = fresh_user
        assert s.get(f"{API}/admin/metrics").status_code == 403
        assert s.get(f"{API}/admin/users").status_code == 403
        # Ban as plain user
        assert s.post(f"{API}/admin/users/some-id/ban", json={"reason": "x"}).status_code == 403

    def test_superadmin_200_and_no_sensitive_fields(self, super_session):
        r = super_session.get(f"{API}/admin/metrics")
        assert r.status_code == 200
        m = r.json()
        for k in ("total_users", "paid_users", "banned_users", "new_signups_last_7d", "admins"):
            assert k in m, f"missing key {k}"

        r = super_session.get(f"{API}/admin/users", params={"limit": 50})
        assert r.status_code == 200
        body = r.json()
        users = body["users"]
        assert isinstance(users, list) and len(users) > 0
        FORBIDDEN = {"password_hash", "reset_token", "email_verification_token",
                     "stripe_customer_id", "stripe_subscription_id"}
        for u in users:
            leaked = FORBIDDEN & set(u.keys())
            assert not leaked, f"sensitive fields leaked: {leaked} in user {u.get('email')}"


# ---------- 4. Ban flow end-to-end ----------
class TestBanFlow:
    def test_ban_unban_cycle(self, super_session):
        # Fresh user
        u_sess, email, pw, uid = _register("banflow")
        # Confirm /auth/me works
        assert u_sess.get(f"{API}/auth/me").status_code == 200

        # Admin bans
        r = super_session.post(f"{API}/admin/users/{uid}/ban", json={"reason": "test"})
        assert r.status_code == 200, r.text
        assert r.json()["banned"] is True

        # Banned user's /auth/me should 403
        r2 = u_sess.get(f"{API}/auth/me")
        assert r2.status_code == 403, f"expected 403, got {r2.status_code}: {r2.text}"
        assert "suspended" in r2.text.lower() or "support" in r2.text.lower()

        # Login should also fail with 403
        login_s = requests.Session()
        r3 = login_s.post(f"{API}/auth/login", json={"email": email, "password": pw})
        assert r3.status_code == 403, f"expected 403, got {r3.status_code}"

        # Unban
        r4 = super_session.post(f"{API}/admin/users/{uid}/unban")
        assert r4.status_code == 200
        assert r4.json()["banned"] is False

        # Login again works
        login_s2 = requests.Session()
        r5 = login_s2.post(f"{API}/auth/login", json={"email": email, "password": pw})
        assert r5.status_code == 200

        # Audit log has rows
        r6 = super_session.get(f"{API}/admin/audit", params={"limit": 50})
        assert r6.status_code == 200
        audit = r6.json()["audit"]
        ban_rows = [a for a in audit if a.get("target_user_id") == uid and a["action"] == "ban"]
        unban_rows = [a for a in audit if a.get("target_user_id") == uid and a["action"] == "unban"]
        assert ban_rows, "no ban audit row"
        assert unban_rows, "no unban audit row"
        b = ban_rows[0]
        for k in ("actor_email", "target_email", "action", "ts"):
            assert k in b, f"missing audit field {k}"
        assert b.get("reason") == "test"


# ---------- 5. Superadmin-only routes ----------
class TestSuperadminOnly:
    def test_admin_cannot_grant_or_revoke(self, super_session):
        # Create regular user, promote to admin via superadmin
        u_sess, email, pw, uid = _register("adminify")
        r = super_session.post(f"{API}/admin/users/{uid}/grant-admin")
        assert r.status_code == 200
        assert r.json()["role"] == "admin"

        # Re-login as new admin to refresh token/cookie context
        admin_sess = requests.Session()
        r2 = admin_sess.post(f"{API}/auth/login", json={"email": email, "password": pw})
        assert r2.status_code == 200
        # Admin tries to grant another user admin
        _, _, _, other_uid = _register("victim")
        assert admin_sess.post(f"{API}/admin/users/{other_uid}/grant-admin").status_code == 403
        assert admin_sess.post(f"{API}/admin/users/{other_uid}/revoke-admin").status_code == 403

        # Admin CAN ban a regular user
        r3 = admin_sess.post(f"{API}/admin/users/{other_uid}/ban", json={"reason": "x"})
        assert r3.status_code == 200

        # Promote other_uid to admin via superadmin
        super_session.post(f"{API}/admin/users/{other_uid}/unban")
        r4 = super_session.post(f"{API}/admin/users/{other_uid}/grant-admin")
        assert r4.status_code == 200

        # Now admin tries to ban another admin → 403
        r5 = admin_sess.post(f"{API}/admin/users/{other_uid}/ban", json={"reason": "x"})
        assert r5.status_code == 403

        # No one can ban the superadmin
        # Get superadmin id
        me = super_session.get(f"{API}/auth/me").json()
        su_id = me["id"]
        r6 = super_session.post(f"{API}/admin/users/{su_id}/ban", json={"reason": "x"})
        assert r6.status_code in (400, 403), f"expected 400/403, got {r6.status_code}"

        # Cannot revoke a superadmin
        r7 = super_session.post(f"{API}/admin/users/{su_id}/revoke-admin")
        assert r7.status_code == 403

        # Superadmin CAN revoke admin
        r8 = super_session.post(f"{API}/admin/users/{uid}/revoke-admin")
        assert r8.status_code == 200


# ---------- 6. /auth/me includes role + banned ----------
class TestAuthMeExtended:
    def test_auth_me_has_new_fields(self, fresh_user):
        s, *_ = fresh_user
        r = s.get(f"{API}/auth/me")
        assert r.status_code == 200
        d = r.json()
        assert d.get("role") == "user"
        assert d.get("banned") is False

    def test_login_register_include_new_fields(self):
        s, email, pw, _ = _register("payloadcheck")
        # register payload
        r = s.get(f"{API}/auth/me")
        d = r.json()
        assert "role" in d and "banned" in d
        # login payload
        r2 = requests.post(f"{API}/auth/login", json={"email": email, "password": pw})
        u = r2.json()["user"]
        assert u["role"] == "user"
        assert u["banned"] is False
