"""
Iteration 16 — DAW Studio FX (5 new mixer_* fields on PersonaIn)
Backend regression: verify that the 5 new fields round-trip on create/update,
defaults are 0, and out-of-range values are rejected (422).
"""
import os
import sys
import uuid

import pytest
import requests

sys.path.insert(0, "/app/backend")

if not os.environ.get("REACT_APP_BACKEND_URL"):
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

NEW_FIELDS = [
    "mixer_distortion",
    "mixer_telephone",
    "mixer_width",
    "mixer_echo",
    "mixer_wobble",
]


@pytest.fixture(scope="module")
def session():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": TEST_EMAIL, "password": TEST_PASS})
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return s


@pytest.fixture
def base_persona_payload():
    return {
        "name": f"TEST_StudioFX_{uuid.uuid4().hex[:6]}",
        "archetype": "test",
        "voice": "onyx",
        "voice_provider": "openai",
        "objective": "Studio FX round-trip test",
        "backstory": "",
        "style": "natural",
        "speed": 1.0,
        "category": "custom",
        "languages": ["en"],
        "language_style": "primary_only",
    }


# --- defaults ---
def test_persona_create_defaults_studio_fx_to_zero(session, base_persona_payload):
    r = session.post(f"{API}/personas", json=base_persona_payload)
    assert r.status_code == 200, f"create failed: {r.status_code} {r.text}"
    body = r.json()
    for f in NEW_FIELDS:
        assert f in body, f"missing field {f} in PersonaOut: {body.keys()}"
        assert body[f] == 0.0, f"expected default 0.0 for {f}, got {body[f]}"
    # cleanup
    session.delete(f"{API}/personas/{body['id']}")


# --- round-trip non-zero values ---
def test_persona_create_round_trips_studio_fx_values(session, base_persona_payload):
    payload = {
        **base_persona_payload,
        "mixer_distortion": 0.5,
        "mixer_telephone": 0.25,
        "mixer_width": 0.75,
        "mixer_echo": 0.1,
        "mixer_wobble": 0.9,
    }
    r = session.post(f"{API}/personas", json=payload)
    assert r.status_code == 200, f"create failed: {r.status_code} {r.text}"
    body = r.json()
    pid = body["id"]
    try:
        assert body["mixer_distortion"] == 0.5
        assert body["mixer_telephone"] == 0.25
        assert body["mixer_width"] == 0.75
        assert body["mixer_echo"] == 0.1
        assert body["mixer_wobble"] == 0.9

        # GET to verify persistence
        g = session.get(f"{API}/personas/{pid}")
        assert g.status_code == 200
        gb = g.json()
        for f, expected in [
            ("mixer_distortion", 0.5),
            ("mixer_telephone", 0.25),
            ("mixer_width", 0.75),
            ("mixer_echo", 0.1),
            ("mixer_wobble", 0.9),
        ]:
            assert gb[f] == expected, f"GET drift on {f}: {gb[f]} != {expected}"
    finally:
        session.delete(f"{API}/personas/{pid}")


# --- update path ---
def test_persona_update_studio_fx_values(session, base_persona_payload):
    r = session.post(f"{API}/personas", json=base_persona_payload)
    assert r.status_code == 200
    pid = r.json()["id"]
    try:
        upd_payload = {
            **base_persona_payload,
            "mixer_distortion": 0.33,
            "mixer_telephone": 0.66,
            "mixer_width": 0.0,
            "mixer_echo": 1.0,
            "mixer_wobble": 0.42,
        }
        u = session.put(f"{API}/personas/{pid}", json=upd_payload)
        assert u.status_code == 200, f"update failed: {u.status_code} {u.text}"
        ub = u.json()
        assert ub["mixer_distortion"] == 0.33
        assert ub["mixer_echo"] == 1.0
        assert ub["mixer_wobble"] == 0.42

        g = session.get(f"{API}/personas/{pid}")
        assert g.json()["mixer_distortion"] == 0.33
    finally:
        session.delete(f"{API}/personas/{pid}")


# --- validation: out of range should reject ---
@pytest.mark.parametrize("field", NEW_FIELDS)
def test_persona_studio_fx_rejects_above_one(session, base_persona_payload, field):
    payload = {**base_persona_payload, field: 1.5}
    r = session.post(f"{API}/personas", json=payload)
    assert r.status_code == 422, f"{field}=1.5 should 422, got {r.status_code} {r.text}"


@pytest.mark.parametrize("field", NEW_FIELDS)
def test_persona_studio_fx_rejects_negative(session, base_persona_payload, field):
    payload = {**base_persona_payload, field: -0.1}
    r = session.post(f"{API}/personas", json=payload)
    assert r.status_code == 422, f"{field}=-0.1 should 422, got {r.status_code} {r.text}"
