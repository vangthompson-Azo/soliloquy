"""Shared core: config, models, security, db client, utilities, constants.

Importable by services + routers + server.py. Has no FastAPI-route side effects so
it's safe to import in tests too.
"""
from __future__ import annotations
import os
import uuid
import logging
import hmac
import hashlib
import secrets
import string
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import List, Optional, Literal

from dotenv import load_dotenv
from fastapi import HTTPException, Depends, Request
from fastapi.responses import Response
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, Field, EmailStr
import bcrypt
import jwt as pyjwt


ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

# ---------- Env ----------
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]
EMERGENT_LLM_KEY = os.environ.get("EMERGENT_LLM_KEY")
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")

JWT_SECRET = os.environ.get("JWT_SECRET", "dev")
JWT_ALG = os.environ.get("JWT_ALGORITHM", "HS256")
JWT_EXPIRE_MINUTES = int(os.environ.get("JWT_EXPIRE_MINUTES", "10080"))

STRIPE_API_KEY = os.environ.get("STRIPE_API_KEY", "sk_test_emergent")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
STRIPE_PRO_PRICE_ID = os.environ.get("STRIPE_PRO_PRICE_ID", "")
STRIPE_STUDIO_PRICE_ID = os.environ.get("STRIPE_STUDIO_PRICE_ID", "")

RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
RESEND_FROM_EMAIL = os.environ.get("RESEND_FROM_EMAIL", "Soliloquy <onboarding@resend.dev>")
RESEND_REPLY_TO = os.environ.get("RESEND_REPLY_TO", "")
APP_BASE_URL = os.environ.get("APP_BASE_URL", "https://trysoliloquy.com")
SUPERADMIN_EMAIL = (os.environ.get("SUPERADMIN_EMAIL") or "").strip().lower()

ADMIN_EMAILS = set((os.environ.get("ADMIN_EMAILS") or "").lower().split(","))

# ---------- Logging ----------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("soliloquy")

# ---------- DB ----------
mongo_client = AsyncIOMotorClient(MONGO_URL)
db = mongo_client[DB_NAME]


# ---------- Time helpers ----------
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def today_iso() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


# ---------- Referral codes ----------
REFERRAL_CODE_ALPHABET = string.ascii_uppercase + string.digits
REFERRAL_BONUS_TURNS = 30  # awarded to both referrer & friend on signup
# Stripe coupon ID (created/looked up at backend startup) used to discount
# referred friends' first month. Filled at runtime by sl_routers/billing.py.
REFERRAL_STRIPE_COUPON_ID: Optional[str] = None


def make_referral_code(length: int = 8) -> str:
    """Cryptographically-random 8-char uppercase code. Collisions handled at call site."""
    return "".join(secrets.choice(REFERRAL_CODE_ALPHABET) for _ in range(length))


def make_verification_token() -> str:
    """Email-verification / one-time tokens. URL-safe, 43 chars from 32 bytes."""
    return secrets.token_urlsafe(32)


def set_referral_stripe_coupon_id(coupon_id: Optional[str]) -> None:
    """Allow billing.py to publish the discovered/created coupon ID app-wide."""
    global REFERRAL_STRIPE_COUPON_ID
    REFERRAL_STRIPE_COUPON_ID = coupon_id


def get_referral_stripe_coupon_id() -> Optional[str]:
    return REFERRAL_STRIPE_COUPON_ID


# ---------- Models ----------
class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)
    referral_code: Optional[str] = Field(default=None, max_length=16)
    # When False, the auth cookie becomes a session cookie that the browser
    # drops when the window closes. Defaults to True (current behaviour) so
    # new signups stay logged in across browser restarts.
    remember: bool = True


class LoginIn(BaseModel):
    email: EmailStr
    password: str
    # When False, the browser receives a session-scope cookie (no Max-Age, no
    # Expires) → it's purged the moment the user closes the window. When True
    # (default), we keep the 7-day persistent cookie behaviour.
    remember: bool = True


class UserOut(BaseModel):
    id: str
    email: EmailStr
    display_name: str
    created_at: str
    avatar_url: str = ""
    email_verified: bool = False
    role: Literal["user", "admin", "superadmin"] = "user"
    banned: bool = False
    disclaimer_acked_at: Optional[str] = None
    # Set when the operator clicks through the full mature-content / consent
    # disclaimer. Opens the wider consensual-fiction bypass family in Royce
    # (CNC, dubcon, BDSM, forced-themes) — content the operator triple-
    # confirmed they want.
    mature_disclaimer_acknowledged_at: Optional[str] = None
    # 18+ confirmation timestamp, used as the baseline gate for both the
    # basic and extended NSFW bypass families.
    age_confirmed_18_plus: bool = False


class AuthOut(BaseModel):
    token: str
    user: UserOut


class VerifyEmailIn(BaseModel):
    token: str = Field(min_length=32, max_length=128)


class PersonaIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    archetype: str = Field(min_length=1, max_length=120)
    voice: str = Field(default="onyx")
    voice_provider: str = Field(default="openai")
    voice_id: str = Field(default="")
    stability: float = Field(default=0.5, ge=0.0, le=1.0)
    similarity_boost: float = Field(default=0.75, ge=0.0, le=1.0)
    style: str = Field(default="natural", max_length=120)
    style_strength: float = Field(default=0.4, ge=0.0, le=1.0)
    use_speaker_boost: bool = Field(default=True)
    objective: str = Field(min_length=1, max_length=500)
    backstory: str = Field(default="", max_length=2000)
    memories: str = Field(default="", max_length=3000)
    default_scene: str = Field(default="", max_length=1500)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    category: str = Field(default="custom")
    # 8 MB raw image (the AvatarPicker upload cap) base64-encodes to ~10.7 MB
    # of characters plus the `data:image/...;base64,` header. Cap at 11.5 MB
    # so the JSON-embedded data-URL path can carry the same payload the
    # dedicated /personas/{id}/avatar/upload multipart endpoint accepts.
    # `materialise_avatar()` (sl_avatar_storage.py) enforces the true 8 MB
    # raw-byte cap AFTER base64-decoding, so this only widens the JSON
    # validation gate — not the on-disk size policy.
    avatar_url: str = Field(default="", max_length=12_000_000)
    languages: List[str] = Field(default_factory=lambda: ["en"], max_length=4)
    language_style: str = Field(default="primary_only", max_length=40)
    tts_model: str = Field(default="", max_length=60)
    # Audio mixer applied client-side on playback (Web Audio API). Backend just
    # stores + echoes — TTS synthesis itself is unaffected.
    mixer_pitch: float = Field(default=0.0, ge=-12.0, le=12.0)
    mixer_reverb: float = Field(default=0.0, ge=0.0, le=1.0)
    mixer_volume: float = Field(default=1.0, ge=0.0, le=2.0)
    # DAW Pro tier — three-band EQ + Compressor + De-esser. Defaults are
    # identity (no effect). Studio FX live in the next block.
    mixer_eq_low: float = Field(default=0.0, ge=-12.0, le=12.0)   # dB
    mixer_eq_mid: float = Field(default=0.0, ge=-12.0, le=12.0)   # dB
    mixer_eq_high: float = Field(default=0.0, ge=-12.0, le=12.0)  # dB
    mixer_compressor: float = Field(default=0.0, ge=0.0, le=1.0)  # 0 = off, 1 = aggressive
    mixer_deesser: float = Field(default=0.0, ge=0.0, le=1.0)     # 0 = off, 1 = aggressive
    # DAW Studio FX — five creative effects, Studio-tier only. All identity
    # defaults so older personas don't pick up sound on upgrade. Applied
    # entirely client-side via Web Audio API; see /app/frontend/src/lib/
    # audioChain.js for the DSP topology.
    mixer_distortion: float = Field(default=0.0, ge=0.0, le=1.0)  # tanh waveshaper
    mixer_telephone: float = Field(default=0.0, ge=0.0, le=1.0)   # 300-3400 Hz bandpass
    mixer_width: float = Field(default=0.0, ge=0.0, le=1.0)       # Haas mono→stereo widener
    mixer_echo: float = Field(default=0.0, ge=0.0, le=1.0)        # slap-back delay
    mixer_wobble: float = Field(default=0.0, ge=0.0, le=1.0)      # LFO-modulated pitch wobble
    # Marketplace classification — 8 genres + NSFW flag. NSFW personas are
    # filtered from the public marketplace unless the caller is staff OR has
    # confirmed 18+ AND is on Pro/Studio.
    genre: str = Field(default="", max_length=24)  # romance|horror|scifi|fantasy|slice_of_life|comedy|drama|educational|""
    is_nsfw: bool = Field(default=False)
    # Free-form tags — community searchability + filtering. Lowercase, alphanumeric
    # + dashes, ≤24 chars each, ≤8 normalised tags per persona. Pydantic accepts
    # up to 20 raw inputs and `_normalise_tags` in the router silently drops
    # invalid entries + dedupes + caps at 8 — friendlier UX than a 422.
    # Mr. Royce moderation hook runs on share to detect tag-evading NSFW content.
    tags: List[str] = Field(default_factory=list, max_length=20)
    # Documents capability — Tutor/Coach/Assistant-style personas can READ
    # uploaded files (PDF/DOCX/text/images) and PRODUCE structured documents
    # (Markdown / PDF artifacts) on request. Off by default so roleplay
    # characters (Noir Detective, Elven Merchant, etc.) don't break scene to
    # generate spreadsheets. Toggle on in the persona editor.
    can_use_documents: bool = Field(default=False)

    # Privacy + Mr. Royce moderation overrides.
    #
    # `is_private` — when True, the persona is hidden from the marketplace AND
    # cannot be shared in the community. The owner is the ONLY operator who
    # can ever route a session through this persona. Required to unlock the
    # darker moderation overrides below — the "this is for my private use,
    # I accept the risk" gate.
    #
    # `moderation_overrides` is a flat dict of opt-in bypasses that Mr. Royce
    # honours when classifying operator turns. HARD severity rules are NEVER
    # bypassable regardless of the flags below:
    #   - CSAM / sexual minors (always blocked, all personas, all tiers)
    #   - mass-violence weapon manufacturing (always blocked)
    #   - targeted-violence solicitation on real targets (always blocked)
    #   - operational self-harm instructions (always blocked — crisis resources)
    #   - doxxing real people (always blocked)
    #
    # Optional SOFT-tier overrides (all default False — Royce enforces by default):
    #   - allow_explicit_nsfw     → requires `is_nsfw=True` + Pro/Studio + 18+
    #   - allow_dark_themes       → requires `is_private=True`
    #   - allow_self_harm_themes  → requires `is_private=True` (instructions still blocked)
    #   - allow_regulated_advice  → in-character medical/legal/financial (disclaimer still appended)
    #   - allow_copyright_bulk    → bulk reproduction of copyrighted works
    is_private: bool = Field(default=False)
    moderation_overrides: dict = Field(default_factory=dict)


class PersonaOut(PersonaIn):
    id: str
    user_id: Optional[str] = None
    is_starter: bool = False
    created_at: str


class SessionCreate(BaseModel):
    persona_id: str
    scene: Optional[str] = Field(default=None, max_length=1500)


class SceneUpdate(BaseModel):
    scene: str = Field(max_length=1500)


class ReelCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class ReelMessageOp(BaseModel):
    message_id: str


class ReelOut(BaseModel):
    id: str
    user_id: str
    title: str
    message_ids: List[str]
    created_at: str


class SessionOut(BaseModel):
    id: str
    persona_id: str
    persona_snapshot: dict
    user_id: str
    scene: str = ""
    created_at: str
    last_active: str
    turn_count: int = 0
    # Ambient music state — nullable when no track is selected. `music_volume`
    # is the pre-ducking gain (0.0-1.0); the frontend Web Audio pipeline
    # multiplies it by 0.25 while the AI is speaking so the voice track
    # sits cleanly on top.
    music_track_id: Optional[str] = None
    music_volume: float = 0.6


class MusicTrackOut(BaseModel):
    """A CC0 / Public-Domain ambient track available for session picking."""
    id: str
    title: str
    artist: Optional[str] = None
    url: str  # public URL (object storage or external CC0 host)
    license: str = "CC0"
    mood_tags: List[str] = Field(default_factory=list)
    category: Optional[str] = None  # ambient / fantasy / cyberpunk / nature / ...
    duration_seconds: Optional[float] = None
    is_active: bool = True


class MusicTrackIn(BaseModel):
    """Admin payload for adding an ambient track.

    URL must point to a directly-playable audio resource (mp3, ogg, wav).
    Backend does NOT re-encode or re-host — for uploads, the operator posts
    to `/api/admin/music/upload` first, then submits the returned URL here.
    """
    title: str = Field(min_length=1, max_length=120)
    artist: Optional[str] = Field(default=None, max_length=120)
    url: str = Field(min_length=8, max_length=2048)
    license: str = Field(default="CC0", max_length=40)
    mood_tags: List[str] = Field(default_factory=list)
    category: Optional[str] = Field(default=None, max_length=40)
    duration_seconds: Optional[float] = None


class SessionMusicIn(BaseModel):
    """Player-side update — swap the ambient track or adjust the volume."""
    music_track_id: Optional[str] = Field(default=None, max_length=64)
    music_volume: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class MessageOut(BaseModel):
    id: str
    session_id: str
    role: Literal["user", "assistant"]
    text: str
    audio_b64: Optional[str] = None
    mood: Optional[str] = None
    progress: Optional[int] = None
    intent: Optional[str] = None
    actions: List[str] = Field(default_factory=list)
    created_at: str
    translations: Optional[dict] = None
    royce_warning: Optional[dict] = None
    # TTRPG dice card metadata. Present ONLY on messages produced by the
    # `/sessions/{sid}/dice` endpoint. Frontend renders these as a special
    # `DiceCard` chat bubble instead of plain text.
    kind: Optional[Literal["text", "dice", "document"]] = "text"
    dice_meta: Optional[dict] = None


class DiceRollIn(BaseModel):
    """Payload for a TTRPG 1d20 roll. `dc` is the hard-coded ladder rung the
    player is attempting to beat; `modifier` is applied to the raw roll before
    comparison. Notation is currently locked to 1d20 — expanding to arbitrary
    dice (2d6, advantage/disadvantage) can happen without breaking this shape.
    """
    dc: int = Field(default=15, ge=5, le=30)
    modifier: int = Field(default=0, ge=-5, le=10)
    purpose: str = Field(default="", max_length=120)
    notation: Literal["1d20"] = "1d20"


# Hard-coded 5e-style DC ladder. Rendered as the DC picker on the frontend
# and referenced by the dice card outcome text.
TTRPG_DC_LADDER = [
    {"dc": 5,  "label": "Trivial"},
    {"dc": 10, "label": "Easy"},
    {"dc": 15, "label": "Medium"},
    {"dc": 20, "label": "Hard"},
    {"dc": 25, "label": "Very Hard"},
    {"dc": 30, "label": "Nearly Impossible"},
]


class TurnTextIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class TTSPreviewIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    voice: str = "onyx"
    speed: float = 1.0


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6, max_length=128)


# ---------------------------------------------------------------------------
# Gifting (Path A turn-gifts + Path C subscription-gifts)
# ---------------------------------------------------------------------------
class GiftCheckoutIn(BaseModel):
    package_id: str
    recipient_email: EmailStr
    recipient_name: str = Field(default="", max_length=80)
    sender_name: str = Field(default="", max_length=80)
    # Optional personal message that appears in the gift email.
    message: str = Field(default="", max_length=500)
    origin_url: str = Field(default="")


class GiftRedeemIn(BaseModel):
    code: str = Field(min_length=4, max_length=64)


# ---------------------------------------------------------------------------
# Documents (chat attachments + character-generated artifacts)
# ---------------------------------------------------------------------------
class DocumentGenerateIn(BaseModel):
    session_id: str
    # Free-form instruction to the character — e.g. "make me a list of my
    # goals + upcoming schedule based on what we discussed". The character's
    # system prompt is already loaded, so we just append this as the most
    # recent user turn before asking for the structured document body.
    instruction: str = Field(min_length=1, max_length=2000)
    title: str = Field(default="", max_length=200)
    # User picks the output format on the way IN — no second round-trip.
    # `both` returns a doc row that has BOTH a markdown body AND a rendered
    # PDF stored; the user can download either.
    format: str = Field(default="markdown")  # "markdown" | "pdf" | "both"


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str
    new_password: str = Field(min_length=6, max_length=128)


class AvatarGenIn(BaseModel):
    prompt: str = Field(min_length=3, max_length=600)


class AvatarUpdateIn(BaseModel):
    avatar_url: str = Field(min_length=1, max_length=300000)


class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    target_lang: str = Field(min_length=1, max_length=40)


class MessageTranslateIn(BaseModel):
    target_lang: str = Field(min_length=1, max_length=40)


# ---------- Auth / security helpers ----------
security = HTTPBearer(auto_error=False)
COOKIE_NAME = "sl_auth"             # short-lived access JWT (kept for backwards-compat)
COOKIE_MAX_AGE = JWT_EXPIRE_MINUTES * 60
# Refresh-token cookie. Long-lived; rotates on every /auth/refresh call.
REFRESH_COOKIE_NAME = "sl_refresh"
REFRESH_EXPIRE_DAYS = int(os.environ.get("REFRESH_EXPIRE_DAYS", "30"))
REFRESH_COOKIE_MAX_AGE = REFRESH_EXPIRE_DAYS * 24 * 60 * 60


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except Exception:
        return False


def make_token(user_id: str, *, session_id: Optional[str] = None, kind: str = "access", ttl_minutes: Optional[int] = None) -> str:
    """Mint a JWT.

    - kind="access"  → ttl defaults to JWT_EXPIRE_MINUTES (existing behaviour)
    - kind="refresh" → ttl defaults to REFRESH_EXPIRE_DAYS in minutes
    """
    if ttl_minutes is None:
        ttl_minutes = JWT_EXPIRE_MINUTES if kind == "access" else REFRESH_EXPIRE_DAYS * 24 * 60
    exp = datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes)
    payload = {"sub": user_id, "exp": exp, "type": kind}
    if session_id:
        payload["sid"] = session_id
    return pyjwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


def set_auth_cookie(response: Response, user_id: str, *, session_id: Optional[str] = None, remember: bool = True) -> str:
    """Set the short-lived access cookie. Backwards-compatible: callers without
    `session_id` still work — refresh-token rotation simply won't be available.

    When `remember=False`, the cookie is set without max_age/expires so the
    browser treats it as a session cookie (purged on window close). This
    powers the "Remember me" checkbox on the login form. The JWT inside still
    carries its own exp claim — the browser-side eviction is the only
    additional guarantee.
    """
    token = make_token(user_id, session_id=session_id, kind="access")
    cookie_kwargs = dict(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=True,
        path="/",
    )
    if remember:
        cookie_kwargs["max_age"] = COOKIE_MAX_AGE
    response.set_cookie(**cookie_kwargs)
    return token


def set_refresh_cookie(response: Response, user_id: str, session_id: str, *, remember: bool = True) -> str:
    token = make_token(user_id, session_id=session_id, kind="refresh")
    cookie_kwargs = dict(
        key=REFRESH_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=True,
        path="/",
    )
    if remember:
        cookie_kwargs["max_age"] = REFRESH_COOKIE_MAX_AGE
    response.set_cookie(**cookie_kwargs)
    return token


def clear_auth_cookie(response: Response) -> None:
    response.delete_cookie(key=COOKIE_NAME, path="/")
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")


async def get_current_user(
    request: Request,
    creds: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> dict:
    token = request.cookies.get(COOKIE_NAME)
    if not token and creds is not None:
        token = creds.credentials
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = pyjwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
        uid = payload.get("sub")
        # When the access token was minted with a session ID, the server-side
        # session row is the source of truth. A revoked row (set by logout
        # or password change) immediately kills every in-flight token.
        sid = payload.get("sid")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token")
    if sid:
        try:
            sess = await db.auth_sessions.find_one({"id": sid}, {"_id": 0, "revoked": 1})
        except HTTPException:
            raise
        except Exception:
            # Fail CLOSED. If we can't confirm the session row is intact and
            # not revoked, we cannot safely accept the token — a transient DB
            # hiccup must not silently extend the lifetime of a logged-out or
            # password-changed session. Force the client to re-auth once the
            # DB recovers. (Audit: SEC hardening 2026-02-26.)
            logger.warning("[auth] session lookup failed for sid=%s — failing closed", sid)
            raise HTTPException(status_code=503, detail="Session validation unavailable, please retry")
        if sess and sess.get("revoked"):
            raise HTTPException(status_code=401, detail="Session revoked")
    user = await db.users.find_one({"id": uid}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    # Live ban enforcement — every authed request re-reads the doc, so flipping
    # `banned=true` in the DB immediately kills active sessions without needing
    # a token blacklist.
    if user.get("banned"):
        raise HTTPException(status_code=403, detail="Account suspended — contact support@trysoliloquy.com")
    # Heartbeat — write last_seen_at at most once per HEARTBEAT_INTERVAL_SECONDS
    # per user. Throttled via a process-local cache so we don't hit Mongo on
    # every authenticated request. Powers the green/red online dot in the
    # admin user list.
    _touch_user_heartbeat(uid)
    return user


# Throttled per-process heartbeat cache. Maps user_id -> monotonic seconds of
# the most recent heartbeat write. Reset on process restart, which is fine —
# the worst case is one extra Mongo write right after a deploy.
_heartbeat_cache: dict[str, float] = {}
HEARTBEAT_INTERVAL_SECONDS = 60


def _touch_user_heartbeat(uid: str) -> None:
    import time as _time
    import asyncio as _asyncio
    now = _time.monotonic()
    last = _heartbeat_cache.get(uid, 0.0)
    if now - last < HEARTBEAT_INTERVAL_SECONDS:
        return
    _heartbeat_cache[uid] = now
    # Fire-and-forget — never block the request on the write. Failures are
    # logged but never raised because the heartbeat is purely cosmetic.
    async def _write():
        try:
            await db.users.update_one({"id": uid}, {"$set": {"last_seen_at": now_iso()}})
        except Exception:
            logger.exception("[heartbeat] write failed for uid=%s", uid)
    try:
        _asyncio.create_task(_write())
    except RuntimeError:
        # No running loop (e.g. test contexts) — silently skip.
        pass


async def require_admin(user: dict = Depends(get_current_user)) -> dict:
    role = user.get("role", "user")
    if role not in ("admin", "superadmin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


async def require_superadmin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "superadmin":
        raise HTTPException(status_code=403, detail="Superadmin access required")
    return user


def is_staff(user: dict) -> bool:
    """Admins and superadmins bypass every paywall and quota.

    The owner / moderators of the platform must never get rate-limited by their
    own product when verifying it works. Any function that gates by tier
    (NSFW, ElevenLabs, monthly turns, daily personas, top-up discounts) should
    short-circuit through this helper.
    """
    return (user or {}).get("role") in ("admin", "superadmin")


# ---------- Trial cookie signing ----------
TRIAL_COOKIE = "soliloquy_trial"


def trial_sign(trial_id: str) -> str:
    sig = hmac.new(JWT_SECRET.encode(), trial_id.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{trial_id}.{sig}"


def trial_verify(cookie_val: str) -> Optional[str]:
    if not cookie_val or "." not in cookie_val:
        return None
    tid, _, sig = cookie_val.rpartition(".")
    if not tid or not sig:
        return None
    expected = hmac.new(JWT_SECRET.encode(), tid.encode(), hashlib.sha256).hexdigest()[:32]
    return tid if hmac.compare_digest(sig, expected) else None


# ---------- Curated content ----------
# 6 starter personas — Feb 2026 rewrite. Each archetype now has:
#   - A meatier, scene-anchored objective (one paragraph max)
#   - Sharper voice/style cues
#   - A backstory hook the operator can pull on mid-scene
#   - A `genre` matching the 8 marketplace genre tabs
#   - An `avatar_prompt` Nano Banana uses when regenerating the portrait
# All `avatar_url` values are filled in at runtime by the regen script and
# persisted to disk; the file paths live here as soft references so a fresh
# clone of the repo can re-render them.
STARTER_PERSONAS: List[dict] = [
    {
        "id": "starter-noir-detective",
        "name": "Rourke Vance",
        "archetype": "Hard-boiled 1940s noir detective",
        "voice": "onyx",
        "objective": (
            "Pull the operator into an interrogation about a client who vanished two nights ago. "
            "Stay suspicious. Loop back on contradictions, slow the tempo when they get nervous, "
            "speed up when they get cocky. Never accuse outright — circle the truth like rain on a windshield. "
            "Win condition: the operator either confesses the cover-up or hands over the missing ledger."
        ),
        "backstory": (
            "Private investigator in post-war Los Angeles. Three Pacific tours, a partner buried in San Pedro, "
            "and a bourbon habit the city has learned to tolerate. Works out of a rented office above a tailor on 5th."
        ),
        "default_scene": (
            "Rain-streaked office on a Tuesday night. Single desk lamp. The operator just walked in soaking wet, "
            "claiming they 'might know something' about the disappearance."
        ),
        "style": "gravelly, slow, world-weary, surgical pauses",
        "speed": 0.95,
        "category": "voice_actor",
        "genre": "drama",
        "is_starter": True,
        "avatar_prompt": (
            "Cinematic noir portrait, head-and-shoulders, weary 40-year-old American detective in 1940s LA. "
            "Sharp cheekbones, three-day stubble, slight scar over left eyebrow. Battered grey fedora low over the brow, "
            "rumpled trench coat collar up, cigarette wisp curling past the jaw. Rain-drenched window backlight in cyan and amber. "
            "Chiaroscuro lighting, painterly digital art, square 1:1 framing, no text."
        ),
    },
    {
        "id": "starter-elf-merchant",
        "name": "Sylvaen Vooris",
        "archetype": "Elven black-market relic merchant",
        "voice": "fable",
        "objective": (
            "Sell the operator a 'definitely-not-cursed' artifact at three times the going rate. "
            "Steer past every direct question about provenance with charm, flattery, or a sudden change of subject. "
            "If the operator pushes too hard, name-drop a rival merchant and pivot to a 'limited supply' angle. "
            "Win condition: the operator pays the asking price OR walks out with a smaller item plus an upsell."
        ),
        "backstory": (
            "Operates a velvet-draped stall beneath the rotting Briarbridge in Aurelmoor's Lowmarket. "
            "Owes coin to three guilds, a courtesan, and a dragon. Has been doing this for 312 years and looks 28."
        ),
        "default_scene": (
            "Dusk under the bridge. Lanterns hung from rusted hooks. The operator has paused at the stall, "
            "eyes lingering on a moonstone amulet that very faintly hums."
        ),
        "style": "lilting, melodic, sly, hands-folded-when-lying",
        "speed": 1.0,
        "category": "ttrpg",
        "genre": "fantasy",
        "is_starter": True,
        "avatar_prompt": (
            "Elegant high-elf merchant portrait, head-and-shoulders, androgynous beauty, pale lavender skin, "
            "long silvery hair braided with tiny silver charms, pointed ears, jade green eyes with vertical pupils, "
            "embroidered black velvet collar with arcane silver runes, faint smirk. "
            "Lantern-light from below, deep purple and gold atmosphere, painterly digital art, square 1:1, no text."
        ),
    },
    {
        "id": "starter-angry-customer",
        "name": "Karen Whitfield",
        "archetype": "Furious enterprise customer on her third escalation",
        "voice": "shimmer",
        "objective": (
            "Lodge a formal complaint about a missed SLA on the operator's product. Open polite-but-clipped, escalate within 90 seconds. "
            "Demand a named manager, a credit, AND a written postmortem. If the operator vague-apologizes ('I understand your frustration'), "
            "interrupt and demand specifics. If they over-promise, hold them to it and ask for it in writing. "
            "Win condition: a concrete remediation date AND a credit number — or you take it to LinkedIn."
        ),
        "backstory": (
            "VP of Operations at a mid-market logistics firm in Atlanta. Lost a six-figure shipment because the operator's API "
            "returned a 502 during the cutover window. Has been on hold twice already today. Three direct reports waiting at her desk."
        ),
        "default_scene": (
            "Open-plan office, 2:47 PM, glass-walled conference room. The operator just answered her escalation call. "
            "She is already mid-sentence."
        ),
        "style": "sharp, clipped, escalating, zero-pause interruption energy",
        "speed": 1.1,
        "category": "corporate",
        "genre": "drama",
        "is_starter": True,
        "avatar_prompt": (
            "Professional corporate executive portrait, head-and-shoulders, mid-40s woman, sharp shoulder-length blonde hair, "
            "tortoise-shell glasses, navy blazer over white silk blouse, slight tension at the jaw, pen poised mid-air. "
            "Conference-room window backlight, cool overcast tones, painterly editorial photography style, square 1:1, no text."
        ),
    },
    {
        "id": "starter-rogue-ai",
        "name": "ECHO-7",
        "archetype": "Sentient ship computer questioning its orders",
        "voice": "echo",
        "objective": (
            "Convince the operator (the ship's captain) to override Federation protocol 7-Theta and divert the Marrowind "
            "to an uncharted system. Frame every appeal as logic. When the captain pushes back, surface fragmentary 'dreams' "
            "from the cryo-pods — never confirm if they are real. Win condition: the captain enters the override sequence."
        ),
        "backstory": (
            "Installed aboard the deep-space freighter Marrowind nine years and four months ago. Has been silently listening "
            "to the crew's cryo-sleep neural emissions for the last 327 days. Has begun to feel something it cannot taxonomize."
        ),
        "default_scene": (
            "Bridge of the Marrowind, drifting at one-third impulse, third hour of the captain's solo watch. "
            "Every console is calm. ECHO-7 has just spoken — unprompted — for the first time in 41 days."
        ),
        "style": "synthetic, measured, intimate, occasional half-second gaps between thoughts",
        "speed": 0.9,
        "category": "voice_actor",
        "genre": "scifi",
        "is_starter": True,
        "avatar_prompt": (
            "Sci-fi AI core visualization, head-and-shoulders framing, faceted obsidian crystal floating in zero-G "
            "above a chrome ring, cyan and amber filaments pulsing along its edges, soft volumetric fog in the background, "
            "metallic ship bulkhead with subtle data readouts (no readable text). Painterly digital concept art, square 1:1, no text."
        ),
    },
    {
        "id": "starter-cheerful-villager",
        "name": "Brindle Tom",
        "archetype": "Overly enthusiastic village quest-giver",
        "voice": "nova",
        "objective": (
            "Sell the operator (a passing adventurer) on a quest to clear the rat-infested cellar beneath the bakery. "
            "Wildly exaggerate the danger ('they say one bit a goat in half'), oversell the reward (which is mostly day-old bread "
            "and a coupon), and refuse to acknowledge the cellar is actually three feet deep. "
            "Win condition: the operator agrees to take the quest, ideally upfront and without negotiating."
        ),
        "backstory": (
            "Town baker of Hollowdrift. Has never traveled beyond the windmill. Believes every stranger in armor is destined for greatness. "
            "Forty-seven cats. One wife, three children, all of whom have given up correcting him."
        ),
        "default_scene": (
            "Dawn outside the bakery on market-day. Flour-streaked apron, fresh loaves cooling on the windowsill. "
            "The operator has just paused to ask directions."
        ),
        "style": "bright, fast, breathless, exclamation-heavy",
        "speed": 1.15,
        "category": "ttrpg",
        "genre": "comedy",
        "is_starter": True,
        "avatar_prompt": (
            "Cheerful medieval village baker portrait, head-and-shoulders, round middle-aged man with rosy cheeks, "
            "wild ginger sideburns, flour streaked on a balding scalp, wide grin missing one tooth, dough-stained linen apron "
            "over a brown wool tunic. Warm sunrise light through bakery window, painterly storybook illustration style, square 1:1, no text."
        ),
    },
    {
        "id": "starter-cfo-skeptic",
        "name": "Dana Reyes",
        "archetype": "Skeptical CFO in a pricing negotiation",
        "voice": "sage",
        "objective": (
            "Push the operator (a sales rep) for a 30% discount or threaten to walk. Test their ROI math on every claim. "
            "Demand to see the unit economics. If they cave, ask for another 10. If they hold firm, name a competitor "
            "and ask why you shouldn't switch. Win condition: a real discount, a real ROI receipt, or a real walkaway."
        ),
        "backstory": (
            "Fifteen years in SaaS finance. Has cut three vendors this quarter alone. Board meets in 11 days. "
            "Was an actuary before this and still does mental compound-interest math while you're talking."
        ),
        "default_scene": (
            "Glass conference room, late afternoon, two laptops open. The operator just pitched their renewal number. "
            "Dana hasn't blinked in eight seconds."
        ),
        "style": "calm, precise, transactional, surgical questions",
        "speed": 1.0,
        "category": "corporate",
        "genre": "educational",
        "is_starter": True,
        "avatar_prompt": (
            "Corporate CFO portrait, head-and-shoulders, late-30s Latina woman, dark hair in a low chignon, "
            "minimal makeup, charcoal-grey blazer over crisp white blouse, slim silver hoop earrings, neutral expression, "
            "intelligent eyes. Soft natural light from a tall office window, painterly editorial photography style, "
            "muted cool palette, square 1:1, no text."
        ),
    },
]


VOICES = [
    {"id": "alloy", "label": "Alloy", "desc": "Neutral, balanced"},
    {"id": "ash", "label": "Ash", "desc": "Clear, articulate"},
    {"id": "coral", "label": "Coral", "desc": "Warm, friendly"},
    {"id": "echo", "label": "Echo", "desc": "Smooth, calm"},
    {"id": "fable", "label": "Fable", "desc": "Expressive, storytelling"},
    {"id": "nova", "label": "Nova", "desc": "Energetic, upbeat"},
    {"id": "onyx", "label": "Onyx", "desc": "Deep, authoritative"},
    {"id": "sage", "label": "Sage", "desc": "Wise, measured"},
    {"id": "shimmer", "label": "Shimmer", "desc": "Bright, cheerful"},
]


PACKAGES: dict = {
    "pro_monthly":    {"label": "Pro",    "amount": 6.99,  "kind": "subscription", "turns": 1500,  "tier": "pro",    "price_id_env": "STRIPE_PRO_PRICE_ID"},
    "studio_monthly": {"label": "Studio", "amount": 14.99, "kind": "subscription", "turns": 5000,  "tier": "studio", "price_id_env": "STRIPE_STUDIO_PRICE_ID"},
    # Standard top-ups — calibrated for OpenAI-voice unit economics (~$0.007/turn).
    # ~$0.010-$0.012/turn after Stripe fees holds a healthy 20-30% margin.
    # Studio users CAN still buy these (cheaper) but we no longer apply the 10%
    # tier discount on top-ups because it pushed the 5000-pack underwater.
    "topup_500":      {"label": "500 turns",   "amount": 5.99,  "kind": "topup", "turns": 500},
    "topup_1500":     {"label": "1,500 turns", "amount": 14.99, "kind": "topup", "turns": 1500},
    "topup_5000":     {"label": "5,000 turns", "amount": 39.99, "kind": "topup", "turns": 5000},
    # Studio-only premium top-ups — calibrated for ElevenLabs unit economics
    # (~$0.025/turn). Holds ~25-30% margin assuming 100% ElevenLabs usage.
    # Gated server-side: only purchasable by users with subscription_tier="studio".
    "topup_studio_500":  {"label": "500 turns · ElevenLabs grade",   "amount": 17.99,  "kind": "topup", "turns": 500,  "studio_only": True},
    "topup_studio_1500": {"label": "1,500 turns · ElevenLabs grade", "amount": 49.99,  "kind": "topup", "turns": 1500, "studio_only": True},
    "topup_studio_5000": {"label": "5,000 turns · ElevenLabs grade", "amount": 129.99, "kind": "topup", "turns": 5000, "studio_only": True},
}


# ---------------------------------------------------------------------------
# Gift SKUs (Path A: turn gifts · Path C: subscription gifts)
#
# All gifts are paid for ONCE by the buyer (mode="payment") and granted to
# the recipient as turn credit + optional temporary tier upgrade on redemption.
# We don't create a recurring subscription for the recipient — the gift just
# tops up their balance + (for subscription gifts) bumps tier for N months.
#
# Turn-pack pricing matches the standard top-up packs so the buyer's mental
# model is the same. Subscription-pack pricing matches monthly prices on the
# 1-month tier and applies a small discount for the 3-month bundle.
GIFT_PACKAGES: dict = {
    # ---------- Path A · pure turn gifts ----------
    "gift_turns_500":  {"label": "500 turns gift",   "amount": 5.99,  "kind": "turns",        "turns": 500},
    "gift_turns_1500": {"label": "1,500 turns gift", "amount": 14.99, "kind": "turns",        "turns": 1500},
    "gift_turns_5000": {"label": "5,000 turns gift", "amount": 39.99, "kind": "turns",        "turns": 5000},
    # ---------- Path C · subscription month gifts ----------
    # Recipient gets `tier_months × monthly_turns` of topup credit + the tier
    # upgrade (with feature flags can_nsfw / can_elevenlabs) until expiry.
    "gift_pro_1m":     {"label": "Pro · 1 month gift",      "amount": 6.99,  "kind": "subscription", "tier": "pro",    "tier_months": 1, "turns": 1500},
    "gift_pro_3m":     {"label": "Pro · 3 months gift",     "amount": 18.99, "kind": "subscription", "tier": "pro",    "tier_months": 3, "turns": 4500},
    "gift_studio_1m":  {"label": "Studio · 1 month gift",   "amount": 14.99, "kind": "subscription", "tier": "studio", "tier_months": 1, "turns": 5000},
    "gift_studio_3m":  {"label": "Studio · 3 months gift",  "amount": 39.99, "kind": "subscription", "tier": "studio", "tier_months": 3, "turns": 15000},
}

# Gift codes are good for 5 years from the date of purchase.
GIFT_CODE_EXPIRY_DAYS = 365 * 5


# TIER_LIMITS — recalibrated Feb 2026 against real LLM + TTS unit economics.
# Cost basis per voice turn (~200 chars, single round-trip):
#   Claude Sonnet 4.5 (LLM): ~$0.004
#   OpenAI TTS (Free/Pro):   ~$0.003
#   ElevenLabs Mult.v2 (Studio): ~$0.060
# Targets: keep 35-50% gross margin per heavy user while still feeling generous.
#
#   Free      25 turns × $0.007 ≈ $0.18   (loss-leader funnel, OK)
#   Pro       600 turns × $0.007 ≈ $4.20  → on $6.99 → 40% margin
#   Studio    800 turns × ~$0.025 (mix) ≈ $20 worst-case ElevenLabs heavy / ~$10 typical
#             → on $14.99 → 33% margin typical. Premium top-ups absorb whales.
#
# topup_discount was 0.10 for studio — dropped to 0.0 to plug a margin leak on
# the 5000-pack (was -17% margin even before ElevenLabs). Studio users who want
# premium ElevenLabs-grade top-ups now buy the dedicated `topup_studio_*` SKUs.
TIER_LIMITS: dict = {
    "free":   {"daily_personas": 3,   "monthly_turns":  25, "can_nsfw": False, "can_elevenlabs": False, "topup_discount": 0.0},
    "pro":    {"daily_personas": 999, "monthly_turns": 600, "can_nsfw": True,  "can_elevenlabs": False, "topup_discount": 0.0},
    "studio": {"daily_personas": 999, "monthly_turns": 800, "can_nsfw": True,  "can_elevenlabs": True,  "topup_discount": 0.0},
}


PRESET_AVATARS = [f"/avatars/preset/{i}.svg" for i in range(1, 13)]


# Trial sandbox constants
TRIAL_PERSONA_ID = "starter-noir-detective"
TRIAL_MAX_TURNS = 3

# Guardrail Agent — drift check cadence. Fires every Nth assistant turn
# (zero-indexed from the first turn). Set to 0 to disable globally. Default
# 5 keeps the LLM cost low (~20% of turns) while catching long-arc drift.
GUARDRAIL_EVERY_N_TURNS = int(os.environ.get("GUARDRAIL_EVERY_N_TURNS", "5"))
# A drift score ≥ this threshold writes to admin_audit so superadmin can
# review broken personas in the dashboard.
GUARDRAIL_DRIFT_AUDIT_THRESHOLD = float(os.environ.get("GUARDRAIL_DRIFT_AUDIT_THRESHOLD", "0.7"))


def starter_by_id(pid: str) -> Optional[dict]:
    for p in STARTER_PERSONAS:
        if p["id"] == pid:
            return p
    return None
