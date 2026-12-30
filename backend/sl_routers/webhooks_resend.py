"""Resend webhook receiver.

Resend delivers signed event webhooks via Svix. We accept the full event
stream (delivered / bounced / complained / opened / clicked /
delivery_delayed / scheduled / failed / sent), verify the signature with
RESEND_WEBHOOK_SECRET, and persist each event to the `email_events`
collection so the admin dashboard can show deliverability health.

Register the endpoint URL at https://resend.com/webhooks pointing at:
    https://trysoliloquy.com/api/webhooks/resend

The secret Resend gives you (whsec_...) goes into the RESEND_WEBHOOK_SECRET
env var on both preview and production. Without it, every payload is
rejected with 400 — defense against forged event spam.
"""
from __future__ import annotations
import os
import json
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from sl_core import db


router = APIRouter(tags=["webhooks"])

logger = logging.getLogger("soliloquy.resend_webhook")

# Resend event taxonomy (Feb 2026). Anything outside this set is still stored
# (so we don't lose future event types) but flagged unknown=True for triage.
KNOWN_EVENTS = {
    "email.sent",
    "email.delivered",
    "email.delivery_delayed",
    "email.bounced",
    "email.complained",
    "email.opened",
    "email.clicked",
    "email.scheduled",
    "email.failed",
}


@router.post("/webhooks/resend")
async def resend_webhook(request: Request):
    """Receive signed Resend events, verify, persist to email_events."""
    secret = os.environ.get("RESEND_WEBHOOK_SECRET", "").strip()
    raw_body = await request.body()
    headers = dict(request.headers)

    # Signature verification. If RESEND_WEBHOOK_SECRET is unset we BLOCK every
    # incoming payload — better to break the webhook visibly than to accept
    # forged bounce events from random IPs.
    if not secret:
        logger.warning("[resend-webhook] RESEND_WEBHOOK_SECRET not set — rejecting payload")
        raise HTTPException(status_code=503, detail="Webhook secret not configured")

    try:
        # Import lazily so the rest of the app boots even if svix is missing.
        from svix.webhooks import Webhook, WebhookVerificationError
        wh = Webhook(secret)
        msg: dict[str, Any] = wh.verify(raw_body, headers)
    except WebhookVerificationError as e:
        logger.warning("[resend-webhook] signature verification failed: %s", e)
        raise HTTPException(status_code=400, detail="Invalid signature")
    except Exception:
        logger.exception("[resend-webhook] verifier crashed")
        raise HTTPException(status_code=400, detail="Invalid payload")

    # Resend payload shape (post-svix):
    # { "type": "email.delivered", "created_at": "...",
    #   "data": { "email_id", "from", "to": [...], "subject", "bounce_reason"? } }
    event_type = msg.get("type") or "unknown"
    data = msg.get("data") or {}
    to_list = data.get("to") or []
    if isinstance(to_list, str):
        to_list = [to_list]

    event_doc = {
        "id": data.get("email_id") or msg.get("id") or "",
        "type": event_type,
        "unknown_type": event_type not in KNOWN_EVENTS,
        "to": to_list,
        "from_email": data.get("from") or "",
        "subject": data.get("subject") or "",
        "bounce_type": data.get("bounce", {}).get("type") if isinstance(data.get("bounce"), dict) else None,
        "bounce_message": data.get("bounce", {}).get("message") if isinstance(data.get("bounce"), dict) else None,
        # Complaint reason for spam-button hits
        "complaint_feedback": data.get("complaint", {}).get("type") if isinstance(data.get("complaint"), dict) else None,
        "click_link": data.get("click", {}).get("link") if isinstance(data.get("click"), dict) else None,
        "created_at": data.get("created_at") or msg.get("created_at") or datetime.now(timezone.utc).isoformat(),
        "received_at": datetime.now(timezone.utc).isoformat(),
        # Keep the full payload for forensics — capped to keep Mongo doc small.
        "raw": json.dumps(msg)[:8000],
    }

    try:
        # Idempotent insert: keyed on (email_id + type) so duplicate webhook
        # retries don't double-insert.
        key = {"id": event_doc["id"], "type": event_doc["type"]}
        await db.email_events.update_one(
            key,
            {"$setOnInsert": event_doc},
            upsert=True,
        )
        # If it's a bounce or complaint, also surface it to the admin_audit
        # collection so it shows up in the existing audit feed without needing
        # a second UI panel.
        if event_type in ("email.bounced", "email.complained", "email.failed"):
            await db.admin_audit.insert_one({
                "id": f"audit_{event_doc['id']}_{event_type}",
                "kind": event_type,
                "actor_email": "system",
                "target_email": (to_list[0] if to_list else ""),
                "subject": event_doc["subject"],
                "bounce_type": event_doc.get("bounce_type"),
                "created_at": event_doc["received_at"],
            })
        logger.info("[resend-webhook] %s for %s (%s)", event_type, (to_list[0] if to_list else "?"), event_doc["id"][:12])
    except Exception:
        logger.exception("[resend-webhook] mongo write failed")
        # Return 200 anyway — we already verified the signature, and a Mongo
        # blip shouldn't cause Resend to retry-storm us.

    return {"ok": True}
