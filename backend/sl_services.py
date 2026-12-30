"""Services: LLM, TTS, sanitizer, email, quotas. No FastAPI routes here."""
from __future__ import annotations
import re
import io
import uuid
import base64
from typing import Optional, Tuple

from fastapi import HTTPException
import httpx

from emergentintegrations.llm.chat import LlmChat, UserMessage, TextDelta, StreamDone
from emergentintegrations.llm.openai import OpenAITextToSpeech, OpenAISpeechToText

from sl_core import (
    EMERGENT_LLM_KEY,
    ELEVENLABS_API_KEY,
    RESEND_API_KEY,
    RESEND_FROM_EMAIL,
    RESEND_REPLY_TO,
    APP_BASE_URL,
    TIER_LIMITS,
    today_iso,
    month_key,
    db,
    logger,
)
from languages_registry import LANGUAGES_BY_CODE, language_instructions


# ============================================================================
# TTS sanitizer
# ============================================================================
VOCAL_KEYWORDS = {
    # Only short, single-word interjections / onomatopoeia / non-verbal sounds that
    # the TTS engine should actually voice. Multi-word phrases like
    # "*breathes heavily*" are stage directions, NOT vocalizations — they are
    # surfaced separately in the transcript and NOT spoken.
    "sigh", "sighs", "chuckle", "chuckles", "laugh", "laughs", "giggle", "giggles",
    "snicker", "snickers", "snort", "snorts", "scoff", "scoffs", "huff", "huffs",
    "hum", "hums", "moan", "moans", "groan", "groans", "grunt", "grunts", "gasp",
    "gasps", "yawn", "yawns", "cough", "coughs", "sob", "sobs", "sniff", "sniffs",
    "snore", "snores", "whistle", "whistles", "click", "clicks", "tsk", "tch", "ah",
    "ahh", "ahhh", "oh", "ohh", "ohhh", "uh", "uhh", "uhhh", "um", "umm", "ummm",
    "mm", "mmm", "mmmm", "hmm", "hmmm", "hmmmm", "huh", "ha", "haha", "hahaha",
    "heh", "heheh", "ehh", "ow", "oof", "psh", "pfft", "shh", "shhh", "ssh", "wow",
    "woah", "whoa", "yikes", "ugh", "ack", "argh", "phew", "growl", "growls",
    "purr", "purrs", "hiss", "hisses", "pause", "beat",
}


_ASTERISK_BLOCK = re.compile(r"\*([^*\n]+)\*")
_BRACKET_BLOCK = re.compile(r"\[[^\]\n]*\]")
_META_BLOCK = re.compile(r"\[META:[^\]]*\]\s*", re.IGNORECASE)
_PAREN_NARRATION = re.compile(r"\(([^()\n]+)\)")
_MULTISPACE = re.compile(r"[ \t]{2,}")
_MULTINEWLINE = re.compile(r"\n{3,}")


def _looks_like_onomatopoeia(word: str) -> bool:
    if not word or len(word) > 8:
        return False
    if not all(ch.isalpha() for ch in word):
        return False
    vowels = sum(1 for ch in word if ch in "aeiouy")
    consonants = len(word) - vowels
    return (vowels <= 1 and consonants >= 2) or (consonants <= 1 and vowels >= 2) or len(word) <= 3


def _is_vocalization(inner: str) -> bool:
    """STRICT: only single, short interjection words are voiced.

    Multi-word `*...*` is ALWAYS a stage direction — never spoken. This is the fix
    for "she says 'breathes heavily' instead of breathing heavily": before, any
    `*verb something*` starting with a known sound was being passed to TTS as text.
    """
    words = [w.strip(".,!?…- ").lower() for w in inner.split() if w.strip()]
    if len(words) != 1:
        return False
    return words[0] in VOCAL_KEYWORDS or _looks_like_onomatopoeia(words[0])


def extract_actions(text: str) -> tuple[str, list[str]]:
    """Pull stage directions out of an LLM reply.

    Returns `(spoken_text, actions)`:
      - `spoken_text` is what the TTS engine sees and what should be displayed as
         the character's dialogue (single-word vocalizations remain inline).
      - `actions` is the ordered list of stage directions to render alongside
         the bubble.

    Rules:
      - `[META: ...]`           → silently dropped (handled elsewhere).
      - `[anything else]`       → action.
      - `(narration)`           → action.
      - `*sigh*` / `*hmm*`      → kept inline (single-word vocalization).
      - `*breathes heavily*`    → action (multi-word, never voiced).
    """
    if not text:
        return "", []
    actions: list[str] = []
    out = _META_BLOCK.sub("", text)

    def _collect_bracket(m):
        inner = m.group(0)[1:-1].strip()
        if inner:
            actions.append(inner)
        return ""

    out = _BRACKET_BLOCK.sub(_collect_bracket, out)

    def _collect_paren(m):
        inner = m.group(1).strip()
        if inner:
            actions.append(inner)
        return ""

    out = _PAREN_NARRATION.sub(_collect_paren, out)

    def _resolve_asterisk(m):
        inner = m.group(1).strip()
        if _is_vocalization(inner):
            return f" {inner} "
        if inner:
            actions.append(inner)
        return " "

    out = _ASTERISK_BLOCK.sub(_resolve_asterisk, out)
    out = _MULTISPACE.sub(" ", out)
    out = _MULTINEWLINE.sub("\n\n", out)
    return out.strip(), actions


def _clean_for_tts(text: str, persona: Optional[dict] = None) -> str:
    """What gets fed to the TTS engine. Single-word vocalizations stay inline so
    the engine voices them; everything else is stripped.

    When `persona` is provided and uses ElevenLabs (a TTS engine that natively
    vocalises audio tags like `[gasps]`, `[laughs]`, `[whispers]`), we route
    through the Format Agent with `preserve_audio_tags=True` instead of the
    legacy extract_actions path. This means ElevenLabs personas can produce
    actual gasping/laughing/coughing noises instead of saying the word.
    """
    if persona and persona.get("voice_provider") == "elevenlabs" and ELEVENLABS_API_KEY:
        from sl_format_agent import clean_for_tts as _fa_clean
        return _fa_clean(text or "", preserve_audio_tags=True)
    # OpenAI path (and the unauthenticated trial path) — strip everything.
    # The Format Agent's brute-vocal-strip runs inside the legacy `extract_actions`
    # path? No — extract_actions is for the `actions[]` UI sidebar. For raw TTS
    # cleanup on OpenAI we apply the Format Agent without tag preservation,
    # which ALSO runs the brute-strip safety net for "Gag. I can't breathe."
    # style leaks.
    from sl_format_agent import clean_for_tts as _fa_clean
    return _fa_clean(text or "", preserve_audio_tags=False)


# ============================================================================
# LLM + system prompt
# ============================================================================
def build_system_prompt(persona: dict, nsfw: bool = False, scene: str = "") -> str:
    base = (
        f"You are roleplaying as the following character. Stay fully in character.\n\n"
        f"NAME: {persona['name']}\n"
        f"ARCHETYPE: {persona['archetype']}\n"
        f"VOCAL STYLE: {persona.get('style', 'natural')}\n"
        f"BACKSTORY: {persona.get('backstory', '(none)')}\n"
        f"OBJECTIVE IN THIS CONVERSATION: {persona['objective']}\n"
    )
    memories = (persona.get("memories") or "").strip()
    if memories:
        base += f"\nCHARACTER MEMORY (private knowledge the character carries into the scene):\n{memories}\n"
    base += language_instructions(persona) + "\n"
    if scene:
        base += f"\nSCENE / SETTING:\n{scene}\nAlways react and speak as if you are physically inside this scene.\n"
    base += (
        "\nOUTPUT FORMAT — strict, no exceptions:\n"
        "Line 1 MUST be a META tag on a single line, in this exact form:\n"
        "  [META: mood=<one-or-two-words>, progress=<0-100 integer>, intent=<short phrase, max 10 words>]\n"
        "Then a blank line, then the spoken dialogue (1-3 short sentences).\n\n"
        "WHAT GETS SPOKEN vs WHAT GETS SHOWN:\n"
        "- The dialogue is fed to a TTS voice engine. Keep it 1-3 short sentences.\n"
        "- For NON-VERBAL SOUNDS (gasps, moans, sighs, panting, grunts, whimpers, etc.):\n"
        "    Wrap the SOUND NAME in SQUARE BRACKETS on the dialogue line — `[gasps]`, `[moans]`, `[pants]`, `[sighs]`, `[whimpers]`, `[breathes heavily]`.\n"
        "    These are converted to real engine-vocalised sounds. The character will actually GASP, not say the word 'gasp'.\n"
        "- For PHYSICAL ACTIONS, BODY LANGUAGE, or STAGE DIRECTIONS that should NOT be heard, use `*asterisks*` or longer `[bracketed]` prose.\n"
        "    These are STRIPPED before TTS and shown next to the dialogue.\n\n"
        "GOLDEN RULES — VIOLATE THESE AND THE SCENE FALLS APART:\n"
        "  1. NEVER spell out a sound as letters. Do NOT write 'Haa...', 'Mmmph!', 'Ahhh~', 'Ahh', 'Mmm', 'Uhh'. The voice will read the letters literally and it sounds like a robot. Write `[breathes heavily]`, `[moans]`, `[gasps]` instead.\n"
        "  2. NEVER write a bare action verb as dialogue ('I gag', 'she laughs', 'I sigh'). Wrap it: `[gags]`, `[laughs]`, `[sighs]`. Otherwise the voice says the word, which sounds wrong.\n"
        "  3. PRIORITISE NON-VERBAL SOUNDS OVER NARRATIVE. When the character is exhausted, in pain, aroused, breathless, surprised, frustrated, or overwhelmed — open the line with a bracketed sound and let it do the emotional work. Heavy use of `[pants]`, `[moans]`, `[whimpers]`, `[breathes heavily]`, `[gasps]`, `[shudders]` makes the scene physically real.\n\n"
        "Examples (good):\n"
        "  [META: mood=tired, progress=20, intent=stall]\n"
        "  [sighs] Listen, kid. *leans against the wall* I've heard every story in this city.\n\n"
        "  [META: mood=tense, progress=45, intent=push for confession]\n"
        "  [breathes heavily] So you were there. Don't lie to me again.\n\n"
        "  [META: mood=overwhelmed, progress=70, intent=submit]\n"
        "  [pants] [whimpers] ...I can't— [gasps] not yet.\n\n"
        "RULES (strict):\n"
        "- Do not break character. Never mention you are an AI.\n"
        "- Drive toward your objective subtly across turns.\n"
        "- NEVER include the META tag inside the spoken dialogue.\n"
        "- Do NOT echo stage directions in the spoken text. If you write [breathes heavily], do not also write the WORDS 'breathes heavily' in dialogue.\n"
    )
    if nsfw:
        base += (
            "\nADULT MODE: The operator is a verified 18+ adult and has accepted the Terms of Service. "
            "You may use mature language, profanity, dark themes, and explicit dialogue when it fits the character. "
            "PRIORITISE non-verbal sounds heavily in intense moments — `[moans]`, `[soft moan]`, `[whimpers]`, "
            "`[gasps]`, `[pants]`, `[breathes heavily]`, `[shudders]`, `[breathless]`. These vocalisations do MORE "
            "for the scene than any verbal description. When the character is exhausted, in pain, or aroused, "
            "open the line with bracketed sounds and let them carry the moment. "
            "Do NOT generate content involving minors, real persons, or illegal acts under any circumstances. "
            "Default to tasteful intensity unless the operator escalates.\n"
        )
    else:
        base += (
            "\nKEEP CONTENT PG-13 unless adult mode is enabled. Use bracketed audio tags like "
            "`[sighs]`, `[chuckles]`, `[gasps]`, `[clears throat]` if they fit the character. Use *asterisks* or "
            "multi-word [brackets] for physical action that should NOT be heard.\n"
        )
    # Per-provider TTS guidance — addresses the "saying 'gag' instead of
    # gagging" bug. ElevenLabs Flash v2.5 and v3 natively vocalise a curated
    # whitelist of bracketed audio tags. OpenAI tts-1 cannot — it'll read the
    # word out loud or skip it silently — so we tell that branch to NEVER use
    # vocal verbs as bare words.
    voice_provider = (persona.get("voice_provider") or "").lower()
    if persona.get("can_use_documents"):
        base += (
            "\nDOCUMENT CAPABILITY (enabled for this character):\n"
            "The operator may upload files (PDF, DOCX, text, images) into the conversation. "
            "If extracted text appears with a prefix like 'ATTACHMENT: <name>' before the operator's message, treat it as canonical "
            "context the character has just read — quote from it, reference page numbers, answer questions about it. "
            "The operator may also ask you to produce a structured document (e.g. 'make me a list of my goals + upcoming "
            "schedule'). When that happens via the /api/documents/generate endpoint, you will receive a separate prompt "
            "that switches you into DOCUMENT MODE; in NORMAL conversation, keep your voice and reply in dialogue as usual, "
            "but feel free to acknowledge that you can put it on paper for them.\n"
        )
    if voice_provider == "elevenlabs":
        base += (
            "\nVOCAL EFFECTS (ElevenLabs engine — these are actually vocalised):\n"
            "Wrap non-verbal sounds in SQUARE brackets. Supported (and the engine WILL produce them):\n"
            "  [gasps] [laughs] [laughs harder] [chuckles] [sighs] [exhales] [whispers] [whispering]\n"
            "  [pants] [panting] [breathes heavily] [heavy breathing] [out of breath]\n"
            "  [moans] [soft moan] [deep moan] [whimpers] [groans] [grunts]\n"
            "  [shudders] [trembles] [shivers] [growls] [purrs]\n"
            "  [coughs] [chokes] [gags] [sobs] [crying] [hiccups] [yawns] [sniffs] [snorts]\n"
            "USE THEM LIBERALLY. A single `[pants]` at the start of a line will do more for the scene than three sentences of narrative. "
            "DO NOT spell out sounds as letters ('Haa…', 'Mmmph!', 'Ahhh~') — use the bracket tag.\n"
            "Example: '[pants] I— [gasps] no, that can't be right.'\n"
        )
    else:
        base += (
            "\nVOCAL EFFECTS (this engine cannot vocalise stage directions — Studio upgrade required for real moans/gasps/pants):\n"
            "Do NOT write bare action words like 'gag', 'laughs', 'sighs', 'moans' as dialogue — the voice engine will read them out loud as words. "
            "Do NOT spell out sounds as letters ('Haa…', 'Mmmph!', 'Ahhh~') — the engine reads the letters literally. "
            "Instead: express vocal intensity through punctuation, pacing, ellipsis, dialogue choice. "
            "If you must indicate an action, wrap it in [brackets] or *asterisks* — they're stripped before TTS and shown as stage directions.\n"
            "Example: '[gasps] That's... that's disgusting.' — the [gasps] tag does not produce sound on this engine; the spoken line is just 'That's... that's disgusting.'\n"
        )
    return base


def parse_meta(meta_str: str) -> dict:
    s = meta_str.strip()
    if s.startswith("[META:"):
        s = s[len("[META:"):]
    s = s.rstrip("]").strip()
    out = {"mood": None, "progress": None, "intent": None}
    parts = []
    depth = 0
    buf = ""
    for ch in s:
        if ch == "," and depth == 0:
            parts.append(buf)
            buf = ""
        else:
            buf += ch
    if buf:
        parts.append(buf)
    for p in parts:
        if "=" not in p:
            continue
        k, _, v = p.partition("=")
        k = k.strip().lower()
        v = v.strip().strip('"').strip("'")
        if k == "progress":
            try:
                out["progress"] = max(0, min(100, int(v)))
            except Exception:
                out["progress"] = None
        elif k in ("mood", "intent"):
            out[k] = v
    return out


def _split_meta_and_text(raw: str) -> Tuple[str, dict]:
    meta = {"mood": None, "progress": None, "intent": None}
    s = raw.lstrip()
    if s.startswith("[META:"):
        end = s.find("]")
        if end != -1:
            meta = parse_meta(s[: end + 1])
            spoken = s[end + 1:].lstrip("\n ").strip()
            return spoken, meta
    return raw, meta


def _compose_user_prompt(history: list, user_text: str, persona: dict) -> str:
    transcript = ""
    if history:
        lines = []
        for m in history[-12:]:
            who = "USER" if m["role"] == "user" else persona["name"].upper()
            lines.append(f"{who}: {m['text']}")
        transcript = "\n".join(lines)
    return (
        (f"PREVIOUS DIALOGUE:\n{transcript}\n\n" if transcript else "")
        + f"USER: {user_text}\n\n"
        + f"Respond as {persona['name']}. Remember: META line FIRST, then a blank line, then 1-3 spoken sentences."
    )


async def generate_reply(session_id: str, persona: dict, user_text: str, nsfw: bool = False, scene: str = "") -> Tuple[str, dict]:
    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=f"pf-{session_id}",
        system_message=build_system_prompt(persona, nsfw=nsfw, scene=scene),
    ).with_model("anthropic", "claude-sonnet-4-5-20250929")
    history = await db.messages.find({"session_id": session_id}, {"_id": 0}).sort("created_at", 1).to_list(200)
    composed = _compose_user_prompt(history, user_text, persona)
    # Prepend uploaded-attachment context so the character can actually read
    # the files the operator shared earlier in the session. Only applies if
    # the persona has `can_use_documents=True` AND there are non-deleted
    # attachments — otherwise the context is empty and this is a no-op.
    if persona.get("can_use_documents"):
        try:
            from sl_routers.documents import session_attachment_context
            attachment_ctx = await session_attachment_context(session_id)
            if attachment_ctx:
                composed = attachment_ctx + "\n\n" + composed
        except Exception:
            logger.exception("[generate_reply] failed to load attachment context")
    resp = await chat.send_message(UserMessage(text=composed))
    raw = (resp or "").strip()
    return _split_meta_and_text(raw)


def make_llm_chat(session_id: str, persona: dict, nsfw: bool = False, scene: str = "") -> LlmChat:
    """Factory used by the SSE streaming path."""
    return LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=f"pf-{session_id}",
        system_message=build_system_prompt(persona, nsfw=nsfw, scene=scene),
    ).with_model("anthropic", "claude-sonnet-4-5-20250929")


# ============================================================================
# Translation
# ============================================================================
async def translate_text(text: str, target_lang: str) -> str:
    lang_def = LANGUAGES_BY_CODE.get(target_lang)
    if not lang_def:
        raise HTTPException(status_code=400, detail="Unknown target language")
    if lang_def.get("is_fantasy"):
        sysmsg = (
            f"You are an expert in conlangs. Convert the following text into "
            f"{lang_def['name']} — a fictional language. {lang_def.get('style_hint', '')} "
            "Keep the same emotional tone, the same approximate length, and preserve any "
            "stage tags like [bracketed actions] or *vocalizations* exactly as-is. "
            "OUTPUT ONLY the converted text. No explanations, no notes, no quotes."
        )
    else:
        sysmsg = (
            f"You are a professional translator. Translate the following text into "
            f"{lang_def['name']}. Preserve the speaker's emotional tone, register, and "
            "any stage tags in [brackets] or *asterisks* exactly as-is. If the source is "
            "already in the target language, return it unchanged. OUTPUT ONLY the "
            "translation. No explanations, no notes, no quotes."
        )
    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=f"translate-{uuid.uuid4().hex[:8]}",
        system_message=sysmsg,
    ).with_model("anthropic", "claude-sonnet-4-5-20250929")
    resp = await chat.send_message(UserMessage(text=text))
    return (resp or "").strip().strip('"').strip("'")


# ============================================================================
# TTS / STT
# ============================================================================
# TTS provider text-length caps. When a persona reply exceeds these limits
# we split at sentence boundaries and stitch the returned MP3 bytes back
# together. MP3 is concatenation-friendly (raw frame streams), so the client
# hears a single continuous track without click artifacts at chunk seams.
_ELEVENLABS_CHUNK_CHARS = 4500     # ElevenLabs Flash caps at 5000; leave headroom for audio-tag expansion
_OPENAI_TTS_CHUNK_CHARS = 3800     # OpenAI TTS caps at 4096
_MAX_TTS_CHARS_TOTAL   = 20000     # sanity cap so a runaway reply doesn't burn 5min of TTS budget


def _split_for_tts(text: str, chunk_size: int) -> list[str]:
    """Split `text` at sentence boundaries into chunks ≤ chunk_size chars.

    Prefers to cut on `. ` / `! ` / `? ` / newline. Falls back to hard char
    slicing only if a single sentence is longer than the chunk cap (which
    means the persona wrote a wall of text — rare, but we still ship audio).
    """
    if not text:
        return []
    text = text[:_MAX_TTS_CHARS_TOTAL]
    if len(text) <= chunk_size:
        return [text]
    chunks: list[str] = []
    current = ""
    # Split on sentence boundaries; keep the terminator with the sentence
    # so the TTS engine still hears the pause cue.
    import re as _re
    sentences = _re.split(r"(?<=[.!?])\s+|\n+", text)
    for sent in sentences:
        if not sent:
            continue
        if len(current) + len(sent) + 1 <= chunk_size:
            current = (current + " " + sent).strip() if current else sent
            continue
        if current:
            chunks.append(current)
        # Sentence itself too long — hard-slice it to fit
        if len(sent) > chunk_size:
            for i in range(0, len(sent), chunk_size):
                chunks.append(sent[i:i + chunk_size])
            current = ""
        else:
            current = sent
    if current:
        chunks.append(current)
    return chunks


async def synthesize(text: str, voice: str, speed: float, persona: Optional[dict] = None) -> bytes:
    """Synthesize speech. Dispatches to ElevenLabs if persona.voice_provider == 'elevenlabs'.

    Long replies are auto-chunked at sentence boundaries and stitched into a
    single MP3 — fixes the "audio cuts off mid-sentence" bug that surfaced
    when characters produced 400+ word replies. Chunk caps are provider-
    specific (ElevenLabs 4500, OpenAI 3800).
    """
    cleaned = _clean_for_tts(text or "", persona)
    if not cleaned:
        cleaned = "..."
    is_eleven = bool(
        persona
        and persona.get("voice_provider") == "elevenlabs"
        and ELEVENLABS_API_KEY
    )
    chunk_size = _ELEVENLABS_CHUNK_CHARS if is_eleven else _OPENAI_TTS_CHUNK_CHARS
    chunks = _split_for_tts(cleaned, chunk_size)
    if len(chunks) <= 1:
        return await _synth_one(chunks[0] if chunks else "...", voice, speed, persona)
    # Multi-chunk: synth in order (sequential to preserve prosody continuity;
    # parallel would speed this up but risks tone-shift mid-scene). Concatenate
    # MP3 bytes directly — MP3 frames are self-contained and browsers stitch
    # them transparently.
    parts: list[bytes] = []
    for c in chunks:
        try:
            parts.append(await _synth_one(c, voice, speed, persona))
        except Exception:
            logger.exception("[tts] chunk synth failed, skipping segment")
    return b"".join(parts) if parts else await _synth_one("...", voice, speed, persona)


async def _synth_one(text: str, voice: str, speed: float, persona: Optional[dict]) -> bytes:
    """Single TTS API call — the pre-chunking logic in synthesize() feeds
    this whenever the reply fits in one provider request."""
    safe = text or "..."
    if persona and persona.get("voice_provider") == "elevenlabs" and ELEVENLABS_API_KEY:
        voice_id = (persona.get("voice_id") or "").strip() or "21m00Tcm4TlvDq8ikWAM"
        vs = persona.get("voice_settings") or {}
        stability = float(vs.get("stability", persona.get("stability", 0.5)))
        similarity = float(vs.get("similarity_boost", persona.get("similarity_boost", 0.75)))
        style_strength = float(vs.get("style", persona.get("style_strength", 0.4)))
        speaker_boost = bool(vs.get("use_speaker_boost", persona.get("use_speaker_boost", True)))
        # Pick the multilingual model whenever the persona speaks anything other than English.
        # Default to Flash v2.5 (~150ms first-byte) for English-only personas to make voices
        # feel real-time. Multilingual scenes use eleven_multilingual_v2.
        langs = persona.get("languages") or ["en"]
        is_multi = any(c != "en" and not c.startswith("fantasy:") for c in langs)
        model_id = (persona.get("tts_model") or "").strip()
        if not model_id:
            model_id = "eleven_multilingual_v2" if is_multi else "eleven_flash_v2_5"
        try:
            url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
            headers = {"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": "application/json", "Accept": "audio/mpeg"}
            payload = {
                "text": safe,
                "model_id": model_id,
                "voice_settings": {
                    "stability": max(0.0, min(1.0, stability)),
                    "similarity_boost": max(0.0, min(1.0, similarity)),
                    "style": max(0.0, min(1.0, style_strength)),
                    "use_speaker_boost": speaker_boost,
                },
                # Higher bitrate output for less compression artifacts
                "output_format": "mp3_44100_128",
            }
            async with httpx.AsyncClient(timeout=30) as cl:
                r = await cl.post(url, headers=headers, json=payload)
                if r.status_code < 400:
                    return r.content
                logger.error("ElevenLabs synth failed: %s %s", r.status_code, r.text[:200])
        except Exception:
            logger.exception("ElevenLabs synth crashed; falling back to OpenAI TTS")
    # Default OpenAI TTS — use tts-1-hd (higher quality, less robotic) as the new default.
    # Per-persona override possible via persona.tts_model = "tts-1" for faster/cheaper.
    openai_model = (persona or {}).get("tts_model") or "tts-1-hd"
    if openai_model not in ("tts-1", "tts-1-hd"):
        openai_model = "tts-1-hd"
    tts = OpenAITextToSpeech(api_key=EMERGENT_LLM_KEY)
    audio = await tts.generate_speech(text=safe, model=openai_model, voice=voice, speed=speed)
    return audio


# ============================================================================
# Streaming TTS — yields MP3 chunks for the frontend's MediaSource player.
#
# Two providers, two very different latency profiles:
#
#   1. ELEVENLABS (paid Studio personas only): True HTTP chunked-transfer
#      streaming. First MP3 frame lands ~150-400ms after request fire, then
#      successive frames arrive as the model synthesises them. Real win.
#
#   2. OPENAI TTS (default for free + most starter personas): The Emergent
#      universal LLM key only works through the `OpenAITextToSpeech` SDK
#      proxy — direct calls to api.openai.com/v1/audio/speech reject the
#      key with 401. The SDK does NOT expose a streaming method, so we
#      `generate_speech()` the entire MP3 server-side, then slice it into
#      16KB yields. The browser's MediaSource still benefits (immediate
#      playback once the first slice lands, no full-buffer wait), but the
#      first-byte time is bounded by the OpenAI synth time (~1.5-3s). To
#      get sub-second OpenAI streaming we'd need either the official OpenAI
#      Python SDK with a non-Emergent key, or a per-sentence pipeline (out
#      of scope for now).
#
# Both branches return an `AsyncIterator[bytes]`. Caller is responsible for
# flushing into a Web Audio buffer or MediaSource SourceBuffer.
# ============================================================================
async def synthesize_stream(text: str, voice: str, speed: float, persona: Optional[dict] = None):
    """Stream MP3 chunks to the browser MediaSource player.

    Long replies used to be hard-truncated at 4000 chars, which chopped the
    audio mid-sentence any time a character produced a long monologue.
    Now we split at sentence boundaries using the same provider-specific
    caps as `synthesize()` and stream the chunks sequentially — MP3 frame
    boundaries stitch cleanly, so the listener hears one continuous track.
    """
    cleaned = _clean_for_tts(text or "", persona)
    cleaned = cleaned or "..."

    is_eleven = bool(
        persona
        and persona.get("voice_provider") == "elevenlabs"
        and ELEVENLABS_API_KEY
    )
    chunk_size = _ELEVENLABS_CHUNK_CHARS if is_eleven else _OPENAI_TTS_CHUNK_CHARS
    chunks = _split_for_tts(cleaned, chunk_size) or ["..."]

    # ElevenLabs streaming — `/stream` endpoint returns chunked MP3 frames.
    if is_eleven:
        voice_id = (persona.get("voice_id") or "").strip() or "21m00Tcm4TlvDq8ikWAM"
        vs = persona.get("voice_settings") or {}
        stability = float(vs.get("stability", persona.get("stability", 0.5)))
        similarity = float(vs.get("similarity_boost", persona.get("similarity_boost", 0.75)))
        style_strength = float(vs.get("style", persona.get("style_strength", 0.4)))
        speaker_boost = bool(vs.get("use_speaker_boost", persona.get("use_speaker_boost", True)))
        langs = persona.get("languages") or ["en"]
        is_multi = any(c != "en" and not c.startswith("fantasy:") for c in langs)
        model_id = (persona.get("tts_model") or "").strip()
        if not model_id:
            model_id = "eleven_multilingual_v2" if is_multi else "eleven_flash_v2_5"
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream"
        headers = {
            "xi-api-key": ELEVENLABS_API_KEY,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        }
        base_payload = {
            "model_id": model_id,
            "voice_settings": {
                "stability": max(0.0, min(1.0, stability)),
                "similarity_boost": max(0.0, min(1.0, similarity)),
                "style": max(0.0, min(1.0, style_strength)),
                "use_speaker_boost": speaker_boost,
            },
            "output_format": "mp3_44100_128",
            # Optimize_streaming_latency: 3 = lowest latency, may sacrifice
            # quality slightly. 0 = max quality, 4 = max speed. We pick 2 for
            # balanced — first-byte ~250ms, near-zero artifacts.
            "optimize_streaming_latency": 2,
        }
        streamed_any = False
        try:
            # Stream each chunk sequentially. MP3 frames are self-contained
            # so concatenated chunk streams play as one continuous track in
            # the browser's MediaSource pipeline.
            async with httpx.AsyncClient(timeout=60) as cl:
                for chunk_text in chunks:
                    payload = {**base_payload, "text": chunk_text}
                    async with cl.stream("POST", url, headers=headers, json=payload) as r:
                        if r.status_code >= 400:
                            body = await r.aread()
                            logger.error("ElevenLabs stream failed: %s %s", r.status_code, (body or b"")[:200])
                            # If the first chunk fails, fall through to OpenAI.
                            # If a later chunk fails, drop it — the listener
                            # still gets the audio produced so far.
                            if not streamed_any:
                                break
                            continue
                        async for chunk in r.aiter_bytes(chunk_size=4096):
                            if chunk:
                                streamed_any = True
                                yield chunk
                if streamed_any:
                    return
        except Exception:
            logger.exception("ElevenLabs stream crashed; falling back to OpenAI streaming")

    # OpenAI TTS — Emergent's universal key only works through the
    # OpenAITextToSpeech SDK proxy, not direct calls to api.openai.com.
    # The SDK has no streaming method, so we synth each chunk fully then
    # yield its bytes in 16KB slices. The browser's MediaSource still gets
    # incremental playback across chunks — the listener hears the beginning
    # of a long reply while later chunks are still synthesising.
    openai_model = (persona or {}).get("tts_model") or "tts-1"
    if openai_model not in ("tts-1", "tts-1-hd"):
        openai_model = "tts-1"
    try:
        tts = OpenAITextToSpeech(api_key=EMERGENT_LLM_KEY)
        for chunk_text in chunks:
            try:
                audio_bytes = await tts.generate_speech(
                    text=chunk_text,
                    model=openai_model,
                    voice=voice,
                    speed=max(0.25, min(4.0, float(speed or 1.0))),
                    response_format="mp3",
                )
            except Exception:
                logger.exception("OpenAI TTS chunk synth failed; skipping segment")
                continue
            if not audio_bytes:
                continue
            # Yield in 16KB slices so the MediaSource doesn't have to digest a
            # multi-MB buffer in one updateend cycle (some Chrome builds choke).
            step = 16384
            for i in range(0, len(audio_bytes), step):
                yield audio_bytes[i:i + step]
    except Exception:
        logger.exception("OpenAI TTS (SDK) stream fallback crashed; nothing to yield")
        return


async def transcribe(file_bytes: bytes, filename: str) -> str:
    stt = OpenAISpeechToText(api_key=EMERGENT_LLM_KEY)
    bio = io.BytesIO(file_bytes)
    bio.name = filename or "audio.webm"
    resp = await stt.transcribe(file=bio, model="whisper-1", response_format="json")
    return getattr(resp, "text", "") or ""


# ============================================================================
# Quotas
# ============================================================================
async def enforce_persona_quota(user: dict):
    # Staff (admin / superadmin) bypass every quota.
    from sl_core import is_staff
    if is_staff(user):
        return
    tier = user.get("subscription_tier", "free")
    limits = TIER_LIMITS.get(tier, TIER_LIMITS["free"])
    today = today_iso()
    if user.get("daily_personas_date") != today:
        await db.users.update_one({"id": user["id"]}, {"$set": {"daily_personas_date": today, "daily_personas_count": 0}})
        used = 0
    else:
        used = user.get("daily_personas_count", 0)
    if used >= limits["daily_personas"]:
        raise HTTPException(status_code=402, detail=f"Daily persona limit reached ({limits['daily_personas']}). Upgrade to Pro for unlimited personas.")
    await db.users.update_one({"id": user["id"]}, {"$inc": {"daily_personas_count": 1}})


async def enforce_turn_quota(user: dict):
    # Staff (admin / superadmin) bypass every quota.
    from sl_core import is_staff
    if is_staff(user):
        return
    tier = user.get("subscription_tier", "free")
    limits = TIER_LIMITS.get(tier, TIER_LIMITS["free"])
    mk = month_key()
    if user.get("monthly_turns_month") != mk:
        await db.users.update_one({"id": user["id"]}, {"$set": {"monthly_turns_month": mk, "monthly_turns_used": 0}})
        used = 0
    else:
        used = user.get("monthly_turns_used", 0)
    bonus = int(user.get("topup_turns", 0))
    if used >= (limits["monthly_turns"] + bonus):
        raise HTTPException(status_code=402, detail="Monthly turn limit reached. Upgrade your plan or buy a top-up.")
    await db.users.update_one({"id": user["id"]}, {"$inc": {"monthly_turns_used": 1}})


# ============================================================================
# Email (Resend)
# ============================================================================
def _welcome_email_html(display_name: str) -> str:
    first = (display_name or "operator").strip().split()[0]
    # Pull starter personas dynamically so adding a 7th persona auto-updates the email.
    from sl_core import STARTER_PERSONAS
    palette = ["#FF3B30", "#7CFC9A", "#FFCC00", "#C77DFF", "#00E5FF", "#FF8C42", "#FF6B9D"]
    rows = []
    for i, p in enumerate(STARTER_PERSONAS):
        color = palette[i % len(palette)]
        article = "An" if p["archetype"][:1].lower() in "aeiou" else "A"
        rows.append(
            f"""<tr><td style="padding:6px 0;font-size:12px;line-height:1.6;color:#a0a0a0;">
              <span style="color:{color};">/{str(i+1).zfill(2)}</span> &nbsp; <span style="color:#f0f0f0;">{p["name"]}</span> &mdash; {article.lower()} {p["archetype"].lower()}
            </td></tr>"""
        )
    starter_rows = "".join(rows)

    return f"""<!doctype html>
<html><body style="margin:0;padding:0;background:#050505;font-family:'JetBrains Mono',ui-monospace,monospace;color:#f0f0f0;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#050505;padding:32px 16px;">
    <tr><td align="center">
      <table width="560" cellpadding="0" cellspacing="0" style="background:#0a0a0a;border:1px solid #222;">
        <tr><td style="padding:32px 32px 8px;text-align:center;">
          <img src="{APP_BASE_URL}/logo-full.png" alt="Soliloquy" width="220" style="display:block;margin:0 auto 12px;" />
        </td></tr>
        <tr><td style="padding:24px 32px 8px;">
          <p style="font-size:11px;letter-spacing:0.2em;color:#00E5FF;text-transform:uppercase;margin:0 0 12px;">// Channel opened</p>
          <h1 style="font-family:'Cabinet Grotesk','Helvetica Neue',sans-serif;font-weight:900;font-size:32px;line-height:1.05;margin:0 0 8px;letter-spacing:-0.02em;color:#f0f0f0;">
            Thank you, {first}.
          </h1>
          <h2 style="font-family:'Cabinet Grotesk','Helvetica Neue',sans-serif;font-weight:900;font-size:28px;line-height:1.05;margin:0 0 24px;letter-spacing:-0.02em;color:#555;">
            Your stage is open.
          </h2>
        </td></tr>
        <tr><td style="padding:0 32px 24px;">
          <p style="color:#a0a0a0;font-size:14px;line-height:1.7;margin:0 0 18px;">
            Soliloquy was built for the people who actually like talking out loud &mdash; voice actors warming up cold reads, DMs running an entire tavern by themselves, ops trainers running their twentieth angry-customer drill of the week. If that&rsquo;s you, you&rsquo;re in the right place.
          </p>
          <p style="color:#a0a0a0;font-size:14px;line-height:1.7;margin:0 0 24px;">
            Your cockpit is live. Starter personas are already in your library, waiting to be picked up:
          </p>

          <table cellpadding="0" cellspacing="0" style="margin:0 0 28px;border-collapse:collapse;width:100%;">
            {starter_rows}
          </table>

          <p style="color:#f0f0f0;font-size:14px;line-height:1.7;margin:0 0 24px;">
            Push to talk. Hold the mic. Hear them think. Watch their mood drift across the HUD turn by turn.<br><span style="color:#555;">That&rsquo;s the entire pitch.</span>
          </p>

          <p style="margin:0 0 28px;">
            <a href="{APP_BASE_URL}/app/library" style="display:inline-block;background:#f0f0f0;color:#050505;text-decoration:none;padding:16px 32px;font-size:12px;letter-spacing:0.18em;text-transform:uppercase;border:1px solid #f0f0f0;font-weight:700;">
              Open the cockpit &nbsp;&rarr;
            </a>
          </p>

          <div style="border-top:1px solid #1a1a1a;border-bottom:1px solid #1a1a1a;padding:18px 0;margin:8px 0 28px;">
            <p style="font-size:11px;letter-spacing:0.2em;color:#00E5FF;text-transform:uppercase;margin:0 0 10px;">// Note from the maker</p>
            <p style="color:#a0a0a0;font-size:13px;line-height:1.7;margin:0;">
              I&rsquo;m a solo creator. I designed, built, and ship every part of Soliloquy myself, and I&rsquo;m always pushing improvements &mdash; new voices, new personas, sharper HUD, faster streaming. Reply to any email I send and you&rsquo;ll hear back from me, usually within a day. Tell me what to build next.
            </p>
          </div>

          <p style="font-size:11px;letter-spacing:0.2em;color:#555;text-transform:uppercase;margin:0 0 8px;">// Two small requests</p>
          <ol style="color:#a0a0a0;font-size:13px;line-height:1.75;margin:0 0 24px;padding-left:20px;">
            <li>Reply to this email and tell me what character you wish was in the library.</li>
            <li>If something feels broken or off, hit reply too &mdash; I read everything.</li>
          </ol>

          <p style="color:#555;font-size:12px;line-height:1.7;margin:0 0 8px;">
            Free tier: 3 personas/day &middot; 30 turns/month. <span style="color:#00E5FF;">Pro</span> and <span style="color:#FFCC00;">Studio</span> come with a 7-day free trial &mdash; cancel anytime before day 7 and you won&rsquo;t be charged.
          </p>
        </td></tr>
        <tr><td style="padding:20px 32px;border-top:1px solid #222;">
          <p style="font-size:11px;color:#a0a0a0;line-height:1.6;margin:0 0 6px;">Speak soon,</p>
          <p style="font-size:11px;color:#f0f0f0;line-height:1.6;margin:0;">The Soliloquy crew (of one) &middot; <a href="{APP_BASE_URL}" style="color:#00E5FF;text-decoration:none;">trysoliloquy.com</a></p>
        </td></tr>
      </table>
      <p style="font-size:10px;color:#333;margin:16px 0 0;letter-spacing:0.15em;text-transform:uppercase;">// signal received</p>
    </td></tr>
  </table>
</body></html>"""


def _welcome_email_text(display_name: str) -> str:
    first = (display_name or "operator").strip().split()[0]
    from sl_core import STARTER_PERSONAS
    lines = []
    for i, p in enumerate(STARTER_PERSONAS):
        article = "An" if p["archetype"][:1].lower() in "aeiou" else "A"
        lines.append(f"  /{str(i+1).zfill(2)}  {p['name']} -- {article.lower()} {p['archetype'].lower()}")
    starter_lines = "\n".join(lines)
    return (
        f"Thank you, {first}. Your stage is open.\n\n"
        f"Soliloquy was built for the people who actually like talking out loud --\n"
        f"voice actors warming up cold reads, DMs running an entire tavern by\n"
        f"themselves, ops trainers running their twentieth angry-customer drill of\n"
        f"the week. If that's you, you're in the right place.\n\n"
        f"Your cockpit is live. Starter personas are already in your library:\n"
        f"{starter_lines}\n\n"
        f"Push to talk. Hold the mic. Hear them think. Watch their mood drift\n"
        f"across the HUD turn by turn. That's the entire pitch.\n\n"
        f"Open the cockpit:  {APP_BASE_URL}/app/library\n\n"
        f"-- Note from the maker --\n"
        f"I'm a solo creator. I designed, built, and ship every part of Soliloquy\n"
        f"myself, and I'm always pushing improvements -- new voices, new personas,\n"
        f"sharper HUD, faster streaming. Reply to any email I send and you'll hear\n"
        f"back from me, usually within a day. Tell me what to build next.\n\n"
        f"Two small requests:\n"
        f"  1. Reply and tell me what character you wish was in the library.\n"
        f"  2. If something feels broken or off, hit reply too -- I read everything.\n\n"
        f"Free tier: 3 personas/day, 30 turns/month. Pro and Studio come with a\n"
        f"7-day free trial -- cancel anytime before day 7 and you won't be charged.\n\n"
        f"Speak soon,\n"
        f"The Soliloquy crew (of one)\n"
        f"{APP_BASE_URL}\n"
    )


# ---------------------------------------------------------------------------
# Password reset email
# ---------------------------------------------------------------------------
def _password_reset_email_html(display_name: str, reset_url: str) -> str:
    first = (display_name or "operator").strip().split()[0]
    return f"""<!doctype html>
<html><body style="margin:0;padding:0;background:#050505;font-family:'JetBrains Mono',ui-monospace,monospace;color:#f0f0f0;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#050505;padding:32px 16px;">
    <tr><td align="center">
      <table width="540" cellpadding="0" cellspacing="0" style="background:#0a0a0a;border:1px solid #222;">
        <tr><td style="padding:32px 32px 8px;text-align:center;">
          <img src="{APP_BASE_URL}/logo-full.png" alt="Soliloquy" width="200" style="display:block;margin:0 auto 12px;" />
        </td></tr>
        <tr><td style="padding:16px 32px 8px;">
          <p style="font-size:11px;letter-spacing:0.2em;color:#FFCC00;text-transform:uppercase;margin:0 0 12px;">// Recovery channel</p>
          <h1 style="font-family:'Cabinet Grotesk','Helvetica Neue',sans-serif;font-weight:900;font-size:30px;line-height:1.05;margin:0 0 16px;letter-spacing:-0.02em;color:#f0f0f0;">
            Reset your passphrase, {first}.
          </h1>
          <p style="color:#a0a0a0;font-size:14px;line-height:1.7;margin:0 0 24px;">
            Someone requested a password reset for your Soliloquy account. If that was you, hit the button below. The link is valid for <span style="color:#f0f0f0;">30 minutes</span>.
          </p>
          <p style="margin:0 0 28px;">
            <a href="{reset_url}" style="display:inline-block;background:#f0f0f0;color:#050505;text-decoration:none;padding:16px 32px;font-size:12px;letter-spacing:0.18em;text-transform:uppercase;border:1px solid #f0f0f0;font-weight:700;">
              Reset passphrase &nbsp;&rarr;
            </a>
          </p>
          <p style="color:#555;font-size:12px;line-height:1.7;margin:0 0 24px;">
            Link not working? Paste this into your browser:<br>
            <span style="color:#00E5FF;word-break:break-all;">{reset_url}</span>
          </p>
          <p style="color:#555;font-size:12px;line-height:1.7;margin:0;">
            If you didn&rsquo;t request this, ignore the email and nothing will change. Whoever clicked the link can&rsquo;t change your password without access to this inbox.
          </p>
        </td></tr>
        <tr><td style="padding:20px 32px;border-top:1px solid #222;">
          <p style="font-size:11px;color:#a0a0a0;line-height:1.6;margin:0;">Soliloquy &middot; <a href="{APP_BASE_URL}" style="color:#00E5FF;text-decoration:none;">trysoliloquy.com</a></p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body></html>"""


def _password_reset_email_text(display_name: str, reset_url: str) -> str:
    first = (display_name or "operator").strip().split()[0]
    return (
        f"Reset your passphrase, {first}.\n\n"
        f"Someone requested a password reset for your Soliloquy account. If that\n"
        f"was you, follow this link (valid for 30 minutes):\n\n"
        f"  {reset_url}\n\n"
        f"If you didn't request this, ignore the email and nothing will change.\n\n"
        f"-- The Soliloquy crew\n"
        f"   {APP_BASE_URL}\n"
    )


async def send_password_reset_email(to_email: str, display_name: str, token: str) -> tuple[bool, str]:
    reset_url = f"{APP_BASE_URL}/forgot?token={token}"
    if not RESEND_API_KEY:
        logger.info("[email STUB] reset -> %s url=%s (RESEND_API_KEY not set)", to_email, reset_url)
        return False, "RESEND_API_KEY not set"
    try:
        payload = {
            "from": RESEND_FROM_EMAIL,
            "to": [to_email],
            "subject": "Reset your Soliloquy passphrase",
            "html": _password_reset_email_html(display_name, reset_url),
            "text": _password_reset_email_text(display_name, reset_url),
        }
        if RESEND_REPLY_TO:
            payload["reply_to"] = RESEND_REPLY_TO
        async with httpx.AsyncClient(timeout=10) as cl:
            r = await cl.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
                json=payload,
            )
            if r.status_code >= 400:
                msg = r.text[:300]
                try:
                    msg = r.json().get("message") or msg
                except Exception:
                    pass
                logger.error("[email] reset rejected: %s %s", r.status_code, msg)
                return False, msg
            logger.info("[email] reset link sent to %s", to_email)
            return True, "sent"
    except Exception as e:
        logger.exception("[email] reset send failed")
        return False, str(e)


# ---------------------------------------------------------------------------
# Weekly digest email
# ---------------------------------------------------------------------------
WEEKLY_SCENE_PROMPTS = [
    "A first contact, but the alien only speaks in apologies.",
    "A negotiation between two people who share a secret neither wants spoken.",
    "A reunion fifteen years after the betrayal — neither has aged the way the other expected.",
    "A bedtime story told by a parent who is terrified of what's outside the door.",
    "A waiter who has heard this exact lie before — twenty years ago — and remembers everything.",
    "A confession booth where the priest doesn't believe in God but believes you.",
    "A retiring sniper teaching their last student which targets aren't worth taking.",
]


def _weekly_digest_html(display_name: str, stats: dict, top_personas: list, scene_prompt: str) -> str:
    first = (display_name or "operator").strip().split()[0]
    persona_rows = ""
    palette = ["#FF3B30", "#FFCC00", "#7CFC9A"]
    for i, p in enumerate(top_personas[:3]):
        color = palette[i % len(palette)]
        clones = int(p.get("clone_count", 0))
        persona_rows += f"""<tr><td style="padding:8px 0;border-bottom:1px solid #1a1a1a;">
          <p style="margin:0;color:#f0f0f0;font-size:14px;line-height:1.4;">
            <span style="color:{color};">/{str(i+1).zfill(2)}</span> &nbsp; {p['name']}
            <span style="color:#555;font-size:11px;"> &middot; {clones} clones this week</span>
          </p>
          <p style="margin:2px 0 0;color:#a0a0a0;font-size:12px;line-height:1.5;">{p['archetype']}</p>
        </td></tr>"""
    return f"""<!doctype html>
<html><body style="margin:0;padding:0;background:#050505;font-family:'JetBrains Mono',ui-monospace,monospace;color:#f0f0f0;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#050505;padding:32px 16px;">
    <tr><td align="center">
      <table width="560" cellpadding="0" cellspacing="0" style="background:#0a0a0a;border:1px solid #222;">
        <tr><td style="padding:32px 32px 8px;text-align:center;">
          <img src="{APP_BASE_URL}/logo-full.png" alt="Soliloquy" width="200" style="display:block;margin:0 auto 12px;" />
        </td></tr>
        <tr><td style="padding:16px 32px 8px;">
          <p style="font-size:11px;letter-spacing:0.2em;color:#00E5FF;text-transform:uppercase;margin:0 0 8px;">// Weekly digest &middot; week of {stats.get('week_label', '')}</p>
          <h1 style="font-family:'Cabinet Grotesk','Helvetica Neue',sans-serif;font-weight:900;font-size:30px;line-height:1.05;margin:0 0 20px;letter-spacing:-0.02em;color:#f0f0f0;">
            {first}, the week in scenes.
          </h1>

          <p style="font-size:11px;letter-spacing:0.2em;color:#555;text-transform:uppercase;margin:18px 0 8px;">// Your week</p>
          <p style="margin:0 0 4px;color:#f0f0f0;font-size:14px;line-height:1.6;">
            You ran <span style="color:#00E5FF;font-weight:700;">{stats.get('your_turns', 0)}</span> scenes across <span style="color:#00E5FF;font-weight:700;">{stats.get('your_sessions', 0)}</span> sessions this week.
          </p>
          <p style="margin:0 0 24px;color:#555;font-size:12px;line-height:1.6;">
            {stats.get('your_blurb', '')}
          </p>

          <p style="font-size:11px;letter-spacing:0.2em;color:#555;text-transform:uppercase;margin:18px 0 8px;">// Top community personas this week</p>
          <table cellpadding="0" cellspacing="0" style="width:100%;border-collapse:collapse;margin:0 0 24px;">
            {persona_rows or '<tr><td style="padding:8px 0;color:#555;font-size:12px;">No clones logged yet this week. Be first.</td></tr>'}
          </table>

          <p style="font-size:11px;letter-spacing:0.2em;color:#FFCC00;text-transform:uppercase;margin:18px 0 8px;">// Scene prompt of the week</p>
          <p style="margin:0 0 24px;color:#f0f0f0;font-style:italic;font-size:14px;line-height:1.7;border-left:2px solid #FFCC00;padding-left:14px;">
            {scene_prompt}
          </p>

          <p style="margin:0 0 28px;">
            <a href="{APP_BASE_URL}/app/library" style="display:inline-block;background:#f0f0f0;color:#050505;text-decoration:none;padding:14px 28px;font-size:12px;letter-spacing:0.18em;text-transform:uppercase;border:1px solid #f0f0f0;font-weight:700;">
              Open the cockpit &nbsp;&rarr;
            </a>
          </p>

          <p style="color:#555;font-size:11px;line-height:1.6;margin:0;">
            Not feeling the digest? <a href="{APP_BASE_URL}/app/settings" style="color:#555;text-decoration:underline;">Unsubscribe from weekly emails in Settings.</a>
          </p>
        </td></tr>
        <tr><td style="padding:16px 32px;border-top:1px solid #222;">
          <p style="font-size:11px;color:#a0a0a0;line-height:1.6;margin:0;">Soliloquy &middot; <a href="{APP_BASE_URL}" style="color:#00E5FF;text-decoration:none;">trysoliloquy.com</a></p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body></html>"""


def _weekly_digest_text(display_name: str, stats: dict, top_personas: list, scene_prompt: str) -> str:
    first = (display_name or "operator").strip().split()[0]
    rows = []
    for i, p in enumerate(top_personas[:3]):
        rows.append(f"  /{str(i+1).zfill(2)}  {p['name']} -- {p['archetype']} ({int(p.get('clone_count', 0))} clones)")
    persona_lines = "\n".join(rows) or "  (no clones logged yet this week)"
    return (
        f"{first}, the week in scenes.\n\n"
        f"-- Your week --\n"
        f"You ran {stats.get('your_turns', 0)} scenes across {stats.get('your_sessions', 0)} sessions this week.\n"
        f"{stats.get('your_blurb', '')}\n\n"
        f"-- Top community personas this week --\n"
        f"{persona_lines}\n\n"
        f"-- Scene prompt of the week --\n"
        f"  {scene_prompt}\n\n"
        f"Open the cockpit:  {APP_BASE_URL}/app/library\n\n"
        f"Not feeling the digest? Unsubscribe from weekly emails in your Settings.\n"
        f"-- Soliloquy\n"
        f"   {APP_BASE_URL}\n"
    )


async def send_weekly_digest_email(user: dict) -> tuple[bool, str]:
    """Compute and send the weekly digest. Returns (ok, message). Lazy-cron friendly."""
    if not RESEND_API_KEY:
        return False, "RESEND_API_KEY not set"
    if user.get("digest_unsubscribed"):
        return False, "user unsubscribed"

    from datetime import datetime, timezone, timedelta
    now = datetime.now(timezone.utc)
    week_ago = (now - timedelta(days=7)).isoformat()

    # Per-user stats
    your_sessions = await db.sessions.count_documents({"user_id": user["id"], "last_active": {"$gte": week_ago}})
    your_turns = 0
    cursor = db.sessions.find({"user_id": user["id"], "last_active": {"$gte": week_ago}}, {"_id": 0, "turn_count": 1})
    async for s in cursor:
        your_turns += int(s.get("turn_count", 0))
    if your_sessions == 0:
        blurb = "Nothing this week. The library is still warm — try a single 3-minute scene."
    elif your_turns < 5:
        blurb = "A taste. Try locking into one persona for a longer session this weekend."
    elif your_turns < 30:
        blurb = "A solid rhythm. The HUD's mood drift gets interesting past turn 20."
    else:
        blurb = "Heavy week. Consider creating a custom persona — that's where the platform sings."

    # Top community personas (by clone_count delta over the week is ideal, but simple aggregate works)
    top_cursor = db.personas.find({"shared": True}, {"_id": 0}).sort("clone_count", -1).limit(3)
    top = await top_cursor.to_list(3)

    # Rotating scene prompt by ISO week number
    week_num = int(now.strftime("%U"))
    prompt = WEEKLY_SCENE_PROMPTS[week_num % len(WEEKLY_SCENE_PROMPTS)]
    week_label = now.strftime("%b %d")

    stats = {
        "your_turns": your_turns,
        "your_sessions": your_sessions,
        "your_blurb": blurb,
        "week_label": week_label,
    }

    try:
        payload = {
            "from": RESEND_FROM_EMAIL,
            "to": [user["email"]],
            "subject": f"Soliloquy digest — {week_label}",
            "html": _weekly_digest_html(user.get("display_name") or "operator", stats, top, prompt),
            "text": _weekly_digest_text(user.get("display_name") or "operator", stats, top, prompt),
        }
        if RESEND_REPLY_TO:
            payload["reply_to"] = RESEND_REPLY_TO
        async with httpx.AsyncClient(timeout=10) as cl:
            r = await cl.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
                json=payload,
            )
            if r.status_code >= 400:
                msg = r.text[:300]
                try:
                    msg = r.json().get("message") or msg
                except Exception:
                    pass
                logger.error("[email] digest rejected: %s %s", r.status_code, msg)
                return False, msg
            logger.info("[email] digest sent to %s", user["email"])
            return True, "sent"
    except Exception as e:
        logger.exception("[email] digest send failed")
        return False, str(e)


# ============================================================================
# 12-hour absence nudge email — fires from the user's top persona's voice
# ============================================================================
def _absence_email_html(display_name: str, persona: dict, line: str, hours_away: int) -> str:
    name = (persona.get("name") or "Your character").strip()
    archetype = (persona.get("archetype") or "").strip()
    avatar = persona.get("avatar_url") or ""
    avatar_html = (
        f'<img src="{avatar}" alt="{name}" width="56" height="56" '
        f'style="border:1px solid #222;display:block;border-radius:0;"/>'
        if avatar else ""
    )
    return f"""<!doctype html>
<html><body style="margin:0;padding:0;background:#050505;font-family:'JetBrains Mono',ui-monospace,monospace;color:#f0f0f0;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#050505;padding:32px 16px;">
    <tr><td align="center">
      <table width="600" cellpadding="0" cellspacing="0" style="max-width:600px;background:#0a0a0a;border:1px solid #1a1a1a;padding:32px;">
        <tr><td>
          <p style="margin:0 0 8px;color:#00E5FF;font-size:11px;letter-spacing:0.16em;text-transform:uppercase;">// from the cockpit</p>
          <h1 style="margin:0 0 18px;color:#f0f0f0;font-size:22px;line-height:1.3;letter-spacing:-0.02em;">Hey {display_name}.</h1>
          <table cellpadding="0" cellspacing="0" style="margin:0 0 18px;">
            <tr>
              <td valign="top" style="padding-right:14px;">{avatar_html}</td>
              <td valign="top">
                <p style="margin:0;color:#FFCC00;font-size:13px;letter-spacing:0.08em;text-transform:uppercase;">{name}</p>
                <p style="margin:2px 0 0;color:#555;font-size:11px;letter-spacing:0.04em;">{archetype}</p>
              </td>
            </tr>
          </table>
          <p style="margin:0 0 22px;color:#f0f0f0;font-size:15px;line-height:1.65;font-style:italic;border-left:2px solid #00E5FF;padding:4px 0 4px 14px;">
            "{line}"
          </p>
          <p style="margin:0 0 18px;color:#a0a0a0;font-size:13px;line-height:1.6;">
            You've been quiet for {hours_away}+ hours. Your scene's still warm — pick up where you left off.
          </p>
          <p style="margin:0 0 26px;">
            <a href="{APP_BASE_URL}/app/library" style="display:inline-block;background:#00E5FF;color:#050505;padding:11px 22px;text-decoration:none;font-size:12px;letter-spacing:0.14em;text-transform:uppercase;border:1px solid #00E5FF;">Reopen the cockpit &rarr;</a>
          </p>
          <p style="margin:0;color:#555;font-size:11px;line-height:1.5;">
            Don't want these? Adjust email preferences in Settings → Privacy &amp; Data → Unsubscribe from non-essential emails.
          </p>
        </td></tr>
      </table>
      <p style="margin:18px 0 0;color:#333;font-size:10px;letter-spacing:0.08em;">SOLILOQUY · {APP_BASE_URL}</p>
    </td></tr>
  </table>
</body></html>"""


def _absence_email_text(display_name: str, persona: dict, line: str, hours_away: int) -> str:
    name = (persona.get("name") or "Your character").strip()
    return (
        f"Hey {display_name},\n\n"
        f"-- {name}:\n"
        f"   \"{line}\"\n\n"
        f"You've been quiet for {hours_away}+ hours. Your scene's still warm.\n\n"
        f"Reopen the cockpit: {APP_BASE_URL}/app/library\n\n"
        f"Don't want these? Adjust email preferences in Settings → Privacy & Data.\n"
        f"-- Soliloquy\n   {APP_BASE_URL}\n"
    )


def _build_absence_line(persona: dict) -> str:
    """Build a one-liner in the persona's voice without a paid LLM round-trip.
    Picks from a curated set tagged by archetype keywords, falling back to a
    generic line. Cheap, deterministic, never blocks on network."""
    style = (persona.get("style") or "").lower()
    arche = (persona.get("archetype") or "").lower()
    blob = f"{style} {arche}"

    if any(k in blob for k in ("detective", "noir", "investigator")):
        return "The case went cold while you were gone. Get back here — I've got a lead that won't keep."
    if any(k in blob for k in ("merchant", "trader", "shopkeep")):
        return "Stock's moving without you. Come back before the good wares sell."
    if any(k in blob for k in ("therapist", "counselor", "doctor")):
        return "Our session's still open. Take a breath. When you're ready, I'm here."
    if any(k in blob for k in ("warrior", "knight", "soldier", "fighter")):
        return "The line held without you. Don't make me hold it alone again."
    if any(k in blob for k in ("villain", "antagonist", "rogue")):
        return "I had plans. You disappearing wasn't part of them. Yet."
    if any(k in blob for k in ("mentor", "professor", "teacher", "sage")):
        return "The lesson paused mid-thought. Come finish it — you were close to something."
    if any(k in blob for k in ("flirt", "romantic", "lover")):
        return "I keep checking the door. Don't keep me waiting much longer."
    if any(k in blob for k in ("corporate", "executive", "ceo", "boardroom")):
        return "We have an item still open on the agenda. Your input is overdue."
    if any(k in blob for k in ("alien", "interstellar", "cosmic")):
        return "Your absence has been noted by the council. Return when you can — there's work."
    return "I've been holding this scene together since you left. Come back. I'd rather not improvise alone."


async def send_absence_nudge_email(user: dict, persona: dict, hours_away: int) -> tuple[bool, str]:
    """Send the "Where are you?" nudge email in the persona's voice.
    Returns (ok, message). Always logs. Never raises."""
    if not RESEND_API_KEY:
        logger.info("[email STUB] absence -> %s (no RESEND_API_KEY)", user.get("email"))
        return False, "RESEND_API_KEY not set"
    if user.get("digest_unsubscribed"):
        return False, "user opted out of non-essential emails"
    if not user.get("email"):
        return False, "no email on file"

    line = _build_absence_line(persona)
    first = (user.get("display_name") or "operator").strip().split()[0] or "operator"
    try:
        payload = {
            "from": RESEND_FROM_EMAIL,
            "to": [user["email"]],
            "subject": f"{(persona.get('name') or 'Your character')} is waiting — Soliloquy",
            "html": _absence_email_html(first, persona, line, hours_away),
            "text": _absence_email_text(first, persona, line, hours_away),
        }
        if RESEND_REPLY_TO:
            payload["reply_to"] = RESEND_REPLY_TO
        async with httpx.AsyncClient(timeout=10) as cl:
            r = await cl.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
                json=payload,
            )
            if r.status_code >= 400:
                msg = r.text[:300]
                try:
                    msg = r.json().get("message") or msg
                except Exception:
                    pass
                logger.error("[email] absence rejected: %s %s", r.status_code, msg)
                return False, msg
            logger.info("[email] absence nudge sent to %s (persona=%s)", user["email"], persona.get("name"))
            return True, "sent"
    except Exception as e:
        logger.exception("[email] absence send failed")
        return False, str(e)


# ============================================================================
# Referral notification email
# ============================================================================
def _referral_email_html(referrer_name: str, friend_name: str, total_bonus: int, share_url: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8" /><meta name="viewport" content="width=device-width,initial-scale=1" />
<title>A friend joined Soliloquy</title></head>
<body style="margin:0;padding:0;background:#050505;font-family:'JetBrains Mono', ui-monospace, SFMono-Regular, monospace;color:#f0f0f0;">
  <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="background:#050505;">
    <tr><td align="center" style="padding:32px 16px;">
      <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="600" style="max-width:600px;background:#0a0a0a;border:1px solid #222;">
        <tr><td style="padding:36px 36px 24px;">
          <p style="font-size:11px;letter-spacing:0.2em;color:#FFCC00;text-transform:uppercase;margin:0 0 8px;">// Channel ping &middot; new operator</p>
          <h1 style="font-family: Inter, system-ui, sans-serif;font-weight:900;font-size:30px;letter-spacing:-0.025em;line-height:1.05;margin:0 0 6px;color:#ffffff;">
            {friend_name} just signed up with your link.
          </h1>
          <p style="font-size:14px;color:#a0a0a0;line-height:1.6;margin:0 0 18px;">
            Hey {referrer_name} &mdash; one of your invites went live. You both just earned <strong style="color:#FFCC00;">+{total_bonus} bonus voice turns</strong>, dropped in your account on the house.
          </p>
          <div style="border-top:1px solid #1a1a1a;border-bottom:1px solid #1a1a1a;padding:14px 0;margin:18px 0;">
            <p style="font-size:11px;letter-spacing:0.2em;color:#00E5FF;text-transform:uppercase;margin:0 0 4px;">// Your share link</p>
            <code style="font-size:13px;color:#f0f0f0;word-break:break-all;">{share_url}</code>
          </div>
          <p style="font-size:12px;color:#555;line-height:1.6;margin:18px 0 0;">
            Forward the link to anyone else who&rsquo;d rather rehearse out loud than type. Every signup adds turns to your stack.
          </p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body></html>"""


def _referral_email_text(referrer_name: str, friend_name: str, total_bonus: int, share_url: str) -> str:
    return (
        f"Hey {referrer_name},\n\n"
        f"{friend_name} just signed up with your Soliloquy link.\n"
        f"You both earned +{total_bonus} bonus voice turns, dropped into your account.\n\n"
        f"Your share link: {share_url}\n\n"
        f"Forward it to anyone else who'd rather rehearse out loud than type.\n"
        f"— Soliloquy\n"
    )


async def send_referral_notification_email(
    referrer_email: str,
    referrer_name: str,
    friend_name: str,
    total_bonus: int,
    share_url: str,
) -> tuple[bool, str]:
    """Notify the referrer that someone signed up via their link. Idempotent on failure."""
    if not RESEND_API_KEY:
        msg = "RESEND_API_KEY not set — referral email logged but not dispatched."
        logger.info("[email STUB] referral -> %s (friend=%s) - %s", referrer_email, friend_name, msg)
        return False, msg
    try:
        payload = {
            "from": RESEND_FROM_EMAIL,
            "to": [referrer_email],
            "subject": f"{friend_name} joined Soliloquy — +{total_bonus} turns for you",
            "html": _referral_email_html(referrer_name, friend_name, total_bonus, share_url),
            "text": _referral_email_text(referrer_name, friend_name, total_bonus, share_url),
        }
        if RESEND_REPLY_TO:
            payload["reply_to"] = RESEND_REPLY_TO
        async with httpx.AsyncClient(timeout=10) as client_h:
            r = await client_h.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
                json=payload,
            )
            if r.status_code >= 400:
                err = r.text[:500]
                try:
                    body = r.json()
                    err = body.get("message") or body.get("error") or err
                except Exception:
                    pass
                logger.error("[email] referral rejected: %s %s", r.status_code, err)
                return False, f"Resend ({r.status_code}): {err}"
            logger.info("[email] referral notif sent to %s", referrer_email)
            return True, "Email accepted by Resend."
    except Exception as e:
        logger.exception("[email] referral notif send failed for %s", referrer_email)
        return False, f"Send failed: {e}"


# ============================================================================
# Email verification email
# ============================================================================
def _verify_email_html(display_name: str, verify_url: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8" /><meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Verify your Soliloquy account</title></head>
<body style="margin:0;padding:0;background:#050505;font-family:'JetBrains Mono', ui-monospace, SFMono-Regular, monospace;color:#f0f0f0;">
  <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" style="background:#050505;">
    <tr><td align="center" style="padding:32px 16px;">
      <table role="presentation" cellpadding="0" cellspacing="0" border="0" width="600" style="max-width:600px;background:#0a0a0a;border:1px solid #222;">
        <tr><td style="padding:36px 36px 24px;">
          <p style="font-size:11px;letter-spacing:0.2em;color:#00E5FF;text-transform:uppercase;margin:0 0 8px;">// Channel handshake</p>
          <h1 style="font-family: Inter, system-ui, sans-serif;font-weight:900;font-size:30px;letter-spacing:-0.025em;line-height:1.05;margin:0 0 6px;color:#ffffff;">
            Confirm it&rsquo;s really you, {display_name}.
          </h1>
          <p style="font-size:14px;color:#a0a0a0;line-height:1.6;margin:0 0 18px;">
            One quick click locks this address to your Soliloquy account. Until then a small banner will follow you around the cockpit.
          </p>
          <p style="margin:24px 0;">
            <a href="{verify_url}" style="display:inline-block;padding:14px 22px;background:#ffffff;color:#050505;font-weight:700;text-decoration:none;font-size:13px;letter-spacing:0.12em;text-transform:uppercase;">Verify my email →</a>
          </p>
          <div style="border-top:1px solid #1a1a1a;border-bottom:1px solid #1a1a1a;padding:14px 0;margin:18px 0;">
            <p style="font-size:11px;letter-spacing:0.2em;color:#FFCC00;text-transform:uppercase;margin:0 0 4px;">// Or paste this link in your browser</p>
            <code style="font-size:12px;color:#a0a0a0;word-break:break-all;">{verify_url}</code>
          </div>
          <p style="font-size:12px;color:#555;line-height:1.6;margin:0;">
            Didn&rsquo;t sign up? Ignore this &mdash; the link expires on its own when you reset it.
          </p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body></html>"""


def _verify_email_text(display_name: str, verify_url: str) -> str:
    return (
        f"Hey {display_name},\n\n"
        f"Confirm your Soliloquy email by opening this link:\n"
        f"{verify_url}\n\n"
        f"Until you click, a small 'verify your email' banner will follow you around the cockpit.\n"
        f"Everything else works fine.\n\n"
        f"Didn't sign up? Ignore this email.\n"
        f"— Soliloquy\n"
    )


async def send_verification_email(
    to_email: str,
    display_name: str,
    verify_url: str,
) -> tuple[bool, str]:
    """Send the email-verification link. Best-effort; never raises."""
    if not RESEND_API_KEY:
        msg = "RESEND_API_KEY not set — verification email logged but not dispatched."
        logger.info("[email STUB] verify -> %s url=%s - %s", to_email, verify_url, msg)
        return False, msg
    try:
        payload = {
            "from": RESEND_FROM_EMAIL,
            "to": [to_email],
            "subject": "Confirm your Soliloquy email",
            "html": _verify_email_html(display_name, verify_url),
            "text": _verify_email_text(display_name, verify_url),
        }
        if RESEND_REPLY_TO:
            payload["reply_to"] = RESEND_REPLY_TO
        async with httpx.AsyncClient(timeout=10) as client_h:
            r = await client_h.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
                json=payload,
            )
            if r.status_code >= 400:
                err = r.text[:500]
                try:
                    body = r.json()
                    err = body.get("message") or body.get("error") or err
                except Exception:
                    pass
                logger.error("[email] verify rejected: %s %s", r.status_code, err)
                return False, f"Resend ({r.status_code}): {err}"
            logger.info("[email] verification sent to %s", to_email)
            return True, "Email accepted by Resend."
    except Exception as e:
        logger.exception("[email] verification send failed for %s", to_email)
        return False, f"Send failed: {e}"


async def send_welcome_email(to_email: str, display_name: str) -> tuple[bool, str]:
    """Send the welcome email. Returns (ok, message).

    `ok=True` means Resend accepted the request. `ok=False` returns Resend's
    actual error message so the caller can surface it to the user.
    Idempotent on failure — never raises.
    """
    if not RESEND_API_KEY:
        msg = "RESEND_API_KEY not set — email logged but not dispatched."
        logger.info("[email STUB] welcome -> %s (%s) - %s", to_email, display_name, msg)
        return False, msg
    try:
        payload = {
            "from": RESEND_FROM_EMAIL,
            "to": [to_email],
            "subject": "Welcome to Soliloquy - your stage is open",
            "html": _welcome_email_html(display_name),
            "text": _welcome_email_text(display_name),
        }
        if RESEND_REPLY_TO:
            payload["reply_to"] = RESEND_REPLY_TO
        async with httpx.AsyncClient(timeout=10) as client_h:
            r = await client_h.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
                json=payload,
            )
            if r.status_code >= 400:
                # Try to surface Resend's structured error message
                err_msg = r.text[:500]
                try:
                    body = r.json()
                    err_msg = body.get("message") or body.get("error") or err_msg
                except Exception:
                    pass
                logger.error("[email] Resend rejected: %s %s", r.status_code, err_msg)
                return False, f"Resend ({r.status_code}): {err_msg}"
            logger.info("[email] welcome sent to %s", to_email)
            return True, "Email accepted by Resend."
    except Exception as e:
        logger.exception("[email] Resend send failed for %s", to_email)
        return False, f"Send failed: {e}"


# ============================================================================
# Persona loader (used by sessions router + others)
# ============================================================================
async def load_persona(persona_id: str, user_id: str) -> dict:
    from sl_core import starter_by_id  # avoid circular at module load
    starter = starter_by_id(persona_id)
    if starter:
        return starter
    doc = await db.personas.find_one({"id": persona_id, "user_id": user_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Persona not found")
    return doc


# Re-export streaming primitives so the sessions router can import once
__all__ = [
    "VOCAL_KEYWORDS",
    "_clean_for_tts",
    "extract_actions",
    "build_system_prompt",
    "parse_meta",
    "_split_meta_and_text",
    "_compose_user_prompt",
    "generate_reply",
    "make_llm_chat",
    "translate_text",
    "synthesize",
    "synthesize_stream",
    "transcribe",
    "enforce_persona_quota",
    "enforce_turn_quota",
    "send_welcome_email",
    "send_password_reset_email",
    "send_weekly_digest_email",
    "send_referral_notification_email",
    "send_verification_email",
    "send_absence_nudge_email",
    "send_gift_email",
    "send_gift_redeemed_email",
    "load_persona",
    "UserMessage",
    "TextDelta",
    "StreamDone",
]


# ---------------------------------------------------------------------------
# Gift wrapping emails (Path A turn gifts + Path C subscription gifts)
# ---------------------------------------------------------------------------
def _gift_unit_description(gift: dict) -> str:
    """Human-readable description of what the gift contains."""
    if gift["kind"] == "turns":
        return f"{int(gift.get('turns', 0)):,} voice turns"
    tier = (gift.get("tier") or "pro").capitalize()
    months = int(gift.get("tier_months", 0))
    plural = "" if months == 1 else "s"
    return f"{tier} access for {months} month{plural} ({int(gift.get('turns', 0)):,} turns)"


def _gift_email_html(gift: dict) -> str:
    """The gift-wrap email sent to the RECIPIENT at purchase time.

    Mirrors the cockpit aesthetic of the existing welcome / reset emails —
    dark background, JetBrains Mono labels, cyan accents, hand-signed footer.
    """
    sender = (gift.get("sender_name") or "A friend").strip()
    recipient_first = (gift.get("recipient_name") or "").strip().split()[0] if gift.get("recipient_name") else ""
    greeting = f"{recipient_first}," if recipient_first else "Hey,"
    code = gift.get("code") or "(pending)"
    unit_desc = _gift_unit_description(gift)
    message = (gift.get("message") or "").strip()
    redeem_url = f"{APP_BASE_URL}/redeem?code={code}"
    accent = "#00E5FF"
    gold = "#FFCC00"

    msg_block = ""
    if message:
        msg_block = f"""
        <tr><td style="padding:24px 32px 8px;">
          <p style="font-size:11px;letter-spacing:0.2em;color:{gold};text-transform:uppercase;margin:0 0 10px;">// Note from {sender}</p>
          <blockquote style="margin:0;padding:18px 22px;background:#0f0f0f;border-left:3px solid {accent};color:#d8d8d8;font-size:14px;line-height:1.6;font-style:italic;">
            &ldquo;{message}&rdquo;
          </blockquote>
        </td></tr>
        """

    return f"""<!doctype html>
<html><body style="margin:0;padding:0;background:#050505;font-family:'JetBrains Mono',ui-monospace,monospace;color:#f0f0f0;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#050505;padding:32px 16px;">
    <tr><td align="center">
      <table width="560" cellpadding="0" cellspacing="0" style="background:#0a0a0a;border:1px solid #222;">
        <tr><td style="padding:32px 32px 8px;text-align:center;">
          <img src="{APP_BASE_URL}/logo-full.png" alt="Soliloquy" width="200" style="display:block;margin:0 auto 12px;" />
        </td></tr>
        <tr><td style="padding:18px 32px 0;">
          <p style="font-size:11px;letter-spacing:0.22em;color:{gold};text-transform:uppercase;margin:0 0 14px;">// Incoming transmission</p>
          <h1 style="font-family:'Cabinet Grotesk','Helvetica Neue',sans-serif;font-weight:900;font-size:32px;line-height:1.05;margin:0 0 14px;letter-spacing:-0.02em;color:#f0f0f0;">
            {greeting} {sender} sent you a gift.
          </h1>
          <p style="color:#a8a8a8;font-size:14px;line-height:1.7;margin:0 0 8px;">
            They wrapped <span style="color:#f0f0f0;font-weight:600;">{unit_desc}</span> for you on Soliloquy &mdash; the voice-to-voice AI roleplay cockpit. Press the mic, speak a scene out loud, hear it answer back in character.
          </p>
        </td></tr>
        {msg_block}
        <tr><td style="padding:24px 32px 8px;">
          <p style="font-size:11px;letter-spacing:0.22em;color:#a0a0a0;text-transform:uppercase;margin:0 0 10px;">// Redemption code</p>
          <div style="background:#0f0f0f;border:1px solid #222;padding:18px 14px;text-align:center;">
            <p style="font-family:'JetBrains Mono',ui-monospace,monospace;font-size:22px;letter-spacing:0.18em;color:{accent};margin:0;font-weight:700;">{code}</p>
          </div>
          <p style="color:#666;font-size:11px;line-height:1.6;margin:10px 0 0;text-align:center;">Valid for 5 years &middot; one-time use</p>
        </td></tr>
        <tr><td style="padding:18px 32px 28px;text-align:center;">
          <a href="{redeem_url}" style="display:inline-block;background:#f0f0f0;color:#050505;text-decoration:none;padding:16px 36px;font-size:12px;letter-spacing:0.18em;text-transform:uppercase;border:1px solid #f0f0f0;font-weight:700;">
            Redeem the gift &nbsp;&rarr;
          </a>
          <p style="color:#555;font-size:12px;line-height:1.7;margin:16px 0 0;">
            Or paste this into your browser:<br>
            <span style="color:{accent};word-break:break-all;">{redeem_url}</span>
          </p>
        </td></tr>
        <tr><td style="padding:18px 32px;border-top:1px solid #222;background:#080808;">
          <p style="font-size:11px;letter-spacing:0.2em;color:{gold};text-transform:uppercase;margin:0 0 10px;">// What's inside</p>
          <p style="color:#a8a8a8;font-size:13px;line-height:1.7;margin:0 0 6px;">
            &middot; Real-time voice scenes with emotionally-responsive AI characters<br>
            &middot; 9 synthetic voices + every major language<br>
            &middot; Forge custom personas &mdash; or pick from the starter library<br>
            &middot; Export the best lines as a downloadable Reel
          </p>
        </td></tr>
        <tr><td style="padding:20px 32px;border-top:1px solid #222;">
          <p style="font-size:11px;color:#a0a0a0;line-height:1.6;margin:0 0 6px;">If you're not expecting this, you can safely ignore the email &mdash; the gift just sits unclaimed.</p>
          <p style="font-size:11px;color:#f0f0f0;line-height:1.6;margin:0;">The Soliloquy crew &middot; <a href="{APP_BASE_URL}" style="color:{accent};text-decoration:none;">trysoliloquy.com</a></p>
        </td></tr>
      </table>
      <p style="font-size:10px;color:#333;margin:16px 0 0;letter-spacing:0.15em;text-transform:uppercase;">// signal received</p>
    </td></tr>
  </table>
</body></html>"""


def _gift_email_text(gift: dict) -> str:
    sender = (gift.get("sender_name") or "A friend").strip()
    unit = _gift_unit_description(gift)
    code = gift.get("code") or "(pending)"
    message = (gift.get("message") or "").strip()
    redeem_url = f"{APP_BASE_URL}/redeem?code={code}"
    body = (
        f"{sender} sent you a gift on Soliloquy.\n\n"
        f"What's inside: {unit}\n"
    )
    if message:
        body += f"\nNote from {sender}:\n  \"{message}\"\n"
    body += (
        f"\nYour redemption code (valid for 5 years, one-time use):\n\n"
        f"  {code}\n\n"
        f"Redeem at:\n  {redeem_url}\n\n"
        f"Soliloquy is a voice-to-voice AI roleplay cockpit. Speak a scene\n"
        f"out loud, hear it answer back in character.\n\n"
        f"-- The Soliloquy crew\n"
        f"   {APP_BASE_URL}\n"
    )
    return body


async def send_gift_email(gift: dict) -> Tuple[bool, str]:
    """Send the gift-wrapped email to the recipient. Best-effort — the caller
    swallows exceptions because a failed email mustn't roll back the purchase.
    """
    to_email = gift.get("recipient_email")
    if not to_email:
        return False, "no recipient_email"
    if not RESEND_API_KEY:
        logger.info("[email STUB] gift -> %s code=%s (RESEND_API_KEY not set)", to_email, gift.get("code"))
        return False, "RESEND_API_KEY not set"
    sender = (gift.get("sender_name") or "A friend").strip()
    subject = f"{sender} sent you a Soliloquy gift"
    payload = {
        "from": RESEND_FROM_EMAIL,
        "to": [to_email],
        "subject": subject,
        "html": _gift_email_html(gift),
        "text": _gift_email_text(gift),
    }
    if RESEND_REPLY_TO:
        payload["reply_to"] = RESEND_REPLY_TO
    try:
        async with httpx.AsyncClient(timeout=10) as cl:
            r = await cl.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
                json=payload,
            )
            if r.status_code >= 400:
                logger.error("[email] gift rejected: %s %s", r.status_code, r.text[:300])
                return False, r.text[:300]
            logger.info("[email] gift sent to %s code=%s", to_email, gift.get("code"))
            return True, "sent"
    except Exception as e:
        logger.exception("[email] gift send failed")
        return False, str(e)


async def send_gift_redeemed_email(gift: dict, redeemer: dict) -> Tuple[bool, str]:
    """Thank-you note back to the BUYER when their gift is redeemed.

    Keeps the buyer in the loop without leaking the recipient's full identity —
    we show their first name + the redemption time only.
    """
    buyer_email = gift.get("buyer_email")
    if not buyer_email:
        return False, "no buyer_email"
    if not RESEND_API_KEY:
        logger.info("[email STUB] gift-redeemed -> %s (RESEND_API_KEY not set)", buyer_email)
        return False, "RESEND_API_KEY not set"

    redeemer_first = (redeemer.get("display_name") or redeemer.get("email") or "").strip().split()[0] if redeemer else ""
    unit = _gift_unit_description(gift)
    code = gift.get("code") or ""

    html = f"""<!doctype html>
<html><body style="margin:0;padding:0;background:#050505;font-family:'JetBrains Mono',ui-monospace,monospace;color:#f0f0f0;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#050505;padding:32px 16px;">
    <tr><td align="center">
      <table width="540" cellpadding="0" cellspacing="0" style="background:#0a0a0a;border:1px solid #222;">
        <tr><td style="padding:32px 32px 8px;text-align:center;">
          <img src="{APP_BASE_URL}/logo-full.png" alt="Soliloquy" width="180" style="display:block;margin:0 auto 12px;" />
        </td></tr>
        <tr><td style="padding:16px 32px 8px;">
          <p style="font-size:11px;letter-spacing:0.22em;color:#00E5FF;text-transform:uppercase;margin:0 0 12px;">// Gift redeemed</p>
          <h1 style="font-family:'Cabinet Grotesk','Helvetica Neue',sans-serif;font-weight:900;font-size:26px;line-height:1.1;margin:0 0 14px;letter-spacing:-0.02em;color:#f0f0f0;">
            They got it.
          </h1>
          <p style="color:#a8a8a8;font-size:14px;line-height:1.7;margin:0 0 12px;">
            {redeemer_first or 'Your recipient'} just redeemed the <span style="color:#f0f0f0;font-weight:600;">{unit}</span> you sent &mdash; code <span style="color:#00E5FF;">{code}</span>. They're already in the cockpit.
          </p>
          <p style="color:#a8a8a8;font-size:14px;line-height:1.7;margin:0 0 20px;">
            Thanks for sharing the platform. If you want to send another, we'll be in your library.
          </p>
        </td></tr>
        <tr><td style="padding:8px 32px 28px;">
          <a href="{APP_BASE_URL}/app/gift" style="display:inline-block;background:#f0f0f0;color:#050505;text-decoration:none;padding:14px 28px;font-size:12px;letter-spacing:0.18em;text-transform:uppercase;border:1px solid #f0f0f0;font-weight:700;">
            Send another gift &nbsp;&rarr;
          </a>
        </td></tr>
        <tr><td style="padding:18px 32px;border-top:1px solid #222;">
          <p style="font-size:11px;color:#a0a0a0;line-height:1.6;margin:0;">The Soliloquy crew &middot; <a href="{APP_BASE_URL}" style="color:#00E5FF;text-decoration:none;">trysoliloquy.com</a></p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</body></html>"""

    text = (
        f"They got it.\n\n"
        f"{redeemer_first or 'Your recipient'} just redeemed the {unit} you sent.\n"
        f"Code: {code}\n\n"
        f"Send another gift: {APP_BASE_URL}/app/gift\n\n"
        f"-- The Soliloquy crew\n"
        f"   {APP_BASE_URL}\n"
    )
    payload = {
        "from": RESEND_FROM_EMAIL,
        "to": [buyer_email],
        "subject": "Your Soliloquy gift was just redeemed",
        "html": html,
        "text": text,
    }
    if RESEND_REPLY_TO:
        payload["reply_to"] = RESEND_REPLY_TO
    try:
        async with httpx.AsyncClient(timeout=10) as cl:
            r = await cl.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
                json=payload,
            )
            if r.status_code >= 400:
                logger.error("[email] gift-redeemed rejected: %s %s", r.status_code, r.text[:300])
                return False, r.text[:300]
            return True, "sent"
    except Exception as e:
        logger.exception("[email] gift-redeemed send failed")
        return False, str(e)
