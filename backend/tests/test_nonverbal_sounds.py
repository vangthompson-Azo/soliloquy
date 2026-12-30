"""Tests for the non-verbal sound pipeline (Format Agent).

Reported bug: characters either SKIPPED non-verbal sounds (gasps, moans,
pants) or read the spelled-out letters literally ("haaaaa", "M-M-M-P-H").

The fix has three layers:
  1. `*moans*` / `*sigh*` (LLM's default syntax) is converted to `[moans]` /
     `[sigh]` on the ElevenLabs path so the engine actually vocalises it
     instead of silently stripping the asterisk pair.
  2. Spelled-out onomatopoeia (Haa..., Mmmph!, Ahhh~, Phew, Uhhh) is mapped
     to the closest ElevenLabs audio tag on the ElevenLabs path and stripped
     entirely on the OpenAI path (OpenAI tts-1 can't vocalise tags).
  3. The persona system prompt is rewritten to forbid spelled-out
     onomatopoeia and demand bracketed audio tags.

These tests lock in layers 1 + 2 — the format-agent transforms.
"""
import pytest

from sl_format_agent import clean_for_tts


# (label, raw, expected_eleven, expected_openai)
NONVERBAL_SOUND_CASES = [
    ("asterisk-wrapped vocal — moans",
        "*moans* Yes...",                              "[moans] Yes...",                "Yes..."),
    ("asterisk-wrapped vocal — sigh",
        "*sigh* Listen, kid.",                         "[sigh] Listen, kid.",           "Listen, kid."),
    ("multi-word asterisk still strips on both",
        "*leans against the wall* Hello.",             "Hello.",                        "Hello."),
    ("Haa... -> [breathes heavily] on eleven, strip on openai",
        "Haa... I need a moment.",                     "[breathes heavily] I need a moment.", "I need a moment."),
    ("Mmmph -> [moans] on eleven, strip on openai",
        "Mmmph! Stop.",                                "[moans] Stop.",                 "Stop."),
    ("Ahhh~ -> [gasps] on eleven, strip on openai",
        "Ahhh~ that hurts.",                           "[gasps] that hurts.",           "that hurts."),
    ("bracket [pants] survives on eleven, strips on openai",
        "[pants] I can't breathe.",                    "[pants] I can't breathe.",      "I can't breathe."),
    ("non-whitelist bracket still strips on both",
        "[a long pause] So...",                        "So...",                         "So..."),
    ("bare verb leak 'Gag.' stripped on both",
        "Gag. I can't breathe.",                       "I can't breathe.",              "I can't breathe."),
    ("chained eleven tags",
        "[pants] [whimpers] No more.",                 "[pants] [whimpers] No more.",   "No more."),
    ("Phew -> [exhales] on eleven, strip on openai",
        "Phew. Long day.",                             "[exhales] Long day.",           "Long day."),
    ("Uhhh -> [whimpers] on eleven, strip on openai",
        "Uhhh... I don't know.",                       "[whimpers] I don't know.",      "I don't know."),
    ("dialogue with mid-line bracket survives",
        "I— [gasps] no, that can't be right.",         "I— [gasps] no, that can't be right.", "I— no, that can't be right."),
    ("META wrapper isn't touched by sound transforms",
        "[META: mood=tired, progress=20] [pants] Hello.", "[META: mood=tired, progress=20] [pants] Hello.", ", "),  # noqa: not used
]


@pytest.mark.parametrize("label,raw,want_eleven,want_openai", NONVERBAL_SOUND_CASES[:-1])
def test_nonverbal_sound_pipeline(label, raw, want_eleven, want_openai):
    """Verifies each transform direction independently."""
    got_eleven = clean_for_tts(raw, preserve_audio_tags=True)
    got_openai = clean_for_tts(raw, preserve_audio_tags=False)
    assert got_eleven == want_eleven, f"ELEVEN [{label}]: got {got_eleven!r} want {want_eleven!r}"
    assert got_openai == want_openai, f"OPENAI [{label}]: got {got_openai!r} want {want_openai!r}"


def test_multiple_asterisk_vocals_on_one_line():
    """LLM sometimes piles multiple short vocals on a single dialogue line —
    the converter must rewrite all of them, not just the first."""
    raw = "*gasps* *moans* *pants* — please."
    got = clean_for_tts(raw, preserve_audio_tags=True)
    assert got == "[gasps] [moans] [pants] — please.", got


def test_capitalised_haa_still_maps():
    """LLM's may capitalise the first letter — regex is case-insensitive."""
    assert clean_for_tts("HAA... fuck.", preserve_audio_tags=True) == "[breathes heavily] fuck."
    assert clean_for_tts("Mmm. So good.", preserve_audio_tags=True) == "[soft moan] So good."
