"""
Iteration 15 — Streaming TTS + Guardrail + Absence scheduler tests
Tests:
  - /api/sessions/{id}/voice/stream — MP3 streaming, error paths
  - /api/sessions/{id}/turn/stream?stream_audio=false — SSE w/o inline audio
  - /api/sessions/{id}/turn/text — guardrail wiring (no latency)
  - /api/sessions/{id}/turn/audio — regression
  - sl_absence_scheduler._scan_and_nudge — single cycle entrypoint
"""
import asyncio
import os
import sys
import time
import uuid
import json
import io

import pytest
import requests

sys.path.insert(0, "/app/backend")

if not os.environ.get("REACT_APP_BACKEND_URL"):
    # Load frontend/.env manually
    try:
        with open("/app/frontend/.env") as f:
            for line in f:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    os.environ["REACT_APP_BACKEND_URL"] = line.split("=", 1)[1].strip()
                    break
    except Exception:
        pass
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
API = f"{BASE_URL}/api"

TEST_EMAIL = "cookietest-001@soliloquy.io"
TEST_PASS = "REPLACE_WITH_TEST_PASSWORD"


@pytest.fixture(scope="module")
def session():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": TEST_EMAIL, "password": TEST_PASS})
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return s


@pytest.fixture(scope="module")
def persona_id(session):
    r = session.get(f"{API}/personas")
    assert r.status_code == 200
    personas = r.json()
    # Prefer starter-noir-detective (OpenAI voice=onyx)
    for p in personas:
        if p.get("id") == "starter-noir-detective":
            return p["id"]
    return personas[0]["id"]


@pytest.fixture(scope="module")
def sess_id(session, persona_id):
    r = session.post(f"{API}/sessions", json={"persona_id": persona_id})
    assert r.status_code == 200
    return r.json()["id"]


# ---- voice/stream tests ----

def test_voice_stream_returns_valid_mp3(session, sess_id):
    # First do a text turn to get an assistant message_id
    r = session.post(f"{API}/sessions/{sess_id}/turn/text", json={"text": "Hello detective, what's the case?"})
    assert r.status_code == 200, r.text
    asst_id = r.json()["id"]

    # Now hit voice/stream
    r2 = session.post(
        f"{API}/sessions/{sess_id}/voice/stream",
        json={"message_id": asst_id},
        stream=True,
        timeout=30,
    )
    assert r2.status_code == 200, r2.text
    assert "audio/mpeg" in r2.headers.get("content-type", "").lower()
    body = r2.content
    assert len(body) > 2000, f"MP3 too small: {len(body)} bytes"
    # MP3 sync frame (0xFF Ex/Fx) or ID3 tag
    head = body[:3]
    assert head[:3] == b"ID3" or (body[0] == 0xFF and (body[1] & 0xE0) == 0xE0), f"not MP3: {head.hex()}"


def test_voice_stream_404_invalid_message(session, sess_id):
    r = session.post(
        f"{API}/sessions/{sess_id}/voice/stream",
        json={"message_id": "does-not-exist-" + uuid.uuid4().hex},
    )
    assert r.status_code == 404, r.text


def test_voice_stream_400_empty(session, sess_id):
    # Provide a real lookup that yields empty text => expect 400 OR 404
    # Use empty text + no message: results in 400 because no spoken_text
    r = session.post(
        f"{API}/sessions/{sess_id}/voice/stream",
        json={"message_id": "", "text": ""},
    )
    # Empty message_id will hit the "not body.text and body.message_id" branch
    # body.message_id is "" (falsy) so it falls to "if not spoken_text: 400"
    assert r.status_code == 400, r.text


def test_voice_stream_401_unauth():
    r = requests.post(
        f"{API}/sessions/abc/voice/stream",
        json={"message_id": "x"},
    )
    assert r.status_code in (401, 403), r.text


def test_voice_stream_404_other_users_session(session):
    r = session.post(
        f"{API}/sessions/{uuid.uuid4().hex}/voice/stream",
        json={"message_id": "x"},
    )
    assert r.status_code == 404


# ---- SSE turn/stream w/o audio ----

def test_turn_stream_no_audio(session, sess_id):
    url = f"{API}/sessions/{sess_id}/turn/stream?stream_audio=false"
    with session.post(url, json={"text": "Tell me one sentence about the rain."}, stream=True, timeout=60) as r:
        assert r.status_code == 200
        events = []
        for line in r.iter_lines(decode_unicode=True):
            if not line:
                continue
            if line.startswith("data: "):
                try:
                    payload = json.loads(line[6:])
                except Exception:
                    continue
                events.append(payload)
                if payload.get("type") == "done":
                    break
        types = [e.get("type") for e in events]
        assert "done" in types, f"no done event; got types={types}"
        done = [e for e in events if e["type"] == "done"][0]
        for k in ("id", "text", "actions", "mood", "progress", "intent"):
            assert k in done, f"missing {k} in done: {done}"
        audio_evs = [e for e in events if e.get("type") == "audio"]
        if audio_evs:
            assert audio_evs[0].get("b64", "") == "", "audio b64 should be empty when stream_audio=false"


# ---- Guardrail wiring ----

def test_guardrail_fire_and_forget(session, persona_id):
    # Fresh session for clean turn-count modulo
    r = session.post(f"{API}/sessions", json={"persona_id": persona_id})
    sid = r.json()["id"]
    asst_id_5 = None
    for i in range(5):
        t0 = time.time()
        rr = session.post(
            f"{API}/sessions/{sid}/turn/text",
            json={"text": f"turn {i+1}, keep it brief"},
            timeout=90,
        )
        dt = time.time() - t0
        assert rr.status_code == 200, f"turn {i+1} failed: {rr.status_code} {rr.text}"
        # Guardrail must not stall the response excessively (allow up to ~30s for LLM+TTS)
        assert dt < 45, f"turn {i+1} too slow ({dt:.1f}s) — guardrail may be blocking"
        if i == 4:
            asst_id_5 = rr.json()["id"]

    # Wait for background task and inspect mongo via authenticated GET messages
    deadline = time.time() + 15
    drift_score = None
    while time.time() < deadline:
        gm = session.get(f"{API}/sessions/{sid}/messages")
        assert gm.status_code == 200
        msgs = gm.json()
        found = next((m for m in msgs if m.get("id") == asst_id_5), None)
        if found is not None and found.get("drift_score") is not None:
            drift_score = found.get("drift_score")
            break
        time.sleep(1.5)
    # If MessageOut model doesn't surface drift_score in API, check via direct mongo
    if drift_score is None:
        # Direct mongo inspection
        from pymongo import MongoClient
        mongo_url = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
        db_name = os.environ.get("DB_NAME", "test_database")
        with MongoClient(mongo_url) as cli:
            db = cli[db_name]
            doc = db.messages.find_one({"id": asst_id_5})
            assert doc is not None, "asst msg not found in mongo"
            drift_score = doc.get("drift_score")
    assert drift_score is not None, "guardrail did not write drift_score within 15s"
    assert isinstance(drift_score, (int, float))
    assert 0.0 <= float(drift_score) <= 1.0


# ---- turn/audio regression ----

def test_turn_audio_regression(session, sess_id):
    # Send a small webm (we can use synthesized silence; backend will transcribe via whisper)
    # Use a tiny known-good webm bytes - we'll fetch from a prior audio_b64 if exists.
    # Simpler: skip if we can't easily produce webm. Try anyway with a tiny mp3-like dummy.
    # Actually transcription requires a valid audio file. Instead, do a multipart upload
    # using a stored audio_b64 from a previous assistant message.
    import base64
    gm = session.get(f"{API}/sessions/{sess_id}/messages")
    msgs = gm.json()
    audio_msgs = [m for m in msgs if m.get("audio_b64")]
    if not audio_msgs:
        pytest.skip("no prior audio to replay as upload")
    raw = base64.b64decode(audio_msgs[0]["audio_b64"])
    files = {"audio": ("clip.mp3", io.BytesIO(raw), "audio/mpeg")}
    r = session.post(f"{API}/sessions/{sess_id}/turn/audio", files=files, timeout=90)
    # transcribe may or may not return meaningful text; accept 200 or 400
    assert r.status_code in (200, 400), r.text
    if r.status_code == 200:
        j = r.json()
        assert "assistant_message" in j
        assert j["assistant_message"].get("audio_b64")


# ---- Absence scheduler ----

def test_absence_scan_and_nudge_runs_cleanly():
    # Ensure backend env vars are loaded for the scheduler module
    try:
        from dotenv import load_dotenv
        load_dotenv("/app/backend/.env")
    except Exception:
        pass
    import sl_absence_scheduler
    loop = asyncio.new_event_loop()
    try:
        result = loop.run_until_complete(sl_absence_scheduler._scan_and_nudge())
    finally:
        loop.close()
    assert isinstance(result, dict)
    # Counters may use granular `skipped_*` keys (cooldown/optout/banned/unverified)
    # or a single `skipped` key. Accept either shape.
    assert "sent" in result and "failed" in result
    has_skipped = "skipped" in result or any(k.startswith("skipped") for k in result)
    assert has_skipped, f"no skipped counter in {result}"
    for k, v in result.items():
        assert isinstance(v, int), f"counter {k} not int: {v}"
