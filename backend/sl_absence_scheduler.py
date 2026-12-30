"""12-hour absence nudge — background scheduler.

Once an hour, scan for users who:
  - have at least one session (i.e. they've used the cockpit before)
  - whose most-recent session went quiet ≥12 hours ago
  - haven't been nudged in the last 7 days
  - haven't unsubscribed from non-essential emails
  - aren't banned

For each candidate, find their "top persona" (the persona attached to their
most-recently-active session) and fire a short "Where are you?" email signed
by that persona via Resend.

Rate limits:
  - At most 1 nudge per user per 7 days (tracked on `users.absence_nudged_at`)
  - Iteration sleeps for `ABSENCE_NUDGE_INTERVAL_SECONDS` (default 3600)
  - Per-cycle batch capped at `ABSENCE_NUDGE_BATCH_LIMIT` to avoid Resend
    rate-limit floods on the first deploy after a long downtime.

Safe defaults: cancellation-clean, exception-isolated, opt-out-aware.
"""
from __future__ import annotations
import asyncio
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from sl_core import db, logger, now_iso
from sl_services import send_absence_nudge_email


ABSENCE_NUDGE_ENABLED = (os.environ.get("ABSENCE_NUDGE_ENABLED", "true").lower() != "false")
ABSENCE_NUDGE_INTERVAL_SECONDS = int(os.environ.get("ABSENCE_NUDGE_INTERVAL_SECONDS", "3600"))
ABSENCE_NUDGE_THRESHOLD_HOURS = int(os.environ.get("ABSENCE_NUDGE_THRESHOLD_HOURS", "12"))
# Stop nudging users who haven't been seen in two weeks — they're probably
# gone for good and Resend will start treating us as a spammer.
ABSENCE_NUDGE_MAX_DAYS = int(os.environ.get("ABSENCE_NUDGE_MAX_DAYS", "14"))
ABSENCE_NUDGE_COOLDOWN_DAYS = int(os.environ.get("ABSENCE_NUDGE_COOLDOWN_DAYS", "7"))
ABSENCE_NUDGE_BATCH_LIMIT = int(os.environ.get("ABSENCE_NUDGE_BATCH_LIMIT", "50"))


async def _find_top_persona(user_id: str) -> Optional[dict]:
    """Return the persona snapshot from the user's most-recently-active session.
    None if they've never started a session."""
    sess = await db.sessions.find_one(
        {"user_id": user_id},
        {"_id": 0, "persona_snapshot": 1, "last_active": 1},
        sort=[("last_active", -1)],
    )
    if not sess:
        return None
    snap = sess.get("persona_snapshot") or {}
    return snap if snap else None


async def _scan_and_nudge() -> dict:
    """One scan cycle. Returns simple counters for logging/tests."""
    now = datetime.now(timezone.utc)
    threshold = (now - timedelta(hours=ABSENCE_NUDGE_THRESHOLD_HOURS)).isoformat()
    floor = (now - timedelta(days=ABSENCE_NUDGE_MAX_DAYS)).isoformat()
    cooldown_floor = (now - timedelta(days=ABSENCE_NUDGE_COOLDOWN_DAYS)).isoformat()

    # Aggregate: most-recent session per user. We use sessions.last_active as
    # the source of truth because it's bumped on every turn (see sl_routers/
    # sessions.py). Users without any session never qualify.
    pipeline = [
        {"$sort": {"last_active": -1}},
        {"$group": {
            "_id": "$user_id",
            "last_active": {"$first": "$last_active"},
            "persona_snapshot": {"$first": "$persona_snapshot"},
        }},
        {"$match": {
            "last_active": {"$lt": threshold, "$gte": floor},
        }},
        {"$limit": ABSENCE_NUDGE_BATCH_LIMIT * 4},  # over-fetch; user-side filter trims
    ]
    sent = 0
    skipped_optout = 0
    skipped_cooldown = 0
    skipped_banned = 0
    skipped_unverified = 0
    failed = 0

    async for row in db.sessions.aggregate(pipeline):
        if sent >= ABSENCE_NUDGE_BATCH_LIMIT:
            break
        user_id = row["_id"]
        last_active = row.get("last_active")
        persona = row.get("persona_snapshot") or {}
        if not user_id or not persona:
            continue
        user = await db.users.find_one(
            {"id": user_id},
            {"_id": 0, "id": 1, "email": 1, "display_name": 1, "banned": 1,
             "digest_unsubscribed": 1, "absence_nudged_at": 1,
             "email_verified": 1},
        )
        if not user:
            continue
        if user.get("banned"):
            skipped_banned += 1
            continue
        if user.get("digest_unsubscribed"):
            skipped_optout += 1
            continue
        # Only nudge verified accounts so we don't double-up with the verify-email reminder.
        if user.get("email_verified") is False:
            skipped_unverified += 1
            continue
        last_nudge = user.get("absence_nudged_at") or ""
        if last_nudge and last_nudge >= cooldown_floor:
            skipped_cooldown += 1
            continue

        try:
            hours_away = max(
                ABSENCE_NUDGE_THRESHOLD_HOURS,
                int((now - datetime.fromisoformat(last_active.replace("Z", "+00:00"))
                     ).total_seconds() // 3600),
            )
        except Exception:
            hours_away = ABSENCE_NUDGE_THRESHOLD_HOURS

        # Stamp BEFORE sending so a Resend hiccup doesn't cause a retry storm.
        await db.users.update_one(
            {"id": user_id},
            {"$set": {"absence_nudged_at": now_iso()}},
        )
        ok, msg = await send_absence_nudge_email(user, persona, hours_away)
        if ok:
            sent += 1
        else:
            failed += 1
            logger.info("[absence] skip user=%s reason=%s", user_id, msg)

    counters = {
        "sent": sent,
        "skipped_cooldown": skipped_cooldown,
        "skipped_optout": skipped_optout,
        "skipped_banned": skipped_banned,
        "skipped_unverified": skipped_unverified,
        "failed": failed,
    }
    if sent or failed:
        logger.info("[absence] cycle complete %s", counters)
    return counters


async def run_absence_scheduler():
    """Long-running task started from the lifespan handler. Cancellation-safe."""
    if not ABSENCE_NUDGE_ENABLED:
        logger.info("[absence] scheduler disabled via env")
        return
    # Stagger the first run so a hot reload doesn't immediately fire a batch.
    await asyncio.sleep(min(120, ABSENCE_NUDGE_INTERVAL_SECONDS))
    while True:
        try:
            await _scan_and_nudge()
        except asyncio.CancelledError:
            logger.info("[absence] scheduler cancelled — clean shutdown")
            raise
        except Exception:
            logger.exception("[absence] scan crashed (next cycle in %ss)", ABSENCE_NUDGE_INTERVAL_SECONDS)
        await asyncio.sleep(ABSENCE_NUDGE_INTERVAL_SECONDS)


__all__ = ["run_absence_scheduler", "_scan_and_nudge"]
