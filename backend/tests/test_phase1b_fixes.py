"""Phase 1b bug fixes — regression suite.

Covers:
  * MP3 streaming chunk stitching (no more `[:4000]` hard truncation).
  * Rate-limit adjustments: IP_LIMIT bumped to 50, `reset_ip_counter` wipes
    a stale IP counter on successful login.
  * Avatar materialisation prefers object storage but falls back to local disk.
"""
from __future__ import annotations

import io
import os
import sys
from unittest.mock import patch

import pytest  # noqa: F401  (kept for potential future markers)

# Make sure the backend package is importable when running from the tests dir.
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


# ---------------------------------------------------------------------------
# Rate-limit changes
# ---------------------------------------------------------------------------
def test_ip_limit_bumped_to_fifty():
    """Shared-IP users (offices, campuses) get 50 attempts per window."""
    from sl_rate_limit import IP_LIMIT
    assert IP_LIMIT == 50, f"expected IP_LIMIT=50 for shared-IP grace, got {IP_LIMIT}"


def test_reset_ip_counter_wipes_pending_failures():
    """After a successful login on a shared IP we clear the IP failure log so
    a stranger's typos don't lock the next user out."""
    from sl_rate_limit import (
        record_login_failure,
        reset_ip_counter,
        check_login_allowed,
    )
    ip = "203.0.113.42"
    email = "alice@example.com"
    # Simulate 5 bad attempts on the shared IP
    for _ in range(5):
        record_login_failure(email + "-noop", ip)
    allowed_before, _ = check_login_allowed("bob@example.com", ip)
    assert allowed_before  # 5 < 50, still under limit
    # Second user auth succeeds — should wipe the IP counter
    reset_ip_counter(ip)
    # Now hit the limit again for the same IP starting fresh — proves state wiped
    for _ in range(49):
        record_login_failure("attacker@x", ip)
    allowed_after, _ = check_login_allowed("bob@example.com", ip)
    assert allowed_after, "49 hits after reset should still be under the 50 IP limit"


# ---------------------------------------------------------------------------
# TTS streaming chunk stitching
# ---------------------------------------------------------------------------
def test_split_for_tts_produces_chunks_under_cap():
    from sl_services import _split_for_tts, _OPENAI_TTS_CHUNK_CHARS
    long_text = ("Sentence number one. " * 500).strip()  # ~10k chars
    chunks = _split_for_tts(long_text, _OPENAI_TTS_CHUNK_CHARS)
    assert len(chunks) > 1
    for c in chunks:
        assert len(c) <= _OPENAI_TTS_CHUNK_CHARS


def test_split_for_tts_preserves_content():
    from sl_services import _split_for_tts
    text = "First sentence. Second sentence. Third."
    chunks = _split_for_tts(text, 100)
    # All original words should still be present across chunks
    joined = " ".join(chunks)
    for word in ("First", "Second", "Third"):
        assert word in joined


def test_synthesize_stream_no_longer_hard_truncates():
    """The old code sliced input at 4000 chars, which cut long replies mid-
    sentence. Now `synthesize_stream` chunks the full input and streams each
    piece sequentially. We patch the OpenAI SDK, feed a 7k-char input, and
    confirm at least two generate_speech calls fire."""
    import asyncio
    from sl_services import synthesize_stream

    long_reply = ("A single spoken sentence. " * 300).strip()  # ~7500 chars
    call_count = {"n": 0}

    class _FakeTTS:
        def __init__(self, api_key=None):
            pass

        async def generate_speech(self, *, text, model, voice, speed, response_format):
            call_count["n"] += 1
            return b"\xff\xfb" + b"\x00" * 32  # tiny MP3-ish payload

    async def _drive():
        buf = io.BytesIO()
        async for chunk in synthesize_stream(long_reply, voice="alloy", speed=1.0, persona=None):
            buf.write(chunk)
        return buf.getvalue()

    with patch("sl_services.OpenAITextToSpeech", _FakeTTS):
        out = asyncio.run(_drive())
    assert call_count["n"] >= 2, f"expected multi-chunk synth, got {call_count['n']} calls"
    assert len(out) > 0


# ---------------------------------------------------------------------------
# Avatar materialisation with object-storage fallback
# ---------------------------------------------------------------------------
def test_materialise_avatar_prefers_object_storage():
    """When object storage is reachable, the returned URL points to the
    /api/avatars/obj/ passthrough route."""
    from sl_avatar_storage import materialise_avatar, OBJSTORE_SERVED_PREFIX

    tiny_png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4//8/AwAI/AL+GQBqBQAAAABJRU5ErkJggg=="
    with patch("sl_avatar_storage._put_objstore", return_value=f"{OBJSTORE_SERVED_PREFIX}/test/x.png"):
        url = materialise_avatar(tiny_png)
    assert url.startswith(OBJSTORE_SERVED_PREFIX + "/")


def test_materialise_avatar_falls_back_to_local_disk():
    """If the object store errors, we still land the avatar on local disk
    so avatar UX never regresses. The passed data URL becomes a legacy
    `/api/uploads/avatars/*.png` path."""
    from sl_avatar_storage import materialise_avatar, SERVED_PREFIX

    tiny_png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4//8/AwAI/AL+GQBqBQAAAABJRU5ErkJggg=="
    with patch("sl_avatar_storage._put_objstore", return_value=None):
        url = materialise_avatar(tiny_png)
    assert url.startswith(SERVED_PREFIX + "/")


def test_materialise_avatar_passes_through_existing_urls():
    """Legacy served URLs (both object-storage and local-disk) must round-trip
    unchanged so lazy migration doesn't re-upload every avatar on every save."""
    from sl_avatar_storage import materialise_avatar
    assert materialise_avatar("") == ""
    assert materialise_avatar(None) is None
    legacy = "/api/uploads/avatars/abc.png"
    assert materialise_avatar(legacy) == legacy
    objstore = "/api/avatars/obj/soliloquy/avatars/shared/xyz.png"
    assert materialise_avatar(objstore) == objstore
    preset = "/avatars/preset/geisha.png"
    assert materialise_avatar(preset) == preset
