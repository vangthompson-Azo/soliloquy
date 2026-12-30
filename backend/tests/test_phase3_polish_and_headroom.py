"""Phase 3 polish + Headroom integration — regression suite.

Locks in:
  * Mood-suggest scoring: tag overlap, category match, empty catalog, no-match
  * Signal-bag pulls from archetype/objective/name (real persona fields)
  * Headroom wrapper: feature flag, min-size gate, fallback behaviour
"""
from __future__ import annotations

import os
import sys

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


# ---------------------------------------------------------------------------
# Mood-suggest scoring
# ---------------------------------------------------------------------------
def test_score_exact_mood_tag_beats_category():
    from sl_routers.music import _score_track_for_persona
    persona = {"category": "voice_actor", "archetype": "noir detective in the rain"}
    track_noir = {"category": "noir", "mood_tags": ["noir", "detective", "rain"]}
    track_random = {"category": "voice_actor", "mood_tags": ["cheerful", "bright"]}
    assert _score_track_for_persona(track_noir, persona, scene="") > \
        _score_track_for_persona(track_random, persona, scene="")


def test_score_zero_when_no_signal():
    from sl_routers.music import _score_track_for_persona
    # Persona has no textual fields, no scene — no signal to match.
    empty = {"category": "ttrpg"}
    track = {"category": "cyberpunk", "mood_tags": ["synth", "night"]}
    assert _score_track_for_persona(track, empty, scene="") == 0


def test_score_scene_text_used_as_signal():
    from sl_routers.music import _score_track_for_persona
    # Persona is bare but the scene explicitly says "cyberpunk" — should match.
    persona = {"category": "ttrpg"}
    track = {"category": "cyberpunk", "mood_tags": ["cyberpunk", "synth"]}
    assert _score_track_for_persona(track, persona, scene="A rainy cyberpunk street") > 0


def test_score_signal_bag_pulls_from_archetype_and_objective():
    """These are the real fields on Soliloquy personas — miss them and mood-
    suggest is useless for the entire starter roster."""
    from sl_routers.music import _score_track_for_persona
    persona = {
        "name": "Anonymous",
        "archetype": "medieval tavern keeper",
        "objective": "welcome travellers over a warm ale",
    }
    track = {"category": "fantasy", "mood_tags": ["medieval", "tavern", "warm"]}
    # Should hit medieval + tavern + warm (tags) + fantasy? no, but plenty of matches
    assert _score_track_for_persona(track, persona, scene="") >= 3


# ---------------------------------------------------------------------------
# Headroom wrapper
# ---------------------------------------------------------------------------
def test_headroom_wrapper_gracefully_handles_short_text():
    """Below the min-chars threshold, we return the text verbatim to avoid
    overhead. Guarantees no perf regression on short prompts."""
    from sl_headroom import compress_reference_text
    short = "hello world"
    assert compress_reference_text(short, label="test") == short


def test_headroom_wrapper_returns_original_on_empty():
    from sl_headroom import compress_reference_text
    assert compress_reference_text("") == ""
    assert compress_reference_text(None) is None


def test_headroom_wrapper_never_returns_none_from_string_input():
    """Contract: if the caller passes a non-empty string, the wrapper must
    return a non-empty string — even if compression internally crashes."""
    from sl_headroom import compress_reference_text
    payload = "The quick brown fox jumps over the lazy dog. " * 100
    out = compress_reference_text(payload, label="regression")
    assert isinstance(out, str) and len(out) > 0


def test_headroom_feature_flag_default_on():
    """Default is HEADROOM_ENABLED=1 (env unset). Operator can kill-switch
    via HEADROOM_ENABLED=0 without a code change."""
    import importlib
    import sl_headroom
    importlib.reload(sl_headroom)
    # Default env: flag should be on.
    assert sl_headroom.HEADROOM_ENABLED is True
