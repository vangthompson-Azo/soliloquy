"""
Backend tests — Soliloquy iteration 4.
Covers:
- GET /api/languages — 25 langs (15 real + 10 fantasy) + 4 styles
- POST /api/translate — en→es real, en→fantasy:elvish, en→fantasy:klingon, invalid 400
- POST /api/messages/{id}/translate — translate stored msg + cache + 403 for others'
- Persona languages + language_style round-trip
- Fantasy persona end-to-end (session + turn/text + audio_b64)
- CORS preflight from allowed origin returns 200/204 with credentials
"""
import os
import uuid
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
ALLOWED_ORIGIN = "https://adaptive-dialogue.preview.emergentagent.com"

SEEDED = {"email": "cookietest-001@soliloquy.io", "password": "REPLACE_WITH_TEST_PASSWORD"}


# ---------- fixtures ----------
@pytest.fixture(scope="module")
def cookie_session():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json=SEEDED, timeout=20)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    assert "sl_auth" in s.cookies
    return s


@pytest.fixture(scope="module")
def second_user_session():
    """A second, disposable user to test cross-user authorization on translate."""
    s = requests.Session()
    email = f"qa-{uuid.uuid4().hex[:8]}@soliloquy.io"
    r = s.post(f"{API}/auth/register",
               json={"email": email, "password": "Pass-Word-1", "display_name": "QA Temp"},
               timeout=20)
    assert r.status_code == 200, r.text
    return s


# ---------- languages list ----------
class TestLanguagesList:
    def test_languages_endpoint_shape(self, cookie_session):
        # Public endpoint — try anonymous first.
        r = requests.get(f"{API}/languages", timeout=15)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "languages" in data and isinstance(data["languages"], list)
        assert "styles" in data and isinstance(data["styles"], list)

    def test_25_languages_15_real_10_fantasy(self):
        data = requests.get(f"{API}/languages", timeout=15).json()
        langs = data["languages"]
        assert len(langs) == 25, f"expected 25 languages, got {len(langs)}"
        real = [lang for lang in langs if not lang.get("is_fantasy")]
        fantasy = [lang for lang in langs if lang.get("is_fantasy")]
        assert len(real) == 15, f"expected 15 real, got {len(real)}"
        assert len(fantasy) == 10, f"expected 10 fantasy, got {len(fantasy)}"
        codes = {lang["code"] for lang in langs}
        # Sanity checks on key codes
        for code in ("en", "es", "fr", "fantasy:elvish", "fantasy:klingon"):
            assert code in codes, f"missing code: {code}"
        # All fantasy codes namespaced
        for lang in fantasy:
            assert lang["code"].startswith("fantasy:")

    def test_four_language_styles(self):
        data = requests.get(f"{API}/languages", timeout=15).json()
        styles = data["styles"]
        assert len(styles) == 4
        codes = {s["code"] for s in styles}
        assert codes == {"primary_only", "code_switching", "accent_words", "ritual"}


# ---------- ad-hoc translation ----------
class TestTranslate:
    def test_translate_requires_auth(self):
        r = requests.post(f"{API}/translate",
                          json={"text": "Hello, friend.", "target_lang": "es"},
                          timeout=30)
        assert r.status_code == 401, f"expected 401 without auth, got {r.status_code}"

    @pytest.mark.timeout(45)
    def test_translate_english_to_spanish(self, cookie_session):
        r = cookie_session.post(f"{API}/translate",
                                json={"text": "Hello, friend. How are you?", "target_lang": "es"},
                                timeout=45)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["target_lang"] == "es"
        out = data["translated"]
        assert isinstance(out, str) and len(out) > 0
        # Heuristic: Spanish output contains at least one expected character
        assert any(t in out.lower() for t in ("hola", "amig", "cómo", "como", "qué", "tal")), \
            f"Spanish output suspicious: {out!r}"

    @pytest.mark.timeout(45)
    def test_translate_english_to_fantasy_elvish(self, cookie_session):
        r = cookie_session.post(f"{API}/translate",
                                json={"text": "Greetings, my friend. The road is long.",
                                      "target_lang": "fantasy:elvish"},
                                timeout=45)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["target_lang"] == "fantasy:elvish"
        assert isinstance(data["translated"], str) and len(data["translated"]) > 0

    @pytest.mark.timeout(45)
    def test_translate_english_to_fantasy_klingon(self, cookie_session):
        r = cookie_session.post(f"{API}/translate",
                                json={"text": "Today is a good day to die.",
                                      "target_lang": "fantasy:klingon"},
                                timeout=45)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["target_lang"] == "fantasy:klingon"
        assert isinstance(data["translated"], str) and len(data["translated"]) > 0

    def test_translate_unknown_lang_rejected(self, cookie_session):
        r = cookie_session.post(f"{API}/translate",
                                json={"text": "Hello", "target_lang": "xx_nope_lang"},
                                timeout=20)
        assert r.status_code == 400, f"expected 400 for unknown lang, got {r.status_code} {r.text[:200]}"


# ---------- message translation + caching + authorization ----------
class TestMessageTranslateCaching:
    @pytest.fixture(scope="class")
    def assistant_message(self, cookie_session):
        """Create a session, take one text turn, return the assistant message id."""
        r = cookie_session.post(f"{API}/sessions",
                                json={"persona_id": "starter-noir-detective"},
                                timeout=20)
        assert r.status_code == 200, r.text
        sess_id = r.json()["id"]
        r2 = cookie_session.post(f"{API}/sessions/{sess_id}/turn/text",
                                 json={"text": "Tell me where you were last night, detective."},
                                 timeout=60)
        assert r2.status_code == 200, r2.text
        # Find the assistant message id
        msgs_r = cookie_session.get(f"{API}/sessions/{sess_id}/messages", timeout=15)
        assert msgs_r.status_code == 200, msgs_r.text
        msgs = msgs_r.json()
        # Locate last assistant message
        assistant = [m for m in (msgs if isinstance(msgs, list) else msgs.get("messages", []))
                     if m.get("role") == "assistant"]
        assert assistant, f"no assistant messages found in: {msgs}"
        msg = assistant[-1]
        yield {"session_id": sess_id, "message_id": msg["id"]}
        # cleanup
        cookie_session.delete(f"{API}/sessions/{sess_id}", timeout=15)

    @pytest.mark.timeout(60)
    def test_translate_message_first_call_not_cached(self, cookie_session, assistant_message):
        mid = assistant_message["message_id"]
        r = cookie_session.post(f"{API}/messages/{mid}/translate",
                                json={"target_lang": "es"},
                                timeout=45)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "translated" in data
        assert isinstance(data["translated"], str) and len(data["translated"]) > 0
        assert data.get("cached") is False

    def test_translate_message_second_call_cached(self, cookie_session, assistant_message):
        mid = assistant_message["message_id"]
        r = cookie_session.post(f"{API}/messages/{mid}/translate",
                                json={"target_lang": "es"},
                                timeout=20)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data.get("cached") is True, f"expected cached:true on second call, got {data}"

    def test_translate_others_message_forbidden(self, second_user_session, assistant_message):
        mid = assistant_message["message_id"]
        r = second_user_session.post(f"{API}/messages/{mid}/translate",
                                     json={"target_lang": "es"},
                                     timeout=20)
        assert r.status_code == 403, f"expected 403 cross-user, got {r.status_code} {r.text[:200]}"


# ---------- persona languages + language_style ----------
class TestPersonaLanguages:
    def test_persona_languages_and_style_roundtrip(self, cookie_session):
        payload = {
            "name": f"TEST_Spanglish_{uuid.uuid4().hex[:6]}",
            "archetype": "Bilingual barista from Miami",
            "voice": "alloy",
            "objective": "Test bilingual persona round-trip.",
            "backstory": "Cuban-American, code-switches naturally.",
            "style": "warm",
            "speed": 1.0,
            "languages": ["en", "es"],
            "language_style": "code_switching",
        }
        r = cookie_session.post(f"{API}/personas", json=payload, timeout=20)
        assert r.status_code == 200, r.text
        pid = r.json()["id"]
        try:
            r2 = cookie_session.get(f"{API}/personas/{pid}", timeout=15)
            assert r2.status_code == 200, r2.text
            got = r2.json()
            assert got["languages"] == ["en", "es"]
            assert got["language_style"] == "code_switching"
        finally:
            cookie_session.delete(f"{API}/personas/{pid}", timeout=15)

    @pytest.mark.timeout(90)
    def test_fantasy_persona_turn_returns_audio(self, cookie_session):
        payload = {
            "name": f"TEST_Elf_{uuid.uuid4().hex[:6]}",
            "archetype": "Elven loremaster",
            "voice": "alloy",
            "objective": "Speak in Elvish.",
            "backstory": "Lived 3,000 years among the silver trees.",
            "style": "lyrical",
            "speed": 1.0,
            "languages": ["fantasy:elvish"],
            "language_style": "primary_only",
        }
        r = cookie_session.post(f"{API}/personas", json=payload, timeout=20)
        assert r.status_code == 200, r.text
        pid = r.json()["id"]
        try:
            rs = cookie_session.post(f"{API}/sessions", json={"persona_id": pid}, timeout=20)
            assert rs.status_code == 200, rs.text
            sid = rs.json()["id"]
            rt = cookie_session.post(f"{API}/sessions/{sid}/turn/text",
                                     json={"text": "Greetings, loremaster."},
                                     timeout=80)
            assert rt.status_code == 200, rt.text[:400]
            flat = str(rt.json())
            assert "audio_b64" in flat
            # locate audio_b64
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
            audio = _find(rt.json(), "audio_b64")
            assert audio and len(audio) > 100, "audio_b64 missing/too small for fantasy persona"
            cookie_session.delete(f"{API}/sessions/{sid}", timeout=15)
        finally:
            cookie_session.delete(f"{API}/personas/{pid}", timeout=15)


# ---------- CORS ----------
# NOTE: When tested through the public ingress, edge CORS headers can override
# what the FastAPI app sends. To validate the application-level CORS contract
# (what the user actually shipped in server.py), we point these tests at the
# local backend (http://localhost:8001). The public-ingress flow is exercised
# implicitly by the Playwright UI test (cross-origin cookie login).
LOCAL_API = "http://localhost:8001/api"


class TestCORS:
    def test_preflight_from_allowed_origin(self):
        r = requests.options(
            f"{LOCAL_API}/auth/me",
            headers={
                "Origin": ALLOWED_ORIGIN,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
            timeout=15,
        )
        # CORSMiddleware returns 200; some setups return 204. Both fine.
        assert r.status_code in (200, 204), f"preflight status {r.status_code}"
        aco = r.headers.get("access-control-allow-origin", "")
        assert aco == ALLOWED_ORIGIN, f"ACAO mismatch: {aco!r}"
        acc = r.headers.get("access-control-allow-credentials", "").lower()
        assert acc == "true", f"ACAC not true: {acc!r}"

    def test_cors_no_wildcard_with_credentials(self):
        # Server must NEVER respond with `*` while credentials=true.
        r = requests.options(
            f"{LOCAL_API}/auth/me",
            headers={
                "Origin": ALLOWED_ORIGIN,
                "Access-Control-Request-Method": "GET",
            },
            timeout=15,
        )
        aco = r.headers.get("access-control-allow-origin", "")
        assert aco != "*", "ACAO is wildcard but credentials=true (spec violation)"

    def test_login_cross_origin_returns_cookie(self):
        """Browser-style cross-origin login from allowed origin should set cookie."""
        s = requests.Session()
        r = s.post(f"{LOCAL_API}/auth/login",
                   json=SEEDED,
                   headers={"Origin": ALLOWED_ORIGIN},
                   timeout=20)
        assert r.status_code == 200, r.text
        # Cookie may not carry through to requests.Session due to Secure flag on http://,
        # so we check the Set-Cookie header text directly.
        sc = r.headers.get("set-cookie", "").lower()
        assert "sl_auth=" in sc, f"sl_auth cookie not issued: {sc[:200]}"
        aco = r.headers.get("access-control-allow-origin", "")
        assert aco == ALLOWED_ORIGIN, f"ACAO on login = {aco!r}"

    def test_disallowed_origin_not_echoed(self):
        """An origin NOT in CORS_ORIGINS must not be echoed back."""
        r = requests.options(
            f"{LOCAL_API}/auth/me",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "GET",
            },
            timeout=15,
        )
        aco = r.headers.get("access-control-allow-origin", "")
        assert aco != "https://evil.example.com" and aco != "*", \
            f"disallowed origin was echoed: {aco!r}"
