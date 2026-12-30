"""
Iteration 10 backend smoke tests.
Validates no regression on auth/me, personas, account/referral, billing/me
for the seeded cookietest user, plus the email-verification flow on a
fresh registration (consume token directly from DB, then assert flag flip).
"""
import os
import time
import uuid
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"

# Pre-seeded preview-DB account — see /app/backend/tests/conftest.py docstring.
from conftest import SEEDED_EMAIL, SEEDED_PASSWORD  # noqa: E402


@pytest.fixture(scope="module")
def seeded_session():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": SEEDED_EMAIL, "password": SEEDED_PASSWORD})
    assert r.status_code == 200, f"Seeded login failed: {r.status_code} {r.text[:200]}"
    return s


@pytest.fixture(scope="module")
def mongo():
    url = os.environ.get("MONGO_URL")
    db_name = os.environ.get("DB_NAME")
    client = MongoClient(url)
    yield client[db_name]
    client.close()


# --- regression smoke ---

class TestSeededRegression:
    def test_auth_me(self, seeded_session):
        r = seeded_session.get(f"{API}/auth/me")
        assert r.status_code == 200
        data = r.json()
        assert data.get("email") == SEEDED_EMAIL
        assert "id" in data

    def test_personas(self, seeded_session):
        r = seeded_session.get(f"{API}/personas")
        assert r.status_code == 200
        data = r.json()
        # should be a list (with starter personas at minimum)
        personas = data if isinstance(data, list) else data.get("personas", [])
        assert isinstance(personas, list)
        assert len(personas) >= 1

    def test_referral(self, seeded_session):
        r = seeded_session.get(f"{API}/account/referral")
        assert r.status_code == 200
        data = r.json()
        assert "code" in data or "referral_code" in data

    def test_billing_me(self, seeded_session):
        r = seeded_session.get(f"{API}/billing/me")
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data, dict)


# --- email verification flow (DB token trick) ---

class TestEmailVerificationFlow:
    def test_register_then_verify_via_db_token(self, mongo):
        ts = int(time.time())
        email = f"TEST_iter10-{ts}-{uuid.uuid4().hex[:6]}@soliloquy.io"
        password = "Iter10-Test-1"

        s = requests.Session()
        reg = s.post(f"{API}/auth/register", json={
            "email": email,
            "password": password,
            "display_name": "Iter10 Smoke",
        })
        assert reg.status_code in (200, 201), f"register: {reg.status_code} {reg.text[:200]}"

        # Pre-state: email_verified should be False
        me1 = s.get(f"{API}/auth/me")
        assert me1.status_code == 200
        assert me1.json().get("email_verified") in (False, None, 0)

        # Look up the verification token in DB.
        token = None
        # Likely collections: email_verification_tokens / verification_tokens / users.verification_token
        for coll_name in ["email_verification_tokens", "verification_tokens", "email_tokens"]:
            try:
                rec = mongo[coll_name].find_one({"email": email}) or mongo[coll_name].find_one({"user_email": email})
                if rec and rec.get("token"):
                    token = rec["token"]
                    break
            except Exception:
                continue
        if not token:
            # check users collection (lower-cased email per iter9 pattern)
            user = (mongo["users"].find_one({"email": email.lower()})
                    or mongo["users"].find_one({"email": email})
                    or {})
            token = user.get("email_verification_token") or user.get("verification_token")

        assert token, "Could not locate email_verification_token on the freshly-registered user"

        # Verify endpoint is POST { token } per iter9
        v = requests.post(f"{API}/auth/verify-email", json={"token": token}, timeout=15)
        assert v.status_code == 200, f"verify: {v.status_code} {v.text[:200]}"

        me2 = s.get(f"{API}/auth/me")
        assert me2.status_code == 200
        assert me2.json().get("email_verified") is True

        # cleanup
        try:
            mongo["users"].delete_one({"email": email})
        except Exception:
            pass
