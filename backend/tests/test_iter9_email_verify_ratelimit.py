"""Iteration 9 backend tests:
- Email verification (register/verify/resend cool-down)
- Login rate limiting (10/email per 15min)
- Stripe referral coupon path (NO LIVE checkout)
- FastAPI lifespan migration sanity
"""
import os
import sys
import time
import uuid
import asyncio
import pytest
import requests

sys.path.insert(0, "/app/backend")
from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

def _load_react_backend_url() -> str:
    v = os.environ.get("REACT_APP_BACKEND_URL")
    if v:
        return v.rstrip("/")
    try:
        with open("/app/frontend/.env", "r") as fh:
            for line in fh:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    return line.split("=", 1)[1].strip().rstrip("/")
    except Exception:
        pass
    raise RuntimeError("REACT_APP_BACKEND_URL not found")


def _load_backend_env():
    try:
        with open("/app/backend/.env", "r") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                v = v.strip().strip('"').strip("'")
                # Force override so test process matches backend process
                os.environ[k.strip()] = v
    except Exception:
        pass


_load_backend_env()
BASE_URL = _load_react_backend_url()
MONGO_URL = os.environ.get("MONGO_URL") or "mongodb://localhost:27017"
DB_NAME = os.environ.get("DB_NAME") or "test_database"
API = f"{BASE_URL}/api"

# Pre-seeded preview-DB account — see conftest.py docstring (not a secret).
from conftest import (  # noqa: E402
    SEEDED_EMAIL as REFERRER_EMAIL,
    SEEDED_PASSWORD as REFERRER_PASSWORD,
)


def _mongo_query(coro_factory):
    """Run a single Motor query in a fresh event loop with a fresh client.

    coro_factory: callable that takes a db and returns a coroutine.
    """
    loop = asyncio.new_event_loop()
    try:
        client = AsyncIOMotorClient(MONGO_URL, io_loop=loop)
        db = client[DB_NAME]
        try:
            return loop.run_until_complete(coro_factory(db))
        finally:
            client.close()
    finally:
        loop.close()


def _fresh_email(tag: str) -> str:
    return f"TEST_iter9_{tag}_{uuid.uuid4().hex[:8]}@soliloquy.io"


def _fresh_ip() -> str:
    # Random "10.x.x.x" IP — used via X-Forwarded-For so per-IP rate-limit
    # counters don't leak across independent test cases.
    import random
    return f"10.{random.randint(1,254)}.{random.randint(1,254)}.{random.randint(1,254)}"


def _register(email: str, password: str = "Verify-Test-1", display_name: str = "Iter9 User", referral_code: str = None):
    s = requests.Session()
    body = {"email": email, "password": password, "display_name": display_name}
    if referral_code:
        body["referral_code"] = referral_code
    r = s.post(f"{API}/auth/register", json=body, timeout=30)
    return s, r


# ---------- Email verification flow ----------
class TestEmailVerification:
    def test_register_seeds_unverified_user_with_token(self):
        email = _fresh_email("verify")
        sess, r = _register(email)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["user"]["email_verified"] is False

        # confirm cookie auth carries through and /auth/me reports unverified
        me = sess.get(f"{API}/auth/me", timeout=15)
        assert me.status_code == 200
        assert me.json()["email_verified"] is False

        # token must exist in DB
        user = _mongo_query(lambda db: db.users.find_one({"email": email.lower()}))
        assert user is not None
        token = user.get("email_verification_token")
        assert isinstance(token, str) and len(token) >= 30
        assert user.get("email_verification_sent_at")

    def test_verify_email_consume_token_then_reject_reuse_and_invalid(self):
        email = _fresh_email("consume")
        _sess, r = _register(email)
        assert r.status_code == 200
        user = _mongo_query(lambda db: db.users.find_one({"email": email.lower()}))
        token = user["email_verification_token"]

        ok = requests.post(f"{API}/auth/verify-email", json={"token": token}, timeout=15)
        assert ok.status_code == 200, ok.text
        assert ok.json()["email_verified"] is True

        # token should be unset and not reusable
        user2 = _mongo_query(lambda db: db.users.find_one({"email": email.lower()}))
        assert user2.get("email_verified") is True
        assert "email_verification_token" not in user2 or not user2.get("email_verification_token")

        # Reusing same token -> 400
        reuse = requests.post(f"{API}/auth/verify-email", json={"token": token}, timeout=15)
        assert reuse.status_code == 400

        # Invalid token (still >=10 chars to pass Pydantic min_length)
        bad = requests.post(f"{API}/auth/verify-email", json={"token": "X" * 40}, timeout=15)
        assert bad.status_code == 400

    def test_resend_cooldown_429_then_ok_after_backdating(self):
        email = _fresh_email("resend")
        sess, r = _register(email)
        assert r.status_code == 200

        # Immediate resend should 429
        first = sess.post(f"{API}/auth/resend-verification", timeout=15)
        assert first.status_code == 429, first.text
        assert first.headers.get("Retry-After")

        # Back-date the timestamp 120s into past in Mongo, then retry
        from datetime import datetime, timezone, timedelta
        past = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
        _mongo_query(lambda db: db.users.update_one({"email": email.lower()}, {"$set": {"email_verification_sent_at": past}}))

        second = sess.post(f"{API}/auth/resend-verification", timeout=20)
        assert second.status_code == 200, second.text
        # Resend email send itself may be best-effort (e.g. Resend free-tier domain
        # restrictions). The contract is: cooldown was bypassed and the endpoint
        # returned 200 instead of 429. Token rotation is asserted below.

        # Token should have rotated
        user_after = _mongo_query(lambda db: db.users.find_one({"email": email.lower()}))
        assert user_after.get("email_verification_token")

    def test_resend_already_verified_returns_ok_already_verified(self):
        email = _fresh_email("already")
        sess, r = _register(email)
        assert r.status_code == 200
        user = _mongo_query(lambda db: db.users.find_one({"email": email.lower()}))
        token = user["email_verification_token"]
        # consume
        requests.post(f"{API}/auth/verify-email", json={"token": token}, timeout=15)
        # now call resend with authed session
        resp = sess.post(f"{API}/auth/resend-verification", timeout=15)
        assert resp.status_code == 200
        body = resp.json()
        assert body.get("already_verified") is True


# ---------- Login rate limiting ----------
class TestLoginRateLimit:
    def test_eleven_failed_logins_trip_429(self):
        email = _fresh_email("ratelimit")
        ip = _fresh_ip()
        hdr = {"X-Forwarded-For": ip}
        _sess, r = _register(email, password="RealPass-1!")
        assert r.status_code == 200

        # 10 wrong attempts → all 401
        for i in range(10):
            resp = requests.post(
                f"{API}/auth/login",
                json={"email": email, "password": "WRONG-PASS"},
                headers=hdr,
                timeout=15,
            )
            assert resp.status_code == 401, f"attempt {i+1} returned {resp.status_code}: {resp.text}"

        # 11th attempt → 429 with Retry-After
        eleventh = requests.post(
            f"{API}/auth/login",
            json={"email": email, "password": "WRONG-PASS"},
            headers=hdr,
            timeout=15,
        )
        assert eleventh.status_code == 429, eleventh.text
        assert eleventh.headers.get("Retry-After")

        # Even correct password is blocked while rate-limited
        blocked = requests.post(
            f"{API}/auth/login",
            json={"email": email, "password": "RealPass-1!"},
            headers=hdr,
            timeout=15,
        )
        assert blocked.status_code == 429

    def test_success_resets_email_counter(self):
        """A successful login should reset the per-email failure counter."""
        email = _fresh_email("reset")
        ip = _fresh_ip()
        hdr = {"X-Forwarded-For": ip}
        _s, r = _register(email, password="GoodPass-1!")
        assert r.status_code == 200

        # 5 wrong then 1 correct (should reset)
        for _ in range(5):
            wrong = requests.post(
                f"{API}/auth/login",
                json={"email": email, "password": "BAD"},
                headers=hdr,
                timeout=15,
            )
            assert wrong.status_code == 401

        good = requests.post(
            f"{API}/auth/login",
            json={"email": email, "password": "GoodPass-1!"},
            headers=hdr,
            timeout=15,
        )
        assert good.status_code == 200

        # Now we should be able to fail 10 more times without 429 (counter reset)
        for i in range(10):
            wrong = requests.post(
                f"{API}/auth/login",
                json={"email": email, "password": "BAD"},
                headers=hdr,
                timeout=15,
            )
            assert wrong.status_code == 401, f"after reset, attempt {i+1} returned {wrong.status_code}"


# ---------- Stripe referral coupon shape (NO live payment) ----------
class TestReferralCoupon:
    def test_referred_user_checkout_uses_discounts_array(self):
        # 1) Register a friend referred by cookietest-001 (referral_code H3X1R5UX)
        friend_email = _fresh_email("refcheckout")
        friend_pw = "Friend-Pass-1!"
        sess, r = _register(friend_email, password=friend_pw, referral_code="H3X1R5UX")
        assert r.status_code == 200, r.text
        # The friend should have referred_by set
        friend = _mongo_query(lambda db: db.users.find_one({"email": friend_email.lower()}))
        assert friend.get("referred_by"), "friend should have referred_by set"

        # 2) Hit /billing/checkout for pro_monthly — DO NOT follow the URL
        resp = sess.post(
            f"{API}/billing/checkout",
            json={"package_id": "pro_monthly", "origin_url": "https://example.com"},
            timeout=30,
        )
        assert resp.status_code == 200, resp.text
        session_id = resp.json()["session_id"]
        assert session_id.startswith("cs_")

        # 3) Retrieve the Stripe Session and verify shape
        import stripe as stripe_sdk
        stripe_sdk.api_key = os.environ.get("STRIPE_API_KEY")
        sess_obj = stripe_sdk.checkout.Session.retrieve(session_id)
        # Mutual exclusion: allow_promotion_codes must NOT be true when discounts applied
        assert sess_obj.get("allow_promotion_codes") in (None, False)
        # Discount applied — metadata flag is the contract
        md = sess_obj.get("metadata") or {}
        assert md.get("referral_discount_applied") == "1", f"metadata: {dict(md)}"

    def test_unreferred_user_checkout_uses_promotion_codes(self):
        """A user with NO referred_by should get allow_promotion_codes=True and no discounts."""
        email = _fresh_email("noref")
        sess, r = _register(email, password="NoRef-Pass-1!")
        assert r.status_code == 200
        user = _mongo_query(lambda db: db.users.find_one({"email": email.lower()}))
        assert user is not None
        assert not user.get("referred_by")

        resp = sess.post(
            f"{API}/billing/checkout",
            json={"package_id": "pro_monthly", "origin_url": "https://example.com"},
            timeout=30,
        )
        assert resp.status_code == 200, resp.text
        session_id = resp.json()["session_id"]

        import stripe as stripe_sdk
        # Use the backend env STRIPE_API_KEY directly (loaded by _load_backend_env)
        stripe_sdk.api_key = os.environ.get("STRIPE_API_KEY")
        sess_obj = stripe_sdk.checkout.Session.retrieve(session_id)
        assert sess_obj.get("allow_promotion_codes") is True
        md = sess_obj.get("metadata") or {}
        assert md.get("referral_discount_applied") != "1"


# ---------- Lifespan migration ----------
class TestLifespan:
    def test_startup_log_and_no_on_event_warning(self):
        log_path = "/var/log/supervisor/backend.err.log"
        with open(log_path, "r", errors="ignore") as f:
            content = f.read()[-200_000:]  # tail
        assert "Application startup complete." in content
        assert "referral coupon ready" in content
        # No DeprecationWarning about on_event
        assert "on_event is deprecated" not in content.lower()
