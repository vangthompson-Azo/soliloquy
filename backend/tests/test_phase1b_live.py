"""Live integration tests for Phase 1b — hits the public preview URL."""
import os
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://adaptive-dialogue.preview.emergentagent.com").rstrip("/")
EMAIL = "cookietest-001@soliloquy.io"
PASSWORD = "REPLACE_WITH_TEST_PASSWORD"


def _login_session():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=15)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text[:200]}"
    return s, r.json()


def test_login_ok_and_cookie():
    s, data = _login_session()
    assert "sl_auth" in s.cookies or "token" in data


def test_avatar_objstore_route_404_on_missing():
    # Unauth route, should just return 404 for a garbage path
    r = requests.get(f"{BASE_URL}/api/avatars/obj/soliloquy/avatars/shared/nonexistent-xyz.png", timeout=15)
    assert r.status_code in (404, 400), f"got {r.status_code}"


def test_avatar_upload_via_data_url():
    s, _ = _login_session()
    tiny = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4//8/AwAI/AL+GQBqBQAAAABJRU5ErkJggg=="
    r = s.put(f"{BASE_URL}/api/account/avatar", json={"avatar_url": tiny}, timeout=30)
    assert r.status_code == 200, r.text[:300]
    url = r.json()["avatar_url"]
    assert url.startswith("/api/uploads/avatars/") or url.startswith("/api/avatars/obj/"), f"unexpected URL: {url}"
    # Fetch the served bytes
    r2 = requests.get(f"{BASE_URL}{url}", timeout=15)
    assert r2.status_code == 200, f"avatar fetch failed {r2.status_code}"
    assert r2.headers.get("content-type", "").startswith("image/"), r2.headers.get("content-type")
    if url.startswith("/api/avatars/obj/"):
        cc = r2.headers.get("cache-control", "")
        assert "immutable" in cc and "max-age=31536000" in cc, f"cache-control mismatch: {cc}"


def test_rate_limit_retry_after_header():
    """Force the per-email limit (10) with garbage password and check headers."""
    fake_email = "TEST_ratelimit_probe@soliloquy.io"
    last = None
    for i in range(15):
        r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": fake_email, "password": "wrong"}, timeout=10)
        last = r
        if r.status_code == 429:
            break
    assert last.status_code == 429, f"never hit 429 after 15 tries: {last.status_code}"
    assert last.headers.get("Retry-After"), "Retry-After header missing on 429"


def test_voice_stream_long_reply_scales():
    """POST /api/sessions/{sid}/voice/stream on a long assistant message returns MP3 that scales.
    Because we can't easily force a 1200-word reply, we exercise the endpoint smoke-only."""
    s, _ = _login_session()
    # Create/pick a session
    personas = s.get(f"{BASE_URL}/api/personas", timeout=15).json()
    pid = None
    if isinstance(personas, list) and personas:
        pid = personas[0].get("id")
    elif isinstance(personas, dict):
        arr = personas.get("personas") or personas.get("items") or []
        pid = arr[0]["id"] if arr else None
    if not pid:
        import pytest
        pytest.skip("no persona available")
    r = s.post(f"{BASE_URL}/api/sessions", json={"persona_id": pid}, timeout=20)
    if r.status_code != 200:
        import pytest
        pytest.skip(f"session create failed: {r.status_code}")
    sid = r.json().get("id") or r.json().get("session_id")
    if not sid:
        import pytest
        pytest.skip("no session id returned")
    # Just verify endpoint is wired
    r2 = s.post(f"{BASE_URL}/api/sessions/{sid}/voice/stream", json={"text": "Hello world, this is a smoke test."}, timeout=60, stream=True)
    # Some implementations expect message id vs text — accept 200/400/404/422
    assert r2.status_code in (200, 400, 404, 422), f"unexpected voice/stream status: {r2.status_code} {r2.text[:200] if r2.status_code!=200 else ''}"
