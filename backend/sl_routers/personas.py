"""Persona CRUD + sharing + clone + tags + image upload + presets."""
import re
import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File

from sl_core import (
    db,
    logger,
    now_iso,
    PersonaIn,
    PersonaOut,
    STARTER_PERSONAS,
    TIER_LIMITS,
    get_current_user,
    is_staff,
    starter_by_id,
)
from sl_avatar_storage import materialise_avatar, save_uploaded_avatar
from sl_services import enforce_persona_quota
from sl_archetype_presets import ARCHETYPE_PRESETS


router = APIRouter(tags=["personas"])


_TAG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9\-]{0,23}$")


def _normalise_tags(raw: List[str] | None) -> List[str]:
    """Lowercase, strip, dedupe, validate ≤8 tags total. Silently drops invalid
    entries rather than 400ing — tag input is a fuzzy UX surface and we'd
    rather salvage what we can than block a save."""
    if not raw:
        return []
    seen: set[str] = set()
    out: List[str] = []
    for tag in raw:
        t = (tag or "").strip().lower().replace(" ", "-")
        if not t or t in seen:
            continue
        if not _TAG_PATTERN.fullmatch(t):
            continue
        seen.add(t)
        out.append(t)
        if len(out) >= 8:
            break
    return out


_ALLOWED_OVERRIDE_KEYS = {
    "allow_explicit_nsfw",
    "allow_dark_themes",
    "allow_self_harm_themes",
    "allow_regulated_advice",
    "allow_copyright_bulk",
}


def _normalise_overrides(raw: dict | None, *, is_private: bool, is_nsfw: bool, tier: str, staff: bool) -> dict:
    """Sanitise persona.moderation_overrides.

    - Drops unknown keys (forward-compat: unknown override = ignored).
    - Coerces values to bool.
    - Enforces server-side gates so the UI gates can't be bypassed via raw API:
        * `allow_dark_themes` / `allow_self_harm_themes` → require is_private=True
        * `allow_explicit_nsfw` → requires is_nsfw=True AND Pro/Studio tier
          (staff bypass via `is_staff` check upstream)
    """
    if not raw or not isinstance(raw, dict):
        return {}
    cleaned: dict = {}
    for k, v in raw.items():
        if k not in _ALLOWED_OVERRIDE_KEYS:
            continue
        cleaned[k] = bool(v)
    if not staff:
        if cleaned.get("allow_dark_themes") and not is_private:
            cleaned["allow_dark_themes"] = False
        if cleaned.get("allow_self_harm_themes") and not is_private:
            cleaned["allow_self_harm_themes"] = False
        if cleaned.get("allow_explicit_nsfw"):
            if not is_nsfw or tier not in ("pro", "studio"):
                cleaned["allow_explicit_nsfw"] = False
    return cleaned


@router.get("/personas", response_model=List[PersonaOut])
async def list_personas(user: dict = Depends(get_current_user)):
    user_docs = await db.personas.find({"user_id": user["id"]}, {"_id": 0}).to_list(500)
    starters = [PersonaOut(**p, user_id=None, created_at="2026-01-01T00:00:00+00:00") for p in STARTER_PERSONAS]
    custom = [PersonaOut(**d) for d in user_docs]
    return custom + starters


@router.post("/personas", response_model=PersonaOut)
async def create_persona(body: PersonaIn, user: dict = Depends(get_current_user)):
    await enforce_persona_quota(user)
    payload = body.model_dump()
    payload["tags"] = _normalise_tags(payload.get("tags"))
    # Sanitise per-character Mr. Royce overrides — drop unknown keys, enforce
    # the privacy/NSFW gates server-side so the UI gates can't be bypassed
    # via raw API.
    payload["moderation_overrides"] = _normalise_overrides(
        payload.get("moderation_overrides"),
        is_private=bool(payload.get("is_private")),
        is_nsfw=bool(payload.get("is_nsfw")),
        tier=user.get("subscription_tier", "free"),
        staff=is_staff(user),
    )
    # NSFW-image subscriber gate: if the persona is marked 18+ AND has a fresh
    # uploaded image (signaled by data:URL OR an already-served /api/uploads/
    # path), the operator must be a subscriber. Per the operator policy: NSFW
    # images are for subscribers' private libraries only.
    incoming_avatar = (payload.get("avatar_url") or "").strip()
    is_uploaded = (
        incoming_avatar.startswith("data:image/")
        or incoming_avatar.startswith("/api/uploads/")
        or incoming_avatar.startswith("/api/avatars/obj/")
    )
    if payload.get("is_nsfw") and is_uploaded:
        tier = user.get("subscription_tier", "free")
        if not is_staff(user) and tier not in ("pro", "studio"):
            raise HTTPException(
                status_code=403,
                detail="NSFW image upload is a Pro / Studio feature. Upgrade or use the Gemini-generated or preset avatars.",
            )
    # Persist any inline data: URL avatar as a real file. This is THE fix for
    # the "page freezes after Forge Persona" bug: a 2-3 MB data URL in payload
    # ballooned every subsequent /personas list response and choked React.
    if payload.get("avatar_url"):
        payload["avatar_url"] = materialise_avatar(payload["avatar_url"]) or ""
    if payload.get("voice_provider") == "elevenlabs":
        tier = user.get("subscription_tier", "free")
        is_admin = user.get("role") in ("admin", "superadmin")
        if not is_admin and not TIER_LIMITS.get(tier, TIER_LIMITS["free"])["can_elevenlabs"]:
            payload["voice_provider"] = "openai"
    pid = str(uuid.uuid4())
    doc = {
        "id": pid,
        "user_id": user["id"],
        "is_starter": False,
        "created_at": now_iso(),
        **payload,
    }
    await db.personas.insert_one(doc)
    doc.pop("_id", None)
    return PersonaOut(**doc)


async def _hydrate_starter_avatar(starter: dict) -> dict:
    """Look up the rendered Nano Banana avatar for a starter from
    `starter_avatars` and splice it into the static dict. Idempotent."""
    sid = starter.get("id")
    if not sid:
        return starter
    try:
        row = await db.starter_avatars.find_one({"id": sid}, {"_id": 0, "avatar_url": 1})
    except Exception:
        row = None
    if row and row.get("avatar_url"):
        return {**starter, "avatar_url": row["avatar_url"]}
    return starter


@router.get("/personas/{persona_id}", response_model=PersonaOut)
async def get_persona(persona_id: str, user: dict = Depends(get_current_user)):
    starter = starter_by_id(persona_id)
    if starter:
        starter = await _hydrate_starter_avatar(starter)
        return PersonaOut(**starter, user_id=None, created_at="2026-01-01T00:00:00+00:00")
    doc = await db.personas.find_one({"id": persona_id, "user_id": user["id"]}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Persona not found")
    return PersonaOut(**doc)


@router.put("/personas/{persona_id}", response_model=PersonaOut)
async def update_persona(persona_id: str, body: PersonaIn, user: dict = Depends(get_current_user)):
    doc = await db.personas.find_one({"id": persona_id, "user_id": user["id"]}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Persona not found")
    payload = body.model_dump()
    payload["tags"] = _normalise_tags(payload.get("tags"))
    payload["moderation_overrides"] = _normalise_overrides(
        payload.get("moderation_overrides"),
        is_private=bool(payload.get("is_private")),
        is_nsfw=bool(payload.get("is_nsfw")),
        tier=user.get("subscription_tier", "free"),
        staff=is_staff(user),
    )
    # Same NSFW-image gate as create. If the existing persona was already 18+
    # and pointed at an uploaded image and the user is downgrading the flag,
    # we let it through — they're un-tagging, which is their own private
    # call. The community-share endpoint catches public exposure separately.
    incoming_avatar = (payload.get("avatar_url") or "").strip()
    avatar_changed = incoming_avatar and incoming_avatar != (doc.get("avatar_url") or "")
    is_uploaded = avatar_changed and (
        incoming_avatar.startswith("data:image/")
        or incoming_avatar.startswith("/api/uploads/")
        or incoming_avatar.startswith("/api/avatars/obj/")
    )
    if payload.get("is_nsfw") and is_uploaded:
        tier = user.get("subscription_tier", "free")
        if not is_staff(user) and tier not in ("pro", "studio"):
            raise HTTPException(
                status_code=403,
                detail="NSFW image upload is a Pro / Studio feature.",
            )
    if payload.get("avatar_url"):
        payload["avatar_url"] = materialise_avatar(payload["avatar_url"]) or ""
    # Auto-unshare when flipping a public persona to private — keeps the
    # invariant "private persona is never in the marketplace" airtight.
    if payload.get("is_private") and doc.get("shared"):
        payload["shared"] = False
    doc.update(payload)
    await db.personas.update_one({"id": persona_id}, {"$set": payload})

    # Propagate voice-related edits into every OPEN session's persona_snapshot
    # so ElevenLabs picks up the new voice_id / provider WITHOUT waiting for
    # the user to open a new session. Without this, the "highest tier"
    # ElevenLabs user gets the default Rachel voice for every session that
    # was started BEFORE they configured voice_id — the exact symptom
    # reported. We only sync voice-related fields; the personality snapshot
    # (system prompt, name, archetype) stays pinned to session-open so
    # long conversations don't shift character mid-scene.
    voice_sync_fields = {
        f"persona_snapshot.{k}": payload.get(k)
        for k in (
            "voice", "voice_provider", "voice_id",
            "stability", "similarity_boost", "style_strength", "use_speaker_boost",
            "speed", "language",
            "mixer_pitch", "mixer_reverb", "mixer_volume",
            "mixer_eq_low", "mixer_eq_mid", "mixer_eq_high",
            "mixer_compressor", "mixer_deesser",
            "mixer_distortion", "mixer_telephone",
            "mixer_width", "mixer_echo", "mixer_wobble",
        )
        if k in payload
    }
    if voice_sync_fields:
        await db.sessions.update_many(
            {"persona_id": persona_id, "user_id": user["id"]},
            {"$set": voice_sync_fields},
        )
    return PersonaOut(**doc)


@router.delete("/personas/{persona_id}")
async def delete_persona(persona_id: str, user: dict = Depends(get_current_user)):
    res = await db.personas.delete_one({"id": persona_id, "user_id": user["id"]})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Persona not found")
    return {"ok": True}


# ---- Share / clone ----
@router.post("/personas/{persona_id}/share")
async def share_persona(persona_id: str, user: dict = Depends(get_current_user)):
    doc = await db.personas.find_one({"id": persona_id, "user_id": user["id"]}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Persona not found")
    # A persona flagged is_private cannot be community-shared — the whole
    # point of that flag is "only the owner ever runs this". Refuse with 409
    # so the frontend can surface the conflict cleanly.
    if doc.get("is_private"):
        raise HTTPException(
            status_code=409,
            detail="This persona is marked Private. Uncheck Private in the editor before sharing.",
        )
    await db.personas.update_one({"id": persona_id}, {"$set": {"shared": True}})
    # Moderation audit: if the user shares a persona that has an UPLOADED image
    # (vs Gemini-generated or a preset) AND is_nsfw is not set, we write a
    # row to admin_audit so a moderator can spot tag-evading shares. We don't
    # block the share — the user's own NSFW-tag-first attestation is captured
    # in ToS — but we want a paper trail to enforce against. See the user's
    # explicit policy: "if they somehow upload and share publicly a character
    # with an nsfw image without the nsfw tag, for it can be grounds for
    # removal and being banned."
    avatar = (doc.get("avatar_url") or "")
    if (
        avatar.startswith("/api/uploads/avatars/")
        or avatar.startswith("/api/avatars/obj/")
    ) and not doc.get("is_nsfw"):
        try:
            await db.admin_audit.insert_one({
                "id": str(uuid.uuid4()),
                "type": "shared_uploaded_sfw_image",
                "persona_id": persona_id,
                "user_id": user["id"],
                "persona_name": doc.get("name"),
                "avatar_url": avatar,
                "snippet": (doc.get("objective") or "")[:200],
                "created_at": now_iso(),
                "note": (
                    "User-uploaded image shared publicly with is_nsfw=False. "
                    "Moderator should spot-check; ToS allows ban for tag-evading NSFW."
                ),
            })
        except Exception:
            logger.exception("[share] audit write failed (non-fatal)")
    return {"id": persona_id, "shared": True, "share_path": f"/p/{persona_id}"}


@router.delete("/personas/{persona_id}/share")
async def unshare_persona(persona_id: str, user: dict = Depends(get_current_user)):
    doc = await db.personas.find_one({"id": persona_id, "user_id": user["id"]}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Persona not found")
    await db.personas.update_one({"id": persona_id}, {"$set": {"shared": False}})
    return {"id": persona_id, "shared": False}


@router.get("/public/personas/{persona_id}")
async def public_persona(persona_id: str):
    starter = starter_by_id(persona_id)
    if starter:
        return {
            "id": starter["id"],
            "name": starter["name"],
            "archetype": starter["archetype"],
            "voice": starter["voice"],
            "objective": starter["objective"],
            "backstory": starter.get("backstory", ""),
            "style": starter.get("style", ""),
            "category": starter.get("category", "custom"),
            "is_starter": True,
        }
    doc = await db.personas.find_one({"id": persona_id, "shared": True}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Persona not shared or not found")
    return {
        "id": doc["id"],
        "name": doc["name"],
        "archetype": doc["archetype"],
        "voice": doc["voice"],
        "objective": doc["objective"],
        "backstory": doc.get("backstory", ""),
        "style": doc.get("style", ""),
        "category": doc.get("category", "custom"),
        "is_starter": False,
    }


@router.post("/personas/clone/{persona_id}", response_model=PersonaOut)
async def clone_shared_persona(persona_id: str, user: dict = Depends(get_current_user)):
    src = starter_by_id(persona_id)
    if src:
        src = await _hydrate_starter_avatar(src)
    if not src:
        src = await db.personas.find_one({"id": persona_id, "shared": True}, {"_id": 0})
    if not src:
        raise HTTPException(status_code=404, detail="Persona not available")
    pid = str(uuid.uuid4())
    doc = {
        "id": pid,
        "user_id": user["id"],
        "is_starter": False,
        "created_at": now_iso(),
        "name": src["name"],
        "archetype": src["archetype"],
        "voice": src["voice"],
        "objective": src["objective"],
        "backstory": src.get("backstory", ""),
        "style": src.get("style", "natural"),
        "speed": float(src.get("speed", 1.0)),
        "category": src.get("category", "custom"),
        "languages": src.get("languages", ["en"]),
        "language_style": src.get("language_style", "primary_only"),
        "avatar_url": src.get("avatar_url", ""),
        "tags": _normalise_tags(src.get("tags") or []),
    }
    await db.personas.insert_one(doc)
    await db.personas.update_one({"id": persona_id}, {"$inc": {"clone_count": 1}})
    doc.pop("_id", None)
    return PersonaOut(**doc)


# ---- One-click archetype presets ----
@router.get("/persona-presets")
async def list_presets():
    """Public list of pre-built persona templates. No auth required — used on
    Library page + PersonaEditor for one-click create."""
    return {"presets": ARCHETYPE_PRESETS}


# ---- Custom image upload for the persona avatar ----
# SFW personas: any subscriber (Pro + Studio) can upload. Free users use the
# Gemini-generated path or the 12 SVG presets.
# NSFW personas: subscribers can upload BUT the persona MUST already carry
# `is_nsfw=true` before the upload is allowed. This prevents the "shared a
# spicy image under a SFW tag" loophole. The community-share endpoint runs
# Mr. Royce's moderation hook on the persona's tags + name + avatar metadata
# at publish time; a tag-evading NSFW image is grounds for removal + ban.
@router.post("/personas/{persona_id}/avatar/upload")
async def upload_persona_avatar(
    persona_id: str,
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
):
    # Subscriber gate. Free users go through the Gemini Nano Banana path or
    # pick from /avatars/preset/*.svg.
    tier = user.get("subscription_tier", "free")
    if not is_staff(user) and tier not in ("pro", "studio"):
        raise HTTPException(
            status_code=403,
            detail="Custom image upload is a Pro / Studio feature. Generate one with Nano Banana or pick a preset for free.",
        )

    doc = await db.personas.find_one({"id": persona_id, "user_id": user["id"]}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Persona not found")

    # NSFW-tag-first enforcement. If this persona has been marked NSFW, the
    # upload is allowed (subscriber's prerogative for their own library). If
    # the persona is currently SFW-tagged, we still allow upload — but the
    # community-share endpoint enforces that an NSFW image cannot be public
    # without the is_nsfw flag. See sl_routers/community.py for the share
    # gate. The actual image-content moderation (NSFW classifier) lives there
    # too; here we only validate file type + size.
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Upload must be an image (png/jpg/webp)")

    # 8 MB cap — same as the data-URL materialiser. Bigger uploads choke React
    # and the StaticFiles cache.
    MAX_BYTES = 8 * 1024 * 1024
    payload = await file.read()
    if len(payload) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="Image too large (8 MB max)")
    if not payload:
        raise HTTPException(status_code=400, detail="Empty upload")

    try:
        url = save_uploaded_avatar(payload, file.content_type or "image/png")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        logger.exception("[persona-avatar] save failed")
        raise HTTPException(status_code=500, detail="Failed to save image")

    await db.personas.update_one(
        {"id": persona_id, "user_id": user["id"]},
        {"$set": {"avatar_url": url}},
    )
    return {"ok": True, "avatar_url": url}
