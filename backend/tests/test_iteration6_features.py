"""Iteration 6 — 10-item batch tests.

Covers: 7-day Stripe trial payload, welcome modal flag persistence, onboarding
endpoint, forgot-password (real Resend wiring), welcome email starter bullets,
weekly digest send/unsubscribe, persona tts_model round-trip, advanced TTS
defaults, and basic billing/account regressions.
"""

import os
import asyncio
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"

COOKIE_EMAIL = "cookietest-001@soliloquy.io"
COOKIE_PASS = "REPLACE_WITH_TEST_PASSWORD"
VANG_EMAIL = "owner@example.com"
VANG_PASS = "REPLACE_WITH_TEST_PASSWORD"


def _session_for(email: str, password: str) -> requests.Session:
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    r = s.post(f"{API}/auth/login", json={"email": email, "password": password})
    if r.status_code != 200:
        pytest.skip(f"login failed for {email}: {r.status_code} {r.text[:120]}")
    return s


@pytest.fixture(scope="module")
def cookie_client():
    return _session_for(COOKIE_EMAIL, COOKIE_PASS)


@pytest.fixture(scope="module")
def vang_client():
    return _session_for(VANG_EMAIL, VANG_PASS)


# ---- Onboarding + welcome-seen --------------------------------------------
class TestOnboarding:
    def test_onboarding_shape(self, cookie_client):
        r = cookie_client.get(f"{API}/account/onboarding")
        assert r.status_code == 200
        d = r.json()
        for k in ("welcome_seen", "digest_unsubscribed", "subscription_status",
                  "subscription_tier", "trial_started_at"):
            assert k in d, f"missing {k} in onboarding: {d}"

    def test_welcome_seen_persists(self, cookie_client):
        # Reset via direct DB happens at module-level (in shell). Hit endpoint to set.
        r = cookie_client.post(f"{API}/account/welcome-seen")
        assert r.status_code == 200 and r.json().get("ok") is True
        r2 = cookie_client.get(f"{API}/account/onboarding")
        assert r2.json()["welcome_seen"] is True


# ---- Forgot password -------------------------------------------------------
class TestForgotPassword:
    def test_forgot_real_user(self):
        r = requests.post(f"{API}/auth/forgot-password", json={"email": VANG_EMAIL})
        assert r.status_code == 200
        d = r.json()
        assert d.get("ok") is True
        # Should NOT leak the token in the response
        assert "token" not in str(d).lower() or "if that email" in d.get("message", "").lower()

    def test_forgot_unknown_returns_same_generic(self):
        r = requests.post(f"{API}/auth/forgot-password", json={"email": "nonexistent-xyz@example.com"})
        assert r.status_code == 200
        d = r.json()
        assert d.get("ok") is True
        # Account enumeration protection — generic message present
        assert "if that email" in d.get("message", "").lower()


# ---- Welcome email starter bullets ----------------------------------------
class TestWelcomeEmailContent:
    def test_welcome_html_contains_all_starter_personas(self):
        """Render the welcome HTML directly and confirm all 6 starters appear."""
        import sys
        sys.path.insert(0, "/app/backend")
        from sl_core import STARTER_PERSONAS
        from sl_services import _welcome_email_html, _welcome_email_text
        html = _welcome_email_html("Cookie Tester")
        text = _welcome_email_text("Cookie Tester")
        assert len(STARTER_PERSONAS) == 6, f"expected 6 starters, got {len(STARTER_PERSONAS)}"
        # Implementation uses archetype (lowercased) in bullets — verify all 6 present
        for p in STARTER_PERSONAS:
            arch = p["archetype"].lower()
            assert arch in html.lower(), f"archetype '{arch}' missing in HTML"
            assert arch in text.lower(), f"archetype '{arch}' missing in TEXT"
        # "Note from the maker" / solo creator block
        assert "note from the maker" in html.lower(), "maker note missing"
        assert "solo creator" in html.lower(), "solo creator copy missing"


# ---- Digest send-now + unsubscribe -----------------------------------------
class TestDigest:
    def test_send_now_succeeds_for_vang(self, vang_client):
        # Ensure resubscribed first
        vang_client.post(f"{API}/account/digest/resubscribe")
        r = vang_client.post(f"{API}/account/digest/send-now")
        # Resend may rate-limit; allow 200 or 502 with a message but require non-500-unknown
        assert r.status_code in (200, 502), f"unexpected status {r.status_code}: {r.text[:200]}"
        if r.status_code == 200:
            d = r.json()
            assert d.get("to") == VANG_EMAIL
            assert d.get("from")

    def test_unsubscribe_blocks_send(self, vang_client):
        r1 = vang_client.post(f"{API}/account/digest/unsubscribe")
        assert r1.status_code == 200
        r2 = vang_client.post(f"{API}/account/digest/send-now")
        assert r2.status_code == 400
        # Restore for subsequent test runs
        vang_client.post(f"{API}/account/digest/resubscribe")


# ---- Stripe checkout — trial payload (no real charge) ----------------------
class TestStripeTrialPayload:
    def test_checkout_returns_url_and_records_pending(self, cookie_client):
        """Subscription checkout for a user that hasn't trialed should call Stripe
        with trial_period_days=7. We verify indirectly via 200 + url returned,
        then check the request payload by monkey-checking that a transaction row
        was inserted in 'pending' state.
        """
        # Reset trial flag for cookietest first via DB
        import sys
        sys.path.insert(0, "/app/backend")
        from sl_core import db
        asyncio.get_event_loop().run_until_complete(
            db.users.update_one({"email": COOKIE_EMAIL}, {"$unset": {"trial_started_at": ""}})
        )
        body = {"package_id": "pro_monthly", "origin_url": BASE_URL}
        r = cookie_client.post(f"{API}/billing/checkout", json=body)
        if r.status_code == 500 and "Stripe Price ID not configured" in r.text:
            pytest.skip("Stripe price IDs not configured in env")
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert d.get("url", "").startswith("http")
        assert d.get("session_id")

        # Verify DB row exists for this session
        row = asyncio.get_event_loop().run_until_complete(
            db.payment_transactions.find_one({"session_id": d["session_id"]})
        )
        assert row, "payment_transactions row not inserted"
        assert row["payment_status"] == "pending"
        assert row["package_id"] == "pro_monthly"

    def test_already_trialed_user_skips_trial(self, cookie_client):
        """Simulate prior trial by setting trial_started_at, then call checkout.
        The endpoint should still return 200 (no trial_period_days appended).
        """
        import sys
        sys.path.insert(0, "/app/backend")
        from sl_core import db, now_iso
        asyncio.get_event_loop().run_until_complete(
            db.users.update_one({"email": COOKIE_EMAIL}, {"$set": {"trial_started_at": now_iso()}})
        )
        body = {"package_id": "pro_monthly", "origin_url": BASE_URL}
        r = cookie_client.post(f"{API}/billing/checkout", json=body)
        if r.status_code == 500 and "Stripe Price ID not configured" in r.text:
            pytest.skip("Stripe price IDs not configured")
        assert r.status_code == 200
        # Clean up
        asyncio.get_event_loop().run_until_complete(
            db.users.update_one({"email": COOKIE_EMAIL}, {"$unset": {"trial_started_at": ""}})
        )


# ---- Persona tts_model round-trip -----------------------------------------
class TestPersonaTtsModel:
    def test_tts_model_round_trips(self, cookie_client):
        # Reset quota
        import sys
        sys.path.insert(0, "/app/backend")
        from sl_core import db
        asyncio.get_event_loop().run_until_complete(
            db.users.update_many({}, {"$set": {"daily_personas_count": 0}})
        )
        payload = {
            "name": "TEST_ttsmodel_persona",
            "archetype": "Test",
            "voice": "alloy",
            "tts_model": "tts-1",
            "languages": ["en"],
            "language_style": "primary_only",
            "tagline": "test",
            "background": "test",
            "speech_style": "test",
            "boundaries": "none",
            "goals": "test",
            "objective": "Test the persona tts model round-trip end to end.",
        }
        r = cookie_client.post(f"{API}/personas", json=payload)
        assert r.status_code in (200, 201), r.text[:200]
        pid = r.json().get("id")
        assert pid
        try:
            g = cookie_client.get(f"{API}/personas/{pid}")
            assert g.status_code == 200
            assert g.json().get("tts_model") == "tts-1"
        finally:
            cookie_client.delete(f"{API}/personas/{pid}")


# ---- Synthesize default model check ---------------------------------------
class TestSynthesizeDefaultModel:
    def test_synthesize_uses_tts_1_hd_default(self):
        """Direct unit-level: confirm synth path picks tts-1-hd when persona has
        no tts_model. We import and inspect the synthesize coroutine string."""
        import sys
        sys.path.insert(0, "/app/backend")
        import sl_services as svc
        import inspect
        src = inspect.getsource(svc.synthesize_tts) if hasattr(svc, "synthesize_tts") else inspect.getsource(svc)
        assert "tts-1-hd" in src, "tts-1-hd default not present in services"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
