"""Audio reels — Pro / Studio tier feature."""
import uuid
import base64
import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from sl_core import (
    db,
    now_iso,
    ReelCreate,
    ReelMessageOp,
    ReelOut,
    get_current_user,
)
from sl_services import synthesize


logger = logging.getLogger("soliloquy")


router = APIRouter(tags=["reels"])


def _require_paid(user: dict):
    if user.get("subscription_tier", "free") == "free":
        raise HTTPException(status_code=402, detail="Reels are a Pro / Studio feature. Upgrade to enable.")


@router.get("/reels", response_model=List[ReelOut])
async def list_reels(user: dict = Depends(get_current_user)):
    _require_paid(user)
    docs = await db.reels.find({"user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(200)
    return [ReelOut(**d) for d in docs]


@router.post("/reels", response_model=ReelOut)
async def create_reel(body: ReelCreate, user: dict = Depends(get_current_user)):
    _require_paid(user)
    doc = {
        "id": str(uuid.uuid4()),
        "user_id": user["id"],
        "title": body.title.strip(),
        "message_ids": [],
        "created_at": now_iso(),
    }
    await db.reels.insert_one(doc)
    doc.pop("_id", None)
    return ReelOut(**doc)


@router.post("/reels/{reel_id}/messages", response_model=ReelOut)
async def add_message_to_reel(reel_id: str, body: ReelMessageOp, user: dict = Depends(get_current_user)):
    _require_paid(user)
    reel = await db.reels.find_one({"id": reel_id, "user_id": user["id"]}, {"_id": 0})
    if not reel:
        raise HTTPException(status_code=404, detail="Reel not found")
    msg = await db.messages.find_one({"id": body.message_id, "role": "assistant"}, {"_id": 0})
    if not msg:
        raise HTTPException(status_code=400, detail="Message not found")
    # Streaming-TTS messages have empty audio_b64 — that's fine, /reels/{id}/download
    # re-synthesizes from text + persona snapshot on demand. The only requirement
    # is that the assistant message carries non-empty text so re-synth has input.
    if not (msg.get("audio_b64") or (msg.get("text") or "").strip()):
        raise HTTPException(status_code=400, detail="Message has no audio or text")
    sess = await db.sessions.find_one({"id": msg["session_id"], "user_id": user["id"]}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=403, detail="Not your message")
    if body.message_id in reel["message_ids"]:
        return ReelOut(**reel)
    reel["message_ids"].append(body.message_id)
    await db.reels.update_one({"id": reel_id}, {"$set": {"message_ids": reel["message_ids"]}})
    return ReelOut(**reel)


@router.delete("/reels/{reel_id}/messages/{message_id}", response_model=ReelOut)
async def remove_message_from_reel(reel_id: str, message_id: str, user: dict = Depends(get_current_user)):
    _require_paid(user)
    reel = await db.reels.find_one({"id": reel_id, "user_id": user["id"]}, {"_id": 0})
    if not reel:
        raise HTTPException(status_code=404, detail="Reel not found")
    reel["message_ids"] = [m for m in reel["message_ids"] if m != message_id]
    await db.reels.update_one({"id": reel_id}, {"$set": {"message_ids": reel["message_ids"]}})
    return ReelOut(**reel)


@router.delete("/reels/{reel_id}")
async def delete_reel(reel_id: str, user: dict = Depends(get_current_user)):
    _require_paid(user)
    res = await db.reels.delete_one({"id": reel_id, "user_id": user["id"]})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Reel not found")
    return {"ok": True}


@router.get("/reels/{reel_id}/mixer")
async def reel_mixer(reel_id: str, user: dict = Depends(get_current_user)):
    """Return the mixer FX block for the persona that voiced this reel.

    Used by the frontend to bake the persona's DAW chain into the downloaded
    MP3 via OfflineAudioContext. Without this round-trip the download would
    contain raw TTS only (pitch / reverb / telephone / etc are browser-only).
    Picks the first message's session-persona; for multi-session reels we
    accept that the FX will match the FIRST clip, which is good enough for
    99% of operator-created reels (almost always one persona per reel).
    """
    reel = await db.reels.find_one({"id": reel_id, "user_id": user["id"]}, {"_id": 0})
    if not reel:
        raise HTTPException(status_code=404, detail="Reel not found")
    if not reel.get("message_ids"):
        return {"mixer": {}}
    first_msg = await db.messages.find_one({"id": reel["message_ids"][0]}, {"_id": 0, "session_id": 1})
    if not first_msg:
        return {"mixer": {}}
    sess = await db.sessions.find_one(
        {"id": first_msg.get("session_id")},
        {"_id": 0, "persona_snapshot": 1},
    )
    persona = (sess or {}).get("persona_snapshot") or {}
    # Mirror the Sandbox mixer shape exactly (see Sandbox.jsx where mixerSettings
    # is assembled). The frontend's `buildMixerChain` reads these same keys.
    mixer = {
        "pitch":       float(persona.get("mixer_pitch") or 0),
        "reverb":      float(persona.get("mixer_reverb") or 0),
        "volume":      float(persona.get("mixer_volume") if persona.get("mixer_volume") is not None else 1),
        "eq_low":      float(persona.get("mixer_eq_low") or 0),
        "eq_mid":      float(persona.get("mixer_eq_mid") or 0),
        "eq_high":     float(persona.get("mixer_eq_high") or 0),
        "compressor":  float(persona.get("mixer_compressor") or 0),
        "deesser":     float(persona.get("mixer_deesser") or 0),
        "distortion":  float(persona.get("mixer_distortion") or 0),
        "telephone":   float(persona.get("mixer_telephone") or 0),
        "width":       float(persona.get("mixer_width") or 0),
        "echo":        float(persona.get("mixer_echo") or 0),
        "wobble":      float(persona.get("mixer_wobble") or 0),
    }
    return {"mixer": mixer, "persona_name": persona.get("name", "")}


@router.get("/reels/{reel_id}/download")
async def download_reel(reel_id: str, user: dict = Depends(get_current_user)):
    _require_paid(user)
    reel = await db.reels.find_one({"id": reel_id, "user_id": user["id"]}, {"_id": 0})
    if not reel:
        raise HTTPException(status_code=404, detail="Reel not found")
    if not reel["message_ids"]:
        raise HTTPException(status_code=400, detail="Reel is empty")

    blobs: list[bytes] = []
    for mid in reel["message_ids"]:
        msg = await db.messages.find_one({"id": mid}, {"_id": 0})
        if not msg:
            continue
        # Legacy/audio-turn path — message has inline audio bytes already.
        if msg.get("audio_b64"):
            try:
                blobs.append(base64.b64decode(msg["audio_b64"]))
                continue
            except Exception:
                logger.exception("[reel] bad b64 on msg=%s; falling through to re-synth", mid)

        # Streaming-TTS path — audio was never stored on the message. Re-synth
        # on demand from the saved text + the session's persona snapshot. The
        # persona snapshot is captured at session creation so voice settings
        # stay consistent even if the user later edits the persona.
        text = (msg.get("text") or "").strip()
        if not text:
            continue
        sess = await db.sessions.find_one(
            {"id": msg.get("session_id")},
            {"_id": 0, "persona_snapshot": 1},
        )
        persona = (sess or {}).get("persona_snapshot") or {}
        try:
            audio = await synthesize(
                text,
                persona.get("voice", "onyx"),
                float(persona.get("speed", 1.0)),
                persona,
            )
            if audio:
                blobs.append(audio)
        except Exception:
            logger.exception("[reel] re-synthesis failed for msg=%s; skipping", mid)

    if not blobs:
        raise HTTPException(status_code=400, detail="No audio available in reel messages")
    safe_title = "".join(c for c in reel["title"] if c.isalnum() or c in (" ", "-", "_")).strip()[:60] or "reel"
    return Response(
        content=b"".join(blobs),
        media_type="audio/mpeg",
        headers={"Content-Disposition": f'attachment; filename="{safe_title}.mp3"'},
    )
