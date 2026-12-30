"""Customer-facing 'What's new' update feed (multi-channel).

Two channels live here today:

- **Hannah** (`channel='hannah'`) — shipped updates that customers should see.
  Curated by admins, surfaced on the public landing page.
- **Mazaki-san** (`channel='mazaki'`) — "potential future updates" / roadmap
  teasers. Lighter touch, distinct accent. Same lifecycle as Hannah's feed.

Endpoints:
- Public read at GET /api/public/updates?channel=hannah|mazaki
- Admin write at POST /api/admin/updates (body must include `channel`)
- Admin delete at DELETE /api/admin/updates/{id}
- Admin list at GET /api/admin/updates (returns BOTH channels grouped)

Stored in the `customer_updates` Mongo collection:
  { id, channel, title, body, badge?, published_at, created_by_email, created_by_id }

The `channel` field defaults to "hannah" so any pre-existing rows continue to
appear in Hannah's panel without a migration.
"""
from __future__ import annotations
import uuid
from typing import Optional, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from sl_core import db, now_iso, require_admin


router = APIRouter(tags=["updates"])


Channel = Literal["hannah", "mazaki"]
VALID_CHANNELS: tuple[str, ...] = ("hannah", "mazaki")


class UpdateIn(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    body: str = Field(min_length=2, max_length=600)
    badge: str = Field(default="NEW", max_length=24)  # NEW / SHIPPED / TIP / VOICES / SOON / IDEA
    channel: Channel = "hannah"


@router.get("/public/updates")
async def list_updates_public(limit: int = 6, channel: Optional[str] = Query(default=None)):
    """Anyone (no auth) can read the most recent customer-facing updates.

    `channel` filters by feed. Omitting it returns Hannah for back-compat with
    callers that pre-date the Mazaki-san channel.
    """
    limit = max(1, min(20, int(limit)))
    q: dict = {}
    if channel:
        if channel not in VALID_CHANNELS:
            raise HTTPException(status_code=400, detail=f"channel must be one of {VALID_CHANNELS}")
        q["channel"] = channel
    else:
        # Default → Hannah only. Treat docs missing `channel` as Hannah.
        q["$or"] = [{"channel": "hannah"}, {"channel": {"$exists": False}}]
    cursor = db.customer_updates.find(q, {"_id": 0, "created_by_id": 0, "created_by_email": 0}).sort("published_at", -1).limit(limit)
    rows = [r async for r in cursor]
    # Surface the channel on every row so clients can render mixed feeds.
    for r in rows:
        r.setdefault("channel", "hannah")
    return {"updates": rows}


@router.post("/admin/updates")
async def create_update(body: UpdateIn, admin: dict = Depends(require_admin)):
    row = {
        "id": str(uuid.uuid4()),
        "channel": body.channel,
        "title": body.title.strip(),
        "body": body.body.strip(),
        "badge": body.badge.strip().upper() or "NEW",
        "published_at": now_iso(),
        "created_by_id": admin["id"],
        "created_by_email": admin.get("email"),
    }
    await db.customer_updates.insert_one(row)
    row.pop("_id", None)
    return row


@router.delete("/admin/updates/{update_id}")
async def delete_update(update_id: str, _admin: dict = Depends(require_admin)):
    res = await db.customer_updates.delete_one({"id": update_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Update not found")
    return {"ok": True, "id": update_id}


@router.get("/admin/updates")
async def list_updates_admin(
    channel: Optional[str] = Query(default=None),
    _admin: dict = Depends(require_admin),
):
    """Admin sees full history, optionally filtered by channel."""
    q: dict = {}
    if channel and channel in VALID_CHANNELS:
        q["channel"] = channel
    cursor = db.customer_updates.find(q, {"_id": 0}).sort("published_at", -1).limit(400)
    rows = [r async for r in cursor]
    for r in rows:
        r.setdefault("channel", "hannah")
    return {"updates": rows}
