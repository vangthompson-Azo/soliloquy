"""Format Agent — strips stage directions, markdown, and parentheticals from
the persona reply BEFORE it hits the TTS engine.

Why: LLMs love to inject things like `*laughs*`, `[sigh]`, `(quietly)`, or
markdown bold/italic into roleplay replies. Those are great for chat-bubble
UIs but they make a TTS engine pronounce literal words like "asterisk laughs
asterisk" or speed-read through markdown. The audio becomes unmistakably AI.

Two outputs:
  - `reply_text`   — what the chat bubble shows (cleaned of pure markdown but
                     still readable as fiction, with stage directions stripped
                     to keep parity with TTS).
  - `tts_text`     — strict TTS-ready string: only the spoken words. No
                     markdown, no brackets, no asterisks, no double-quotes
                     around the entire line, no emoji, normalised whitespace.

Pure function. Synchronous. Zero IO. Safe to call on every reply.
"""
from __future__ import annotations
import re
import unicodedata
from typing import Tuple


# ElevenLabs natively vocalises a curated set of "audio tags" wrapped in
# square brackets. When the persona uses ElevenLabs, we want these to survive
# the cleaner so the model can produce a real gasp/laugh/whisper instead of
# saying the word "gasp" out loud. OpenAI tts-1 cannot vocalise tags — for
# OpenAI personas we strip these too (the brute pass below also catches
# bare-word leaks like "I gag" / "she laughs").
#
# Reference: https://elevenlabs.io/docs/product/sound-effects#audio-tags
# Sourced from the v3 + Flash v2.5 documented tag set (Feb 2026).
_ELEVEN_AUDIO_TAGS = {
    # Vocalisations
    "laughs", "laugh", "laughs harder", "starts laughing", "laughing",
    "wheezing", "chuckles", "chuckle", "chuckling",
    "sighs", "sigh", "sighing", "exhales", "exhale", "exhaling",
    "inhales", "inhale", "inhaling", "breathes deeply",
    "breathes heavily", "breathing heavily", "heavy breathing", "breathes",
    "pants", "pant", "panting", "out of breath", "catches breath",
    "yawns", "yawn", "yawning",
    "gasp", "gasps", "gasping", "screams", "scream", "screaming",
    "shouts", "shout", "shouting", "whispers", "whisper", "whispering",
    "mumbles", "mumble", "mumbling",
    "groans", "groan", "groaning", "moans", "moan", "moaning",
    "soft moan", "deep moan", "loud moan", "low moan", "soft moans",
    "whimpers", "whimper", "whimpering", "sobs", "sob", "sobbing",
    "crying", "cries", "weeps", "weep", "weeping",
    "coughs", "cough", "coughing", "clears throat",
    "sniffs", "sniff", "sniffing", "snorts", "snort", "snorting",
    "snickers", "snicker", "snickering",
    "gulps", "gulp", "swallows", "swallow", "swallowing",
    "gags", "gag", "gagging", "chokes", "choke", "choking",
    "hiccups", "hiccup", "hiccupping",
    "grunts", "grunt", "grunting", "huffs", "huff", "huffing",
    "shudders", "shudder", "shuddering",
    "trembles", "tremble", "trembling",
    "shivers", "shiver", "shivering",
    "purrs", "purr", "purring", "growls", "growl", "growling",
    "hmm", "hmms", "mmm", "mmmm", "ahh", "ahhh", "ahhhh", "oh", "ooh", "ahhh~",
    # Emotion cues
    "sarcastic", "curious", "excited", "tired", "mischievously",
    "playful", "stern", "happy", "sad", "angry", "nervous",
    "breathless", "aroused", "exhausted", "in pain",
    # Sound effects
    "gunshot", "applause", "clapping", "explosion", "thunder",
}

# Brute-strip fallback for bare-word vocal leaks that survive `*...*` removal —
# e.g. an LLM writes "I gag and step back" without asterisks. Replacing the
# entire `<subject> <verb>` cluster would mutilate dialogue, so we only kill
# isolated single-word interjections: a vocal verb sitting on its own line, in
# its own sentence, or as a parenthetical aside.
_BARE_VOCAL_VERBS = (
    r"gag|gags|gagged|gagging|"
    r"laughs?|laughing|laughed|"
    r"sighs?|sighed|sighing|"
    r"groans?|groaned|groaning|"
    r"moans?|moaned|moaning|"
    r"whimpers?|whimpered|whimpering|"
    r"coughs?|coughed|coughing|"
    r"sobs?|sobbed|sobbing|"
    r"chokes?|choked|choking|"
    r"snickers?|snickered|snickering|"
    r"snorts?|snorted|snorting|"
    r"gasps?|gasped|gasping|"
    r"hiccups?|hiccuped|hiccupping|"
    r"yawns?|yawned|yawning"
)
# Match a vocal verb that sits as its own sentence / clause boundary. Examples:
#   "Gag. I can't breathe."           ← strip "Gag."
#   "...and then-- gag --she runs."   ← strip "gag"
#   "I... laugh. Anyway."             ← keep, "I" precedes
_BARE_VOCAL_PATTERN = re.compile(
    r"(?:(?<=^)|(?<=[.!?\n—–\-])|(?<=[.!?\n—–\-]\s))"  # sentence/clause start
    r"\s*("  + _BARE_VOCAL_VERBS + r")"
    r"[\.\!\?,;:](?=\s|$)",                              # ending punctuation
    flags=re.IGNORECASE,
)


# Stage directions / non-verbal cues. Match the most common LLM patterns
# without nuking quoted dialogue or legitimate punctuation. Lookarounds skip
# `**bold**` markdown — those are emphasis, not stage directions.
_STAGE_PATTERNS = [
    # *laughs*   *sighs heavily*   *whispers*   (single-asterisk pair only)
    re.compile(r"(?<!\*)\*[^*\n]{1,80}\*(?!\*)"),
    # [laughs]  [sigh]  [a long pause]
    re.compile(r"\[[^\]\n]{1,80}\]"),
]


def _is_eleven_audio_tag(inner: str) -> bool:
    """True if `inner` (without surrounding brackets) is a recognised ElevenLabs
    audio tag we want to preserve when synthesising via ElevenLabs."""
    if not inner:
        return False
    return inner.strip().lower() in _ELEVEN_AUDIO_TAGS


# When ElevenLabs is the engine, a single-word vocalisation wrapped in
# asterisks (the syntax the LLM defaults to: *sigh*, *moans*, *gasps*) should
# be CONVERTED to the bracketed tag form so the engine actually vocalises it,
# not stripped silently. We do this conversion only for vocab in the whitelist;
# other asterisk blocks (e.g. *leans against the wall*) are still treated as
# stage directions and removed downstream.
_ASTERISK_VOCAL_PATTERN = re.compile(r"(?<!\*)\*([^*\n]{1,40})\*(?!\*)")


def _asterisk_vocals_to_brackets(text: str) -> str:
    """Rewrite `*moans*` → `[moans]` (etc.) when the inner phrase is a known
    ElevenLabs audio tag. Leaves other asterisk blocks alone — they get
    stripped by `_strip_stage_blocks` afterwards."""
    def replace(m: re.Match) -> str:
        inner = (m.group(1) or "").strip()
        if not inner:
            return m.group(0)
        if inner.lower() in _ELEVEN_AUDIO_TAGS:
            return f"[{inner}]"
        return m.group(0)
    return _ASTERISK_VOCAL_PATTERN.sub(replace, text)


# Spelled-out onomatopoeia that LLMs produce on the dialogue line, often when
# asked to "use non-verbal sounds". The TTS engine reads these literally
# (ElevenLabs says "haaaaa", OpenAI says "M-M-M-P-H") which is the exact bug
# the user reports as "characters... say the words". When using ElevenLabs we
# remap them to the closest bracketed audio tag so the engine vocalises the
# correct sound instead of spelling the letters out.
#
# Order matters — longer variants first so "Ahhhh" doesn't accidentally match
# "Ahh". `re.IGNORECASE` and word boundaries keep us from chewing real words
# (e.g. "haunt" must not match "Haa", "moo" must not match "moan").
_ONOMATOPOEIA_TO_TAG = [
    # Heavy / aroused breathing — the voice.ai-style examples
    (re.compile(r"\b(haa+h?[\.\!~]*)", re.IGNORECASE),     "[breathes heavily]"),
    (re.compile(r"\b(hah[ah]+[\.\!~]*)", re.IGNORECASE),   "[breathes heavily]"),
    # Moans / pleasure — Mmmph, Mmmm, Mmm
    (re.compile(r"\b(m+m+ph+[\.\!~]*)", re.IGNORECASE),    "[moans]"),
    (re.compile(r"\b(mm+m+[\.\!~]*)", re.IGNORECASE),      "[soft moan]"),
    # Gasps / shock — Ahhh, Ah-
    (re.compile(r"\b(ah+h+[\.\!~]*)", re.IGNORECASE),      "[gasps]"),
    # Sighs / exhales — Hahh, Phew
    (re.compile(r"\b(phew[\.\!~]*)", re.IGNORECASE),       "[exhales]"),
    # Whimpers — uhh, uhmm
    (re.compile(r"\b(uh+h+[\.\!~]*)", re.IGNORECASE),      "[whimpers]"),
    # Pleasure / contentment — ooh, oooh
    (re.compile(r"\b(oo+h+[\.\!~]*)", re.IGNORECASE),      "[soft moan]"),
]


def _remap_onomatopoeia_for_eleven(text: str) -> str:
    """Rewrite spelled-out non-verbal sounds (Haa..., Mmmph!, Ahhh~) to the
    nearest ElevenLabs audio tag. Only applied on the ElevenLabs path; the
    OpenAI path can't vocalise tags and uses `_strip_onomatopoeia_for_openai`
    instead so the sound is dropped rather than read letter-by-letter."""
    for pat, tag in _ONOMATOPOEIA_TO_TAG:
        text = pat.sub(tag, text)
    return text


def _strip_onomatopoeia_for_openai(text: str) -> str:
    """OpenAI tts-1 reads spelled-out sounds ('Haa...', 'Mmmph!', 'Ahhh~')
    as flat letters — exactly the bug the user reports as 'characters say
    the words'. Drop them silently on the OpenAI path so the dialogue line
    stays clean. This is the right tradeoff: a missing breath is less
    disruptive than a robotic 'H-A-A'."""
    for pat, _ in _ONOMATOPOEIA_TO_TAG:
        text = pat.sub("", text)
    return text

# Markdown styling. We strip the *characters* but preserve inner words because
# the LLM often emphasises a real spoken word ("**absolutely** not").
_MD_BOLD = re.compile(r"\*\*([^*\n]+?)\*\*")
_MD_ITAL = re.compile(r"(?<!\*)\*([^*\n]+?)\*(?!\*)")
_MD_UND  = re.compile(r"(?<!_)_([^_\n]+?)_(?!_)")
_MD_CODE = re.compile(r"`([^`\n]+?)`")
_MD_HEADER = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_MD_BULLET = re.compile(r"^\s*[-*+]\s+", re.MULTILINE)
_MD_NUMBERED = re.compile(r"^\s*\d+[.)]\s+", re.MULTILINE)
_MD_LINK = re.compile(r"\[([^\]\n]+?)\]\([^\)\n]+?\)")

# Parenthetical asides. Trickier — `(don't)` is a legit contraction wrap,
# `(quietly, leaning in)` is a stage direction. We strip parentheticals that
# look like directions: ≥ 2 words AND contain a verb in -ing form or a known
# direction keyword. Otherwise we leave them alone.
_PAREN = re.compile(r"\(([^)\n]{1,120})\)")
_STAGE_HINT = re.compile(
    r"\b("
    r"laughs?|laughing|sighs?|sighing|smiles?|smiling|grins?|grinning|"
    r"whispers?|whispering|mutters?|muttering|shouts?|shouting|yells?|yelling|"
    r"pauses?|pausing|chuckles?|chuckling|gasps?|gasping|sobs?|sobbing|"
    r"nods?|nodding|shrugs?|shrugging|winks?|winking|frowns?|frowning|"
    r"leans?\s+(?:in|back|forward)|crosses?\s+arms?|raises?\s+eyebrow|"
    r"quietly|softly|loudly|sharply|coldly|warmly|slowly|quickly|gently"
    r")\b",
    re.IGNORECASE,
)

# Emoji & misc cleanup — TTS reads "smiling face emoji" if we don't drop.
_EMOJI = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U0001F600-\U0001F64F"
    "\U0001F900-\U0001F9FF"
    "\u2600-\u27BF"
    "]",
    flags=re.UNICODE,
)


def _strip_parentheticals(text: str) -> str:
    """Remove `(...)` stage-direction blocks. Conservative: only when the
    inner text is either (a) ≥ 2 words AND contains a stage-hint verb, or
    (b) a SINGLE word that is itself a stage hint (e.g. `(chuckling)`).
    Other parentheticals (contractions, asides, citations) stay."""
    def replace(m: re.Match) -> str:
        inner = m.group(1).strip()
        words = inner.split()
        if not inner:
            return m.group(0)
        if len(words) == 1 and _STAGE_HINT.fullmatch(inner):
            return ""
        if len(words) >= 2 and _STAGE_HINT.search(inner):
            return ""
        return m.group(0)
    return _PAREN.sub(replace, text)


def _strip_stage_blocks(text: str, preserve_audio_tags: bool = False) -> str:
    """Strip stage directions until idempotent. A first pass may consume
    asterisk pairs that orphan a NEW pair, so we iterate until the string
    stops shrinking (max 3 rounds).

    When `preserve_audio_tags=True`, square-bracket blocks matching a known
    ElevenLabs audio tag (e.g. `[gasps]`, `[laughs]`) are kept verbatim so the
    downstream TTS engine can vocalise them. Asterisk blocks still go because
    ElevenLabs only honours bracketed tags."""
    asterisk_pat, bracket_pat = _STAGE_PATTERNS
    for _ in range(3):
        before = text
        text = asterisk_pat.sub("", text)
        if preserve_audio_tags:
            # Keep `[gasps]` etc. but still kill `[a long pause]` style prose.
            text = bracket_pat.sub(
                lambda m: m.group(0) if _is_eleven_audio_tag(m.group(0)[1:-1]) else "",
                text,
            )
        else:
            text = bracket_pat.sub("", text)
        text = _strip_parentheticals(text)
        if text == before:
            break
    return text


def _brute_strip_bare_vocals(text: str) -> str:
    """Safety net for the OpenAI TTS path. Catches LLM leaks like
    "Gag. I can't breathe." where the vocal verb survived because it had no
    asterisks. Only strips standalone interjections — multi-word clauses are
    left alone."""
    return _BARE_VOCAL_PATTERN.sub("", text).strip()


def _normalise_whitespace(text: str) -> str:
    # Collapse internal whitespace; preserve sentence ends.
    text = re.sub(r"[ \t\u00A0]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Drop space before punctuation that TTS engines mis-pronounce.
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)
    return text.strip()


def clean_for_tts(raw: str, *, preserve_audio_tags: bool = False) -> str:
    """Return a TTS-ready string. Aggressive: nothing the engine can stumble on.

    - Drops all stage directions and `*...*` `[...]` blocks (iterated)
    - When `preserve_audio_tags=True` (ElevenLabs path): keeps `[gasps]`,
      `[laughs]`, `[sighs]`, `[whispers]`, `[coughs]`, `[gags]` and the rest
      of the documented ElevenLabs audio-tag whitelist so the engine can
      vocalise them. Non-whitelisted `[...]` blocks (e.g. `[a long pause]`)
      still go.
    - Drops bold / italic / underscore / code / header / bullet markdown
    - Brute-strips bare vocal verbs that escaped without asterisks
      ("Gag. I can't breathe." → "I can't breathe.") — applies on BOTH paths
      because ElevenLabs also reads the bare word literally if no tag is set.
    - Drops emoji
    - Collapses whitespace
    - Returns "" if nothing remained (caller should skip TTS in that case)
    """
    if not raw:
        return ""
    t = unicodedata.normalize("NFC", raw)
    # ElevenLabs-only transforms — must run BEFORE stage-block stripping so
    # the asterisk-wrapped vocalisations get converted to bracket tags that
    # then survive the strip step. Without this, the LLM's *moans* / *sighs*
    # get silently deleted instead of vocalised — the user-reported bug
    # "characters skip the sound entirely".
    if preserve_audio_tags:
        t = _asterisk_vocals_to_brackets(t)
        t = _remap_onomatopoeia_for_eleven(t)
    else:
        # OpenAI path: strip onomatopoeia entirely (engine can't vocalise it,
        # would read letter-by-letter). Asterisk blocks are still removed by
        # _strip_stage_blocks below; we deliberately do NOT convert them here.
        t = _strip_onomatopoeia_for_openai(t)
    t = _strip_stage_blocks(t, preserve_audio_tags=preserve_audio_tags)
    # Markdown — keep the words inside the syntax, drop the syntax markers.
    t = _MD_LINK.sub(r"\1", t)
    t = _MD_BOLD.sub(r"\1", t)
    t = _MD_ITAL.sub(r"\1", t)
    t = _MD_UND.sub(r"\1", t)
    t = _MD_CODE.sub(r"\1", t)
    t = _MD_HEADER.sub("", t)
    t = _MD_BULLET.sub("", t)
    t = _MD_NUMBERED.sub("", t)
    t = _EMOJI.sub("", t)
    # Brute-strip bare vocal verbs as a safety net. The audio-tag preserve
    # flag does NOT exempt these — a bare word "gag" is always wrong; a
    # bracketed `[gag]` survived the stage-block pass above.
    t = _brute_strip_bare_vocals(t)
    # Trim wrapper quotes around the entire reply (LLMs do this for dialogue).
    t = t.strip()
    if (t.startswith('"') and t.endswith('"')) or (t.startswith("\u201c") and t.endswith("\u201d")):
        t = t[1:-1]
    return _normalise_whitespace(t)


def clean_for_chat(raw: str) -> str:
    """Lightly cleaned reply for the chat bubble. Stage directions OUT (so the
    user doesn't see something the AI didn't say out loud), but inline italic /
    bold left alone for readability. Audio tags ([gasps] etc.) also stripped
    here — the chat bubble is the user-facing rendering and shouldn't show
    engine-direction metadata even when the audio uses them.

    Bare-word vocal interjections ("Gag.", "Cough.", "Sighs.") also dropped —
    these are LLM stage-direction leaks that shouldn't appear as dialogue."""
    if not raw:
        return ""
    t = unicodedata.normalize("NFC", raw)
    t = _strip_stage_blocks(t, preserve_audio_tags=False)
    t = _brute_strip_bare_vocals(t)
    # We keep markdown markers here — frontend renderer may interpret them.
    # But we still trim wrapper quotes + collapse whitespace.
    t = t.strip()
    if (t.startswith('"') and t.endswith('"')) or (t.startswith("\u201c") and t.endswith("\u201d")):
        t = t[1:-1]
    return _normalise_whitespace(t)


def format_reply(raw: str, *, preserve_audio_tags: bool = False) -> Tuple[str, str]:
    """One-stop: returns `(chat_text, tts_text)`.

    `chat_text` always has tags stripped — the chat bubble shouldn't show
    `[gasps]` as a literal. `tts_text` preserves ElevenLabs audio tags when
    `preserve_audio_tags=True` (caller is responsible for setting this based
    on the persona's voice_provider)."""
    chat = clean_for_chat(raw)
    tts = clean_for_tts(raw, preserve_audio_tags=preserve_audio_tags)
    return chat, tts


__all__ = ["clean_for_tts", "clean_for_chat", "format_reply"]
