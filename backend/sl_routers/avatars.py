"""Avatars: presets, AI generation, user avatar update, object-storage passthrough."""
import asyncio
import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from emergentintegrations.llm.chat import LlmChat, UserMessage

from sl_core import (
    db,
    logger,
    EMERGENT_LLM_KEY,
    AvatarGenIn,
    AvatarUpdateIn,
    PRESET_AVATARS,
    get_current_user,
)


router = APIRouter(tags=["avatars"])


@router.get("/avatars/presets")
async def list_preset_avatars():
    return {"presets": PRESET_AVATARS}


@router.get("/avatars/obj/{path:path}")
async def serve_objstore_avatar(path: str):
    """Passthrough — stream an avatar stored in Emergent Object Storage.

    Avatars uploaded on/after the object-storage migration are persisted with
    URLs like ``/api/avatars/obj/soliloquy/avatars/shared/<uuid>.png``. The
    browser hits this route which fetches the bytes from the object store
    and returns them with the original Content-Type. Public — no auth (same
    behaviour as the local ``/api/uploads/avatars`` StaticFiles mount).

    Security: hard-locked to the ``soliloquy/avatars/`` prefix so this route
    can never be abused to fetch private documents, attachments, or reels
    from the same object store bucket. Traversal (``..``) is also rejected.
    """
    if not path or ".." in path:
        raise HTTPException(status_code=400, detail="Invalid path")
    # Only serve keys inside the avatars prefix. Anything else (documents,
    # attachments, reels) has its own authenticated download route in the
    # relevant router.
    if not path.startswith("soliloquy/avatars/"):
        raise HTTPException(status_code=404, detail="Avatar not found")
    try:
        from sl_object_storage import get_object
        payload, ctype = await asyncio.to_thread(get_object, path)
    except Exception:
        logger.exception("[avatars] objstore fetch failed for %s", path)
        raise HTTPException(status_code=404, detail="Avatar not found")
    # Belt-and-braces: even if the prefix check somehow lets a non-image
    # object through, refuse to serve anything with an unexpected MIME.
    if ctype and not ctype.startswith("image/"):
        raise HTTPException(status_code=404, detail="Avatar not found")
    # Cache aggressively — avatars are content-addressed (UUID in path) so
    # they never mutate at the same URL.
    return Response(
        content=payload,
        media_type=ctype or "image/png",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.post("/avatars/generate")
async def generate_avatar(body: AvatarGenIn, user: dict = Depends(get_current_user)):
    """Generate a character avatar with Gemini Nano Banana. Returns a data: URL."""
    if not EMERGENT_LLM_KEY:
        raise HTTPException(status_code=503, detail="LLM key not configured")
    crafted = (
        "A high-quality, stylized character portrait avatar for a roleplay app. "
        "Square 1:1 framing, head-and-shoulders, centered subject on a clean atmospheric background. "
        "Cinematic lighting, painterly digital art, expressive but not photorealistic, no text or watermarks. "
        f"\n\nCharacter description: {body.prompt.strip()}"
    )
    try:
        chat = (
            LlmChat(
                api_key=EMERGENT_LLM_KEY,
                session_id=f"avatar-{user['id']}-{uuid.uuid4().hex[:8]}",
                system_message="You are an avatar generator. Produce one square character portrait image only.",
            )
            .with_model("gemini", "gemini-3.1-flash-image-preview")
            .with_params(modalities=["image", "text"])
        )
        _, images = await chat.send_message_multimodal_response(UserMessage(text=crafted))
    except Exception as e:
        logger.exception("Avatar generation failed")
        raise HTTPException(status_code=500, detail=f"Generation failed: {e}")
    if not images:
        raise HTTPException(status_code=502, detail="No image returned by generator")
    img = images[0]
    mime = img.get("mime_type", "image/png")
    # Materialise the base64 blob to disk so we don't have to round-trip 2 MB
    # data URLs through the frontend on every persona list/save. Returns a
    # short served URL like /api/uploads/avatars/<uuid>.png.
    from sl_avatar_storage import materialise_avatar
    served = materialise_avatar(f"data:{mime};base64,{img['data']}")
    if not served:
        # Defensive: if disk write fails, fall back to the raw data URL so the
        # user still gets *something* — they can re-generate.
        served = f"data:{mime};base64,{img['data']}"
    return {"avatar_url": served}


@router.put("/account/avatar")
async def update_user_avatar(body: AvatarUpdateIn, user: dict = Depends(get_current_user)):
    from sl_avatar_storage import materialise_avatar
    val = (body.avatar_url or "").strip()
    if val and not (
        val.startswith("/avatars/preset/")
        or val.startswith("/api/uploads/avatars/")
        or val.startswith("/api/avatars/obj/")
        or val.startswith("data:image/")
    ):
        raise HTTPException(status_code=400, detail="Avatar must be a preset path, hosted URL, or data:image URL")
    # If a fresh data: URL was sent (e.g. user generated an avatar in the picker),
    # materialise it to disk before persisting so user docs stay small.
    if val.startswith("data:image/"):
        val = materialise_avatar(val) or ""
    await db.users.update_one({"id": user["id"]}, {"$set": {"avatar_url": val}})
    return {"ok": True, "avatar_url": val}
