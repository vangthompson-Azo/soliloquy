"""Curated language registry for Soliloquy personas.

Real languages: ISO-639-1 codes that OpenAI TTS + ElevenLabs Multilingual v2 both
support well.

Fantasy languages: namespaced under `fantasy:` so they never collide with ISO codes.
For TTS, fantasy text is just sent as plain Latin-script — the engine pronounces it
phonetically, which is exactly the otherworldly effect we want.
"""

# Each entry contains:
#   code      — the canonical key (also the value stored on persona.languages)
#   name      — human label
#   native    — endonym, for UI flair
#   is_fantasy — used to route translation behavior
#   tts_locale — hint passed to TTS providers that need an explicit locale (optional)
#   style_hint — short paragraph the LLM uses when speaking / translating into this language
LANGUAGES = [
    # ---- Real languages (ISO 639-1) ----
    {"code": "en", "name": "English",    "native": "English",  "is_fantasy": False, "tts_locale": "en"},
    {"code": "es", "name": "Spanish",    "native": "Español",  "is_fantasy": False, "tts_locale": "es"},
    {"code": "fr", "name": "French",     "native": "Français", "is_fantasy": False, "tts_locale": "fr"},
    {"code": "de", "name": "German",     "native": "Deutsch",  "is_fantasy": False, "tts_locale": "de"},
    {"code": "it", "name": "Italian",    "native": "Italiano", "is_fantasy": False, "tts_locale": "it"},
    {"code": "pt", "name": "Portuguese", "native": "Português","is_fantasy": False, "tts_locale": "pt"},
    {"code": "ja", "name": "Japanese",   "native": "日本語",     "is_fantasy": False, "tts_locale": "ja"},
    {"code": "ko", "name": "Korean",     "native": "한국어",      "is_fantasy": False, "tts_locale": "ko"},
    {"code": "zh", "name": "Mandarin Chinese", "native": "中文",  "is_fantasy": False, "tts_locale": "zh"},
    {"code": "ru", "name": "Russian",    "native": "Русский",  "is_fantasy": False, "tts_locale": "ru"},
    {"code": "ar", "name": "Arabic",     "native": "العربية",   "is_fantasy": False, "tts_locale": "ar"},
    {"code": "hi", "name": "Hindi",      "native": "हिन्दी",     "is_fantasy": False, "tts_locale": "hi"},
    {"code": "nl", "name": "Dutch",      "native": "Nederlands","is_fantasy": False, "tts_locale": "nl"},
    {"code": "pl", "name": "Polish",     "native": "Polski",   "is_fantasy": False, "tts_locale": "pl"},
    {"code": "tr", "name": "Turkish",    "native": "Türkçe",   "is_fantasy": False, "tts_locale": "tr"},

    # ---- Fantasy / fictional languages ----
    {
        "code": "fantasy:elvish",
        "name": "Elvish",
        "native": "Edhellen",
        "is_fantasy": True,
        "style_hint": (
            "Lilting, vowel-rich, melodic. Apostrophes are common; word endings are soft. "
            "Style cues: 'mellon nín', 'Aiya!', 'le hannon'. Avoid harsh consonants. "
            "Use musical phrasing, never percussive."
        ),
    },
    {
        "code": "fantasy:dwarvish",
        "name": "Dwarvish",
        "native": "Khuzdul",
        "is_fantasy": True,
        "style_hint": (
            "Guttural, consonant-heavy, percussive. Short, hammered syllables. "
            "Style cues: 'Khazâd ai-mênu!', 'Baruk!', 'aglâb'. Heavy on K, KH, Z, R sounds. "
            "Convey weight, stone, and centuries of grudges."
        ),
    },
    {
        "code": "fantasy:orcish",
        "name": "Orcish",
        "native": "Black Speech",
        "is_fantasy": True,
        "style_hint": (
            "Harsh, snarling, full of plosives. Spit consonants. "
            "Style cues: 'Shâkh bûrz-ishi', 'Glob ghâsh!', 'Nazg gimbatul'. "
            "Sentences should feel like threats even when they aren't."
        ),
    },
    {
        "code": "fantasy:goblin",
        "name": "Goblin",
        "native": "Gob-talk",
        "is_fantasy": True,
        "style_hint": (
            "Chittery, sing-song, hissy. Lots of K, SK, TZ, EE sounds. Often repeats syllables. "
            "Style cues: 'Skritch-skratch!', 'Yip-yip, smell-bag!', 'Tzeek tzeek'. "
            "Always slightly mocking."
        ),
    },
    {
        "code": "fantasy:draconic",
        "name": "Draconic",
        "native": "Dovahzul",
        "is_fantasy": True,
        "style_hint": (
            "Ancient, sibilant, breath-driven. Long drawn vowels and hissing S/SH/TH sounds. "
            "Style cues: 'Dovahkiin', 'Fus ro dah', 'Tiid vahzah'. "
            "Each phrase should feel like a half-suppressed roar."
        ),
    },
    {
        "code": "fantasy:klingon",
        "name": "Klingon",
        "native": "tlhIngan Hol",
        "is_fantasy": True,
        "style_hint": (
            "Harsh throat sounds, glottal stops, lots of Q and apostrophes. "
            "Style cues: 'nuqneH', 'Heghlu'meH QaQ jajvam', 'Qapla'!'. "
            "Honor-bound, blunt, no softening."
        ),
    },
    {
        "code": "fantasy:simlish",
        "name": "Simlish",
        "native": "Simlish",
        "is_fantasy": True,
        "style_hint": (
            "Gibberish that SOUNDS like a real language. Use invented English-adjacent phonemes. "
            "Style cues: 'Sul sul!', 'Dag dag', 'Wabadebadoo'. Cheerful nonsense; emotional tone "
            "must still be clear from rhythm."
        ),
    },
    {
        "code": "fantasy:thieves_cant",
        "name": "Thieves' Cant",
        "native": "The Cant",
        "is_fantasy": True,
        "style_hint": (
            "Slang-heavy underground code. Mostly English with replaced nouns and verbs that mean "
            "something else to insiders. 'Crow' = lookout. 'Marks' = targets. 'Twiddle' = pickpocket. "
            "Speak as if the listener might be a fink."
        ),
    },
    {
        "code": "fantasy:drow",
        "name": "Drow",
        "native": "Undercommon",
        "is_fantasy": True,
        "style_hint": (
            "Cold, sibilant, melodic but cruel. Heavy on Z, X, ZH sounds. "
            "Style cues: 'Vendui'', 'Ilharess', 'Quarth uns'aa'. "
            "Always condescending."
        ),
    },
    {
        "code": "fantasy:aetherial",
        "name": "Aetherial",
        "native": "Aetherspeak",
        "is_fantasy": True,
        "style_hint": (
            "Ethereal, breathy, vowel-heavy whisper-tongue. Heavy on AE, OH, EE diphthongs. "
            "Style cues: 'Aeloth', 'Mae'iola', 'Sevh-aen'. "
            "Each word should sound like wind through a temple."
        ),
    },
]

LANGUAGES_BY_CODE = {lang["code"]: lang for lang in LANGUAGES}

LANGUAGE_STYLES = [
    {
        "code": "primary_only",
        "label": "Primary only",
        "desc": "Speaks only in the primary language even when bilingual.",
    },
    {
        "code": "code_switching",
        "label": "Code-switching",
        "desc": "Naturally mixes languages mid-sentence the way real bilinguals do (e.g. Spanglish, Hinglish, Franglais).",
    },
    {
        "code": "accent_words",
        "label": "Occasional phrases",
        "desc": "Primarily uses the first language but drops in 1–2 secondary words/phrases per response for color.",
    },
    {
        "code": "ritual",
        "label": "Ritual / emphasis",
        "desc": "Uses the secondary language only for oaths, curses, blessings, spells, or moments of deep emotion.",
    },
]

LANGUAGE_STYLE_CODES = {s["code"] for s in LANGUAGE_STYLES}


def language_instructions(persona: dict) -> str:
    """Build the LANGUAGE section of the persona system prompt."""
    langs = [c for c in (persona.get("languages") or ["en"]) if c in LANGUAGES_BY_CODE]
    if not langs:
        langs = ["en"]
    style = persona.get("language_style") or "primary_only"
    if style not in LANGUAGE_STYLE_CODES:
        style = "primary_only"

    primary = LANGUAGES_BY_CODE[langs[0]]
    out = f"\nPRIMARY LANGUAGE: {primary['name']}"
    if primary.get("is_fantasy"):
        out += f" — a fictional language. {primary.get('style_hint', '')}"

    if len(langs) >= 2:
        secondary = [LANGUAGES_BY_CODE[c] for c in langs[1:4]]
        sec_names = ", ".join(s["name"] for s in secondary)
        out += f"\nSECONDARY LANGUAGE(S): {sec_names}"
        for s in secondary:
            if s.get("is_fantasy"):
                out += f"\n  - {s['name']}: {s.get('style_hint', '')}"

        if style == "code_switching":
            out += (
                "\nLANGUAGE STYLE: code-switching. Naturally weave words and phrases from your "
                "secondary language(s) into your primary language mid-sentence, the way real "
                "bilingual speakers actually talk. Use them for emphasis, family terms, food, "
                "culturally specific concepts, or emotional reactions. Do NOT translate or "
                "explain — drop them in seamlessly."
            )
        elif style == "accent_words":
            out += (
                "\nLANGUAGE STYLE: occasional foreign phrases. Mostly speak in your primary "
                "language, but drop in 1-2 short phrases from your secondary language(s) per "
                "response when you're emotional, swearing, or making a point."
            )
        elif style == "ritual":
            out += (
                "\nLANGUAGE STYLE: ritual / emphasis only. Use your secondary language ONLY for "
                "oaths, curses, blessings, magical incantations, or moments of deep emotion. "
                "Default to the primary language otherwise."
            )
        else:
            out += (
                "\nLANGUAGE STYLE: primary only. You understand your secondary language(s) "
                "but choose to respond only in your primary language."
            )
    elif primary["code"] != "en":
        out += "\nALWAYS respond in this language. Do not slip into English."

    return out
