"""Prompt helper + transcript exports.

`POST /api/prompt-helper`
  Takes a rough user draft and runs it through a low-cost LLM pass to clean
  up grammar, sharpen intent, and strip filler. Returns the polished text.
  Uses Claude Haiku for fast / cheap inference (~$0.0002/call). Rate limited
  per user; paid tiers get more.

`GET /api/sessions/{id}/export.md`
  Returns the full transcript as a markdown document. Includes persona
  metadata, scene, every turn with timestamps + mood. Suitable for archiving
  or pasting into a sheet. Auth required; only the session owner can export.

`GET /api/sessions/{id}/export.pdf`
  Same content as the markdown export, rendered to a PDF via reportlab.
  Cockpit-aesthetic styling (monospace, dark accents).
"""
from __future__ import annotations
import io
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from emergentintegrations.llm.chat import LlmChat, UserMessage

from sl_core import db, logger, get_current_user, EMERGENT_LLM_KEY, is_staff


router = APIRouter(tags=["helpers"])


class PromptHelperIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    # Optional mode: "polish" (default) cleans up grammar + filler.
    # "expand" turns a one-line idea into 2-3 sentences. "shorten" condenses.
    mode: str = Field(default="polish")


_MODE_INSTRUCTIONS = {
    "polish": (
        "Clean up grammar, spelling, and filler. Keep the user's voice and "
        "intent intact. Don't change meaning. Don't add new ideas. Return "
        "ONLY the cleaned text, no commentary, no quotes around it."
    ),
    "expand": (
        "The user has a short draft. Expand it into 2-3 sentences that say "
        "the same thing with more clarity and detail. Keep the user's voice "
        "and intent. Return ONLY the expanded text, no commentary."
    ),
    "shorten": (
        "The user has a wordy draft. Condense it to the shortest version "
        "that preserves all key information. Keep their voice. Return ONLY "
        "the shortened text, no commentary."
    ),
}


@router.post("/prompt-helper")
async def prompt_helper(body: PromptHelperIn, user: dict = Depends(get_current_user)):
    """Polish / expand / shorten a user's rough draft via Claude Haiku.

    Rate-limited: 30 calls/hour for free, 200/hour for paid. The limit is
    advisory — we count + log but only hard-block at 5× the limit to keep
    the UX forgiving."""
    mode = body.mode if body.mode in _MODE_INSTRUCTIONS else "polish"
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text is empty")

    # Soft rate limit (in-memory could be ideal — Mongo is heavy for this —
    # but we keep it in the user doc so it persists across pod restarts).
    from datetime import timedelta
    now = datetime.now(timezone.utc)
    hour_key = now.strftime("%Y-%m-%dT%H")
    used = user.get("prompt_helper_usage", {}) or {}
    used_count = used.get(hour_key, 0)
    tier = user.get("subscription_tier", "free")
    limit = 200 if tier in ("pro", "studio") else 30
    if used_count >= limit * 5 and not is_staff(user):
        raise HTTPException(
            status_code=429,
            detail=f"Hourly prompt-helper limit reached ({limit}/hr soft, 5× hard). Try again next hour.",
        )

    sys_prompt = (
        "You are a writing assistant that rewrites short text drafts. "
        + _MODE_INSTRUCTIONS[mode]
        + "\nNEVER include explanations, quotes, prefixes like 'Here is...', or "
          "any text other than the rewritten version."
    )
    try:
        chat = LlmChat(
            api_key=EMERGENT_LLM_KEY,
            session_id=f"prompt-helper-{user['id']}-{hour_key}",
            system_message=sys_prompt,
        ).with_model("anthropic", "claude-haiku-4-5")
        resp = await chat.send_message(UserMessage(text=text))
    except Exception as e:
        logger.exception("[prompt-helper] LLM call failed")
        raise HTTPException(status_code=502, detail=f"LLM call failed: {str(e)[:120]}")

    # Persist usage counter (best-effort; absence of update doesn't break the call).
    try:
        await db.users.update_one(
            {"id": user["id"]},
            {"$set": {f"prompt_helper_usage.{hour_key}": used_count + 1}},
        )
    except Exception:
        pass

    return {"text": (resp or "").strip(), "mode": mode}


# ============================================================================
# Transcript exports — Markdown + PDF
# ============================================================================
def _format_timestamp(iso: Optional[str]) -> str:
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return iso[:19]


async def _load_session_for_export(session_id: str, user: dict) -> tuple[dict, list]:
    sess = await db.sessions.find_one(
        {"id": session_id, "user_id": user["id"]}, {"_id": 0},
    )
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    messages = await db.messages.find(
        {"session_id": session_id},
        {"_id": 0, "role": 1, "text": 1, "actions": 1, "mood": 1, "created_at": 1},
        sort=[("created_at", 1)],
    ).to_list(2000)
    return sess, messages


def _build_markdown(sess: dict, messages: list) -> str:
    persona = sess.get("persona_snapshot") or {}
    lines = []
    lines.append(f"# {persona.get('name', 'Untitled')} — Transcript")
    lines.append("")
    lines.append(f"_Exported from Soliloquy on {_format_timestamp(datetime.now(timezone.utc).isoformat())}_")
    lines.append("")
    lines.append("## Persona")
    lines.append(f"- **Name**: {persona.get('name', '')}")
    lines.append(f"- **Archetype**: {persona.get('archetype', '')}")
    lines.append(f"- **Style**: {persona.get('style', '')}")
    lines.append(f"- **Objective**: {persona.get('objective', '')}")
    if persona.get("backstory"):
        lines.append(f"- **Backstory**: {persona['backstory']}")
    lines.append("")
    if sess.get("scene"):
        lines.append("## Scene")
        lines.append(sess["scene"])
        lines.append("")
    lines.append("## Session metadata")
    lines.append(f"- **Started**: {_format_timestamp(sess.get('created_at'))}")
    lines.append(f"- **Last active**: {_format_timestamp(sess.get('last_active'))}")
    lines.append(f"- **Turns**: {sess.get('turn_count', len([m for m in messages if m.get('role') == 'user']))}")
    lines.append("")
    lines.append("## Transcript")
    lines.append("")
    for msg in messages:
        role = msg.get("role", "?")
        speaker = persona.get("name", "Character") if role == "assistant" else "You"
        ts = _format_timestamp(msg.get("created_at"))
        text = (msg.get("text") or "").strip()
        actions = msg.get("actions") or []
        mood = msg.get("mood")
        meta_bits = [b for b in [ts, mood] if b]
        meta_str = f" — _{' · '.join(meta_bits)}_" if meta_bits else ""
        lines.append(f"**{speaker}**{meta_str}")
        if actions:
            for a in actions:
                lines.append(f"> *{a}*")
        lines.append("")
        lines.append(text)
        lines.append("")
    lines.append("---")
    lines.append("_Generated by Soliloquy. Do not reproduce without operator consent._")
    return "\n".join(lines)


@router.get("/sessions/{session_id}/export.md")
async def export_session_md(session_id: str, user: dict = Depends(get_current_user)):
    sess, messages = await _load_session_for_export(session_id, user)
    body = _build_markdown(sess, messages)
    persona_name = (sess.get("persona_snapshot") or {}).get("name", "session")
    safe_name = "".join(c if c.isalnum() else "-" for c in persona_name.lower())[:40] or "session"
    fname = f"soliloquy-{safe_name}-{session_id[:8]}.md"
    return Response(
        content=body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/sessions/{session_id}/export.pdf")
async def export_session_pdf(session_id: str, user: dict = Depends(get_current_user)):
    sess, messages = await _load_session_for_export(session_id, user)
    persona = sess.get("persona_snapshot") or {}
    persona_name = persona.get("name", "session")
    safe_name = "".join(c if c.isalnum() else "-" for c in persona_name.lower())[:40] or "session"
    fname = f"soliloquy-{safe_name}-{session_id[:8]}.pdf"

    # reportlab is imported lazily so a missing system dep never breaks the
    # backend boot — only the PDF endpoint.
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import inch
        from reportlab.lib import colors
        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, HRFlowable,
        )
    except Exception:
        logger.exception("[export-pdf] reportlab import failed")
        raise HTTPException(status_code=500, detail="PDF export unavailable on this server")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=letter,
        leftMargin=0.7 * inch, rightMargin=0.7 * inch,
        topMargin=0.7 * inch, bottomMargin=0.7 * inch,
        title=f"{persona_name} — Soliloquy transcript",
        author="Soliloquy",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "title", parent=styles["Title"],
        fontName="Helvetica-Bold", fontSize=22, leading=26,
        textColor=colors.HexColor("#111111"), spaceAfter=8,
    )
    meta_style = ParagraphStyle(
        "meta", parent=styles["Normal"],
        fontName="Helvetica", fontSize=9, leading=12,
        textColor=colors.HexColor("#666666"), spaceAfter=14,
    )
    h2_style = ParagraphStyle(
        "h2", parent=styles["Heading2"],
        fontName="Helvetica-Bold", fontSize=12, leading=16,
        textColor=colors.HexColor("#111111"),
        spaceBefore=10, spaceAfter=6,
    )
    speaker_user = ParagraphStyle(
        "user", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=10, leading=14,
        textColor=colors.HexColor("#00838f"), spaceBefore=10, spaceAfter=2,
    )
    speaker_ai = ParagraphStyle(
        "ai", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=10, leading=14,
        textColor=colors.HexColor("#a85a00"), spaceBefore=10, spaceAfter=2,
    )
    body_style = ParagraphStyle(
        "body", parent=styles["Normal"],
        fontName="Helvetica", fontSize=10.5, leading=14,
        textColor=colors.HexColor("#1a1a1a"), spaceAfter=4,
    )
    action_style = ParagraphStyle(
        "action", parent=styles["Italic"],
        fontName="Helvetica-Oblique", fontSize=9.5, leading=13,
        textColor=colors.HexColor("#666666"),
        leftIndent=14, spaceAfter=2,
    )

    def esc(s: str) -> str:
        return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    story = []
    story.append(Paragraph(f"{esc(persona_name)} — Transcript", title_style))
    story.append(Paragraph(
        f"Exported from Soliloquy · {_format_timestamp(datetime.now(timezone.utc).isoformat())}",
        meta_style,
    ))
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#cccccc")))
    story.append(Spacer(1, 8))

    story.append(Paragraph("Persona", h2_style))
    persona_block = [
        f"<b>Archetype:</b> {esc(persona.get('archetype', ''))}",
        f"<b>Style:</b> {esc(persona.get('style', ''))}",
        f"<b>Objective:</b> {esc(persona.get('objective', ''))}",
    ]
    if persona.get("backstory"):
        persona_block.append(f"<b>Backstory:</b> {esc(persona['backstory'])}")
    for line in persona_block:
        story.append(Paragraph(line, body_style))

    if sess.get("scene"):
        story.append(Paragraph("Scene", h2_style))
        story.append(Paragraph(esc(sess["scene"]), body_style))

    story.append(Paragraph("Transcript", h2_style))
    for msg in messages:
        role = msg.get("role", "?")
        if role == "assistant":
            speaker = persona_name
            sty = speaker_ai
        else:
            speaker = "You"
            sty = speaker_user
        ts = _format_timestamp(msg.get("created_at"))
        mood = msg.get("mood")
        meta_bits = " · ".join([b for b in [ts, mood] if b])
        header = f"{esc(speaker)}" + (f" <font size=8 color='#999'>· {esc(meta_bits)}</font>" if meta_bits else "")
        story.append(Paragraph(header, sty))
        for a in (msg.get("actions") or []):
            story.append(Paragraph(f"<i>* {esc(a)}</i>", action_style))
        text = (msg.get("text") or "").strip()
        if text:
            # Convert single newlines to <br/> for paragraph spacing
            html = esc(text).replace("\n", "<br/>")
            story.append(Paragraph(html, body_style))

    story.append(Spacer(1, 18))
    story.append(HRFlowable(width="100%", thickness=0.3, color=colors.HexColor("#cccccc")))
    story.append(Paragraph(
        "Generated by Soliloquy · Do not reproduce without operator consent.",
        meta_style,
    ))

    try:
        doc.build(story)
    except Exception:
        logger.exception("[export-pdf] reportlab build failed")
        raise HTTPException(status_code=500, detail="Failed to render PDF")

    pdf_bytes = buf.getvalue()
    buf.close()
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
