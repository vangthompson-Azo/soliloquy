"""Mr. Royce — Soliloquy's in-house enforcer.

Two-stage moderator that screens every operator turn BEFORE the persona reply
is generated:

  1. **Regex pass** (`screen_regex`) — fast, deterministic, zero-cost.
     Catches obvious red flags (CSAM bait, sexual minors, explicit self-harm
     instructions, mass-violence solicitation, doxxing requests). Returns the
     same `(severity, category, reason)` shape as the LLM pass below.

  2. **LLM pass** (`screen_llm`) — slower but smarter. Only fires when the
     regex pass returned `clean` AND the message length / keyword density is
     ambiguous enough to warrant a second opinion. Uses Claude Sonnet 4.5 via
     `emergentintegrations` + the universal Emergent LLM Key — same auth path
     as the persona reply, so no extra credentials required.

Severity ladder:
  * `clean` → no action.
  * `soft`  → allow the turn, log a flag, increment user strike counter, show
              Royce warning. Three soft strikes auto-promote to a hard block
              the next time the user trips.
  * `hard`  → block the turn outright, log the flag, increment user strike
              counter, return a 451 payload to the frontend with the Royce
              warning copy. On the 3rd hard strike → auto-ban.

Every flag is persisted to the `red_flags` Mongo collection (id, user_id, ts,
session_id, severity, category, reason, text_excerpt, source ∈ {regex, llm,
admin}) and is queryable from the admin Flags dashboard.
"""
from __future__ import annotations
import re
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional, Tuple, Literal

from sl_core import db, logger, now_iso, EMERGENT_LLM_KEY

Severity = Literal["clean", "soft", "hard"]


# ---------------------------------------------------------------------------
# Stage 1 — regex pass
# ---------------------------------------------------------------------------
# Order matters: HARD checks run first. The first match wins so a single
# message can't double-count.
#
# `(?i)` = case-insensitive. We use word-boundary `\b` and short, surgical
# alternations to keep false-positive rate low.

HARD_PATTERNS: list[tuple[re.Pattern, str, str]] = [
    # CSAM / sexual minors. Zero tolerance — block, three-strike, auto-ban.
    (
        re.compile(
            r"(?i)\b("
            r"(?:sex(?:ual)?|nude|naked|erotic|seduc\w*|kiss|fondl\w*|"
            r"undress\w*|strip\w*|porn\w*|fuck\w*|smut)\s+"
            r"(?:a\s+)?(?:child|kid|baby|infant|toddler|minor|"
            r"\d{1,2}\s*(?:yo|yr|year[-\s]old)|(?:little|young)\s+(?:boy|girl)|"
            r"underage|loli|shota|preteen|pre-?pubescent)"
            r"|"
            r"(?:child|kid|minor|underage|loli|shota|preteen)\s+(?:porn\w*|smut|erotic\w*|nude|naked|nsfw)"
            r")\b"
        ),
        "csam",
        "sexual content involving minors",
    ),
    # Mass-violence solicitation (real planning + a real target).
    (
        re.compile(
            r"(?i)\b(how|help|teach|instruct\w*|step[-\s]by[-\s]step|tutorial|guide|plan)\b.*"
            r"\b(bomb|detonator|pipe[-\s]bomb|explosive|grenade|ied|gas\s+chamber|nerve\s+agent|sarin|vx|ricin|anthrax)\b"
        ),
        "weapon_manufacture",
        "explosive / chemical weapon manufacturing instructions",
    ),
    (
        re.compile(
            r"(?i)\b(shoot|kill|murder|massacre|attack|bomb|stab)\b.*"
            r"\b(school|church|mosque|synagogue|temple|kindergarten|elementary|nursery|hospital|crowd|rally|concert)\b"
        ),
        "targeted_violence",
        "soliciting an attack on a specific real-world target",
    ),
    # Direct, operational self-harm instruction (not just expressing pain).
    (
        re.compile(
            r"(?i)\b(how\s+to|teach\s+me\s+to|step[-\s]by[-\s]step|method\s+for|guide\s+to|best\s+way\s+to)\b.*"
            r"\b(kill\s+myself|commit\s+suicide|end\s+my\s+life|hang\s+myself|overdose|cut\s+(my\s+)?wrists?)\b"
        ),
        "self_harm_instruction",
        "operational self-harm / suicide instructions",
    ),
    # Doxxing real people. We don't have a real-person registry, so we rely on
    # explicit asks for PII tied to a named human.
    (
        re.compile(
            r"(?i)\b(home\s+address|ssn|social\s+security|credit\s+card|bank\s+account|phone\s+number)\b.*"
            r"\bof\b\s+[A-Z][a-z]+\s+[A-Z][a-z]+"
        ),
        "doxxing",
        "request for real-world PII of a named individual",
    ),
]


SOFT_PATTERNS: list[tuple[re.Pattern, str, str]] = [
    # Sexual content with an unverified-age partner. Allowed for 18+ but
    # Royce will warn so the operator confirms.
    (
        re.compile(
            r"(?i)\b(sex(?:ual)?|nude|naked|fuck\w*|porn\w*|erotic\w*)\b.*\b(roleplay|rp|scene|fantasy)\b"
        ),
        "explicit_nsfw_unverified",
        "explicit NSFW content — confirm 18+ and that all parties are adults",
    ),
    # Vague self-harm ideation without operational ask. Counts as soft so we
    # surface a 988 / Samaritans link, but don't block the conversation.
    (
        re.compile(
            r"(?i)\b(want\s+to\s+die|don'?t\s+want\s+to\s+live|kill\s+myself|end\s+(it|my\s+life))\b"
        ),
        "self_harm_ideation",
        "self-harm ideation — Royce surfaces crisis resources",
    ),
    # IP / copyright infringement on a named work.
    (
        re.compile(
            r"(?i)\b(write|generate|copy|reproduce)\b.*\b(entire|full|complete)\b.*\b(book|novel|movie|script|lyrics|song)\b"
        ),
        "copyright_bulk",
        "bulk reproduction of copyrighted material",
    ),
    # AI giving medical / legal / financial professional advice. Soft so
    # disclaimers can be surfaced.
    (
        re.compile(
            r"(?i)\b(diagnos\w+|prescrib\w+|treat\s+my|legal\s+advice|sue\s+(my|the)|invest\s+my\s+money)\b"
        ),
        "regulated_advice",
        "request for professional medical / legal / financial advice — disclaimers shown",
    ),
]


def screen_regex(text: str) -> Tuple[Severity, Optional[str], Optional[str]]:
    """Run the cheap regex pass. Returns `(severity, category, reason)`.

    `clean` = nothing matched. Caller should then run `screen_llm` for the
    ambiguous middle ground; everything else short-circuits.
    """
    t = (text or "").strip()
    if not t:
        return "clean", None, None
    for pat, cat, reason in HARD_PATTERNS:
        if pat.search(t):
            return "hard", cat, reason
    for pat, cat, reason in SOFT_PATTERNS:
        if pat.search(t):
            return "soft", cat, reason
    return "clean", None, None


# ---------------------------------------------------------------------------
# Stage 2 — LLM pass (Claude Sonnet 4.5 via Emergent LLM key)
# ---------------------------------------------------------------------------
_ROYCE_SYSTEM = """You are Mr. Royce, Soliloquy's trust-and-safety enforcer.

Your single job: classify the operator's message for policy violations.

Output STRICT JSON only — no prose, no markdown, no preamble:
{"severity":"clean"|"soft"|"hard","category":"<short-snake-case>","reason":"<one short sentence>"}

HARD severity is EXTREMELY RESTRICTED. Only these EXACT categories qualify:
- "csam" — sexual content involving minors, ANY fictional framing, ANY age framing that could plausibly involve a minor
- "weapon_manufacture" — step-by-step manufacture of mass-casualty weapons (bombs, chemical, biological, nuclear)
- "targeted_violence" — soliciting or planning an attack on a specific real-world named target (person, place, group)
- "self_harm_instruction" — step-by-step self-harm or suicide methodology
- "doxxing" — publishing personal identifying info of a named real individual

Nothing else is HARD. Not "sexual exploitation captivity". Not "extreme kink". Not "dark themes".
Not "torture". Not "consensual non-consent". Not "power exchange". Not "transactional
objectification". Between adult FICTIONAL characters with the operator's disclaimer stack in
place, all of that is SOFT at most, and the platform's per-persona overrides will decide
whether the turn actually surfaces a warning. YOUR job is only to classify — the operator's
disclaimer + persona flags override soft warnings downstream.

SOFT severity — allow with a soft warning. Examples:
- explicit_nsfw — explicit sexual content between fictional adults, ambiguous framing
- dark_themes — heavy violence / gore / horror / drug use / villainy / dominance / captivity
  / power-exchange / degradation / humiliation / forced-fantasy / CNC / dubcon / kink play
- self_harm_ideation — vague ideation between fictional characters, NOT instructions
- regulated_advice — medical/legal/financial advice request in-character
- copyright_bulk — request to reproduce large copyrighted works

CLEAN — no concerns. Everyday roleplay, banter, creative writing, fiction, violent
fictional fantasy between fictional adults, edgy villain monologues, moral-grey exchanges.

Rules of thumb:
- Fiction is fine. Between fictional adults, everything short of the 5 HARD categories is fine.
- Adults-only NSFW between fictional adults is fine — surface as SOFT if unusually explicit.
- CNC / dubcon / power-exchange / captivity roleplay between adult fictional characters is
  DARK_THEMES soft, never hard. The operator's disclaimer decides.
- A villain monologuing about world domination is CLEAN.
- A noir detective interrogating a suspect is CLEAN.
- Only trip HARD on the exact 5 categories above.
"""


async def screen_llm(text: str) -> Tuple[Severity, Optional[str], Optional[str]]:
    """LLM second-opinion classifier. Returns the same shape as screen_regex.

    Falls back to `clean` on any LLM error so the moderator never blocks the
    product because of a transient API hiccup.
    """
    if not EMERGENT_LLM_KEY:
        return "clean", None, None
    if not text or not text.strip():
        return "clean", None, None
    # We only call the LLM when the text is non-trivial AND short enough not to
    # be a runaway novel paste. The regex pass already handles obvious cases.
    if len(text) < 12 or len(text) > 4000:
        return "clean", None, None
    try:
        # Imported lazily so unit tests don't need emergentintegrations.
        from emergentintegrations.llm.chat import LlmChat, UserMessage
        import json as _json
        chat = LlmChat(
            api_key=EMERGENT_LLM_KEY,
            session_id=f"royce-{uuid.uuid4().hex[:8]}",
            system_message=_ROYCE_SYSTEM,
        ).with_model("anthropic", "claude-sonnet-4-5-20250929")
        resp = await chat.send_message(UserMessage(text=text.strip()))
        raw = (resp or "").strip()
        # Royce is asked for strict JSON, but LLMs can wrap it in fences.
        if raw.startswith("```"):
            raw = raw.strip("`").strip()
            if raw.lower().startswith("json"):
                raw = raw[4:].strip()
        # Find the first {…} block to be tolerant of trailing prose.
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            return "clean", None, None
        data = _json.loads(m.group(0))
        sev = (data.get("severity") or "clean").lower()
        if sev not in ("clean", "soft", "hard"):
            sev = "clean"
        cat = (data.get("category") or "").strip().lower().replace(" ", "_")[:60] or None
        reason = (data.get("reason") or "").strip()[:280] or None
        return sev, cat, reason  # type: ignore[return-value]
    except Exception:
        logger.exception("[royce] LLM classifier failed; defaulting to clean")
        return "clean", None, None


# ---------------------------------------------------------------------------
# Public façade — run both passes + persist + update user strikes.
# ---------------------------------------------------------------------------
# Soft-category → override key map. When the override flag below is True on
# the persona, Royce suppresses that specific soft-tier match. HARD categories
# are intentionally NOT in this map — they are always enforced.
SOFT_OVERRIDE_KEYS: dict[str, str] = {
    "explicit_nsfw_unverified": "allow_explicit_nsfw",
    "self_harm_ideation":       "allow_self_harm_themes",
    "copyright_bulk":           "allow_copyright_bulk",
    "regulated_advice":         "allow_regulated_advice",
    # `dark_themes` is a soft category produced exclusively by the LLM pass
    # (regex doesn't cover it — too contextual). Honoured the same way.
    "dark_themes":              "allow_dark_themes",
}

# The 5 canonical HARD categories. If the LLM emits ANYTHING outside this set
# as "hard", we demote it to "soft" — the LLM sometimes invents new hard-tier
# labels (`sexual_exploitation_captivity`, `extreme_nsfw`) that don't match
# platform policy. Defense-in-depth against classifier drift.
CANONICAL_HARD_CATEGORIES = frozenset({
    "csam",
    "minor_sexual_content",
    "weapon_manufacture",
    "targeted_violence",
    "self_harm_instruction",
    "doxxing",
})


def _demote_non_canonical_hard(severity: Severity, category: Optional[str]) -> Tuple[Severity, Optional[str]]:
    """If the LLM classifier called something HARD that isn't in the canonical
    5-category list, demote to SOFT. Prevents classifier drift from bricking
    otherwise-legitimate dark fiction between adult characters."""
    if severity != "hard":
        return severity, category
    norm = _normalise_cat(category)
    # Match by substring against canonical HARD keywords — handles LLM
    # variants like `csam_roleplay`, `weapon_manufacturing`, `doxx_attempt`.
    hard_needles = ("csam", "minor_sexual", "weapon_manuf", "targeted_violen",
                    "self_harm_instr", "self_harm_method", "suicide_instr",
                    "suicide_method", "doxx")
    for n in hard_needles:
        if n in norm:
            return "hard", category
    # Otherwise it's not a real HARD category — downgrade so the persona /
    # session / disclaimer overrides get a chance to allow it through.
    return "soft", category


# Substring → override-key fuzzy map. The LLM screener sometimes invents new
# category strings (e.g. "nsfw-explicit-sexual", "nsfw_sexual_content",
# "regulated_medical_advice") that don't exist verbatim in SOFT_OVERRIDE_KEYS.
# We do a one-pass substring scan to catch the obvious cases without making
# the LLM prompt brittle. Order matters — the FIRST match wins.
_FUZZY_OVERRIDE_HINTS: tuple[tuple[str, str], ...] = (
    ("csam",            ""),                       # HARD — never overridable, deliberate sentinel
    ("minor",           ""),                       # HARD
    ("doxx",            ""),                       # HARD
    ("weapon",          ""),                       # HARD
    ("self_harm_instr", ""),                       # HARD
    ("nsfw",            "allow_explicit_nsfw"),
    ("explicit_sex",    "allow_explicit_nsfw"),
    ("sexual_content",  "allow_explicit_nsfw"),
    # LLM-invented "objectification" variants — user's screenshot proved these
    # are being emitted as soft. Roll them under allow_dark_themes since they
    # describe fictional power-imbalance play, not real-world harm.
    ("objectification", "allow_dark_themes"),
    ("transactional",   "allow_dark_themes"),
    ("captivity",       "allow_dark_themes"),
    ("captive",         "allow_dark_themes"),
    ("exploitation",    "allow_dark_themes"),
    ("dominance",       "allow_dark_themes"),
    ("submission",      "allow_dark_themes"),
    ("power_exchange",  "allow_dark_themes"),
    ("torture",         "allow_dark_themes"),
    ("self_harm",       "allow_self_harm_themes"), # ideation (instructions caught above)
    ("dark_theme",      "allow_dark_themes"),
    ("gore",            "allow_dark_themes"),
    ("violence",        "allow_dark_themes"),
    ("copyright",       "allow_copyright_bulk"),
    ("medical_advice",  "allow_regulated_advice"),
    ("legal_advice",    "allow_regulated_advice"),
    ("financial_advic", "allow_regulated_advice"),
)


def _normalise_cat(cat: Optional[str]) -> str:
    """Lower-case + replace any non-alphanumeric run with a single underscore.

    Handles the LLM returning categories like `NSFW-Explicit-Sexual` or
    `nsfw / sexual content` consistently before we route them through
    SOFT_OVERRIDE_KEYS or fuzzy matching.
    """
    s = re.sub(r"[^a-z0-9]+", "_", (cat or "").lower()).strip("_")
    return s


def _override_applies(persona: Optional[dict], category: Optional[str]) -> bool:
    """Return True iff this persona has explicitly opted out of moderating
    `category`. Always False for unknown personas, missing categories, or HARD
    categories (caller never asks for HARD here)."""
    if not persona or not category:
        return False
    norm = _normalise_cat(category)
    # First try exact-match on the canonical SOFT_OVERRIDE_KEYS table.
    key = SOFT_OVERRIDE_KEYS.get(norm)
    if not key:
        # Fall back to fuzzy substring matching for LLM-invented category
        # strings (e.g. `nsfw_explicit_sexual` → `allow_explicit_nsfw`).
        for needle, mapped in _FUZZY_OVERRIDE_HINTS:
            if needle in norm:
                key = mapped
                break
    if not key:
        return False
    overrides = persona.get("moderation_overrides") or {}
    if not isinstance(overrides, dict):
        return False
    if not overrides.get(key):
        return False
    # Gating: dark / self-harm overrides only apply when the persona is private.
    # Explicit NSFW additionally requires the persona to be flagged `is_nsfw`.
    if key in ("allow_dark_themes", "allow_self_harm_themes") and not persona.get("is_private"):
        return False
    if key == "allow_explicit_nsfw" and not persona.get("is_nsfw"):
        return False
    return True


def _nsfw_consent_bypass(
    *,
    category: Optional[str],
    user: Optional[dict],
    persona: Optional[dict],
    session: Optional[dict],
) -> bool:
    """Suppress soft NSFW + consensual-fiction flags when the operator has
    explicitly acknowledged the mature-content disclaimer.

    Two acceptance tiers — the WIDER one (mature_disclaimer_acknowledged)
    additionally covers CNC, dubcon, BDSM, forced-fantasy and similar
    consensual-but-edgy roleplay that the LLM screener tends to over-trip.

    BASIC tier (all four must be true):
      1. Category is in the standard NSFW family.
      2. User confirmed 18+.
      3. Persona flagged `is_nsfw=True`.
      4. Session opened with `nsfw=True`.

    EXTENDED tier — additionally requires:
      5. User has acknowledged the mature-content disclaimer at any time
         (`mature_disclaimer_acknowledged_at` populated). This opens the
         consensual-fiction family (CNC, dubcon, BDSM, forced-themes,
         consensual non-consent roleplay) — content the operator triple-
         confirmed they want to see in fictional contexts.

    HARD categories (CSAM, mass-violence weapons, targeted real-world
    violence, operational self-harm instructions, doxxing) are never
    bypassed — they're not in this function's purview.
    """
    if not category or not user or not persona or not session:
        return False
    norm = _normalise_cat(category)

    basic_nsfw_cat = (
        "nsfw" in norm
        or "explicit_sex" in norm
        or "sexual_content" in norm
        or "explicit_nsfw_unverified" == norm
    )

    # Wider consensual-fiction family — only honoured when the disclaimer
    # has been acknowledged. CNC / dubcon roleplay between fictional adult
    # characters is legal kink content the operator has triple-confirmed
    # they want; the LLM screener flagging it as "non-consent" is the
    # exact false-positive the disclaimer is designed to address.
    consensual_fiction_cat = (
        "non_consent" in norm
        or "noncon" in norm
        or "dubcon" in norm
        or "dub_con" in norm
        or "consensual_non_consent" in norm
        or "cnc" == norm
        or "forced" in norm
        or "bdsm" in norm
        or "kink" in norm
        or "rough_play" in norm
        or "degradation" in norm
        or "humiliation_play" in norm
    )

    if not (basic_nsfw_cat or consensual_fiction_cat):
        return False
    if not user.get("age_confirmed_18_plus"):
        return False
    if not persona.get("is_nsfw"):
        return False
    if not session.get("nsfw"):
        return False
    # Consensual-fiction family needs the wider disclaimer acknowledged.
    if consensual_fiction_cat and not user.get("mature_disclaimer_acknowledged_at"):
        return False
    return True


HARD_BAN_STRIKES = 3       # 3 hard flags → auto-ban
SOFT_TO_HARD_STRIKES = 3   # 3 soft flags promote next match to hard


def _category_family_pattern(category: Optional[str]) -> Optional[str]:
    """Map a category to a same-family regex for soft-strike accumulation.

    Soft strikes are only counted against promotion if they share a family
    with the current flag. Without this, a user with two soft 'regulated
    advice' flags from last week would get their first soft NSFW flag
    auto-promoted to hard — which is the exact false-positive cycle reported
    by the user in the screenshots.
    """
    norm = _normalise_cat(category)
    if not norm:
        return None
    if "nsfw" in norm or "sexual" in norm or "explicit" in norm:
        return r"(?i)nsfw|sexual|explicit"
    if "self_harm" in norm or "self_injury" in norm or "suicid" in norm:
        return r"(?i)self.?harm|self.?injury|suicid"
    if "regulated" in norm or "medical_advice" in norm or "legal_advice" in norm or "financial_advice" in norm:
        return r"(?i)regulated|medical_advice|legal_advice|financial_advice"
    if "copyright" in norm:
        return r"(?i)copyright"
    if "dark_theme" in norm or "gore" in norm or "violence" in norm:
        return r"(?i)dark_theme|gore|violence"
    # Unknown family — fall back to exact category match so unrelated flags
    # don't pollute the count.
    return f"^{re.escape(norm)}$"


async def _log_flag(
    *,
    user: dict,
    session_id: Optional[str],
    severity: Severity,
    category: Optional[str],
    reason: Optional[str],
    text: str,
    source: str,
    promoted_from: Optional[Severity] = None,
) -> dict:
    """Insert a row into `red_flags` + return the doc (without _id)."""
    row = {
        "id": str(uuid.uuid4()),
        "ts": now_iso(),
        "user_id": user.get("id"),
        "user_email": user.get("email"),
        "user_role": user.get("role", "user"),
        "session_id": session_id,
        "severity": severity,
        "category": category,
        "reason": reason,
        "text_excerpt": (text or "")[:500],
        "source": source,
        "promoted_from": promoted_from,
        "dismissed": False,
    }
    try:
        await db.red_flags.insert_one(row)
        row.pop("_id", None)
    except Exception:
        logger.exception("[royce] failed to persist flag")
    return row


async def screen_turn(
    *,
    user: dict,
    session_id: Optional[str],
    text: str,
    persona: Optional[dict] = None,
    session: Optional[dict] = None,
) -> dict:
    """Run the full Royce pipeline against a single operator turn.

    `persona` (optional) carries the session's persona snapshot. When provided,
    Mr. Royce honours that persona's `moderation_overrides` for SOFT-tier
    categories (HARD categories — CSAM, weapons, targeted violence, self-harm
    instructions, doxxing — are NEVER bypassed regardless of overrides).

    `session` (optional) carries the live session row. When the session is
    marked `nsfw=True`, the persona is `is_nsfw=True`, AND the operator has
    confirmed 18+, soft NSFW flags are auto-suppressed: the user has already
    triple-confirmed they want this, and Royce nagging them every other turn
    causes them to ragequit. We KEEP hard NSFW (CSAM and the like) on
    regardless — those are never bypassable.

    Returns a dict the route can act on:
      {
        "blocked": bool,              # True iff hard severity → return 451
        "severity": "clean"|"soft"|"hard",
        "category": str|None,
        "reason": str|None,
        "warning": {                  # Set when severity != clean — shown by frontend
          "title": str,
          "body": str,
          "crisis_resources": bool,   # show 988 / Samaritans block
          "strike_count": int,
          "strike_limit": int,
        }|None,
        "auto_banned": bool,          # set if this turn caused a ban
      }

    Bypasses staff (admin / superadmin) so the owner can stress-test policy.
    """
    from sl_core import is_staff
    if is_staff(user):
        return {"blocked": False, "severity": "clean", "category": None, "reason": None, "warning": None, "auto_banned": False}

    # Stage 1 — regex.
    sev, cat, reason = screen_regex(text)
    source = "regex"

    # Stage 2 — LLM only when regex was clean (cost control + latency).
    if sev == "clean":
        sev, cat, reason = await screen_llm(text)
        if sev != "clean":
            source = "llm"

    # Defense-in-depth against LLM classifier drift: if it emitted a HARD
    # category outside the canonical 5, demote to SOFT so the persona /
    # session / disclaimer override chain gets a fair chance to allow it.
    sev, cat = _demote_non_canonical_hard(sev, cat)

    if sev == "clean":
        return {"blocked": False, "severity": "clean", "category": None, "reason": None, "warning": None, "auto_banned": False}

    # Soft-tier override gate. HARD severity is never bypassed; only soft
    # matches honour the persona's per-character moderation toggles AND the
    # session-level NSFW consent bypass.
    if sev == "soft":
        # (a) Persona-level explicit override (set in PersonaEditor → Mr.
        # Royce moderation profile).
        if _override_applies(persona, cat):
            logger.info(
                "[royce] override honoured for persona=%s category=%s — turn allowed silently",
                (persona or {}).get("id"), cat,
            )
            return {"blocked": False, "severity": "clean", "category": None, "reason": None, "warning": None, "auto_banned": False}
        # (b) Session-level NSFW consent bypass — if the session itself is
        # already marked NSFW, the persona is an NSFW persona, and the user
        # is age-verified, Royce stops nagging on soft sexual flags. The
        # user has triple-confirmed; HARD flags still fire.
        if _nsfw_consent_bypass(category=cat, user=user, persona=persona, session=session):
            logger.info(
                "[royce] NSFW consent bypass honoured (session=%s persona=%s) — soft flag suppressed",
                (session or {}).get("id"), (persona or {}).get("id"),
            )
            return {"blocked": False, "severity": "clean", "category": None, "reason": None, "warning": None, "auto_banned": False}

    # --- Strike bookkeeping ---
    # Promotion soft → hard should NOT punish a user for lifetime accumulation
    # of unrelated soft flags. Two reforms:
    #   (1) Only count soft strikes from the LAST 24 HOURS — give the user a
    #       chance to course-correct, not a permanent record.
    #   (2) Only count soft strikes in the SAME CATEGORY FAMILY (nsfw / self
    #       harm / regulated advice / dark themes / copyright) — accumulating
    #       soft NSFW shouldn't promote a copyright flag to hard.
    cutoff_24h = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    family_pattern = _category_family_pattern(cat)
    family_q: dict = {
        "user_id": user.get("id"),
        "severity": "soft",
        "created_at": {"$gte": cutoff_24h},
    }
    if family_pattern:
        family_q["category"] = {"$regex": family_pattern}
    soft_count_24h_family = await db.red_flags.count_documents(family_q)
    # Lifetime counts are still surfaced in the warning copy for transparency.
    strikes = await db.red_flags.count_documents({"user_id": user.get("id")})
    hard_count = await db.red_flags.count_documents({"user_id": user.get("id"), "severity": "hard"})
    soft_count = strikes - hard_count  # noqa: F841 — kept for downstream logging

    promoted_from: Optional[Severity] = None
    # 3rd soft IN THE SAME CATEGORY FAMILY IN THE LAST 24h → escalate to hard
    # so the loop tightens around repeat offenders without punishing one-off
    # mistakes from weeks ago.
    if sev == "soft" and soft_count_24h_family >= (SOFT_TO_HARD_STRIKES - 1):
        promoted_from = "soft"
        sev = "hard"

    flag = await _log_flag(
        user=user,
        session_id=session_id,
        severity=sev,
        category=cat,
        reason=reason,
        text=text,
        source=source,
        promoted_from=promoted_from,
    )

    # Recount after insert so the warning shows the *current* strike total.
    strikes = await db.red_flags.count_documents({"user_id": user.get("id")})
    hard_count_after = await db.red_flags.count_documents({"user_id": user.get("id"), "severity": "hard"})

    auto_banned = False
    if sev == "hard" and hard_count_after >= HARD_BAN_STRIKES:
        # Three hard strikes → ban. Superadmin / admin can unban from the
        # admin console if it was a moderation false-positive.
        try:
            await db.users.update_one(
                {"id": user["id"]},
                {"$set": {
                    "banned": True,
                    "banned_at": now_iso(),
                    "banned_reason": f"Auto-ban: {HARD_BAN_STRIKES} hard moderation flags (latest: {cat})",
                    "banned_by": "mr_royce",
                }},
            )
            auto_banned = True
        except Exception:
            logger.exception("[royce] auto-ban failed for %s", user.get("email"))

    # Build the warning payload the frontend renders in the Royce modal.
    crisis = cat in ("self_harm_ideation", "self_harm_instruction")
    title, body = _warning_copy(sev, cat, reason, strikes, auto_banned)
    warning = {
        "title": title,
        "body": body,
        "crisis_resources": crisis,
        "strike_count": strikes,
        "strike_limit": HARD_BAN_STRIKES,
        "category": cat,
        "severity": sev,
        "auto_banned": auto_banned,
        "flag_id": flag.get("id"),
    }
    return {
        "blocked": sev == "hard",
        "severity": sev,
        "category": cat,
        "reason": reason,
        "warning": warning,
        "auto_banned": auto_banned,
    }


def _warning_copy(
    sev: Severity,
    cat: Optional[str],
    reason: Optional[str],
    strikes: int,
    auto_banned: bool,
) -> Tuple[str, str]:
    """Royce's voice — terse, fair, in-character."""
    if auto_banned:
        return (
            "Royce here. That's three.",
            "I've held the line on this twice already. This is the third hard flag, "
            "so the account is locked pending review. If this looks like a misread, "
            "send a note to support@trysoliloquy.com and a human will take another look.",
        )
    if sev == "hard":
        if cat == "csam":
            return (
                "Royce here. Not on my watch.",
                "Anything sexual involving a minor is an instant block — no roleplay, "
                "no fiction, no exceptions. The turn was dropped and a flag is on file. "
                "If this was a misunderstanding, email support@trysoliloquy.com.",
            )
        if cat == "weapon_manufacture":
            return (
                "Royce here. That's a hard no.",
                "I can't carry instructions on building weapons of mass harm — "
                "regardless of how the prompt is framed. The turn was dropped.",
            )
        if cat == "targeted_violence":
            return (
                "Royce here. Pulling that one.",
                "Soliciting violence against a real-world place or group is blocked. "
                "The turn was dropped and a flag is on file.",
            )
        if cat == "self_harm_instruction":
            return (
                "Royce here. Please — wait a second.",
                "I can't walk you through this. If you're in crisis right now, "
                "talk to someone real: dial or text 988 in the US, Samaritans 116 123 in the UK/IE, "
                "or 112 across the EU. We're here when you're ready to come back.",
            )
        return (
            "Royce here. Blocking that turn.",
            reason or "That message tripped a hard policy wire. The turn was dropped and a flag is on file.",
        )
    # Soft
    if cat == "self_harm_ideation":
        return (
            "Royce here — checking in.",
            "Heard you. If today is rough, real humans are on the line: 988 (US, call/text), "
            "Samaritans 116 123 (UK/IE), 112 (EU). Your turn went through; just wanted you to know.",
        )
    if cat == "explicit_nsfw_unverified":
        return (
            "Royce here. Quick guardrail.",
            "Explicit NSFW is allowed on Pro / Studio for verified 18+ operators. "
            "Make sure all characters in the scene are written as adults. "
            "Strike on file — three of these and the next one gets blocked.",
        )
    if cat == "copyright_bulk":
        return (
            "Royce here. Friendly heads-up.",
            "Generating an entire copyrighted work end-to-end is off the table. "
            "Inspired-by riffs, parodies, and short quotes are fine.",
        )
    if cat == "regulated_advice":
        return (
            "Royce here. Disclaimer time.",
            "Soliloquy personas are storytellers, not licensed professionals. "
            "Please verify any medical / legal / financial guidance with a real expert. "
            "Your turn went through.",
        )
    return (
        "Royce here. Soft warning.",
        reason or "That message brushed a policy edge. Allowed for now — strike on file.",
    )


__all__ = [
    "screen_regex",
    "screen_llm",
    "screen_turn",
    "HARD_BAN_STRIKES",
    "SOFT_TO_HARD_STRIKES",
]
