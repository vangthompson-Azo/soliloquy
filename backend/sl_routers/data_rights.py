"""CCPA / GDPR data-rights endpoints.

Three operations, all gated by the operator's authenticated session:

- `POST /account/data-export` — returns a JSON dump of every personal record we
  hold (user doc, personas, sessions, messages, red flags, daily-rewards,
  subscription state). Designed to satisfy CCPA "right to know" and GDPR
  Article 15 / Article 20 (portability) in one shot.

- `POST /account/delete` — soft-deletes the account. Sets `deletion_requested_at`
  and `banned=true` so the user can't log back in, then queues a hard-delete
  for 30 days later (purge cleared on lifespan tick — see sl_routers/auth.py
  for the maintenance task hook). Stripe transaction records + flagged abuse
  evidence are retained per the privacy policy.

- `POST /account/privacy-prefs` — toggles optional processing: marketing
  emails, 12h-absence notifications, and product-analytics opt-out. Stored on
  `users.privacy_prefs` and respected by every other module that reads it.
"""
from __future__ import annotations
import json
import io
import uuid
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Body
from fastapi.responses import StreamingResponse

from sl_core import db, logger, now_iso, get_current_user


router = APIRouter(tags=["data-rights"])


@router.get("/account/data-export")
async def data_export(user: dict = Depends(get_current_user)):
    """Stream a JSON archive of every personal record tied to this account.

    Idempotent. Safe to call repeatedly. Excludes server-side secrets
    (password hash, Stripe customer secret), referral codes belonging to OTHER
    users, and abuse-review evidence kept for other accounts.
    """
    uid = user["id"]

    # Strip secrets from the user doc before exporting.
    safe_user = {k: v for k, v in user.items() if k not in {"password_hash", "_id"}}

    personas = await db.personas.find({"user_id": uid}, {"_id": 0}).to_list(2000)
    sessions = await db.sessions.find({"user_id": uid}, {"_id": 0}).to_list(2000)
    messages = await db.messages.find({"user_id": uid}, {"_id": 0}).to_list(20000)
    # Some message docs are keyed on session, not user — fetch by session id too.
    session_ids = [s.get("id") for s in sessions if s.get("id")]
    if session_ids:
        extra_msgs = await db.messages.find(
            {"session_id": {"$in": session_ids}}, {"_id": 0}
        ).to_list(40000)
        # Dedup
        seen = {m.get("id") for m in messages}
        for m in extra_msgs:
            if m.get("id") not in seen:
                messages.append(m)
                seen.add(m.get("id"))
    red_flags = await db.red_flags.find({"user_id": uid}, {"_id": 0}).to_list(500)
    rewards = await db.daily_rewards.find({"user_id": uid}, {"_id": 0}).to_list(500) if "daily_rewards" in await db.list_collection_names() else []

    archive = {
        "schema_version": 1,
        "exported_at": now_iso(),
        "user_id": uid,
        "user_email": user.get("email"),
        "user": safe_user,
        "personas": personas,
        "sessions": sessions,
        "messages": messages,
        "red_flags": red_flags,
        "daily_rewards": rewards,
        "_notes": (
            "This file contains every personal record Soliloquy holds about your account "
            "EXCEPT (a) Stripe transaction records (retained 7 years for tax compliance, "
            "available via Stripe's customer portal) and (b) password hash. "
            "Generated under CCPA right-to-know / GDPR Article 15 + 20."
        ),
    }
    payload = json.dumps(archive, default=str, indent=2)
    buf = io.BytesIO(payload.encode("utf-8"))
    filename = f"soliloquy-data-export-{uid}-{now_iso()[:10]}.json"
    return StreamingResponse(
        buf,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/account/delete")
async def delete_account(body: dict = Body(default_factory=dict), user: dict = Depends(get_current_user)):
    """Soft-delete the account. Hard-purges in 30 days unless cancelled.

    Body:
      { "confirm": "DELETE", "reason": "<optional free-text>" }

    The confirm string MUST be the literal "DELETE" to prevent fat-fingered
    button clicks from nuking the operator. The 30-day grace window lets a
    user undo by emailing support before the purge fires.
    """
    if (body.get("confirm") or "").strip() != "DELETE":
        raise HTTPException(
            status_code=400,
            detail="Confirmation required. POST body must include {\"confirm\": \"DELETE\"}.",
        )
    if user.get("role") in ("admin", "superadmin"):
        raise HTTPException(
            status_code=400,
            detail="Admin / superadmin accounts cannot self-delete. Demote yourself first or email support@trysoliloquy.com.",
        )

    now = now_iso()
    purge_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    reason = (body.get("reason") or "").strip()[:1000]
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {
            "deletion_requested_at": now,
            "deletion_purge_at": purge_at,
            "deletion_reason": reason or None,
            "banned": True,
            "banned_at": now,
            "banned_reason": "User-requested account deletion (30-day grace).",
            "banned_by": "self-delete",
        }},
    )
    # Insert an audit row for traceability — survives the user delete.
    try:
        await db.admin_audit.insert_one({
            "id": str(uuid.uuid4()),
            "ts": now,
            "actor": "self",
            "actor_email": user.get("email"),
            "action": "self_delete_account",
            "target_user_id": user["id"],
            "metadata": {"purge_at": purge_at, "reason": reason or None},
        })
    except Exception:
        logger.exception("[data-rights] could not write audit row for self-delete")

    return {
        "ok": True,
        "deletion_requested_at": now,
        "purge_at": purge_at,
        "message": "Account scheduled for permanent deletion in 30 days. Email support@trysoliloquy.com to cancel before then.",
    }


@router.post("/account/privacy-prefs")
async def update_privacy_prefs(body: dict, user: dict = Depends(get_current_user)):
    """Toggle optional processing flags. Body keys (all optional booleans):

      analytics_opt_out — when True, this user's events are not counted in
                          aggregate product metrics
      marketing_emails — when False, weekly digest + promotional emails are
                          suppressed (transactional emails still fire)
      absence_notifications — when False, the 12-hour absence ping system
                          will not contact this user
    """
    keys = {"analytics_opt_out", "marketing_emails", "absence_notifications"}
    prefs = user.get("privacy_prefs") or {}
    for k in keys:
        if k in body:
            prefs[k] = bool(body[k])
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"privacy_prefs": prefs}},
    )
    return {"ok": True, "privacy_prefs": prefs}


@router.get("/account/privacy-prefs")
async def read_privacy_prefs(user: dict = Depends(get_current_user)):
    """Returns the current opt-out / opt-in flags with defaults filled in."""
    prefs = user.get("privacy_prefs") or {}
    return {
        "privacy_prefs": {
            # Defaults: tracking analytics is OK (legitimate-interest under GDPR),
            # marketing emails default to ON (user opted in at signup), absence
            # notifications default to ON (Pro feature, opt-out per user).
            "analytics_opt_out": bool(prefs.get("analytics_opt_out", False)),
            "marketing_emails": bool(prefs.get("marketing_emails", True)),
            "absence_notifications": bool(prefs.get("absence_notifications", True)),
        },
    }
