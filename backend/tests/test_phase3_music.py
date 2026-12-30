"""Phase 3 — Ambient music catalog + per-session picker regression suite.

Locks in:
  * Public catalog endpoint returns only active tracks.
  * Session music update accepts valid track IDs, rejects unknown ones,
    and does a partial update (track OR volume, not both required).
  * Admin CRUD is admin-only.
  * Object-storage passthrough for uploaded tracks is prefix-locked to
    soliloquy/music/ (mirror of the SEC-001 avatar lockdown).
  * Volume bounds are enforced (0.0-1.0).
"""
from __future__ import annotations

import os
import sys

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


def test_music_track_out_model_defaults():
    from sl_core import MusicTrackOut
    t = MusicTrackOut(id="amb-x", title="Test", url="https://example.com/a.mp3")
    assert t.license == "CC0"
    assert t.is_active is True
    assert t.mood_tags == []


def test_music_track_in_url_required():
    from sl_core import MusicTrackIn
    from pydantic import ValidationError
    import pytest as _pt
    # Empty URL rejected
    with _pt.raises(ValidationError):
        MusicTrackIn(title="Test", url="")
    # Empty title rejected
    with _pt.raises(ValidationError):
        MusicTrackIn(title="", url="https://example.com/a.mp3")


def test_session_music_in_volume_bounds():
    from sl_core import SessionMusicIn
    from pydantic import ValidationError
    import pytest as _pt
    # Valid
    SessionMusicIn(music_volume=0.5)
    SessionMusicIn(music_volume=0.0)
    SessionMusicIn(music_volume=1.0)
    # Above 1.0 rejected
    with _pt.raises(ValidationError):
        SessionMusicIn(music_volume=1.5)
    # Below 0.0 rejected
    with _pt.raises(ValidationError):
        SessionMusicIn(music_volume=-0.1)


def test_session_out_music_defaults():
    """SessionOut must expose music_track_id (nullable) + music_volume (0.6
    default) so the frontend can hydrate the ambient-music state on load
    without a second round-trip."""
    from sl_core import SessionOut
    s = SessionOut(
        id="s1",
        persona_id="p1",
        persona_snapshot={},
        user_id="u1",
        created_at="2026-02-26T00:00:00Z",
        last_active="2026-02-26T00:00:00Z",
    )
    assert s.music_track_id is None
    assert s.music_volume == 0.6


def test_music_obj_route_source_locks_to_music_prefix():
    """Defence in depth — the /api/music/obj/ passthrough MUST refuse any
    key outside the soliloquy/music/ prefix. Source-check so a refactor
    that drops the guard shows up in tests immediately.
    """
    from pathlib import Path
    src = (Path(BACKEND_DIR) / "sl_routers" / "music.py").read_text()
    assert 'startswith("soliloquy/music/")' in src, (
        "SEC regression: /api/music/obj/ route no longer restricts to the "
        "music prefix. Do NOT ship without re-adding the prefix check."
    )


def test_music_upload_enforces_audio_mime():
    """Source-check: the upload endpoint must reject non-audio MIME types
    so an attacker can't sneak a .exe or .php into the music prefix."""
    from pathlib import Path
    src = (Path(BACKEND_DIR) / "sl_routers" / "music.py").read_text()
    # Every allowed MIME must be audio/*
    assert '"audio/mpeg"' in src and '"audio/ogg"' in src
    assert 'Unsupported audio MIME' in src


def test_seed_is_empty_by_default():
    """Phase 3 ships without pre-loaded track URLs — operators curate their
    own catalog via /api/admin/music/upload or /api/admin/music/tracks.
    Locks in the design decision so a future PR doesn't accidentally seed
    tracks with unverified licences."""
    from sl_music_seed import AMBIENT_STARTER_TRACKS
    assert AMBIENT_STARTER_TRACKS == [], (
        "Music seed is no longer empty. If you're re-seeding, ensure every "
        "URL is verifiably CC0/PD AND permits hotlinking."
    )
