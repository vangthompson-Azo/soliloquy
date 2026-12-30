"""Anonymous trial sandbox."""
import uuid
import base64

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from emergentintegrations.llm.chat import LlmChat, UserMessage

from sl_core import (
    db,
    now_iso,
    EMERGENT_LLM_KEY,
    STARTER_PERSONAS,
    TRIAL_PERSONA_ID,
    TRIAL_MAX_TURNS,
    TRIAL_COOKIE,
    trial_sign,
    trial_verify,
)
from sl_services import build_system_prompt, _split_meta_and_text, synthesize
from sl_rate_limit import consume as rl_consume


router = APIRouter(tags=["trial"])

# SEC-001 fix: the cookie-keyed trial is trivially defeatable (clear cookie ->
# fresh allowance). Backstop with a per-IP sliding-window cap so a script can't
# loop unbounded LLM + TTS calls on the platform's keys. 30 turns/hour/IP
# tolerates legitimate try-before-signup users while killing automation.
_TRIAL_IP_WINDOW_SECONDS = 60 * 60   # 1 hour
_TRIAL_IP_LIMIT = 30


def _client_ip(http_request: Request) -> str:
    # SEC-001 (re-audit): Cloudflare sits in front of the K8s ingress in
    # production. CF sets `cf-connecting-ip` to the true visitor IP and
    # rejects any client attempt to override it, so prefer that header.
    # If we ever run without Cloudflare we fall back to the RIGHTMOST entry
    # of `x-forwarded-for` (the closest trusted hop), then to `x-real-ip`,
    # then to the raw socket peer. NEVER trust the leftmost forwarded entry —
    # that is whatever the visitor's browser/script chose to send.
    cf_ip = (http_request.headers.get("cf-connecting-ip") or "").strip()
    if cf_ip:
        return cf_ip
    fwd = http_request.headers.get("x-forwarded-for") or ""
    if fwd:
        parts = [p.strip() for p in fwd.split(",") if p.strip()]
        if parts:
            return parts[-1]
    real_ip = (http_request.headers.get("x-real-ip") or "").strip()
    if real_ip:
        return real_ip
    return (http_request.client.host if http_request.client else "unknown") or "unknown"


async def _get_or_create_trial(http_request: Request, response: Response | None = None) -> dict:
    raw = http_request.cookies.get(TRIAL_COOKIE)
    tid = trial_verify(raw) if raw else None
    if tid:
        rec = await db.trial_sessions.find_one({"id": tid}, {"_id": 0})
        if rec:
            return rec
    tid = str(uuid.uuid4())
    persona = next(p for p in STARTER_PERSONAS if p["id"] == TRIAL_PERSONA_ID)
    rec = {
        "id": tid,
        "persona_id": TRIAL_PERSONA_ID,
        "persona_snapshot": persona,
        "scene": "",
        "messages": [],
        "turns_used": 0,
        "created_at": now_iso(),
    }
    await db.trial_sessions.insert_one(rec)
    if response is not None:
        response.set_cookie(
            key=TRIAL_COOKIE,
            value=trial_sign(tid),
            max_age=60 * 60 * 24 * 30,
            httponly=True,
            samesite="lax",
            secure=True,
        )
    return rec


@router.get("/trial/session")
async def trial_session(http_request: Request, response: Response):
    rec = await _get_or_create_trial(http_request, response)
    return {
        "id": rec["id"],
        "persona": {
            "name": rec["persona_snapshot"]["name"],
            "archetype": rec["persona_snapshot"]["archetype"],
            "objective": rec["persona_snapshot"]["objective"],
            "voice": rec["persona_snapshot"]["voice"],
            "style": rec["persona_snapshot"].get("style", "natural"),
        },
        "messages": rec.get("messages", []),
        "turns_used": rec.get("turns_used", 0),
        "max_turns": TRIAL_MAX_TURNS,
    }


@router.post("/trial/turn")
async def trial_turn(payload: dict, http_request: Request, response: Response):
    # SEC-001: per-IP throttle BEFORE we spend any LLM/TTS budget. Cookieless
    # loop attackers hit this gate first; legitimate trial users get 30
    # turns/hour/IP which is well above the per-cookie TRIAL_MAX_TURNS=3.
    ip = _client_ip(http_request)
    over, retry = rl_consume("trial_turn", ip, _TRIAL_IP_WINDOW_SECONDS, _TRIAL_IP_LIMIT)
    if over:
        raise HTTPException(
            status_code=429,
            detail="Trial usage limit reached from your network. Sign up free to keep talking.",
            headers={"Retry-After": str(retry)},
        )
    rec = await _get_or_create_trial(http_request, response)
    if rec.get("turns_used", 0) >= TRIAL_MAX_TURNS:
        raise HTTPException(status_code=402, detail="Trial limit reached — sign up free to keep talking.")
    text = (payload.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="text required")
    if len(text) > 1000:
        text = text[:1000]

    persona = rec["persona_snapshot"]
    user_msg = {"id": str(uuid.uuid4()), "role": "user", "text": text, "created_at": now_iso()}
    history = rec.get("messages", [])

    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=f"trial-{rec['id']}",
        system_message=build_system_prompt(persona, nsfw=False, scene=""),
    ).with_model("anthropic", "claude-sonnet-4-5-20250929")
    transcript = ""
    if history:
        lines = [f"{'USER' if m['role'] == 'user' else persona['name'].upper()}: {m['text']}" for m in history[-8:]]
        transcript = "\n".join(lines)
    composed = (
        (f"PREVIOUS DIALOGUE:\n{transcript}\n\n" if transcript else "")
        + f"USER: {text}\n\n"
        + f"Respond as {persona['name']}. META line FIRST, then a blank line, then 1-3 short sentences."
    )
    resp = await chat.send_message(UserMessage(text=composed))
    spoken, meta = _split_meta_and_text((resp or "").strip())
    audio = await synthesize(spoken or "...", persona.get("voice", "onyx"), float(persona.get("speed", 1.0)), persona)
    audio_b64 = base64.b64encode(audio).decode()

    asst_msg = {
        "id": str(uuid.uuid4()),
        "role": "assistant",
        "text": spoken,
        "audio_b64": audio_b64,
        "mood": meta.get("mood"),
        "progress": meta.get("progress"),
        "intent": meta.get("intent"),
        "created_at": now_iso(),
    }
    messages = history + [user_msg, asst_msg]
    new_turns = int(rec.get("turns_used", 0)) + 1
    await db.trial_sessions.update_one(
        {"id": rec["id"]},
        {"$set": {"messages": messages, "turns_used": new_turns, "last_active": now_iso()}},
    )
    return {
        "user_message": user_msg,
        "assistant_message": asst_msg,
        "turns_used": new_turns,
        "max_turns": TRIAL_MAX_TURNS,
        "turns_remaining": TRIAL_MAX_TURNS - new_turns,
    }
