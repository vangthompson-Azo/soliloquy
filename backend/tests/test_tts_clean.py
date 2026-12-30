"""Tests for the TTS pre-synthesis sanitizer + action extractor.

Goal (current, post non-verbal-sound fix):
- Strip ALL stage directions: bracketed `[...]`, parenthetical `(...)`, and any
  asterisk pair `*...*` regardless of word count.
- Strip spelled-out onomatopoeia (`Hmmm`, `Ah!`, `Haa...`, `Mmmph!`) on the
  OpenAI path — the engine reads them letter-by-letter which sounds robotic.
- On the ElevenLabs path (different test file: test_nonverbal_sounds.py)
  asterisks like `*moans*` are REWRITTEN to bracket tags `[moans]` that the
  engine vocalises. Onomatopoeia (`Haa...`, `Mmmph!`) is REMAPPED to the
  nearest bracket tag (`[breathes heavily]`, `[moans]`).
- extract_actions() returns the cleaned spoken text + a list of stage directions.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server import _clean_for_tts  # noqa: E402
from sl_services import extract_actions  # noqa: E402


# ---- _clean_for_tts (what reaches the TTS engine) ----

def test_strips_meta_tag():
    raw = "[META: mood=tense, progress=10, intent=probe] Where were you Tuesday night?"
    assert _clean_for_tts(raw) == "Where were you Tuesday night?"


def test_strips_bracketed_stage_direction():
    raw = "[leans forward across the table] You're hiding something."
    assert _clean_for_tts(raw) == "You're hiding something."


def test_strips_paren_narration():
    """Parens get stripped when they contain a stage-hint verb (laughs, leans,
    whispers, etc.). Conservative by design — `(don't)` style legit
    parentheticals stay. This test uses an explicit stage-hint verb."""
    raw = "(He laughs quietly) You sure about that, kid?"
    out = _clean_for_tts(raw)
    assert "laughs" not in out
    assert "He" not in out
    assert "You sure about that, kid?" in out


def test_strips_asterisk_vocalization_on_openai_path():
    """On the OpenAI path (no persona / no ElevenLabs), `*sighs*` is STRIPPED.
    The character will not say the word and will not produce a sigh — this is
    a deliberate tradeoff. Use ElevenLabs (Studio tier) for actual sighs."""
    raw = "*sighs* I knew you'd say that."
    out = _clean_for_tts(raw)
    assert "sighs" not in out, "single-word asterisks must be stripped on OpenAI path"
    assert "*" not in out
    assert "I knew you'd say that." in out


def test_strips_onomatopoeia_hmmm_on_openai():
    """`*Hmmm.*` would be read as `H-M-M` letter-by-letter on OpenAI tts-1
    (the user-reported 'character says the words' bug). Strip it instead."""
    raw = "*Hmmm.* Interesting choice."
    out = _clean_for_tts(raw)
    assert "Hmmm" not in out
    assert "Interesting choice." in out


def test_strips_short_interjection_ahh_on_openai():
    """Same reason: `*Ah!*` reads as a flat letter A, not a real gasp. Strip."""
    raw = "*Ah!* So that's the play."
    out = _clean_for_tts(raw)
    assert "Ah!" not in out
    assert "Ah " not in out
    assert "So that's the play." in out


def test_strips_multiword_action_in_asterisks():
    raw = "*leans forward across the table* You're hiding something."
    out = _clean_for_tts(raw)
    assert "leans" not in out
    assert "forward" not in out
    assert "You're hiding something." in out


# THE REGRESSION FROM THE USER: previously kept "breathes heavily" inline → spoken.
# Now multi-word *…* is ALWAYS an action, never voiced.
def test_strips_breathes_heavily():
    raw = "*breathes heavily* So you came back."
    out = _clean_for_tts(raw)
    assert "breathes" not in out
    assert "heavily" not in out
    assert "So you came back." in out


def test_strips_sighs_heavily():
    raw = "*sighs heavily* It's been a long night."
    out = _clean_for_tts(raw)
    assert "heavily" not in out
    assert "It's been a long night." in out


def test_strips_shouts_angrily():
    raw = "*shouts angrily* Get out of my house!"
    out = _clean_for_tts(raw)
    assert "shouts" not in out
    assert "angrily" not in out
    assert "Get out of my house!" in out


def test_combination_openai_strips_all_directions():
    """On the OpenAI path, NOTHING in asterisks/brackets/parens reaches TTS —
    the whole point of this layer is to leave only clean dialogue."""
    raw = (
        "[META: mood=weary, progress=30, intent=push for confession]\n\n"
        "*sigh* [leans against the wall] Listen, kid. *taps cigarette ash on floor* "
        "I've heard every story in this city. (He exhales smoke.) So tell me yours."
    )
    out = _clean_for_tts(raw)
    assert "sigh" not in out, "asterisk vocal stripped on OpenAI"
    assert "Listen, kid." in out
    assert "I've heard every story in this city." in out
    assert "tell me yours." in out
    assert "leans" not in out
    assert "taps" not in out
    assert "META" not in out


def test_empty_input():
    assert _clean_for_tts("") == ""
    assert _clean_for_tts(None) == ""


def test_no_changes_when_clean():
    raw = "Hello there, traveler. What brings you to Aurelmoor?"
    assert _clean_for_tts(raw) == raw


# ---- extract_actions (transcript-side stage directions) ----

def test_extract_actions_empty():
    spoken, acts = extract_actions("")
    assert spoken == ""
    assert acts == []


def test_extract_actions_just_dialogue():
    spoken, acts = extract_actions("Hello there.")
    assert spoken == "Hello there."
    assert acts == []


def test_extract_actions_bracket():
    spoken, acts = extract_actions("[lights a cigarette] You sure?")
    assert spoken == "You sure?"
    assert acts == ["lights a cigarette"]


def test_extract_actions_multiword_asterisks():
    spoken, acts = extract_actions("*breathes heavily* So you came.")
    assert "breathes" not in spoken
    assert spoken.endswith("So you came.")
    assert acts == ["breathes heavily"]


def test_extract_actions_single_word_voc_stays_inline():
    spoken, acts = extract_actions("*sigh* I'm done.")
    assert "sigh" in spoken
    assert acts == []


def test_extract_actions_mixed():
    raw = "[META: mood=tense] *sigh* [leans on wall] *breathes heavily* Listen up. (a pause)"
    spoken, acts = extract_actions(raw)
    assert "sigh" in spoken
    assert "Listen up." in spoken
    assert "META" not in spoken
    assert "breathes" not in spoken
    assert acts == ["leans on wall", "a pause", "breathes heavily"] or set(acts) == {
        "leans on wall", "a pause", "breathes heavily",
    }


def test_extract_actions_preserves_order():
    raw = "[opens door] Hi. [closes door behind her] Take a seat. [sits down]"
    spoken, acts = extract_actions(raw)
    assert acts == ["opens door", "closes door behind her", "sits down"]
    assert spoken == "Hi. Take a seat."
