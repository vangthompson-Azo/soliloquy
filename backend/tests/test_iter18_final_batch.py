"""iter18 — Final batch before month freeze.

Covers:
  - P0 TTS bug: bare vocal verbs ("Gag.") stripped on BOTH providers, ElevenLabs
    audio-tag whitelist preserved for vocalisation.
  - P1 Archetype presets endpoint
  - P1 Persona-document export (markdown only — PDF is environment-dependent
    on reportlab and we test it lazily)
  - P1 Prompt-helper LLM endpoint
  - P2 Persona tags field round-trip + normalisation
  - P2 NSFW-subscriber image-upload gate
  - P2 Community report endpoint + admin list/resolve
"""
import os
import uuid

import pytest
import httpx


BASE_URL = (
    os.environ.get("REACT_APP_BACKEND_URL")
    or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[-1].split("\n")[0].strip()
)
API = f"{BASE_URL}/api"


@pytest.fixture(scope="module")
def free_client():
    c = httpx.Client(base_url=API, timeout=30, follow_redirects=False)
    email = f"iter18-free-{uuid.uuid4().hex[:10]}@example.com"
    r = c.post("/auth/register", json={
        "email": email, "password": "TestPass-1234",
        "display_name": "Iter18 Free",
    })
    assert r.status_code == 200, r.text
    yield c
    c.close()


@pytest.fixture(scope="module")
def staff_client():
    """cookietest-001 is staff:true — used to bypass subscriber gates."""
    c = httpx.Client(base_url=API, timeout=30, follow_redirects=False)
    r = c.post("/auth/login", json={
        "email": "cookietest-001@soliloquy.io",
        "password": "REPLACE_WITH_TEST_PASSWORD",
    })
    assert r.status_code == 200, r.text
    yield c
    c.close()


# ---- P0 TTS bug ----------------------------------------------------------
def test_format_agent_strips_bare_gag():
    """The user-reported bug: AI says 'Gag.' instead of gagging. Bare vocal
    verbs at sentence boundaries are now brute-stripped on both providers."""
    from sl_format_agent import format_reply
    chat, tts_eleven = format_reply("Gag. That tastes terrible.", preserve_audio_tags=True)
    chat2, tts_openai = format_reply("Gag. That tastes terrible.", preserve_audio_tags=False)
    assert "Gag." not in tts_eleven, "Bare Gag survived on ElevenLabs path"
    assert "Gag." not in tts_openai, "Bare Gag survived on OpenAI path"
    assert "That tastes terrible." in tts_eleven
    assert "That tastes terrible." in tts_openai
    assert "Gag." not in chat, "Bare Gag survived in chat text"


def test_format_agent_preserves_elevenlabs_audio_tags():
    """When ElevenLabs is the engine, the bracketed audio-tag whitelist must
    survive the cleaner so the engine vocalises them."""
    from sl_format_agent import clean_for_tts
    out = clean_for_tts("[gasps] I cannot believe this.", preserve_audio_tags=True)
    assert "[gasps]" in out
    out_openai = clean_for_tts("[gasps] I cannot believe this.", preserve_audio_tags=False)
    assert "[gasps]" not in out_openai
    assert "I cannot believe this." in out_openai


def test_format_agent_drops_unknown_brackets():
    """Brackets that AREN'T on the ElevenLabs whitelist (e.g. '[a long pause]')
    still get stripped even when preserve_audio_tags=True."""
    from sl_format_agent import clean_for_tts
    out = clean_for_tts("[a long pause] He stares.", preserve_audio_tags=True)
    assert "[a long pause]" not in out
    assert "He stares." in out


def test_format_agent_preserves_legit_dialogue():
    """Words like 'cough' or 'gag' that appear inside legitimate dialogue
    (not as standalone interjections) MUST survive the brute-strip."""
    from sl_format_agent import clean_for_tts
    assert "cough syrup" in clean_for_tts("The cough syrup is on the table.", preserve_audio_tags=False)
    assert "gag reflex" in clean_for_tts("His gag reflex kicked in.", preserve_audio_tags=False)


def test_system_prompt_includes_per_provider_tts_guidance():
    """build_system_prompt emits ElevenLabs- or OpenAI-specific TTS guidance."""
    from sl_services import build_system_prompt
    eleven_persona = {
        "name": "T", "archetype": "X", "objective": "Y",
        "voice_provider": "elevenlabs",
    }
    openai_persona = {
        "name": "T", "archetype": "X", "objective": "Y",
        "voice_provider": "openai",
    }
    eleven = build_system_prompt(eleven_persona)
    openai = build_system_prompt(openai_persona)
    assert "[gasps]" in eleven
    assert "[laughs]" in eleven
    assert "[gags]" in eleven
    # OpenAI version must NOT instruct the LLM to use audio tags (engine can't vocalise)
    assert "[gasps]" not in openai or "Do NOT" in openai
    assert "cannot vocalise" in openai.lower() or "cannot" in openai


# ---- P1 Archetype presets ------------------------------------------------
def test_persona_presets_endpoint_returns_eight():
    """Public endpoint; no auth needed."""
    r = httpx.get(f"{API}/persona-presets", timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert "presets" in body
    assert len(body["presets"]) == 8
    # Each preset has the fields the frontend expects
    for p in body["presets"]:
        assert p.get("id") and p.get("label") and p.get("tagline")
        assert isinstance(p.get("payload"), dict)
        assert p["payload"].get("name")
        assert p["payload"].get("archetype")
        assert isinstance(p["payload"].get("tags"), list)


def test_persona_presets_payload_creates_valid_persona(free_client):
    """The payload returned by /persona-presets must be directly POSTable to
    /personas without modification — that's the whole point of one-click."""
    r = httpx.get(f"{API}/persona-presets", timeout=15)
    payload = r.json()["presets"][3]["payload"]  # patient-tutor
    r2 = free_client.post("/personas", json=payload)
    assert r2.status_code == 200, r2.text
    pid = r2.json()["id"]
    assert r2.json()["name"] == "Patient Tutor"
    assert "tutor" in r2.json().get("tags", [])
    free_client.delete(f"/personas/{pid}")


# ---- P2 tags round-trip --------------------------------------------------
def test_tags_normalisation(free_client):
    """Tags get lowercased, deduped, sanitised, and capped at 8."""
    r = free_client.post("/personas", json={
        "name": "Tag Normalisation Test",
        "archetype": "test",
        "objective": "tag test",
        "voice": "onyx", "speed": 1.0,
        "tags": ["Roleplay", "TUTOR", "@@bad@@", "tag-five", "tag-six",
                 "tag-seven", "tag-eight", "tag-nine-cut", "tag-ten-cut", "tag-eleven-cut"],
    })
    assert r.status_code == 200, r.text
    out = r.json()["tags"]
    assert "roleplay" in out
    assert "tutor" in out
    assert "@@bad@@" not in out
    assert len(out) <= 8
    free_client.delete(f"/personas/{r.json()['id']}")


# ---- P2 NSFW-subscriber image-upload gate --------------------------------
def test_free_user_blocked_from_nsfw_image_upload(free_client):
    """Free user tries to create an NSFW persona with a data: URL avatar — must 403."""
    # A tiny valid PNG data URL (1x1 transparent)
    tiny_png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
    r = free_client.post("/personas", json={
        "name": "NSFW Block Test",
        "archetype": "test",
        "objective": "should be blocked",
        "voice": "onyx", "speed": 1.0,
        "is_nsfw": True,
        "avatar_url": tiny_png,
    })
    assert r.status_code == 403, f"expected 403, got {r.status_code}: {r.text}"
    assert "Pro" in r.text or "Studio" in r.text


def test_free_user_can_upload_sfw_image():
    """SFW image upload is free for all (it's just an avatar). Uses a fresh
    user to avoid quota collisions with other tests in this module."""
    c = httpx.Client(base_url=API, timeout=30)
    email = f"iter18-sfw-{uuid.uuid4().hex[:8]}@example.com"
    c.post("/auth/register", json={"email": email, "password": "TestPass-1234", "display_name": "sfw"})
    tiny_png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
    r = c.post("/personas", json={
        "name": "SFW Upload Free",
        "archetype": "test",
        "objective": "upload SFW",
        "voice": "onyx", "speed": 1.0,
        "is_nsfw": False,
        "avatar_url": tiny_png,
    })
    assert r.status_code == 200, r.text
    # After Phase 1b, avatars land in Emergent Object Storage (falls back to
    # local disk if unreachable). Accept either canonical served URL.
    assert r.json()["avatar_url"].startswith(("/api/uploads/avatars/", "/api/avatars/obj/"))
    c.delete(f"/personas/{r.json()['id']}")
    c.close()


def test_staff_can_upload_nsfw_image(staff_client):
    """Staff (cookietest-001) bypass the subscriber gate — they should be
    able to create an NSFW persona with an uploaded image."""
    tiny_png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
    r = staff_client.post("/personas", json={
        "name": "Staff NSFW Upload",
        "archetype": "test",
        "objective": "staff bypass",
        "voice": "onyx", "speed": 1.0,
        "is_nsfw": True,
        "avatar_url": tiny_png,
    })
    assert r.status_code == 200, r.text
    staff_client.delete(f"/personas/{r.json()['id']}")


# ---- P1 Prompt helper ----------------------------------------------------
def test_prompt_helper_polish_returns_clean_text(free_client):
    """A messy draft becomes a clean polished version."""
    r = free_client.post("/prompt-helper", json={
        "text": "hey hows it goin can yu halp me with thise bug i seen",
        "mode": "polish",
    })
    assert r.status_code == 200, r.text
    out = r.json().get("text", "")
    assert len(out) > 0
    # Polished version should not equal the messy original
    assert out.lower() != "hey hows it goin can yu halp me with thise bug i seen"
    assert r.json().get("mode") == "polish"


def test_prompt_helper_400_on_empty():
    """Empty text → 422 (Pydantic min_length validation)."""
    c = httpx.Client(base_url=API, timeout=15)
    email = f"iter18-empty-{uuid.uuid4().hex[:6]}@example.com"
    c.post("/auth/register", json={"email": email, "password": "T-1234abcd", "display_name": "x"})
    r = c.post("/prompt-helper", json={"text": "", "mode": "polish"})
    assert r.status_code == 422, r.text


# ---- P1 Transcript export (markdown) -------------------------------------
def test_transcript_md_export_round_trip(staff_client):
    """Create a session, add a turn, export to markdown, verify content."""
    # Create a session against the noir detective starter
    s = staff_client.post("/sessions", json={"persona_id": "starter-noir-detective"})
    assert s.status_code == 200, s.text
    sid = s.json()["id"]
    # Send one text turn
    r = staff_client.post(f"/sessions/{sid}/turn/text", json={"text": "Hello, what brings you here?"})
    assert r.status_code == 200, r.text
    # Export
    e = staff_client.get(f"/sessions/{sid}/export.md")
    assert e.status_code == 200, e.text
    md = e.text
    assert "# " in md, "Markdown should start with an h1"
    assert "Persona" in md
    assert "Transcript" in md
    assert "Hello, what brings you here?" in md
    assert e.headers.get("content-type", "").startswith("text/markdown")
    # PDF endpoint is opt-in (reportlab) — just verify the route exists
    p = staff_client.get(f"/sessions/{sid}/export.pdf")
    # Either 200 with PDF bytes, or 500 if reportlab is unavailable in this env
    assert p.status_code in (200, 500), p.text
    if p.status_code == 200:
        assert p.headers.get("content-type", "").startswith("application/pdf")
        assert p.content.startswith(b"%PDF-"), "PDF should have %PDF- header"


# ---- P2 Community report -------------------------------------------------
def test_persona_report_filed_and_listable(staff_client):
    """A user files a report on a shared persona; staff admin can list +
    resolve it. We use staff_client to create the target persona because the
    free fixture is quota-capped after earlier tests in this module."""
    # Create + share a persona owned by the staff user
    r = staff_client.post("/personas", json={
        "name": "Report Test Persona",
        "archetype": "test",
        "objective": "to be reported",
        "voice": "onyx", "speed": 1.0,
    })
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    staff_client.post(f"/personas/{pid}/share")

    # File a report (staff user reporting their own persona — moderator
    # spot-checking flow)
    rep = staff_client.post(f"/public/personas/{pid}/report", json={
        "reason": "nsfw_untagged",
        "detail": "looks 18+ but no NSFW tag",
    })
    assert rep.status_code == 200, rep.text

    # Staff lists open reports
    listing = staff_client.get("/admin/persona-reports")
    assert listing.status_code == 200, listing.text
    reports = listing.json()["reports"]
    assert any(r["persona_id"] == pid for r in reports), "Report should appear in listing"

    # Resolve it
    target_report = next(r for r in reports if r["persona_id"] == pid)
    resolve = staff_client.post(
        f"/admin/persona-reports/{target_report['id']}/resolve",
        json={"action": "dismissed", "note": "checked, false positive"},
    )
    assert resolve.status_code == 200, resolve.text

    # Cleanup
    staff_client.delete(f"/personas/{pid}")
