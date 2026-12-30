"""PersonaForge AI backend integration tests."""
import os
import time
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://adaptive-dialogue.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"


@pytest.fixture(scope="session")
def user_creds():
    return {
        "email": f"qa-{uuid.uuid4().hex[:10]}@personaforge.io",
        "password": "Cockpit-Test-1",
        "display_name": "QA Operator",
    }


@pytest.fixture(scope="session")
def auth(user_creds):
    r = requests.post(f"{API}/auth/register", json=user_creds, timeout=30)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "token" in data and data["user"]["email"] == user_creds["email"]
    return data


@pytest.fixture
def headers(auth):
    return {"Authorization": f"Bearer {auth['token']}"}


# ----- Health -----
def test_root():
    r = requests.get(f"{API}/", timeout=15)
    assert r.status_code == 200
    assert r.json().get("status") == "ok"


# ----- Auth -----
def test_login_after_register(user_creds, auth):
    r = requests.post(f"{API}/auth/login", json={"email": user_creds["email"], "password": user_creds["password"]}, timeout=15)
    assert r.status_code == 200
    assert r.json()["user"]["email"] == user_creds["email"]


def test_login_bad_pw(user_creds, auth):
    r = requests.post(f"{API}/auth/login", json={"email": user_creds["email"], "password": "wrong"}, timeout=15)
    assert r.status_code == 401


def test_duplicate_register(user_creds, auth):
    r = requests.post(f"{API}/auth/register", json=user_creds, timeout=15)
    assert r.status_code == 400


def test_me(headers):
    r = requests.get(f"{API}/auth/me", headers=headers, timeout=15)
    assert r.status_code == 200


# ----- 401 on protected endpoints -----
@pytest.mark.parametrize("method,path", [
    ("GET", "/personas"),
    ("POST", "/sessions"),
    ("POST", "/sessions/abc/turn/text"),
    ("GET", "/sessions/abc/messages"),
    ("PUT", "/personas/abc"),
    ("DELETE", "/personas/abc"),
])
def test_protected_requires_auth(method, path):
    r = requests.request(method, f"{API}{path}", json={}, timeout=15)
    assert r.status_code == 401, f"{method} {path} => {r.status_code}"


# ----- Personas -----
def test_list_starters(headers):
    r = requests.get(f"{API}/personas", headers=headers, timeout=15)
    assert r.status_code == 200
    personas = r.json()
    starters = [p for p in personas if p.get("is_starter")]
    assert len(starters) == 6
    ids = {p["id"] for p in starters}
    assert "starter-noir-detective" in ids


def test_create_update_delete_persona(headers):
    payload = {
        "name": "TEST_Persona",
        "archetype": "Test archetype",
        "voice": "onyx",
        "objective": "Drive test conversation",
        "backstory": "qa",
        "style": "neutral",
        "speed": 1.0,
        "category": "custom",
    }
    r = requests.post(f"{API}/personas", json=payload, headers=headers, timeout=15)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]

    # Verify persistence via GET
    r2 = requests.get(f"{API}/personas/{pid}", headers=headers, timeout=15)
    assert r2.status_code == 200
    assert r2.json()["name"] == "TEST_Persona"

    # Update
    payload["name"] = "TEST_Persona_Updated"
    r3 = requests.put(f"{API}/personas/{pid}", json=payload, headers=headers, timeout=15)
    assert r3.status_code == 200
    assert r3.json()["name"] == "TEST_Persona_Updated"

    # Delete
    r4 = requests.delete(f"{API}/personas/{pid}", headers=headers, timeout=15)
    assert r4.status_code == 200

    # Verify gone
    r5 = requests.get(f"{API}/personas/{pid}", headers=headers, timeout=15)
    assert r5.status_code == 404


# ----- Voices -----
def test_voices_list():
    r = requests.get(f"{API}/voices", timeout=15)
    assert r.status_code == 200
    assert len(r.json()["voices"]) >= 9


# ----- TTS preview -----
def test_tts_preview(headers):
    r = requests.post(f"{API}/tts/preview", json={"text": "Hello operator.", "voice": "onyx", "speed": 1.0}, headers=headers, timeout=60)
    assert r.status_code == 200
    assert r.headers.get("content-type", "").startswith("audio/")
    assert len(r.content) > 1000


# ----- Sessions + Turn Text (E2E with Claude + TTS) -----
@pytest.fixture(scope="session")
def session_id(auth):
    h = {"Authorization": f"Bearer {auth['token']}"}
    r = requests.post(f"{API}/sessions", json={"persona_id": "starter-noir-detective"}, headers=h, timeout=20)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_session_created(session_id, headers):
    r = requests.get(f"{API}/sessions/{session_id}", headers=headers, timeout=15)
    assert r.status_code == 200
    assert r.json()["persona_id"] == "starter-noir-detective"


def test_turn_text_e2e(session_id, headers):
    r = requests.post(
        f"{API}/sessions/{session_id}/turn/text",
        json={"text": "Detective, where were you last night?"},
        headers=headers,
        timeout=120,
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["role"] == "assistant"
    assert data["text"] and len(data["text"]) > 5
    assert data["audio_b64"] and len(data["audio_b64"]) > 1000


def test_messages_list(session_id, headers):
    r = requests.get(f"{API}/sessions/{session_id}/messages", headers=headers, timeout=15)
    assert r.status_code == 200
    msgs = r.json()
    assert len(msgs) >= 2
    roles = [m["role"] for m in msgs]
    assert "user" in roles and "assistant" in roles


def test_sessions_list(session_id, headers):
    r = requests.get(f"{API}/sessions", headers=headers, timeout=15)
    assert r.status_code == 200
    assert any(s["id"] == session_id for s in r.json())
