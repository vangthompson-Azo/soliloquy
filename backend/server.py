"""Soliloquy AI — slim FastAPI entry. All routes live in `sl_routers/`."""
import os
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware

from sl_core import db, logger, mongo_client
from sl_routers import api
from sl_services import build_system_prompt, _split_meta_and_text, synthesize
from sl_avatar_storage import UPLOADS_DIR
from sl_absence_scheduler import run_absence_scheduler


# ---------- Discord bot bridge (used inside lifespan) ----------
async def _consume_link_code(code: str, discord_user_id: str) -> Optional[str]:
    rec = await db.discord_link_codes.find_one({"code": code.upper().strip()})
    if not rec:
        return None
    try:
        if datetime.fromisoformat(rec["expires_at"]) < datetime.now(timezone.utc):
            await db.discord_link_codes.delete_one({"code": rec["code"]})
            return None
    except Exception:
        return None
    user_id = rec["user_id"]
    await db.users.update_one({"id": user_id}, {"$set": {"discord_id": discord_user_id}})
    await db.discord_link_codes.delete_one({"code": rec["code"]})
    return user_id


async def _lookup_user_by_discord(discord_user_id: str) -> Optional[dict]:
    return await db.users.find_one({"discord_id": discord_user_id}, {"_id": 0})


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Modern startup/shutdown handler (replaces deprecated @app.on_event).

    Boot order:
      1. Best-effort warm the Stripe referral coupon so the first referred
         checkout doesn't pay the look-up cost.
      2. Best-effort spin up the Discord bot (never blocks API startup).
    Shutdown:
      Close the Mongo client cleanly.
    """
    # --- startup ---
    try:
        from sl_routers.billing import ensure_referral_coupon
        coupon_id = ensure_referral_coupon()
        if coupon_id:
            logger.info("[stripe] referral coupon ready: %s", coupon_id)
    except Exception:
        logger.exception("[stripe] could not warm referral coupon (non-fatal)")

    # Idempotent superadmin promotion. If a user with SUPERADMIN_EMAIL already
    # exists, mark them. If not, log a warning — they'll sign up normally and
    # the next backend restart will promote them.
    try:
        from sl_core import SUPERADMIN_EMAIL
        if SUPERADMIN_EMAIL:
            existing = await db.users.find_one({"email": SUPERADMIN_EMAIL}, {"id": 1, "role": 1})
            if not existing:
                logger.warning("[admin] SUPERADMIN_EMAIL=%s is set but no matching user yet — will promote on next boot after signup", SUPERADMIN_EMAIL)
            elif existing.get("role") != "superadmin":
                await db.users.update_one(
                    {"id": existing["id"]},
                    {"$set": {"role": "superadmin", "banned": False}},
                )
                logger.info("[admin] promoted %s to superadmin", SUPERADMIN_EMAIL)
            else:
                logger.info("[admin] superadmin already in place: %s", SUPERADMIN_EMAIL)
    except Exception:
        logger.exception("[admin] superadmin promotion crashed (non-fatal)")

    try:
        from discord_bot import start_discord_bot
        from sl_core import EMERGENT_LLM_KEY
        start_discord_bot(
            db=db,
            build_system_prompt=build_system_prompt,
            split_meta=_split_meta_and_text,
            synthesize=synthesize,
            emergent_llm_key=EMERGENT_LLM_KEY,
            link_lookup=_lookup_user_by_discord,
            link_consume=_consume_link_code,
        )
    except Exception:
        logger.exception("[discord] Failed to start bot — continuing without it")

    # 12-hour absence nudge scheduler. Fire-and-forget background task that
    # checks for inactive users hourly and sends a "Where are you?" email
    # signed by their top persona. Cancelled cleanly on shutdown.
    absence_task = None
    try:
        absence_task = asyncio.create_task(run_absence_scheduler())
        logger.info("[absence] scheduler started")
    except Exception:
        logger.exception("[absence] failed to start scheduler (non-fatal)")

    # Emergent object storage — one-shot init for chat attachments + generated
    # documents. Failures are non-fatal at boot; the documents router re-tries
    # on first use. We do this in a thread because the underlying call is sync.
    try:
        from sl_object_storage import init_storage
        await asyncio.to_thread(init_storage)
        logger.info("[objstore] initialized")
    except Exception:
        logger.exception("[objstore] init failed at startup — will retry on first use")

    # Ambient music (Phase 3) — one-shot seed of the CC0 starter catalog.
    # Idempotent: only inserts when the music_tracks collection is empty, so
    # operator curation is never overwritten.
    try:
        from sl_music_seed import seed_music_tracks_if_empty
        inserted = await seed_music_tracks_if_empty(db)
        if inserted:
            logger.info("[music] seeded %d starter ambient tracks", inserted)
    except Exception:
        logger.exception("[music] seed failed (non-fatal)")

    # Resend deliverability sanity check. If RESEND_FROM_EMAIL is still pointed
    # at Resend's sandbox domain (onboarding@resend.dev), Resend will silently
    # drop every email going to anyone OTHER than the API-key owner. This is the
    # #1 footgun for our gift / verification / digest flows. Emit a loud WARN at
    # boot so the operator sees it in supervisor logs immediately.
    try:
        from sl_core import RESEND_API_KEY, RESEND_FROM_EMAIL
        if RESEND_API_KEY and "resend.dev" in (RESEND_FROM_EMAIL or "").lower():
            logger.warning(
                "[email] RESEND_FROM_EMAIL is using the sandbox domain (%s). "
                "Resend will ONLY deliver to the API-key owner. Verify your "
                "domain at https://resend.com/domains and set "
                "RESEND_FROM_EMAIL=Soliloquy <noreply@yourdomain.com>",
                RESEND_FROM_EMAIL,
            )
        elif not RESEND_API_KEY:
            logger.warning("[email] RESEND_API_KEY is not set — all transactional emails are no-ops")
        else:
            logger.info("[email] Resend configured: from=%s", RESEND_FROM_EMAIL)
    except Exception:
        logger.exception("[email] resend config check crashed (non-fatal)")

    yield

    # --- shutdown ---
    if absence_task is not None:
        absence_task.cancel()
        try:
            await absence_task
        except (asyncio.CancelledError, Exception):
            pass
    try:
        mongo_client.close()
    except Exception:
        logger.exception("[mongo] shutdown close failed (non-fatal)")


app = FastAPI(title="Soliloquy AI", lifespan=lifespan)


@app.get("/")
async def root():
    return {"service": "Soliloquy AI", "status": "ok"}


app.include_router(api)

# Serve materialised avatar PNGs that the frontend references via
# /api/uploads/avatars/<file>. Files are written by sl_avatar_storage.
app.mount("/api/uploads/avatars", StaticFiles(directory=str(UPLOADS_DIR)), name="avatar-uploads")


# ---------- CORS ----------
_cors_raw = os.environ.get("CORS_ORIGINS", "")
_cors_origins = [o.strip() for o in _cors_raw.split(",") if o.strip() and o.strip() != "*"]
if not _cors_origins:
    # Fail-safe: never combine wildcard with allow_credentials (browsers reject it).
    _cors_origins = ["https://adaptive-dialogue.preview.emergentagent.com"]

# In production, drop any localhost / 127.0.0.1 origins from the allow-list.
# We honour them only when APP_ENV explicitly opts into dev/local. Cookies
# are cross-site-Secure — an attacker phishing a user onto localhost isn't a
# realistic attack, but the audit flagged it and there's no reason to keep
# a dev-only origin in the prod allow-list. (SEC audit 2026-02-26.)
_app_env = (os.environ.get("APP_ENV") or os.environ.get("ENV") or "").lower()
if _app_env not in ("dev", "development", "local"):
    _cors_origins = [
        o for o in _cors_origins
        if "localhost" not in o and "127.0.0.1" not in o
    ]
    if not _cors_origins:
        _cors_origins = ["https://adaptive-dialogue.preview.emergentagent.com"]

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=_cors_origins,
    allow_origin_regex=r"https://([a-z0-9-]+\.)?trysoliloquy\.com$",
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Cookie", "X-Requested-With"],
)


# ---------- Backward-compat re-exports (used by tests + discord_bot) ----------
from sl_services import _clean_for_tts  # noqa: E402,F401  (test_tts_clean imports this)
