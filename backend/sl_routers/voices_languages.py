"""Voices, languages, and translation."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from sl_core import (
    db,
    is_staff,
    VOICES,
    TTSPreviewIn,
    TranslateIn,
    MessageTranslateIn,
    get_current_user,
)
from sl_services import synthesize, translate_text
from languages_registry import LANGUAGES, LANGUAGE_STYLES
from sl_rate_limit import consume as rl_consume


router = APIRouter(tags=["voices_languages"])


# SEC-002: per-user rate limits for ad-hoc LLM/TTS endpoints that don't go
# through enforce_turn_quota (which is reserved for billable conversational
# turns). These caps stop a free account from looping the preview endpoints
# indefinitely. Staff (admin/superadmin) bypass.
_TTS_PREVIEW_WINDOW = 60 * 60   # 1 hour
_TTS_PREVIEW_LIMIT = 60         # 60 voice auditions/hour/user
_TRANSLATE_WINDOW = 60 * 60     # 1 hour
_TRANSLATE_LIMIT = 200          # 200 translations/hour/user (transcript switches add up)


def _throttle(name: str, user: dict, window: int, limit: int) -> None:
    if is_staff(user):
        return
    over, retry = rl_consume(name, user["id"], window, limit)
    if over:
        raise HTTPException(
            status_code=429,
            detail="Rate limit reached. Try again shortly.",
            headers={"Retry-After": str(retry)},
        )


@router.get("/")
async def api_root():
    """Health check for /api/ path itself (used by tests)."""
    return {"service": "Soliloquy AI", "status": "ok"}


@router.get("/voices")
async def list_voices():
    return {"voices": VOICES}


@router.post("/tts/preview")
async def tts_preview(body: TTSPreviewIn, user: dict = Depends(get_current_user)):
    _throttle("tts_preview", user, _TTS_PREVIEW_WINDOW, _TTS_PREVIEW_LIMIT)
    audio = await synthesize(body.text, body.voice, body.speed)
    return Response(content=audio, media_type="audio/mpeg")


@router.get("/languages")
async def list_languages():
    return {"languages": LANGUAGES, "styles": LANGUAGE_STYLES}


@router.post("/translate")
async def translate(body: TranslateIn, user: dict = Depends(get_current_user)):
    _throttle("translate", user, _TRANSLATE_WINDOW, _TRANSLATE_LIMIT)
    out = await translate_text(body.text, body.target_lang)
    return {"translated": out, "target_lang": body.target_lang}


@router.post("/messages/{message_id}/translate")
async def translate_message(
    message_id: str,
    body: MessageTranslateIn,
    user: dict = Depends(get_current_user),
):
    _throttle("translate", user, _TRANSLATE_WINDOW, _TRANSLATE_LIMIT)
    msg = await db.messages.find_one({"id": message_id}, {"_id": 0})
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    sess = await db.sessions.find_one(
        {"id": msg["session_id"], "user_id": user["id"]}, {"_id": 0}
    )
    if not sess:
        raise HTTPException(status_code=403, detail="Not your message")
    cache = msg.get("translations") or {}
    if body.target_lang in cache:
        return {"translated": cache[body.target_lang], "cached": True}
    out = await translate_text(msg["text"], body.target_lang)
    await db.messages.update_one(
        {"id": message_id}, {"$set": {f"translations.{body.target_lang}": out}}
    )
    return {"translated": out, "cached": False}
