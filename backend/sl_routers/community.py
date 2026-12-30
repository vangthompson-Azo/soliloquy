"""Community: public marketplace, trending, admin feature flag."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from sl_core import db, logger, now_iso, STARTER_PERSONAS, ADMIN_EMAILS, TIER_LIMITS, get_current_user, is_staff


router = APIRouter(tags=["community"])


# Canonical 8 genre tabs surfaced in the marketplace. Personas without a
# `genre` set are treated as `general`.
GENRE_KEYS: tuple[str, ...] = (
    "romance", "horror", "scifi", "fantasy",
    "slice_of_life", "comedy", "drama", "educational",
)


def _can_see_nsfw(user: dict | None) -> bool:
    """A caller can see NSFW personas iff they are staff OR (subscribed to
    Pro/Studio AND have confirmed 18+ via /account/confirm-18plus).

    Mirrors the existing NSFW gate in account.py — we keep both in sync.
    """
    if not user:
        return False
    if is_staff(user):
        return True
    tier = user.get("subscription_tier", "free")
    if not TIER_LIMITS.get(tier, TIER_LIMITS["free"])["can_nsfw"]:
        return False
    return bool(user.get("age_confirmed_18_plus")) and bool(user.get("nsfw_consent_at"))


async def _starter_avatar_map() -> dict[str, str]:
    """Resolve `id → avatar_url` for the starter personas from the
    `starter_avatars` collection populated by sl_starter_avatars. Returns
    `{}` when nothing has been rendered yet (the marketplace will fall
    through to the legacy empty `avatar_url`).
    """
    out: dict[str, str] = {}
    try:
        async for doc in db.starter_avatars.find({}, {"_id": 0, "id": 1, "avatar_url": 1}):
            url = (doc.get("avatar_url") or "").strip()
            if url:
                out[doc["id"]] = url
    except Exception:
        # If the collection doesn't exist yet, just return empty.
        pass
    return out


def _shape_persona(p: dict, *, is_starter: bool, allow_nsfw: bool) -> dict | None:
    """Project a persona doc/starter into the marketplace card shape. Returns
    None if the persona is NSFW and the caller isn't entitled to see it.
    """
    nsfw = bool(p.get("is_nsfw"))
    if nsfw and not allow_nsfw:
        return None
    return {
        "id": p["id"],
        "name": p["name"],
        "archetype": p["archetype"],
        "voice": p["voice"],
        "category": p.get("category", "custom"),
        "objective": p["objective"],
        "is_starter": is_starter,
        "featured": bool(p.get("featured")) if not is_starter else True,
        "clone_count": int(p.get("clone_count", 0)) if not is_starter else 0,
        "genre": (p.get("genre") or "").strip().lower(),
        "is_nsfw": nsfw,
        "avatar_url": p.get("avatar_url", ""),
    }


@router.get("/public/marketplace")
async def public_marketplace():
    """Public — no auth. Returns SFW personas only. NSFW is never exposed on
    the unauthenticated surface even if the caller's session would otherwise
    qualify; they must hit the authed `/marketplace` route for that."""
    avatars = await _starter_avatar_map()
    starters = [_shape_persona({**p, "avatar_url": avatars.get(p["id"], "")}, is_starter=True, allow_nsfw=False) for p in STARTER_PERSONAS]
    shared_docs = await db.personas.find(
        {"shared": True, "is_nsfw": {"$ne": True}}, {"_id": 0}
    ).sort("created_at", -1).to_list(500)
    shared = [_shape_persona(d, is_starter=False, allow_nsfw=False) for d in shared_docs]
    personas = [p for p in (shared + starters) if p is not None]
    return {"personas": personas}


@router.get("/public/trending")
async def public_trending(limit: int = 5):
    docs = await db.personas.find(
        {"shared": True, "is_nsfw": {"$ne": True}}, {"_id": 0}
    ).sort("clone_count", -1).limit(int(limit)).to_list(int(limit))
    out = [{
        "id": d["id"], "name": d["name"], "archetype": d["archetype"],
        "clone_count": int(d.get("clone_count", 0)),
    } for d in docs]
    if len(out) < limit:
        for p in STARTER_PERSONAS[: int(limit) - len(out)]:
            out.append({"id": p["id"], "name": p["name"], "archetype": p["archetype"], "clone_count": 0})
    return {"personas": out}


@router.get("/marketplace")
async def marketplace(
    sort: str = "trending",
    genre: str | None = None,
    nsfw: bool = False,
    user: dict = Depends(get_current_user),
):
    """Authed marketplace listing. Adds `genre` + `nsfw` filters.

    - `genre` — one of GENRE_KEYS, or omit/"" for all.
    - `nsfw=true` — request NSFW slice; only honoured for entitled callers.
    """
    allow_nsfw = _can_see_nsfw(user) if nsfw else False
    show_only_nsfw = nsfw and allow_nsfw

    avatars = await _starter_avatar_map()
    starters_full = [_shape_persona({**p, "avatar_url": avatars.get(p["id"], "")}, is_starter=True, allow_nsfw=allow_nsfw) for p in STARTER_PERSONAS]
    starters = [s for s in starters_full if s is not None]
    shared_docs = await db.personas.find({"shared": True}, {"_id": 0}).to_list(1000)
    shared_full = [_shape_persona(d, is_starter=False, allow_nsfw=allow_nsfw) for d in shared_docs]
    shared = [s for s in shared_full if s is not None]

    all_p = shared + starters

    # NSFW slice toggle. Default view is SFW-only; when nsfw=true & allowed, we
    # invert to show only NSFW so the operator can browse mature content cleanly.
    if show_only_nsfw:
        all_p = [p for p in all_p if p["is_nsfw"]]
    else:
        all_p = [p for p in all_p if not p["is_nsfw"]]

    # Genre filter.
    if genre and genre in GENRE_KEYS:
        all_p = [p for p in all_p if p.get("genre") == genre]

    if sort == "featured":
        all_p = [p for p in all_p if p["featured"]]
        all_p.sort(key=lambda x: (-x["clone_count"], x["name"]))
    elif sort == "new":
        pass
    else:  # trending
        all_p.sort(key=lambda x: (-int(x["featured"]), -x["clone_count"], x["name"]))
    return {
        "personas": all_p,
        "nsfw_allowed": _can_see_nsfw(user),
        "genres": list(GENRE_KEYS),
    }


@router.post("/admin/personas/{persona_id}/feature")
async def admin_feature(persona_id: str, body: dict, user: dict = Depends(get_current_user)):
    if user["email"].lower() not in ADMIN_EMAILS and user.get("role") not in ("admin", "superadmin"):
        raise HTTPException(status_code=403, detail="Admin only")
    featured = bool(body.get("featured", True))
    res = await db.personas.update_one({"id": persona_id}, {"$set": {"featured": featured}})
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Persona not found")
    return {"ok": True, "featured": featured}


# ---- Community moderation: report a persona ----
class PersonaReportIn(BaseModel):
    reason: str = Field(default="other", max_length=40)  # nsfw_untagged | tag_evasion | underage | harassment | other
    detail: str = Field(default="", max_length=600)


@router.post("/public/personas/{persona_id}/report")
async def report_persona(
    persona_id: str,
    body: PersonaReportIn,
    user: dict = Depends(get_current_user),
):
    """User-initiated moderation report. Per the operator policy: "if they
    upload and share publicly a character with an NSFW image without the
    NSFW tag, it can be grounds for removal and being banned." This endpoint
    funnels reports into `persona_reports` for admin review."""
    target = await db.personas.find_one(
        {"id": persona_id, "shared": True}, {"_id": 0, "id": 1, "name": 1, "user_id": 1, "is_nsfw": 1, "avatar_url": 1},
    )
    if not target:
        raise HTTPException(status_code=404, detail="Shared persona not found")
    reason = body.reason if body.reason in (
        "nsfw_untagged", "tag_evasion", "underage", "harassment", "spam", "other",
    ) else "other"
    try:
        await db.persona_reports.insert_one({
            "id": str(uuid.uuid4()),
            "persona_id": persona_id,
            "persona_name": target.get("name"),
            "owner_id": target.get("user_id"),
            "reporter_id": user["id"],
            "reporter_email": user.get("email"),
            "reason": reason,
            "detail": (body.detail or "")[:600],
            "is_nsfw_at_report_time": bool(target.get("is_nsfw")),
            "avatar_url": target.get("avatar_url", ""),
            "status": "open",
            "created_at": now_iso(),
        })
    except Exception:
        logger.exception("[report] insert failed")
        raise HTTPException(status_code=500, detail="Could not file report")
    return {"ok": True, "status": "filed"}


@router.get("/admin/persona-reports")
async def list_persona_reports(user: dict = Depends(get_current_user)):
    """Admin endpoint — list all open reports for review."""
    if user.get("role") not in ("admin", "superadmin") and not is_staff(user):
        raise HTTPException(status_code=403, detail="Admin only")
    reports = await db.persona_reports.find(
        {"status": "open"},
        {"_id": 0},
        sort=[("created_at", -1)],
    ).to_list(200)
    return {"reports": reports, "count": len(reports)}


@router.post("/admin/persona-reports/{report_id}/resolve")
async def resolve_persona_report(
    report_id: str,
    body: dict,
    user: dict = Depends(get_current_user),
):
    """Admin endpoint — mark a report as resolved with an action note."""
    if user.get("role") not in ("admin", "superadmin") and not is_staff(user):
        raise HTTPException(status_code=403, detail="Admin only")
    action = (body.get("action") or "dismissed")[:40]
    note = (body.get("note") or "")[:600]
    res = await db.persona_reports.update_one(
        {"id": report_id, "status": "open"},
        {"$set": {
            "status": "resolved",
            "resolution": action,
            "resolution_note": note,
            "resolved_by": user["id"],
            "resolved_at": now_iso(),
        }},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Report not found or already resolved")
    return {"ok": True}
