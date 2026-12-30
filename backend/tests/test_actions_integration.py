"""Integration regression test for the new `actions` field exposure across
turn/text, turn/stream SSE, and GET /messages (incl. legacy on-the-fly compute)."""
import os
import json
import uuid
import asyncio
import httpx
import pytest
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
EMAIL = "cookietest-001@soliloquy.io"
PWD = "REPLACE_WITH_TEST_PASSWORD"


@pytest.fixture(scope="module")
def client():
    s = httpx.Client(timeout=120)
    r = s.post(f"{API}/auth/login", json={"email": EMAIL, "password": PWD})
    assert r.status_code == 200, r.text
    yield s
    s.close()


@pytest.fixture(scope="module")
def session_id(client):
    # Use the noir detective starter persona
    r = client.post(f"{API}/sessions", json={"persona_id": "starter-noir-detective"})
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    yield sid
    client.delete(f"{API}/sessions/{sid}")


def test_turn_text_returns_actions_field(client, session_id):
    """POST /sessions/{id}/turn/text -> MessageOut.actions is list[str]."""
    r = client.post(
        f"{API}/sessions/{session_id}/turn/text",
        json={"text": "I have nothing more to say to you, detective."},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert "actions" in data
    assert isinstance(data["actions"], list)
    assert all(isinstance(a, str) for a in data["actions"])
    assert isinstance(data["text"], str) and len(data["text"]) > 0
    assert isinstance(data["audio_b64"], str) and len(data["audio_b64"]) > 100
    # Asterisk/bracket markers should NOT appear in the action strings themselves
    for a in data["actions"]:
        assert "*" not in a
        assert "[" not in a and "]" not in a


def test_messages_endpoint_returns_actions(client, session_id):
    r = client.get(f"{API}/sessions/{session_id}/messages")
    assert r.status_code == 200
    msgs = r.json()
    # Find the assistant message we just generated
    assistants = [m for m in msgs if m["role"] == "assistant"]
    assert len(assistants) >= 1
    for m in assistants:
        assert "actions" in m
        assert isinstance(m["actions"], list)


def test_legacy_message_without_actions_computes_on_the_fly(client, session_id):
    """Insert a raw assistant doc lacking 'actions' field; GET should compute it."""
    from pymongo import MongoClient
    mc = MongoClient(os.environ["MONGO_URL"])
    db = mc[os.environ["DB_NAME"]]
    legacy_id = str(uuid.uuid4())
    db.messages.insert_one({
        "id": legacy_id,
        "session_id": session_id,
        "role": "assistant",
        "text": "*breathes heavily* So you came back. [lights a cigarette]",
        "audio_b64": "",
        "created_at": "2024-01-01T00:00:00Z",
        # NOTE: no 'actions' field — legacy row
    })
    try:
        r = client.get(f"{API}/sessions/{session_id}/messages")
        assert r.status_code == 200
        msg = next((m for m in r.json() if m["id"] == legacy_id), None)
        assert msg is not None, "Legacy message not returned"
        assert isinstance(msg.get("actions"), list)
        assert "breathes heavily" in msg["actions"]
        assert "lights a cigarette" in msg["actions"]
    finally:
        db.messages.delete_one({"id": legacy_id})
        mc.close()


def test_sse_stream_done_event_has_actions(client, session_id):
    """POST /sessions/{id}/turn/stream — last 'done' event JSON includes actions[]."""
    # Use a fresh session to avoid bloating history
    r = client.post(f"{API}/sessions", json={"persona_id": "starter-noir-detective"})
    sid2 = r.json()["id"]
    try:
        last_done = None
        with client.stream(
            "POST", f"{API}/sessions/{sid2}/turn/stream",
            json={"text": "Tell me what you really think, detective."},
        ) as resp:
            assert resp.status_code == 200
            for line in resp.iter_lines():
                if not line or not line.startswith("data:"):
                    continue
                payload = line[len("data:"):].strip()
                try:
                    evt = json.loads(payload)
                except Exception:
                    continue
                if evt.get("type") == "done":
                    last_done = evt
        assert last_done is not None, "No 'done' SSE event received"
        assert "actions" in last_done
        assert isinstance(last_done["actions"], list)
    finally:
        client.delete(f"{API}/sessions/{sid2}")
