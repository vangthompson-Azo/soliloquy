"""Phase 3 — Live integration tests for ambient music.

Runs against the deployed preview URL. Covers:
- public catalog (empty + populated)
- admin CRUD (add-by-URL, toggle, delete)
- admin upload happy-path + MIME rejection + empty rejection
- object-storage passthrough (prefix lock + traversal reject)
- session music PUT (valid, unknown track, volume bounds, ownership)
- SessionOut hydration (music_track_id/music_volume defaults)
- non-admin 403 on admin routes
"""
from __future__ import annotations

import io
import os
import struct
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL", "https://adaptive-dialogue.preview.emergentagent.com").rstrip("/")
API = f"{BASE}/api"

ADMIN_EMAIL = "cookietest-001@soliloquy.io"
ADMIN_PASS = "REPLACE_WITH_TEST_PASSWORD"


def _login(email, password):
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=20)
    assert r.status_code == 200, f"login failed {r.status_code}: {r.text}"
    return s


@pytest.fixture(scope="module")
def admin_session():
    return _login(ADMIN_EMAIL, ADMIN_PASS)


@pytest.fixture(scope="module")
def non_admin_session():
    # Register a throwaway user
    s = requests.Session()
    import uuid
    email = f"qa-music-{uuid.uuid4().hex[:8]}@soliloquy.io"
    payload = {"email": email, "password": "Cockpit-Test-1", "display_name": "QA Music"}
    r = s.post(f"{API}/auth/register", json=payload, timeout=20)
    if r.status_code not in (200, 201):
        # Fallback: try login
        r2 = s.post(f"{API}/auth/login", json={"email": email, "password": "Cockpit-Test-1"}, timeout=20)
        assert r2.status_code == 200, f"register+login failed: {r.status_code}/{r.text}"
    return s, email


@pytest.fixture(scope="module")
def created_track(admin_session):
    """Create a URL-based track. Yields track dict; delete on teardown."""
    body = {
        "title": "TEST_Ambient_Live",
        "url": "https://example.com/test-ambient.mp3",
        "artist": "QA",
        "license": "CC0",
        "mood_tags": ["calm", "test"],
        "category": "test",
    }
    r = admin_session.post(f"{API}/admin/music/tracks", json=body, timeout=20)
    assert r.status_code == 200, f"create failed: {r.status_code} {r.text}"
    track = r.json()
    yield track
    # cleanup
    admin_session.delete(f"{API}/admin/music/tracks/{track['id']}", timeout=20)


# ---------- Public catalog ----------
class TestPublicCatalog:
    def test_list_tracks_public_no_auth(self):
        r = requests.get(f"{API}/music/tracks", timeout=20)
        assert r.status_code == 200
        data = r.json()
        assert "tracks" in data
        assert isinstance(data["tracks"], list)

    def test_only_active_tracks_returned(self, admin_session, created_track):
        # Toggle inactive
        tid = created_track["id"]
        r = admin_session.put(f"{API}/admin/music/tracks/{tid}/toggle",
                              json={"is_active": False}, timeout=20)
        assert r.status_code == 200
        # Public list should NOT include it
        r2 = requests.get(f"{API}/music/tracks", timeout=20)
        assert r2.status_code == 200
        ids = [t["id"] for t in r2.json()["tracks"]]
        assert tid not in ids
        # Toggle back on for downstream tests
        admin_session.put(f"{API}/admin/music/tracks/{tid}/toggle",
                          json={"is_active": True}, timeout=20)


# ---------- Admin CRUD ----------
class TestAdminCRUD:
    def test_add_track_id_format(self, created_track):
        assert created_track["id"].startswith("amb-")
        assert len(created_track["id"]) == len("amb-") + 12
        assert created_track["title"] == "TEST_Ambient_Live"
        assert created_track["is_active"] is True

    def test_admin_list_includes_inactive(self, admin_session, created_track):
        tid = created_track["id"]
        admin_session.put(f"{API}/admin/music/tracks/{tid}/toggle",
                          json={"is_active": False}, timeout=20)
        r = admin_session.get(f"{API}/admin/music/tracks", timeout=20)
        assert r.status_code == 200
        ids = [t["id"] for t in r.json()["tracks"]]
        assert tid in ids
        admin_session.put(f"{API}/admin/music/tracks/{tid}/toggle",
                          json={"is_active": True}, timeout=20)

    def test_toggle_flips_is_active(self, admin_session, created_track):
        tid = created_track["id"]
        r = admin_session.put(f"{API}/admin/music/tracks/{tid}/toggle",
                              json={"is_active": False}, timeout=20)
        assert r.status_code == 200
        assert r.json()["is_active"] is False
        r2 = admin_session.put(f"{API}/admin/music/tracks/{tid}/toggle",
                               json={"is_active": True}, timeout=20)
        assert r2.json()["is_active"] is True

    def test_delete_track_and_verify_gone(self, admin_session):
        body = {"title": "TEST_ToDelete", "url": "https://example.com/x.mp3"}
        r = admin_session.post(f"{API}/admin/music/tracks", json=body, timeout=20)
        tid = r.json()["id"]
        d = admin_session.delete(f"{API}/admin/music/tracks/{tid}", timeout=20)
        assert d.status_code == 200
        # Not found on second delete
        d2 = admin_session.delete(f"{API}/admin/music/tracks/{tid}", timeout=20)
        assert d2.status_code == 404

    def test_add_rejects_non_http_url(self, admin_session):
        r = admin_session.post(f"{API}/admin/music/tracks",
                               json={"title": "T", "url": "ftp://x.com/a.mp3"}, timeout=20)
        assert r.status_code == 400


# ---------- Non-admin forbidden ----------
class TestNonAdmin403:
    def test_post_admin_track_403(self, non_admin_session):
        s, _ = non_admin_session
        r = s.post(f"{API}/admin/music/tracks", json={"title": "x", "url": "https://a.com/a.mp3"}, timeout=20)
        assert r.status_code == 403

    def test_get_admin_track_403(self, non_admin_session):
        s, _ = non_admin_session
        r = s.get(f"{API}/admin/music/tracks", timeout=20)
        assert r.status_code == 403

    def test_toggle_admin_403(self, non_admin_session):
        s, _ = non_admin_session
        r = s.put(f"{API}/admin/music/tracks/anything/toggle", json={"is_active": True}, timeout=20)
        assert r.status_code == 403

    def test_delete_admin_403(self, non_admin_session):
        s, _ = non_admin_session
        r = s.delete(f"{API}/admin/music/tracks/anything", timeout=20)
        assert r.status_code == 403

    def test_upload_admin_403(self, non_admin_session):
        s, _ = non_admin_session
        files = {"file": ("t.mp3", b"\x00\x00\x00", "audio/mpeg")}
        data = {"title": "x"}
        r = s.post(f"{API}/admin/music/upload", files=files, data=data, timeout=20)
        assert r.status_code == 403


# ---------- Upload ----------
def _tiny_mp3_bytes() -> bytes:
    # Minimal ID3v2 header + a few silence frame stubs. Not a valid decodable
    # mp3, but non-empty and enough to test the upload path (server accepts
    # based on MIME, not decoding).
    return b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" * 32


class TestAdminUpload:
    def test_upload_happy_path_lands_in_music_prefix(self, admin_session):
        files = {"file": ("silence.mp3", _tiny_mp3_bytes(), "audio/mpeg")}
        data = {"title": "TEST_Upload_Silence", "category": "test"}
        r = admin_session.post(f"{API}/admin/music/upload", files=files, data=data, timeout=30)
        # Accept 200 (uploaded) or 502 (object storage unreachable in preview)
        if r.status_code == 502:
            pytest.skip("Object storage unreachable in preview env")
        assert r.status_code == 200, f"upload failed: {r.status_code} {r.text}"
        track = r.json()
        assert track["url"].startswith("/api/music/obj/soliloquy/music/")
        assert track["title"] == "TEST_Upload_Silence"
        # cleanup
        admin_session.delete(f"{API}/admin/music/tracks/{track['id']}", timeout=20)

    def test_upload_rejects_non_audio_mime(self, admin_session):
        files = {"file": ("t.png", b"\x89PNG\r\n\x1a\n", "image/png")}
        data = {"title": "TEST_bad"}
        r = admin_session.post(f"{API}/admin/music/upload", files=files, data=data, timeout=20)
        assert r.status_code == 400

    def test_upload_rejects_empty(self, admin_session):
        files = {"file": ("empty.mp3", b"", "audio/mpeg")}
        data = {"title": "TEST_empty"}
        r = admin_session.post(f"{API}/admin/music/upload", files=files, data=data, timeout=20)
        assert r.status_code == 400


# ---------- Object storage passthrough ----------
class TestMusicObjPassthrough:
    def test_prefix_lock_rejects_non_music_prefix(self):
        r = requests.get(f"{API}/music/obj/soliloquy/documents/foo.pdf", timeout=20)
        assert r.status_code == 404

    def test_path_traversal_rejected(self):
        # requests will normalise `..`; use raw call
        import urllib.parse
        path = urllib.parse.quote("../etc/passwd", safe="")
        r = requests.get(f"{API}/music/obj/{path}", timeout=20)
        assert r.status_code in (400, 404)


# ---------- Session music update ----------
@pytest.fixture(scope="module")
def user_session(admin_session):
    """Create a session tied to the admin user for music testing."""
    # Fetch a persona
    r = admin_session.get(f"{API}/personas", timeout=20)
    assert r.status_code == 200
    j = r.json()
    personas = j if isinstance(j, list) else j.get("personas") or []
    pid = personas[0]["id"] if personas else None
    assert pid, f"no persona to test with: {personas}"
    s = admin_session.post(f"{API}/sessions", json={"persona_id": pid}, timeout=20)
    assert s.status_code in (200, 201), f"session create: {s.status_code} {s.text}"
    return s.json()["id"]


class TestSessionMusicUpdate:
    def test_set_valid_track(self, admin_session, user_session, created_track):
        r = admin_session.put(f"{API}/sessions/{user_session}/music",
                              json={"music_track_id": created_track["id"]}, timeout=20)
        assert r.status_code == 200, f"{r.status_code} {r.text}"
        # verify via GET
        g = admin_session.get(f"{API}/sessions/{user_session}", timeout=20)
        assert g.status_code == 200
        assert g.json()["music_track_id"] == created_track["id"]

    def test_set_volume(self, admin_session, user_session):
        r = admin_session.put(f"{API}/sessions/{user_session}/music",
                              json={"music_volume": 0.4}, timeout=20)
        assert r.status_code == 200
        g = admin_session.get(f"{API}/sessions/{user_session}", timeout=20)
        assert abs(g.json()["music_volume"] - 0.4) < 1e-6

    def test_unknown_track_returns_404(self, admin_session, user_session):
        r = admin_session.put(f"{API}/sessions/{user_session}/music",
                              json={"music_track_id": "amb-doesnotexist"}, timeout=20)
        assert r.status_code == 404

    def test_volume_out_of_range_422(self, admin_session, user_session):
        r = admin_session.put(f"{API}/sessions/{user_session}/music",
                              json={"music_volume": 1.5}, timeout=20)
        assert r.status_code == 422
        r2 = admin_session.put(f"{API}/sessions/{user_session}/music",
                               json={"music_volume": -0.1}, timeout=20)
        assert r2.status_code == 422

    def test_ownership_enforced(self, non_admin_session, user_session):
        s, _ = non_admin_session
        r = s.put(f"{API}/sessions/{user_session}/music",
                  json={"music_volume": 0.3}, timeout=20)
        assert r.status_code == 404

    def test_session_out_hydrates_music_fields(self, admin_session, user_session):
        g = admin_session.get(f"{API}/sessions/{user_session}", timeout=20)
        assert g.status_code == 200
        data = g.json()
        assert "music_track_id" in data
        assert "music_volume" in data
        assert isinstance(data["music_volume"], (int, float))
