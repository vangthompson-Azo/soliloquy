"""Admin endpoints for Mr. Royce's red-flag dashboard.

Mounted under the `/admin` prefix already used by `sl_routers/admin.py` so the
existing role guards apply. We use a separate file to keep `admin.py` focused
on user / role mutations.
"""
from __future__ import annotations
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from sl_core import db, now_iso, require_admin


router = APIRouter(tags=["admin-moderation"], prefix="/admin")


@router.get("/flags")
async def list_flags(
    severity: Optional[str] = Query(None, pattern="^(soft|hard|all)?$"),
    dismissed: bool = False,
    user_id: Optional[str] = None,
    limit: int = 50,
    skip: int = 0,
    _admin: dict = Depends(require_admin),
):
    """Most-recent-first list of Mr. Royce flags. Filter by severity/user."""
    limit = max(1, min(200, int(limit)))
    skip = max(0, int(skip))
    q: dict = {}
    if severity in ("soft", "hard"):
        q["severity"] = severity
    if dismissed is False:
        q["dismissed"] = {"$ne": True}
    elif dismissed is True:
        q["dismissed"] = True
    if user_id:
        q["user_id"] = user_id
    cursor = db.red_flags.find(q, {"_id": 0}).sort("ts", -1).skip(skip).limit(limit)
    rows = [r async for r in cursor]
    total = await db.red_flags.count_documents(q)
    # Lightweight aggregate counters for the dashboard header tiles.
    summary = {
        "open_total": await db.red_flags.count_documents({"dismissed": {"$ne": True}}),
        "open_hard": await db.red_flags.count_documents({"dismissed": {"$ne": True}, "severity": "hard"}),
        "open_soft": await db.red_flags.count_documents({"dismissed": {"$ne": True}, "severity": "soft"}),
        "total_all_time": await db.red_flags.count_documents({}),
    }
    return {"flags": rows, "total": int(total), "limit": limit, "skip": skip, "summary": summary}


@router.post("/flags/{flag_id}/dismiss")
async def dismiss_flag(flag_id: str, admin: dict = Depends(require_admin)):
    res = await db.red_flags.update_one(
        {"id": flag_id, "dismissed": {"$ne": True}},
        {"$set": {"dismissed": True, "dismissed_by": admin.get("email"), "dismissed_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Flag not found or already dismissed")
    return {"ok": True, "id": flag_id, "dismissed": True}


@router.post("/flags/{flag_id}/restore")
async def restore_flag(flag_id: str, _admin: dict = Depends(require_admin)):
    res = await db.red_flags.update_one(
        {"id": flag_id, "dismissed": True},
        {"$set": {"dismissed": False}, "$unset": {"dismissed_by": "", "dismissed_at": ""}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Flag not found or not dismissed")
    return {"ok": True, "id": flag_id, "dismissed": False}
