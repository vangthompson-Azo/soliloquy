"""
Backend tests — Soliloquy iteration 3.
Covers:
- httpOnly cookie auth (sl_auth) on register/login/logout/me
- Bearer-token fallback
- Avatar gallery + Gemini Nano Banana generation
- User avatar persistence + validation
- Persona memory + voice_settings round-trip
- TTS sanitizer end-to-end (POST /sessions/:id/turn/text)
"""
import os
import uuid
import time
import pytest
import requests

def _read_frontend_env():
    try:
        with open("/app/frontend/.env") as f:
            for line in f:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return None

BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or _read_frontend_env() or "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL not configured"
API = f"{BASE_URL}/api"

SEEDED = {"email": "cookietest-001@soliloquy.io", "password": "REPLACE_WITH_TEST_PASSWORD"}


# ---------- session/fixtures ----------
@pytest.fixture(scope="module")
def cookie_session():
    """Logs in the seeded user; cookie auto-stored in the session."""
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=SEEDED, timeout=20)
    if r.status_code != 200:
        # fallback: register
        r = s.post(f"{API}/auth/register", json={**SEEDED, "display_name": "Cookie Tester"}, timeout=20)
    assert r.status_code == 200, f"login/register failed: {r.status_code} {r.text}"
    assert "sl_auth" in s.cookies, "sl_auth cookie was not set on login"
    return s


@pytest.fixture(scope="module")
def login_payload():
    """Plain login to capture token for Bearer-header fallback test."""
    r = requests.post(f"{API}/auth/login", json=SEEDED, timeout=20)
    assert r.status_code == 200
    return r.json()


# ---------- Auth: cookie + bearer ----------
class TestAuthCookie:
    def test_register_sets_cookie(self):
        s = requests.Session()
        email = f"qa-{uuid.uuid4().hex[:8]}@soliloquy.io"
        r = s.post(f"{API}/auth/register",
                   json={"email": email, "password": "Pass-Word-1", "display_name": "QA Temp"},
                   timeout=20)
        assert r.status_code == 200, r.text
        # Cookie present
        assert "sl_auth" in s.cookies
        # Validate cookie attrs via Set-Cookie header
        sc = r.headers.get("set-cookie", "").lower()
        assert "httponly" in sc, f"cookie not httpOnly: {sc}"
        assert "secure" in sc, f"cookie not Secure: {sc}"
        # JSON contract preserved
        body = r.json()
        assert "token" in body and isinstance(body["token"], str) and len(body["token"]) > 10
        assert body["user"]["email"] == email

    def test_login_sets_cookie_and_returns_token(self, cookie_session):
        # Already exercised in fixture; assert cookie attrs from a fresh login.
        s = requests.Session()
        r = s.post(f"{API}/auth/login", json=SEEDED, timeout=20)
        assert r.status_code == 200
        sc = r.headers.get("set-cookie", "").lower()
        assert "sl_auth=" in sc and "httponly" in sc and "secure" in sc

    def test_me_with_cookie_only(self, cookie_session):
        r = cookie_session.get(f"{API}/auth/me", timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["email"] == SEEDED["email"]
        assert "id" in data

    def test_me_with_bearer_fallback(self, login_payload):
        token = login_payload["token"]
        r = requests.get(f"{API}/auth/me",
                         headers={"Authorization": f"Bearer {token}"},
                         timeout=15)
        assert r.status_code == 200, r.text
        assert r.json()["email"] == SEEDED["email"]

    def test_me_without_credentials_unauthorized(self):
        r = requests.get(f"{API}/auth/me", timeout=15)
        assert r.status_code == 401

    def test_logout_clears_cookie(self):
        s = requests.Session()
        s.post(f"{API}/auth/login", json=SEEDED, timeout=20)
        assert "sl_auth" in s.cookies
        r = s.post(f"{API}/auth/logout", timeout=15)
        assert r.status_code == 200
        # Either cookie removed from jar OR cleared via Max-Age=0 in response
        sc = r.headers.get("set-cookie", "").lower()
        cleared = ("sl_auth" not in s.cookies) or ("max-age=0" in sc) or ('sl_auth=""' in sc) or ("sl_auth=;" in sc)
        assert cleared, f"logout did not clear cookie. cookies={s.cookies} set-cookie={sc}"
        # And subsequent /me without cookie is 401
        s2 = requests.Session()
        r2 = s2.get(f"{API}/auth/me", timeout=15)
        assert r2.status_code == 401


# ---------- Avatars ----------
class TestAvatars:
    def test_presets_returns_12(self, cookie_session):
        r = requests.get(f"{API}/avatars/presets", timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert "presets" in data
        assert len(data["presets"]) == 12
        # Each should be /avatars/preset/N.svg
        for p in data["presets"]:
            assert p.startswith("/avatars/preset/") and p.endswith(".svg")

    def test_preset_svg_files_reachable_on_frontend(self):
        # The /avatars/preset/N.svg paths are static files served by the frontend.
        for i in range(1, 13):
            url = f"{BASE_URL}/avatars/preset/{i}.svg"
            r = requests.get(url, timeout=15)
            assert r.status_code == 200, f"{url} returned {r.status_code}"
            ct = r.headers.get("content-type", "")
            assert "svg" in ct or "xml" in ct or r.text.lstrip().startswith("<"), f"{url} not SVG: ct={ct}"

    def test_update_user_avatar_with_preset(self, cookie_session):
        r = cookie_session.put(f"{API}/account/avatar",
                               json={"avatar_url": "/avatars/preset/3.svg"},
                               timeout=15)
        assert r.status_code == 200, r.text
        assert r.json().get("ok") is True
        # Persisted on /auth/me
        me = cookie_session.get(f"{API}/auth/me", timeout=15).json()
        assert me.get("avatar_url") == "/avatars/preset/3.svg"

    def test_update_user_avatar_rejects_external_url(self, cookie_session):
        r = cookie_session.put(f"{API}/account/avatar",
                               json={"avatar_url": "http://evil.com/x.png"},
                               timeout=15)
        assert r.status_code == 400, r.text

    @pytest.mark.timeout(60)
    def test_generate_avatar_returns_data_url(self, cookie_session):
        r = cookie_session.post(f"{API}/avatars/generate",
                                json={"prompt": "1940s noir detective fedora cigarette rain alley"},
                                timeout=60)
        assert r.status_code == 200, f"{r.status_code} {r.text[:300]}"
        data = r.json()
        assert "avatar_url" in data
        assert data["avatar_url"].startswith("data:image/"), data["avatar_url"][:40]
        # Non-trivial length
        assert len(data["avatar_url"]) > 500


# ---------- Persona memory + voice_settings ----------
class TestPersonaMemoryAndVoiceSettings:
    def test_create_persona_with_memories_and_voice_tuning(self, cookie_session):
        payload = {
            "name": f"TEST_Memory_{uuid.uuid4().hex[:6]}",
            "archetype": "Test archetype",
            "voice": "alloy",
            "objective": "Test memory + voice tuning round-trip.",
            "backstory": "Backstory for memory test.",
            "style": "calm",
            "speed": 1.0,
            "memories": "Knows the user's late partner.",
            "stability": 0.3,
            "style_strength": 0.7,
            "similarity_boost": 0.6,
            "use_speaker_boost": False,
        }
        r = cookie_session.post(f"{API}/personas", json=payload, timeout=20)
        assert r.status_code == 200, r.text
        created = r.json()
        assert "id" in created
        pid = created["id"]
        # Round-trip via GET
        r2 = cookie_session.get(f"{API}/personas/{pid}", timeout=15)
        assert r2.status_code == 200
        got = r2.json()
        assert got["memories"] == "Knows the user's late partner."
        assert abs(got["stability"] - 0.3) < 1e-6
        assert abs(got["style_strength"] - 0.7) < 1e-6
        assert abs(got["similarity_boost"] - 0.6) < 1e-6
        assert got["use_speaker_boost"] is False
        # Cleanup
        cookie_session.delete(f"{API}/personas/{pid}", timeout=15)


# ---------- TTS sanitizer end-to-end via /sessions/:id/turn/text ----------
class TestTtsTurnText:
    @pytest.mark.timeout(60)
    def test_turn_text_returns_audio(self, cookie_session):
        # Use the noir starter — fastest, deterministic enough.
        r = cookie_session.post(f"{API}/sessions",
                                json={"persona_id": "starter-noir-detective"},
                                timeout=20)
        assert r.status_code == 200, r.text
        sess_id = r.json()["id"]
        r2 = cookie_session.post(f"{API}/sessions/{sess_id}/turn/text",
                                 json={"text": "Detective, where were you last night? Be specific."},
                                 timeout=60)
        assert r2.status_code == 200, f"{r2.status_code} {r2.text[:300]}"
        data = r2.json()
        # Best-effort: locate audio_b64 and text fields anywhere in the response
        # (the API has used both shapes historically — `assistant` vs `message`).
        flat = str(data)
        assert "audio_b64" in flat, f"no audio_b64 key in response: {flat[:300]}"
        # Find non-empty audio_b64
        def _find(d, key):
            if isinstance(d, dict):
                if key in d and d[key]:
                    return d[key]
                for v in d.values():
                    f = _find(v, key)
                    if f:
                        return f
            elif isinstance(d, list):
                for v in d:
                    f = _find(v, key)
                    if f:
                        return f
            return None
        audio = _find(data, "audio_b64")
        assert audio and isinstance(audio, str) and len(audio) > 100, "audio_b64 missing or too small"
        text = _find(data, "text")
        assert text and isinstance(text, str), "no text field in response"
        # Cleanup
        cookie_session.delete(f"{API}/sessions/{sess_id}", timeout=15)


# ---------- Billing under cookie auth (no real checkout) ----------
class TestBillingCookieAuth:
    def test_billing_me_with_cookie(self, cookie_session):
        r = cookie_session.get(f"{API}/billing/me", timeout=15)
        assert r.status_code == 200, r.text
