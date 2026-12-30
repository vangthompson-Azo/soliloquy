"""Regenerate starter-persona avatars via Gemini Nano Banana.

Reads the 6 starter prompts from `STARTER_PERSONAS[*].avatar_prompt`, calls the
same Nano Banana model the user-facing avatar picker uses, and materialises the
PNGs through `sl_avatar_storage`. The resulting served URLs are written into
the `starter_avatars` Mongo collection (one doc per starter id) so the public
marketplace + sandbox can resolve them without rerunning the model.

Idempotent: re-running re-renders and overwrites. Skips a starter that
already has a usable avatar unless `force=True`. Calling the route as an
admin/superadmin runs the regen out-of-band (no quota cost, no blocking).
"""
from __future__ import annotations
import asyncio
import uuid
from typing import Optional

from emergentintegrations.llm.chat import LlmChat, UserMessage

from sl_core import db, logger, EMERGENT_LLM_KEY, STARTER_PERSONAS, now_iso
from sl_avatar_storage import materialise_avatar


async def _generate_one(starter: dict) -> Optional[str]:
    """Render one starter avatar with Nano Banana. Returns the served URL."""
    prompt = (starter.get("avatar_prompt") or "").strip()
    if not prompt:
        logger.warning("[starter-avatars] starter %s has no avatar_prompt; skipping", starter.get("id"))
        return None
    if not EMERGENT_LLM_KEY:
        logger.error("[starter-avatars] EMERGENT_LLM_KEY missing — cannot render")
        return None
    try:
        chat = (
            LlmChat(
                api_key=EMERGENT_LLM_KEY,
                session_id=f"starter-avatar-{starter['id']}-{uuid.uuid4().hex[:6]}",
                system_message="You are an avatar generator. Produce one square character portrait image only.",
            )
            .with_model("gemini", "gemini-3.1-flash-image-preview")
            .with_params(modalities=["image", "text"])
        )
        _text, images = await chat.send_message_multimodal_response(UserMessage(text=prompt))
    except Exception:
        logger.exception("[starter-avatars] generation failed for %s", starter.get("id"))
        return None
    if not images:
        logger.warning("[starter-avatars] no image returned for %s", starter.get("id"))
        return None
    img = images[0]
    mime = img.get("mime_type", "image/png")
    served = materialise_avatar(f"data:{mime};base64,{img['data']}")
    if not served:
        logger.warning("[starter-avatars] could not materialise %s", starter.get("id"))
        return None
    return served


async def regen_starter_avatars(force: bool = False) -> dict:
    """Walk all STARTER_PERSONAS and regenerate avatars where needed.

    Returns `{rendered: [...], skipped: [...], failed: [...]}` for visibility.
    """
    rendered: list[dict] = []
    skipped: list[str] = []
    failed: list[str] = []
    for starter in STARTER_PERSONAS:
        sid = starter["id"]
        if not force:
            existing = await db.starter_avatars.find_one({"id": sid})
            if existing and existing.get("avatar_url"):
                skipped.append(sid)
                continue
        url = await _generate_one(starter)
        if not url:
            failed.append(sid)
            continue
        await db.starter_avatars.update_one(
            {"id": sid},
            {"$set": {
                "id": sid,
                "name": starter["name"],
                "avatar_url": url,
                "rendered_at": now_iso(),
                "prompt": starter.get("avatar_prompt", ""),
            }},
            upsert=True,
        )
        rendered.append({"id": sid, "name": starter["name"], "avatar_url": url})
        # Friendly pacing so we don't smash the Gemini endpoint.
        await asyncio.sleep(0.4)
    return {"rendered": rendered, "skipped": skipped, "failed": failed}


__all__ = ["regen_starter_avatars"]
