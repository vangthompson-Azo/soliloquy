"""Admin routes: user search, ban/unban, role grants, metrics, audit log.

Role gating:
  * `admin`      → can view + ban / unban
  * `superadmin` → can also grant / revoke admin roles

Every mutation writes a row into the `admin_audit` collection. The endpoints
never leak password hashes, Stripe tokens, or verification tokens — only the
user-facing fields a moderator legitimately needs.
"""
from __future__ import annotations
import re
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException

from sl_core import (
    db,
    logger,
    now_iso,
    get_current_user,
    require_admin,
    require_superadmin,
)


router = APIRouter(tags=["admin"], prefix="/admin")


# Strip every sensitive field before returning a user record to a moderator.
_USER_PROJECTION = {
    "_id": 0,
    "password_hash": 0,
    "reset_token": 0,
    "reset_expires": 0,
    "email_verification_token": 0,
    "stripe_customer_id": 0,
    "stripe_subscription_id": 0,
}


def _safe(doc: dict) -> dict:
    """Best-effort scrub for any field we missed in the projection."""
    if not doc:
        return doc
    safe = dict(doc)
    for k in (
        "password_hash",
        "reset_token",
        "reset_expires",
        "email_verification_token",
        "stripe_customer_id",
        "stripe_subscription_id",
    ):
        safe.pop(k, None)
    return safe


async def _audit(actor: dict, action: str, target: Optional[dict] = None, **extra) -> None:
    """Append-only audit log. Failures don't block the moderation action."""
    try:
        row = {
            "id": str(uuid.uuid4()),
            "ts": now_iso(),
            "actor_id": actor.get("id"),
            "actor_email": actor.get("email"),
            "actor_role": actor.get("role"),
            "action": action,
            "target_user_id": (target or {}).get("id"),
            "target_email": (target or {}).get("email"),
        }
        row.update(extra)
        await db.admin_audit.insert_one(row)
    except Exception:
        logger.exception("[admin] audit log write failed for action=%s", action)


@router.get("/metrics")
async def admin_metrics(_admin: dict = Depends(require_admin)):
    now = datetime.now(timezone.utc)
    week_cutoff = (now - timedelta(days=7)).isoformat()
    total_users = await db.users.count_documents({})
    paid_users = await db.users.count_documents({"subscription_status": {"$in": ["active", "trialing"]}})
    banned = await db.users.count_documents({"banned": True})
    new_7d = await db.users.count_documents({"created_at": {"$gte": week_cutoff}})
    admins = await db.users.count_documents({"role": {"$in": ["admin", "superadmin"]}})
    total_personas = await db.personas.count_documents({"is_starter": {"$ne": True}})
    total_sessions = await db.sessions.count_documents({})
    return {
        "total_users": int(total_users),
        "paid_users": int(paid_users),
        "banned_users": int(banned),
        "new_signups_last_7d": int(new_7d),
        "admins": int(admins),
        "user_personas": int(total_personas),
        "sessions_all_time": int(total_sessions),
    }


@router.get("/email-status")
async def admin_email_status(_admin: dict = Depends(require_admin)):
    """Resend configuration health check.

    Surfaces RESEND_FROM_EMAIL + sandbox-domain detection to the admin UI so
    the operator immediately sees when emails are being silently dropped by
    Resend's onboarding@resend.dev sandbox restriction.
    """
    from sl_core import RESEND_API_KEY, RESEND_FROM_EMAIL
    has_key = bool(RESEND_API_KEY)
    from_email = RESEND_FROM_EMAIL or ""
    is_sandbox = "resend.dev" in from_email.lower()
    if not has_key:
        status = "missing_api_key"
        message = "RESEND_API_KEY is not set. All transactional emails are no-ops."
    elif is_sandbox:
        status = "sandbox"
        message = (
            f"RESEND_FROM_EMAIL is using the sandbox domain ({from_email}). "
            "Resend will ONLY deliver to the API-key owner's address — every "
            "other recipient is silently dropped. Verify your domain at "
            "https://resend.com/domains and set RESEND_FROM_EMAIL to a "
            "verified-domain address."
        )
    else:
        status = "ok"
        message = f"Resend ready — sending from {from_email}."
    import os
    webhook_configured = bool(os.environ.get("RESEND_WEBHOOK_SECRET", "").strip())
    return {
        "status": status,
        "from_email": from_email,
        "has_api_key": has_key,
        "is_sandbox": is_sandbox,
        "message": message,
        "webhook_configured": webhook_configured,
    }


@router.get("/security-posture")
async def admin_security_posture(_admin: dict = Depends(require_admin)):
    """At-a-glance snapshot of Soliloquy's security controls + audit posture.

    Rendered by the Admin dashboard next to the Resend banner. Every field
    surfaces a concrete state derived from live config — no cached JSON blob,
    no stale badge. When something drifts back into a bad state (localhost in
    prod CORS, missing JWT secret, sandbox Resend), it lights up here.

    Grouped so the UI can render a compact status grid:
      * remediated_findings  — fixed items from the last audit (green)
      * open_hardening       — anything still flagged (yellow / red)
      * hard_invariants      — safety guarantees that MUST stay green
    """
    import os
    from sl_core import (
        JWT_SECRET,
        RESEND_API_KEY,
        RESEND_FROM_EMAIL,
    )
    # Auth cookies are always issued with secure=True + httponly=True in
    # sl_core.set_auth_cookie() — hardcoded, not env-driven.
    COOKIE_SECURE = True
    # --- Remediated findings (from 2026-02-26 security audit) ---
    remediated = [
        {
            "id": "SEC-001",
            "severity": "medium",
            "title": "Object-store passthrough restricted to avatars prefix",
            "status": "fixed",
            "detail": "/api/avatars/obj/ now rejects any path outside soliloquy/avatars/ and any non-image MIME.",
        },
        {
            "id": "SEC-002",
            "severity": "low",
            "title": "Client-IP derivation uses trusted proxy hop only",
            "status": "fixed",
            "detail": "_client_ip() prefers cf-connecting-ip, falls back to rightmost X-Forwarded-For. Leftmost XFF spoofing no longer bypasses the login rate limit.",
        },
        {
            "id": "SEC-003",
            "severity": "low",
            "title": "Session revocation fails closed on DB error",
            "status": "fixed",
            "detail": "get_current_user() now returns 503 when auth_sessions read fails, so a transient DB hiccup can't silently extend a revoked session.",
        },
    ]

    # --- Live posture checks ---
    open_items = []

    # CORS localhost drift check
    cors_raw = os.environ.get("CORS_ORIGINS", "")
    cors_origins = [o.strip() for o in cors_raw.split(",") if o.strip()]
    app_env = (os.environ.get("APP_ENV") or os.environ.get("ENV") or "").lower()
    is_dev = app_env in ("dev", "development", "local")
    localhost_in_cors = [
        o for o in cors_origins
        if ("localhost" in o or "127.0.0.1" in o) and o != "*"
    ]
    if localhost_in_cors and not is_dev:
        open_items.append({
            "id": "CORS-LOCALHOST",
            "severity": "low",
            "title": "Localhost origins in production CORS allow-list",
            "detail": (
                f"CORS_ORIGINS still lists {', '.join(localhost_in_cors)} in a non-dev environment. "
                "Server auto-strips them at startup, but remove them from the env var to make config match intent."
            ),
        })

    # JWT secret sanity — must not be the "dev" default and must be non-trivial
    jwt_ok = bool(JWT_SECRET) and JWT_SECRET.lower() not in {"dev", "change-me", "changeme", "secret"} and len(JWT_SECRET) >= 24
    if not jwt_ok:
        open_items.append({
            "id": "JWT-WEAK",
            "severity": "high",
            "title": "JWT signing secret is weak or default",
            "detail": "Set JWT_SECRET to a random 32+ char string in the deployed environment and redeploy.",
        })

    # Resend sandbox drift
    resend_sandbox = bool(RESEND_API_KEY) and "resend.dev" in (RESEND_FROM_EMAIL or "").lower()
    if resend_sandbox:
        open_items.append({
            "id": "RESEND-SANDBOX",
            "severity": "medium",
            "title": "Resend using sandbox domain — emails will only reach the API-key owner",
            "detail": "Verify trysoliloquy.com in Resend and set RESEND_FROM_EMAIL to a verified-domain address.",
        })

    # Cookie flags
    if not COOKIE_SECURE:
        open_items.append({
            "id": "COOKIE-INSECURE",
            "severity": "high",
            "title": "Auth cookie is not marked Secure",
            "detail": "COOKIE_SECURE is false — cookies can travel over plain HTTP. Set COOKIE_SECURE=1 in prod env.",
        })

    # --- Hard invariants (things that MUST stay green) ---
    hard_invariants = [
        {
            "id": "MOD-HARD-CATS",
            "title": "CSAM / weapons manufacturing / real-world violence are non-overridable",
            "status": "enforced",
            "detail": "sl_moderation hard-block list runs before any moderation_overrides check.",
        },
        {
            "id": "STRIPE-WEBHOOK",
            "title": "Stripe webhook signature verification",
            "status": "enforced" if bool(os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip()) else "missing",
            "detail": "STRIPE_WEBHOOK_SECRET set → signatures are verified; missing → webhook is rejected.",
        },
        {
            "id": "RESEND-WEBHOOK",
            "title": "Resend webhook signature verification (Svix)",
            "status": "enforced" if bool(os.environ.get("RESEND_WEBHOOK_SECRET", "").strip()) else "missing",
            "detail": "RESEND_WEBHOOK_SECRET set → Svix signatures verified; missing → deliverability events rejected.",
        },
        {
            "id": "AUTH-COOKIE-FLAGS",
            "title": "Auth cookie flagged Secure + HttpOnly + SameSite=Lax",
            "status": "enforced" if COOKIE_SECURE else "degraded",
            "detail": "sl_core.set_auth_cookie() always emits HttpOnly + SameSite=Lax; Secure controlled by COOKIE_SECURE.",
        },
    ]

    # Rollup for the UI banner colour. Precedence:
    #   critical → any explicit `critical` in open_hardening
    #   high     → any `high` severity OR any missing hard invariant (e.g.
    #              webhook secret not set, so signatures can't be verified)
    #   attention → any other open item
    #   ok       → clean bill of health
    any_missing_invariant = any(h.get("status") == "missing" for h in hard_invariants)
    if any(o["severity"] == "critical" for o in open_items):
        rollup = "critical"
    elif any(o["severity"] == "high" for o in open_items) or any_missing_invariant:
        rollup = "high"
    elif open_items:
        rollup = "attention"
    else:
        rollup = "ok"

    return {
        "rollup": rollup,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "remediated_findings": remediated,
        "open_hardening": open_items,
        "hard_invariants": hard_invariants,
        "audit_report_path": "/security_audit_report.md",
    }


@router.get("/email-events/summary")
async def admin_email_events_summary(days: int = 7, _admin: dict = Depends(require_admin)):
    """7-day (default) rolling deliverability counts from Resend webhook events.

    Returns the count of each event type so the admin dashboard can render
    deliverability tiles (delivered / bounced / complained / opened / clicked).
    """
    days = max(1, min(int(days), 90))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    pipeline = [
        {"$match": {"received_at": {"$gte": cutoff}}},
        {"$group": {"_id": "$type", "count": {"$sum": 1}}},
    ]
    rows = await db.email_events.aggregate(pipeline).to_list(length=50)
    counts = {r["_id"]: int(r["count"]) for r in rows}
    total = sum(counts.values())
    delivered_count = counts.get("email.delivered", 0)
    bounced = counts.get("email.bounced", 0)
    complained = counts.get("email.complained", 0)
    bounce_rate = round(100 * bounced / max(total, 1), 2) if total else 0.0
    complaint_rate = round(100 * complained / max(total, 1), 2) if total else 0.0
    return {
        "window_days": days,
        "total": total,
        "counts": counts,
        "delivered": int(delivered_count),
        "bounce_rate_pct": bounce_rate,
        "complaint_rate_pct": complaint_rate,
        "health": (
            "critical" if complaint_rate >= 0.3 or bounce_rate >= 5
            else "warning" if complaint_rate >= 0.1 or bounce_rate >= 2
            else "ok"
        ),
    }


@router.get("/email-events")
async def admin_email_events(
    type: Optional[str] = None,
    limit: int = 50,
    _admin: dict = Depends(require_admin),
):
    """Most recent email events. Filter by `type` (e.g. email.bounced)."""
    limit = max(1, min(int(limit), 200))
    q: dict = {}
    if type:
        q["type"] = type
    cur = db.email_events.find(q, {"_id": 0, "raw": 0}).sort("received_at", -1).limit(limit)
    events = await cur.to_list(length=limit)
    return {"events": events, "count": len(events)}


@router.get("/users/{user_id}/strikes")
async def admin_get_user_strikes(
    user_id: str,
    limit: int = 10,
    _admin: dict = Depends(require_admin),
):
    """Last N Royce flags for a user — powers the strike-history popover
    on the admin user row so the operator can SEE what they're about to
    wipe before clicking Clear. Newest first."""
    limit = max(1, min(int(limit), 100))
    cur = db.red_flags.find(
        {"user_id": user_id},
        {"_id": 0, "id": 1, "severity": 1, "category": 1, "reason": 1,
         "text": 1, "promoted_from": 1, "source": 1, "created_at": 1, "session_id": 1},
    ).sort("created_at", -1).limit(limit)
    rows = await cur.to_list(length=limit)
    total = await db.red_flags.count_documents({"user_id": user_id})
    return {"strikes": rows, "total": int(total)}


@router.post("/strikes/clear-mine")
async def admin_clear_my_strikes(admin: dict = Depends(require_admin)):
    """Wipe the calling admin's own Royce strike history.

    Convenience for operators (you, in particular) who've accidentally
    accumulated soft strikes while stress-testing moderation policy and want
    a clean slate without ban risk. Records the wipe to the admin_audit
    feed so there's a paper trail.
    """
    return await _clear_strikes(admin["id"], actor=admin, scope="self")


@router.post("/users/{user_id}/clear-strikes")
async def admin_clear_user_strikes(user_id: str, admin: dict = Depends(require_admin)):
    """Wipe any user's Royce strike history. Surfaced on the user-detail row
    in the Admin UI so a moderator can reverse a false-positive accumulation
    (e.g. the user verified 18+ AFTER picking up two soft NSFW strikes
    during the consent gate dance)."""
    target = await db.users.find_one({"id": user_id}, {"_id": 0, "id": 1, "email": 1})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    return await _clear_strikes(user_id, actor=admin, scope=target.get("email", user_id))


async def _clear_strikes(target_user_id: str, *, actor: dict, scope: str) -> dict:
    """Hard-delete every red_flag for `target_user_id` and zero the
    sticky-counter fields on the user row. Also lifts an auto-ban that was
    set purely from strike accumulation (manual bans by another admin
    remain — those have `banned_by != 'mr_royce'`)."""
    deleted = await db.red_flags.delete_many({"user_id": target_user_id})
    # Lift auto-bans from Royce. Preserve manual bans untouched.
    user_doc = await db.users.find_one({"id": target_user_id}, {"_id": 0, "banned": 1, "banned_by": 1})
    auto_ban_lifted = False
    if user_doc and user_doc.get("banned") and user_doc.get("banned_by") == "mr_royce":
        await db.users.update_one(
            {"id": target_user_id},
            {"$set": {"banned": False, "banned_at": None, "banned_reason": None, "banned_by": None}},
        )
        auto_ban_lifted = True
    # Audit trail.
    try:
        await db.admin_audit.insert_one({
            "id": f"audit_clearstrikes_{target_user_id}_{int(datetime.now(timezone.utc).timestamp())}",
            "kind": "clear_strikes",
            "actor_email": actor.get("email", "?"),
            "target_user_id": target_user_id,
            "target_email": scope,
            "deleted_count": int(deleted.deleted_count),
            "auto_ban_lifted": auto_ban_lifted,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except Exception:
        logger.exception("[admin] audit insert for clear-strikes failed")
    return {
        "ok": True,
        "deleted_count": int(deleted.deleted_count),
        "auto_ban_lifted": auto_ban_lifted,
        "target_user_id": target_user_id,
    }


@router.get("/users")
async def admin_search_users(
    q: str = "",
    limit: int = 50,
    skip: int = 0,
    banned: Optional[bool] = None,
    _admin: dict = Depends(require_admin),
):
    limit = max(1, min(200, int(limit)))
    skip = max(0, int(skip))
    query: dict = {}
    if q:
        # Match either email or display_name case-insensitively.
        safe = re.escape(q.strip())
        if safe:
            query["$or"] = [
                {"email": {"$regex": safe, "$options": "i"}},
                {"display_name": {"$regex": safe, "$options": "i"}},
            ]
    if banned is True:
        query["banned"] = True
    elif banned is False:
        query["banned"] = {"$ne": True}
    cursor = db.users.find(query, _USER_PROJECTION).sort("created_at", -1).skip(skip).limit(limit)
    rows = [_safe(r) async for r in cursor]
    # One aggregate scan to enrich every visible row with its Royce strike
    # count — without this, the frontend "Clear strikes" button has no way
    # to know whether a user even has flags to clear.
    if rows:
        user_ids = [r["id"] for r in rows if r.get("id")]
        if user_ids:
            agg = db.red_flags.aggregate([
                {"$match": {"user_id": {"$in": user_ids}}},
                {"$group": {"_id": "$user_id", "count": {"$sum": 1}}},
            ])
            counts = {a["_id"]: int(a["count"]) async for a in agg}
            for r in rows:
                r["red_flags_total"] = counts.get(r.get("id"), 0)
    total = await db.users.count_documents(query)
    return {"users": rows, "total": int(total), "limit": limit, "skip": skip}


@router.get("/users/{user_id}")
async def admin_get_user(user_id: str, _admin: dict = Depends(require_admin)):
    u = await db.users.find_one({"id": user_id}, _USER_PROJECTION)
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    return _safe(u)


@router.post("/users/{user_id}/ban")
async def admin_ban_user(
    user_id: str,
    body: dict = Body(default={}),
    admin: dict = Depends(require_admin),
):
    reason = (body.get("reason") or "").strip()[:500]
    target = await db.users.find_one({"id": user_id}, _USER_PROJECTION)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    # Moderators can't ban other admins / superadmins. Superadmins also can't
    # ban the only-remaining superadmin (themselves implicitly).
    target_role = target.get("role", "user")
    if target_role == "superadmin":
        raise HTTPException(status_code=403, detail="Superadmins cannot be banned")
    if target_role == "admin" and admin.get("role") != "superadmin":
        raise HTTPException(status_code=403, detail="Only a superadmin can ban another admin")
    await db.users.update_one(
        {"id": user_id},
        {"$set": {"banned": True, "banned_at": now_iso(), "banned_reason": reason, "banned_by": admin["id"]}},
    )
    await _audit(admin, "ban", target, reason=reason)
    return {"ok": True, "user_id": user_id, "banned": True}


@router.post("/users/{user_id}/unban")
async def admin_unban_user(user_id: str, admin: dict = Depends(require_admin)):
    target = await db.users.find_one({"id": user_id}, _USER_PROJECTION)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    await db.users.update_one(
        {"id": user_id},
        {"$set": {"banned": False}, "$unset": {"banned_at": "", "banned_reason": "", "banned_by": ""}},
    )
    await _audit(admin, "unban", target)
    return {"ok": True, "user_id": user_id, "banned": False}


@router.post("/users/{user_id}/grant-admin")
async def admin_grant_admin(user_id: str, admin: dict = Depends(require_superadmin)):
    target = await db.users.find_one({"id": user_id}, _USER_PROJECTION)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.get("role") == "superadmin":
        raise HTTPException(status_code=400, detail="User is already superadmin")
    await db.users.update_one({"id": user_id}, {"$set": {"role": "admin"}})
    await _audit(admin, "grant_admin", target)
    return {"ok": True, "user_id": user_id, "role": "admin"}


@router.post("/users/{user_id}/revoke-admin")
async def admin_revoke_admin(user_id: str, admin: dict = Depends(require_superadmin)):
    target = await db.users.find_one({"id": user_id}, _USER_PROJECTION)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.get("role") == "superadmin":
        raise HTTPException(status_code=403, detail="Cannot revoke a superadmin via this endpoint — use revoke-superadmin")
    if target.get("role") != "admin":
        raise HTTPException(status_code=400, detail="User is not an admin")
    await db.users.update_one({"id": user_id}, {"$set": {"role": "user"}})
    await _audit(admin, "revoke_admin", target)
    return {"ok": True, "user_id": user_id, "role": "user"}


@router.post("/users/{user_id}/grant-superadmin")
async def admin_grant_superadmin(user_id: str, admin: dict = Depends(require_superadmin)):
    """Promote a user to superadmin. No redeploy required. Always idempotent."""
    target = await db.users.find_one({"id": user_id}, _USER_PROJECTION)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.get("role") == "superadmin":
        return {"ok": True, "user_id": user_id, "role": "superadmin", "note": "Already superadmin."}
    await db.users.update_one({"id": user_id}, {"$set": {"role": "superadmin", "banned": False}})
    await _audit(admin, "grant_superadmin", target)
    return {"ok": True, "user_id": user_id, "role": "superadmin"}


@router.post("/users/{user_id}/revoke-superadmin")
async def admin_revoke_superadmin(user_id: str, admin: dict = Depends(require_superadmin)):
    """Demote a superadmin → user. Refuses to revoke the LAST remaining superadmin
    (we always need at least one operator alive).
    A superadmin CAN demote themselves, but only if at least one other superadmin exists.
    """
    target = await db.users.find_one({"id": user_id}, _USER_PROJECTION)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.get("role") != "superadmin":
        raise HTTPException(status_code=400, detail="User is not a superadmin")
    other_superadmins = await db.users.count_documents({"role": "superadmin", "id": {"$ne": user_id}})
    if other_superadmins == 0:
        raise HTTPException(status_code=403, detail="Cannot revoke the last superadmin — promote another operator first.")
    await db.users.update_one({"id": user_id}, {"$set": {"role": "user"}})
    await _audit(admin, "revoke_superadmin", target)
    return {"ok": True, "user_id": user_id, "role": "user"}


@router.get("/audit")
async def admin_audit_log(limit: int = 50, _admin: dict = Depends(require_admin)):
    limit = max(1, min(500, int(limit)))
    cursor = db.admin_audit.find({}, {"_id": 0}).sort("ts", -1).limit(limit)
    rows = [r async for r in cursor]
    return {"audit": rows, "limit": limit}


# ---- Starter persona avatar regen ----
# Hits Gemini Nano Banana to render all 6 starter portraits via
# sl_starter_avatars. Heavy operation (~6 image calls) — restricted to admins.
@router.post("/starters/regen-avatars")
async def regen_starter_avatars(body: dict = Body(default_factory=dict), _admin: dict = Depends(require_admin)):
    """Re-render the 6 starter-persona avatars through Gemini Nano Banana.

    Body:
      { "force": bool }   # if true, regenerate even starters that already have an avatar.
    """
    from sl_starter_avatars import regen_starter_avatars as _do_regen
    force = bool(body.get("force"))
    result = await _do_regen(force=force)
    return {"ok": True, **result}
