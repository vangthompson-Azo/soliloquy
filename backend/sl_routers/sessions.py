"""Sessions + turns (text/audio) + SSE streaming."""
import asyncio
import re
import uuid
import json
import base64
from typing import List

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from sl_core import (
    db,
    logger,
    now_iso,
    SessionCreate,
    SceneUpdate,
    SessionOut,
    MessageOut,
    TurnTextIn,
    DiceRollIn,
    TTRPG_DC_LADDER,
    get_current_user,
    GUARDRAIL_EVERY_N_TURNS,
    GUARDRAIL_DRIFT_AUDIT_THRESHOLD,
)
from sl_services import (
    load_persona,
    enforce_turn_quota,
    generate_reply,
    make_llm_chat,
    parse_meta,
    _split_meta_and_text,
    _compose_user_prompt,
    extract_actions,
    synthesize,
    synthesize_stream,
    transcribe,
    UserMessage,
    TextDelta,
    StreamDone,
)
from sl_moderation import screen_turn
from sl_format_agent import format_reply, clean_for_tts
from sl_guardrail_agent import check_drift
from sl_core import is_staff
from sl_rate_limit import consume as rl_consume


router = APIRouter(tags=["sessions"])


# SEC-002: /voice/stream re-synthesises TTS audio for an already-persisted
# assistant message. It is NOT billable (no LLM call, no $0.025/turn). But it
# does cost real TTS budget, so cap it per-user to defeat looping scripts.
# 120 re-synths/hour/user comfortably supports replay button mashing without
# letting a free-tier user binge unbounded ElevenLabs audio.
_VOICE_STREAM_WINDOW = 60 * 60
_VOICE_STREAM_LIMIT = 120


def _strip_mongo_id(doc: dict) -> dict:
    """Defensive helper — Motor's `insert_one` MUTATES the dict to attach the
    BSON `_id`, which is not JSON-serialisable. Three of our turn endpoints
    return this dict; forgetting to pop `_id` was the root cause of a prod-
    breaking HTTP 500 caught in iter15. Call this on the returned copy."""
    if isinstance(doc, dict):
        doc.pop("_id", None)
    return doc


def _attach_actions(msg: dict) -> dict:
    """Compute `actions` from raw text for assistant messages that don't have them
    stored yet (legacy rows). Kept idempotent — won't overwrite stored actions."""
    if not msg or msg.get("role") != "assistant":
        msg["actions"] = []
        return msg
    if "actions" in msg and isinstance(msg["actions"], list):
        return msg
    _, acts = extract_actions(msg.get("text") or "")
    msg["actions"] = acts
    return msg


def _should_run_guardrail(turn_count: int) -> bool:
    """Cheap modulo gate — N=5 means turns 5, 10, 15… get checked. Disabled
    globally when GUARDRAIL_EVERY_N_TURNS is 0."""
    if GUARDRAIL_EVERY_N_TURNS <= 0 or turn_count <= 0:
        return False
    return turn_count % GUARDRAIL_EVERY_N_TURNS == 0


# Character-triggered document generation — regex trigger for phrases that
# clearly signal "produce a downloadable artifact". Ordered by specificity to
# reduce false positives. The heuristic is conservative on purpose; we'd
# rather miss an implicit request than surprise the operator with an
# unexpected doc when they just wanted the character to talk about it.
_DOC_REQUEST_RE = re.compile(
    r"\b("
    # explicit "make me a document" style
    r"(make|create|generate|write|draft|build|prepare|put together)\s+(me\s+)?(up\s+)?(a|an|the)?\s*"
    r"(document|doc|pdf|list|plan|worksheet|guide|outline|schedule|itinerary|summary|"
    r"report|letter|essay|cheat[- ]?sheet|breakdown|writeup|write[- ]?up)"
    r"|"
    # "give me a downloadable"
    r"(give|send|hand|deliver|export)\s+(me\s+)?(a|an|the)?\s*(downloadable|printable|saveable)"
    r"|"
    # "put this in a document"
    r"(put|save|export|dump|drop)\s+(this|that|it|everything|all\s+of\s+this|this\s+whole\s+thing)\s+in(to)?\s+"
    r"(a\s+)?(document|doc|pdf|file|list|plan)"
    r"|"
    # "write it up as X"
    r"(write|type)\s+(it|this|that)\s+up\s+as"
    r"|"
    # "can you make me X"
    r"can\s+you\s+(make|create|generate|write|draft)\s+(me\s+)?(a|an|the)?\s*"
    r"(document|pdf|list|plan|guide|worksheet)"
    r")\b",
    re.IGNORECASE,
)


def _looks_like_doc_request(text: str) -> bool:
    """Heuristic: does the operator's message read as an ask for a
    downloadable artifact? Fires the auto-doc pipeline in the background."""
    if not text or len(text) < 12:
        return False
    return _DOC_REQUEST_RE.search(text) is not None


async def _auto_generate_document_async(*, session_id: str, user: dict, instruction: str) -> None:
    """Fire-and-forget: run the document generator with the operator's raw
    message as the instruction, using the same code path the manual modal
    hits. Failures are logged, never surfaced to the client — the primary
    chat reply already returned successfully by the time this task starts.
    """
    try:
        from sl_routers.documents import generate_document, GenerateDocIn
        body = GenerateDocIn(
            session_id=session_id,
            instruction=instruction[:2000],
            title=None,
            format="both",
        )
        await generate_document(body, user=user)
    except Exception:
        # Deliberately swallow — auto-generation is a UX bonus, not a
        # contract. The manual button still works if the operator wants
        # to retry explicitly.
        import logging
        logging.getLogger("sl.sessions").exception("[auto-doc] background generation failed")


async def _run_guardrail_async(
    *,
    session_id: str,
    message_id: str,
    persona: dict,
    reply_text: str,
    user_id: str,
):
    """Background drift check. Fires AFTER the reply has been persisted and
    returned to the client, so a slow LLM call (or failure) never blocks the
    user. Stores drift_score on the message and writes to admin_audit on high
    drift. Swallows every exception — guardrail must never crash the session.
    """
    try:
        result = await check_drift(
            archetype=str(persona.get("archetype") or ""),
            objective=str(persona.get("objective") or ""),
            style=str(persona.get("style") or ""),
            reply=reply_text or "",
        )
        score = float(result.get("drift_score") or 0.0)
        issue = result.get("issue")
        await db.messages.update_one(
            {"id": message_id, "session_id": session_id},
            {"$set": {"drift_score": score, "drift_issue": issue}},
        )
        if score >= GUARDRAIL_DRIFT_AUDIT_THRESHOLD:
            await db.admin_audit.insert_one({
                "id": str(uuid.uuid4()),
                "type": "persona_drift",
                "session_id": session_id,
                "message_id": message_id,
                "user_id": user_id,
                "persona_name": persona.get("name"),
                "persona_id": persona.get("id"),
                "drift_score": score,
                "drift_issue": issue,
                "snippet": (reply_text or "")[:280],
                "created_at": now_iso(),
            })
            logger.warning(
                "[guardrail] persona=%s drift=%.2f issue=%s",
                persona.get("name"), score, issue,
            )
    except Exception:
        logger.exception("[guardrail] background check crashed")


# ---- Sessions ----
@router.post("/sessions", response_model=SessionOut)
async def create_session(body: SessionCreate, user: dict = Depends(get_current_user)):
    persona = await load_persona(body.persona_id, user["id"])
    sid = str(uuid.uuid4())
    scene = (body.scene or persona.get("default_scene") or "").strip()
    doc = {
        "id": sid,
        "user_id": user["id"],
        "persona_id": persona["id"],
        "persona_snapshot": persona,
        "scene": scene,
        "created_at": now_iso(),
        "last_active": now_iso(),
        "turn_count": 0,
    }
    await db.sessions.insert_one(doc)
    doc.pop("_id", None)
    return SessionOut(**doc)


@router.put("/sessions/{session_id}/scene", response_model=SessionOut)
async def update_session_scene(session_id: str, body: SceneUpdate, user: dict = Depends(get_current_user)):
    sess = await db.sessions.find_one({"id": session_id, "user_id": user["id"]}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    await db.sessions.update_one({"id": session_id}, {"$set": {"scene": body.scene}})
    sess["scene"] = body.scene
    return SessionOut(**sess)


@router.get("/sessions", response_model=List[SessionOut])
async def list_sessions(user: dict = Depends(get_current_user)):
    docs = await db.sessions.find({"user_id": user["id"]}, {"_id": 0}).sort("last_active", -1).to_list(200)
    return [SessionOut(**d) for d in docs]


@router.get("/sessions/{session_id}", response_model=SessionOut)
async def get_session(session_id: str, user: dict = Depends(get_current_user)):
    doc = await db.sessions.find_one({"id": session_id, "user_id": user["id"]}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Session not found")
    return SessionOut(**doc)


@router.get("/sessions/{session_id}/messages", response_model=List[MessageOut])
async def get_messages(session_id: str, user: dict = Depends(get_current_user)):
    sess = await db.sessions.find_one({"id": session_id, "user_id": user["id"]}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    docs = await db.messages.find({"session_id": session_id}, {"_id": 0}).sort("created_at", 1).to_list(2000)
    return [MessageOut(**_attach_actions(d)) for d in docs]


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str, user: dict = Depends(get_current_user)):
    res = await db.sessions.delete_one({"id": session_id, "user_id": user["id"]})
    await db.messages.delete_many({"session_id": session_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"ok": True}


# ---- TTRPG dice mode ----
@router.get("/ttrpg/dc-ladder")
async def ttrpg_dc_ladder():
    """Public DC ladder — the frontend renders this as the DC picker so the
    dropdown stays in sync with the backend outcome logic without hardcoding
    the ladder in JS."""
    return {"ladder": TTRPG_DC_LADDER}


def _dice_outcome(natural: int, total: int, dc: int) -> str:
    """5e-style outcome: natural 20 always crits, natural 1 always fails.
    Otherwise compare the modified total against the DC.
    """
    if natural == 20:
        return "critical_success"
    if natural == 1:
        return "critical_fail"
    return "pass" if total >= dc else "fail"


@router.post("/sessions/{session_id}/dice", response_model=MessageOut)
async def roll_dice(session_id: str, body: DiceRollIn, user: dict = Depends(get_current_user)):
    """Roll 1d20 + modifier vs a DC, persist the result as a dice card
    message, and return it. Available only inside TTRPG-tagged sessions.

    The next assistant turn will see this card in the transcript and can
    narrate the outcome (Claude reacts to the "you rolled 14 vs DC 15 → fail"
    line just like a human GM would).
    """
    sess = await db.sessions.find_one({"id": session_id, "user_id": user["id"]}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")

    # Gate to TTRPG personas only. Both the live persona doc AND the frozen
    # persona_snapshot are checked so mid-session category changes can't
    # accidentally lock a running campaign out of dice.
    persona = sess.get("persona_snapshot") or {}
    if (persona.get("category") or "").lower() != "ttrpg":
        # Fall back to a live lookup in case the snapshot is stale
        live = await db.personas.find_one({"id": sess.get("persona_id")}, {"category": 1, "_id": 0})
        if not live or (live.get("category") or "").lower() != "ttrpg":
            raise HTTPException(status_code=400, detail="Dice mode is only available for TTRPG personas")

    import secrets
    # Cryptographically-random 1d20 — secrets.randbelow uses the OS RNG so a
    # curious player can't predict rolls (matters for high-stakes campaigns).
    natural = secrets.randbelow(20) + 1
    total = natural + int(body.modifier or 0)
    outcome = _dice_outcome(natural, total, int(body.dc))

    dice_meta = {
        "notation": "1d20",
        "natural": natural,
        "modifier": int(body.modifier or 0),
        "total": total,
        "dc": int(body.dc),
        "outcome": outcome,
        "purpose": (body.purpose or "").strip(),
    }

    # Human-readable transcript line — this is what the LLM sees in context
    # when generating the next assistant reply, so it narrates the outcome
    # like a proper GM.
    outcome_word = {
        "critical_success": "CRITICAL SUCCESS",
        "pass": "SUCCESS",
        "fail": "FAILURE",
        "critical_fail": "CRITICAL FAILURE",
    }[outcome]
    purpose_frag = f" ({dice_meta['purpose']})" if dice_meta["purpose"] else ""
    mod_frag = ""
    if dice_meta["modifier"] > 0:
        mod_frag = f" + {dice_meta['modifier']}"
    elif dice_meta["modifier"] < 0:
        mod_frag = f" − {abs(dice_meta['modifier'])}"
    text = (
        f"[Dice roll{purpose_frag}: 1d20 = {natural}{mod_frag} "
        f"→ total {total} vs DC {dice_meta['dc']} · {outcome_word}]"
    )

    msg = {
        "id": str(uuid.uuid4()),
        "session_id": session_id,
        "role": "user",
        "text": text,
        "created_at": now_iso(),
        "kind": "dice",
        "dice_meta": dice_meta,
    }
    await db.messages.insert_one(msg)
    await db.sessions.update_one(
        {"id": session_id},
        {"$set": {"last_active": now_iso()}},
    )
    msg.pop("_id", None)
    return MessageOut(**msg)


# ---- Turns (non-streaming) ----
@router.post("/sessions/{session_id}/turn/text", response_model=MessageOut)
async def turn_text(session_id: str, body: TurnTextIn, user: dict = Depends(get_current_user)):
    sess = await db.sessions.find_one({"id": session_id, "user_id": user["id"]}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")

    # Mr. Royce screens every operator turn before the persona reply or the
    # quota tick. Hard flags short-circuit with HTTP 451 and a structured
    # warning payload; soft flags allow the turn but attach a warning header.
    # Persona snapshot is forwarded so per-character moderation overrides
    # (is_private + allow_dark_themes etc) can suppress soft-tier matches.
    royce = await screen_turn(
        user=user,
        session_id=session_id,
        text=body.text,
        persona=sess.get("persona_snapshot"),
        session=sess,
    )
    if royce.get("blocked"):
        raise HTTPException(status_code=451, detail={"royce": royce.get("warning"), "moderation": "blocked"})

    await enforce_turn_quota(user)
    persona = sess["persona_snapshot"]

    user_msg = {
        "id": str(uuid.uuid4()),
        "session_id": session_id,
        "role": "user",
        "text": body.text,
        "audio_b64": None,
        "created_at": now_iso(),
    }
    await db.messages.insert_one(user_msg)

    reply, meta = await generate_reply(
        session_id, persona, body.text,
        nsfw=bool(user.get("nsfw_enabled")),
        scene=sess.get("scene", ""),
    )
    # Format Agent: split the raw LLM output into (chat_text, tts_text). The
    # chat bubble may keep light markdown for readability; TTS receives only
    # spoken words — no `*laughs*`, `[sigh]`, asterisks, or emoji. For
    # ElevenLabs personas we preserve the audio-tag whitelist (`[gasps]`,
    # `[laughs]`, etc.) so the engine vocalises them instead of dropping them.
    is_eleven = bool(persona.get("voice_provider") == "elevenlabs")
    chat_text, tts_text = format_reply(reply, preserve_audio_tags=is_eleven)
    audio = await synthesize(tts_text or chat_text, persona.get("voice", "onyx"), float(persona.get("speed", 1.0)), persona)
    audio_b64 = base64.b64encode(audio).decode()
    _, actions = extract_actions(reply)

    asst_msg = {
        "id": str(uuid.uuid4()),
        "session_id": session_id,
        "role": "assistant",
        "text": chat_text or reply,
        "audio_b64": audio_b64,
        "mood": meta.get("mood"),
        "progress": meta.get("progress"),
        "intent": meta.get("intent"),
        "actions": actions,
        "created_at": now_iso(),
    }
    await db.messages.insert_one(asst_msg)
    await db.sessions.update_one(
        {"id": session_id},
        {"$set": {"last_active": now_iso()}, "$inc": {"turn_count": 1}},
    )
    # Guardrail Agent — fire-and-forget drift check on every Nth turn. Runs in
    # the background so it never adds latency to the user-facing response.
    new_turn_count = int(sess.get("turn_count") or 0) + 1
    if _should_run_guardrail(new_turn_count):
        asyncio.create_task(_run_guardrail_async(
            session_id=session_id,
            message_id=asst_msg["id"],
            persona=persona,
            reply_text=chat_text or reply,
            user_id=user["id"],
        ))
    # Character-triggered document generation — if the operator asked for a
    # doc in natural language AND the persona has can_use_documents enabled,
    # kick off a fire-and-forget generation in the background so the user
    # gets both the character's chat reply AND a downloadable artifact
    # without touching the documents modal. The generated doc lands in the
    # sidebar via /sessions/{sid}/documents on next poll.
    if persona.get("can_use_documents") and _looks_like_doc_request(body.text):
        asyncio.create_task(_auto_generate_document_async(
            session_id=session_id,
            user=user,
            instruction=body.text,
        ))
    asst_msg.pop("_id", None)
    # Attach Royce soft-warning if one fired (hard was already raised above).
    if royce.get("warning"):
        asst_msg["royce_warning"] = royce["warning"]
    return MessageOut(**_strip_mongo_id(asst_msg))


@router.post("/sessions/{session_id}/turn/audio")
async def turn_audio(session_id: str, audio: UploadFile = File(...), user: dict = Depends(get_current_user)):
    sess = await db.sessions.find_one({"id": session_id, "user_id": user["id"]}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    await enforce_turn_quota(user)
    persona = sess["persona_snapshot"]

    raw = await audio.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty audio")
    transcript = await transcribe(raw, audio.filename or "audio.webm")
    if not transcript.strip():
        raise HTTPException(status_code=400, detail="Could not transcribe audio. Try again.")

    # Royce screens the transcript before the persona replies. Persona
    # snapshot is forwarded so per-character moderation overrides are honoured
    # exactly like the text-turn path.
    royce = await screen_turn(
        user=user,
        session_id=session_id,
        text=transcript,
        persona=sess.get("persona_snapshot"),
        session=sess,
    )
    if royce.get("blocked"):
        raise HTTPException(status_code=451, detail={"royce": royce.get("warning"), "moderation": "blocked"})

    user_msg = {
        "id": str(uuid.uuid4()),
        "session_id": session_id,
        "role": "user",
        "text": transcript,
        "audio_b64": None,
        "created_at": now_iso(),
    }
    await db.messages.insert_one(user_msg)

    reply, meta = await generate_reply(
        session_id, persona, transcript,
        nsfw=bool(user.get("nsfw_enabled")),
        scene=sess.get("scene", ""),
    )
    # Format Agent — separate chat-readable text from TTS-clean text. ElevenLabs
    # personas preserve the audio-tag whitelist for TTS-side vocalisation.
    is_eleven = bool(persona.get("voice_provider") == "elevenlabs")
    chat_text, tts_text = format_reply(reply, preserve_audio_tags=is_eleven)
    audio_bytes = await synthesize(tts_text or chat_text, persona.get("voice", "onyx"), float(persona.get("speed", 1.0)), persona)
    audio_b64 = base64.b64encode(audio_bytes).decode()
    _, actions = extract_actions(reply)

    asst_msg = {
        "id": str(uuid.uuid4()),
        "session_id": session_id,
        "role": "assistant",
        "text": chat_text or reply,
        "audio_b64": audio_b64,
        "mood": meta.get("mood"),
        "progress": meta.get("progress"),
        "intent": meta.get("intent"),
        "actions": actions,
        "created_at": now_iso(),
    }
    await db.messages.insert_one(asst_msg)
    await db.sessions.update_one(
        {"id": session_id},
        {"$set": {"last_active": now_iso()}, "$inc": {"turn_count": 1}},
    )
    new_turn_count = int(sess.get("turn_count") or 0) + 1
    if _should_run_guardrail(new_turn_count):
        asyncio.create_task(_run_guardrail_async(
            session_id=session_id,
            message_id=asst_msg["id"],
            persona=persona,
            reply_text=chat_text or reply,
            user_id=user["id"],
        ))
    out_asst = _strip_mongo_id({**asst_msg})
    out_user = _strip_mongo_id({**user_msg})
    if royce.get("warning"):
        out_asst["royce_warning"] = royce["warning"]
    return {"user_message": out_user, "assistant_message": out_asst}


# ---- SSE streaming turn ----
@router.post("/sessions/{session_id}/turn/stream")
async def turn_stream(session_id: str, body: TurnTextIn, request: Request, user: dict = Depends(get_current_user)):
    sess = await db.sessions.find_one({"id": session_id, "user_id": user["id"]}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    # When the frontend will call the new /voice/stream endpoint right after
    # the SSE `done` event arrives, it passes `?stream_audio=false` so we skip
    # the slow inline TTS round-trip. This cuts the SSE response time from
    # ~2.5s to ~LLM-only (~600ms).
    stream_audio = request.query_params.get("stream_audio", "true").lower() != "false"
    # Royce gate BEFORE we open the stream — a hard flag short-circuits with
    # 451 just like the non-streaming endpoints; a soft flag emits a `royce`
    # event mid-stream so the modal can fire without blocking the reply.
    # Persona snapshot is forwarded so per-character moderation overrides are
    # honoured here too.
    royce = await screen_turn(
        user=user,
        session_id=session_id,
        text=body.text,
        persona=sess.get("persona_snapshot"),
        session=sess,
    )
    if royce.get("blocked"):
        raise HTTPException(status_code=451, detail={"royce": royce.get("warning"), "moderation": "blocked"})
    await enforce_turn_quota(user)
    persona = sess["persona_snapshot"]

    async def gen():
        # Soft-warning emitted at the very start of the SSE stream so the
        # frontend can render the Royce modal in parallel with the persona reply.
        if royce.get("warning"):
            yield f"data: {json.dumps({'type': 'royce', 'warning': royce['warning']})}\n\n"
        # Persist user message first
        user_msg = {
            "id": str(uuid.uuid4()),
            "session_id": session_id,
            "role": "user",
            "text": body.text,
            "audio_b64": None,
            "created_at": now_iso(),
        }
        await db.messages.insert_one(user_msg)
        yield f"data: {json.dumps({'type': 'user', 'id': user_msg['id'], 'text': user_msg['text']})}\n\n"

        history = await db.messages.find({"session_id": session_id}, {"_id": 0}).sort("created_at", 1).to_list(200)
        history = [h for h in history if h["id"] != user_msg["id"]]
        composed = _compose_user_prompt(history, body.text, persona)
        # Same attachment-context prepend as the non-streaming path. We do it
        # inline (no shared helper) because importing `session_attachment_context`
        # at module top would create a circular import (documents -> services
        # -> sessions). Lazy import keeps the dependency edge clean.
        if persona.get("can_use_documents"):
            try:
                from sl_routers.documents import session_attachment_context
                attachment_ctx = await session_attachment_context(session_id)
                if attachment_ctx:
                    composed = attachment_ctx + "\n\n" + composed
            except Exception:
                pass

        chat = make_llm_chat(
            session_id, persona,
            nsfw=bool(user.get("nsfw_enabled")),
            scene=sess.get("scene", ""),
        )

        state = "meta"
        meta_buf = ""
        text_buf = ""
        meta_emitted = False
        try:
            async for ev in chat.stream_message(UserMessage(text=composed)):
                if isinstance(ev, TextDelta):
                    content = ev.content or ""
                    if not content:
                        continue
                    if state == "meta":
                        meta_buf += content
                        if "]" in meta_buf:
                            idx = meta_buf.index("]")
                            meta_chunk = meta_buf[: idx + 1]
                            rest = meta_buf[idx + 1:].lstrip("\n ")
                            meta = (
                                _split_meta_and_text(meta_chunk + "\n")[1]
                                if meta_chunk.startswith("[META")
                                else parse_meta(meta_chunk)
                            )
                            yield f"data: {json.dumps({'type': 'meta', **meta})}\n\n"
                            meta_emitted = True
                            state = "text"
                            if rest:
                                text_buf += rest
                                yield f"data: {json.dumps({'type': 'delta', 'content': rest})}\n\n"
                    else:
                        text_buf += content
                        yield f"data: {json.dumps({'type': 'delta', 'content': content})}\n\n"
                elif isinstance(ev, StreamDone):
                    break
        except Exception as e:
            logger.exception("LLM stream failed")
            yield f"data: {json.dumps({'type': 'error', 'detail': str(e)})}\n\n"
            return

        if not meta_emitted:
            spoken, meta = _split_meta_and_text(meta_buf + text_buf)
            text_buf = spoken or (meta_buf + text_buf).strip()
            yield f"data: {json.dumps({'type': 'meta', **meta})}\n\n"

        spoken_text = text_buf.strip()
        # Format Agent — clean stage directions + markdown out for TTS only.
        # The chat bubble keeps the lighter clean (stage directions stripped
        # so the user doesn't see something the AI never voiced). ElevenLabs
        # personas preserve `[gasps]`/`[laughs]` audio tags for TTS-side
        # vocalisation.
        is_eleven = bool(persona.get("voice_provider") == "elevenlabs")
        chat_text, tts_text = format_reply(spoken_text, preserve_audio_tags=is_eleven)
        audio_b64 = ""
        if stream_audio:
            try:
                audio_bytes = await synthesize(
                    (tts_text or chat_text or "..."),
                    persona.get("voice", "onyx"),
                    float(persona.get("speed", 1.0)),
                    persona,
                )
                audio_b64 = base64.b64encode(audio_bytes).decode()
            except Exception:
                logger.exception("TTS failed")
                audio_b64 = ""

        _, last_meta = _split_meta_and_text(meta_buf + ("\n" + text_buf if state == "text" else ""))
        _, actions = extract_actions(spoken_text)
        asst_id = str(uuid.uuid4())
        asst_msg = {
            "id": asst_id,
            "session_id": session_id,
            "role": "assistant",
            "text": chat_text or spoken_text,
            "audio_b64": audio_b64,
            "mood": last_meta.get("mood"),
            "progress": last_meta.get("progress"),
            "intent": last_meta.get("intent"),
            "actions": actions,
            "created_at": now_iso(),
        }
        await db.messages.insert_one(asst_msg)
        await db.sessions.update_one(
            {"id": session_id},
            {"$set": {"last_active": now_iso()}, "$inc": {"turn_count": 1}},
        )
        new_turn_count = int(sess.get("turn_count") or 0) + 1
        if _should_run_guardrail(new_turn_count):
            asyncio.create_task(_run_guardrail_async(
                session_id=session_id,
                message_id=asst_id,
                persona=persona,
                reply_text=chat_text or spoken_text,
                user_id=user["id"],
            ))

        yield f"data: {json.dumps({'type': 'audio', 'b64': audio_b64})}\n\n"
        yield f"data: {json.dumps({'type': 'done', 'id': asst_id, 'text': spoken_text, 'mood': last_meta.get('mood'), 'progress': last_meta.get('progress'), 'intent': last_meta.get('intent'), 'actions': actions})}\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


# =============================================================================
# Streaming TTS — separated from the LLM/text turn so the cockpit can play
# audio for an already-generated assistant message with near-zero first-byte
# latency. Mounted at:
#
#   POST /sessions/{session_id}/voice/stream   { "message_id": "<asst_msg_id>" }
#
# Returns audio/mpeg as chunked transfer encoding. The frontend feeds the
# chunks into a MediaSource Extensions SourceBuffer so playback begins as
# soon as the first ~4KB lands (typically ~200-400ms).
#
# Falls back to ElevenLabs Flash v2.5 when the persona uses ElevenLabs,
# otherwise streams OpenAI tts-1 in chunked mode.
# =============================================================================
class VoiceStreamIn(BaseModel):
    # SEC-002 hardening: we no longer trust client-supplied `text` for
    # re-synthesis — that would let a free user feed arbitrary prompts into
    # the TTS engine with no quota. The endpoint now ALWAYS looks up the
    # owned assistant message by id and re-synthesises its persisted text.
    message_id: str


@router.post("/sessions/{session_id}/voice/stream")
async def voice_stream(session_id: str, body: VoiceStreamIn, user: dict = Depends(get_current_user)):
    # Per-user soft rate limit so free accounts can't loop re-synthesis.
    if not is_staff(user):
        over, retry = rl_consume("voice_stream", user["id"], _VOICE_STREAM_WINDOW, _VOICE_STREAM_LIMIT)
        if over:
            raise HTTPException(
                status_code=429,
                detail="Audio rate limit reached. Try again shortly.",
                headers={"Retry-After": str(retry)},
            )
    sess = await db.sessions.find_one({"id": session_id, "user_id": user["id"]}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")

    msg = await db.messages.find_one(
        {"id": body.message_id, "session_id": session_id, "role": "assistant"},
        {"_id": 0, "text": 1},
    )
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")
    spoken_text = (msg.get("text") or "").strip()
    if not spoken_text:
        raise HTTPException(status_code=400, detail="Nothing to speak")

    persona = sess["persona_snapshot"]
    is_eleven = bool(persona.get("voice_provider") == "elevenlabs")
    tts_text = clean_for_tts(spoken_text, preserve_audio_tags=is_eleven) or spoken_text

    async def iter_audio():
        try:
            async for chunk in synthesize_stream(
                tts_text,
                persona.get("voice", "onyx"),
                float(persona.get("speed", 1.0)),
                persona,
            ):
                yield chunk
        except Exception:
            logger.exception("voice_stream upstream crashed")
            return

    return StreamingResponse(
        iter_audio(),
        media_type="audio/mpeg",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
