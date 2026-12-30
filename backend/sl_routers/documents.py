"""Documents in/out of chat.

Two flows in this module
------------------------

(a) INBOUND — user uploads a file into a session
    `POST /api/sessions/{sid}/attachments` (multipart)
    `GET  /api/sessions/{sid}/attachments`
    `GET  /api/attachments/{attachment_id}/download`
    `DELETE /api/sessions/{sid}/attachments/{attachment_id}` (soft-delete)

    Bytes go to Emergent object storage; we keep an `attachments` MongoDB row
    with the canonical storage path + extracted text. The extracted text is
    prepended to the LLM context the next time the user takes a turn so the
    character can actually read the file.

(b) OUTBOUND — character generates a document
    `POST /api/documents/generate`
    `GET  /api/documents/{document_id}`
    `GET  /api/documents/{document_id}/download?format=md|pdf`

    The user sends an instruction ("make me a list of my goals + upcoming
    schedule"). We run a one-shot Claude call with the persona's full system
    prompt + the recent conversation history + the instruction, ask for a
    structured Markdown body, then render it to both Markdown and PDF (via
    reportlab) so the user can download either. Both formats are uploaded to
    object storage; the `documents` MongoDB row keeps the canonical paths.

Persona gating
--------------
Both flows require the persona to have `can_use_documents = True`. Other
personas get a clear 403 ("This character isn't set up to handle documents —
toggle Documents capability in the persona editor"). Sandbox can hide the
upload button when the flag is off.
"""
from __future__ import annotations

import asyncio
import io
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from emergentintegrations.llm.chat import LlmChat, UserMessage

from sl_core import (
    db,
    now_iso,
    get_current_user,
    DocumentGenerateIn,
    EMERGENT_LLM_KEY,
)
from sl_document_extractor import (
    EXT_TO_MIME,
    is_extractable_text,
    is_image,
    extract as extract_text,
)
from sl_object_storage import put_object, get_object, make_path
from sl_services import build_system_prompt


logger = logging.getLogger("sl.documents")

router = APIRouter(tags=["documents"])

# ----- Limits ---------------------------------------------------------------
MAX_FILE_BYTES = 25 * 1024 * 1024   # 25 MB raw upload cap
MAX_ATTACHMENTS_PER_SESSION = 25    # bumped from 10 — Claude 200k ctx handles it
MAX_GENERATED_DOCS_PER_USER = 200   # soft cap for storage hygiene


# ============================================================================
# Helpers
# ============================================================================

def _slugify(text: str, max_len: int = 60) -> str:
    """Filename-safe slug for downloads. Falls back to 'document' if empty."""
    s = re.sub(r"[^a-zA-Z0-9_\- ]+", "", (text or "").strip()).strip()
    s = re.sub(r"\s+", "_", s)
    return (s[:max_len] or "document").lower()


def _file_ext(filename: str) -> str:
    if not filename or "." not in filename:
        return ""
    return filename.rsplit(".", 1)[-1].lower()


async def _require_owned_session(sid: str, user: dict) -> dict:
    sess = await db.sessions.find_one({"id": sid, "user_id": user["id"]}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    return sess


async def _load_persona_for_session(sess: dict) -> dict:
    """The persona snapshot is captured on session create — that's what the
    LLM has been talking to. Fall back to the live persona doc if the
    snapshot somehow vanished (older sessions)."""
    snap = sess.get("persona_snapshot")
    if snap:
        return snap
    p = await db.personas.find_one({"id": sess["persona_id"]}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Persona not found")
    return p


def _require_documents_capable(persona: dict) -> None:
    if not persona.get("can_use_documents"):
        raise HTTPException(
            status_code=403,
            detail="This character isn't set up to handle documents. Enable 'Documents capability' in the persona editor.",
        )


async def _session_attachment_context(session_id: str) -> str:
    """Return the concatenated extracted text of every NON-deleted attachment
    on the session, ready to prepend to a user turn. Empty string if there
    are none. The Sandbox-side per-turn endpoint calls this so the LLM sees
    the file contents on the very next reply."""
    cur = db.attachments.find(
        {"session_id": session_id, "is_deleted": {"$ne": True}, "extracted_text": {"$ne": ""}},
        {"_id": 0, "original_filename": 1, "extracted_text": 1, "content_type": 1},
    ).sort("created_at", 1).limit(MAX_ATTACHMENTS_PER_SESSION)
    rows = await cur.to_list(length=MAX_ATTACHMENTS_PER_SESSION)
    if not rows:
        return ""
    blocks = []
    for r in rows:
        blocks.append(
            f"--- ATTACHMENT: {r['original_filename']} ({r.get('content_type', 'unknown')}) ---\n"
            f"{r['extracted_text']}"
        )
    raw = (
        "The operator has shared the following files with you. Treat them as canonical "
        "context the character has just read.\n\n" + "\n\n".join(blocks)
    )
    # Compress the whole attachment blob through Headroom before returning.
    # File attachments are the #1 prompt-size driver in Soliloquy — a single
    # docx can add 15-30k tokens per turn — and they're pure reference
    # material (never user intent), so Headroom's SmartCrusher / router
    # path can safely rewrite them. When Headroom is disabled or the payload
    # is too small, this is a no-op.
    from sl_headroom import compress_reference_text
    return compress_reference_text(raw, label="session_attachments")


# ============================================================================
# INBOUND — chat attachment upload + download
# ============================================================================
@router.post("/sessions/{sid}/attachments")
async def upload_attachment(
    sid: str,
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
):
    """Upload a file into a chat session. Stores bytes in object storage,
    extracts text into MongoDB so the LLM can read it on the next turn."""
    sess = await _require_owned_session(sid, user)
    persona = await _load_persona_for_session(sess)
    _require_documents_capable(persona)

    ext = _file_ext(file.filename or "")
    if ext not in EXT_TO_MIME:
        raise HTTPException(status_code=415, detail=f"Unsupported file type .{ext}. Allowed: {', '.join(sorted(EXT_TO_MIME))}")
    mime = EXT_TO_MIME[ext]

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail=f"File too large — max {MAX_FILE_BYTES // (1024 * 1024)} MB")

    existing_count = await db.attachments.count_documents(
        {"session_id": sid, "is_deleted": {"$ne": True}}
    )
    if existing_count >= MAX_ATTACHMENTS_PER_SESSION:
        raise HTTPException(status_code=400, detail=f"Max {MAX_ATTACHMENTS_PER_SESSION} attachments per session — remove one first")

    # Extract text BEFORE upload — if extraction fails on a text-type file we
    # don't want to burn the storage cost on a useless upload. Images skip
    # extraction (Claude vision handles them at LLM-call time).
    # CRITICAL: extract_text is synchronous and CPU-bound — pdfplumber chews
    # through every page on the calling thread. Without asyncio.to_thread it
    # blocks the entire event loop, which is why uploads of multi-page PDFs
    # appeared to "hang" and required 3 retries to succeed. Off-loading to a
    # thread means concurrent requests breathe + axios doesn't time out.
    extracted = ""
    if is_extractable_text(mime):
        extracted = await asyncio.to_thread(extract_text, data, mime)
        if not extracted:
            raise HTTPException(status_code=422, detail=f"Could not extract any text from this {ext.upper()} file")
    elif not is_image(mime):
        raise HTTPException(status_code=415, detail=f"File type {mime} not supported")

    storage_path = make_path(kind="attachments", owner_user_id=user["id"], ext=ext)
    try:
        put_result = await asyncio.to_thread(put_object, storage_path, data, mime)
    except Exception as e:
        logger.exception("[documents] upload to object storage failed")
        raise HTTPException(status_code=502, detail=f"Storage upload failed: {e}")

    attachment_id = uuid.uuid4().hex
    row = {
        "id": attachment_id,
        "session_id": sid,
        "user_id": user["id"],
        "storage_path": put_result["path"],
        "original_filename": file.filename or f"file.{ext}",
        "content_type": mime,
        "size_bytes": len(data),
        "extracted_text": extracted,
        "is_image": is_image(mime),
        "is_deleted": False,
        "created_at": now_iso(),
    }
    await db.attachments.insert_one(row)
    # Echo back without storage_path (frontend doesn't need it — it downloads
    # via /api/attachments/{id}/download which checks auth).
    return {
        "id": attachment_id,
        "original_filename": row["original_filename"],
        "content_type": mime,
        "size_bytes": len(data),
        "extracted_text_preview": (extracted[:300] + "...") if len(extracted) > 300 else extracted,
        "is_image": row["is_image"],
        "created_at": row["created_at"],
    }


@router.get("/sessions/{sid}/attachments")
async def list_attachments(sid: str, user: dict = Depends(get_current_user)):
    await _require_owned_session(sid, user)
    cur = db.attachments.find(
        {"session_id": sid, "is_deleted": {"$ne": True}},
        {"_id": 0, "storage_path": 0, "extracted_text": 0},
    ).sort("created_at", 1)
    return await cur.to_list(length=MAX_ATTACHMENTS_PER_SESSION)


@router.get("/attachments/{attachment_id}/download")
async def download_attachment(attachment_id: str, user: dict = Depends(get_current_user)):
    row = await db.attachments.find_one(
        {"id": attachment_id, "is_deleted": {"$ne": True}},
        {"_id": 0},
    )
    if not row:
        raise HTTPException(status_code=404, detail="Attachment not found")
    # Owner OR session participant — for now both reduce to user_id check
    # since sessions are single-user. Adjust if multi-user sessions ship.
    if row["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Not your attachment")
    try:
        data, ct = await asyncio.to_thread(get_object, row["storage_path"])
    except Exception as e:
        logger.exception("[documents] storage fetch failed for %s", row["storage_path"])
        raise HTTPException(status_code=502, detail=f"Storage fetch failed: {e}")
    fname = row.get("original_filename") or f"{attachment_id}.bin"
    return Response(
        content=data,
        media_type=row.get("content_type") or ct,
        headers={"Content-Disposition": f'inline; filename="{fname}"'},
    )


@router.delete("/sessions/{sid}/attachments/{attachment_id}")
async def delete_attachment(sid: str, attachment_id: str, user: dict = Depends(get_current_user)):
    """Soft-delete only — storage has no delete API per the playbook. The
    row stays in MongoDB with `is_deleted=True` so future audits can show
    the file existed; LLM context queries filter it out."""
    res = await db.attachments.update_one(
        {"id": attachment_id, "session_id": sid, "user_id": user["id"]},
        {"$set": {"is_deleted": True, "deleted_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return {"ok": True}


# ============================================================================
# OUTBOUND — character generates a document
# ============================================================================
def _generate_doc_system_prompt(persona: dict, persona_system: str) -> str:
    """Build a DOCUMENT-MODE system prompt that genuinely produces a document.

    The original implementation appended a short "DOCUMENT MODE" footer to the
    persona's full in-character system prompt. That failed in practice because
    the persona prompt is dense with instructions like "always reply with a
    [META: ...] tag", "stay in voice", "keep replies short" — and the LLM
    simply continued the conversation, emitting a one-liner like "*pulls up
    document template* Generating it now…" which became the entire document.

    The fix is to DROP the persona's full system prompt and replace it with a
    distilled author-mode prompt that:
      - keeps the persona's NAME, ARCHETYPE and OBJECTIVE for voice texture
      - DOES NOT inherit the META-tag / reply-length / scene-keeping rules
      - uses Claude-friendly XML tagging for crisp instruction following
      - hard-mandates Markdown structure with headings, lists, body paragraphs
      - explicitly forbids preambles, narration, asterisk-actions, META tags
      - sets an aggressive minimum length so terse Claude outputs are caught
    """
    name = (persona.get("name") or "the character").strip()
    archetype = (persona.get("archetype") or "").strip()
    objective = (persona.get("objective") or "").strip()
    voice_hints = []
    if persona.get("language_style"):
        voice_hints.append(f"Language style: {persona['language_style']}")
    if persona.get("tone"):
        voice_hints.append(f"Tone: {persona['tone']}")
    voice_block = ("\n  - " + "\n  - ".join(voice_hints)) if voice_hints else ""

    return (
        "<role>\n"
        f"You are {name}"
        + (f", a {archetype}" if archetype else "")
        + (f". Your guiding objective is: {objective}" if objective else "")
        + ".\n</role>\n\n"
        "<task>\n"
        "You are switching into DOCUMENT AUTHOR MODE. The operator has asked "
        "you to produce a structured, downloadable document. This is NOT a "
        "chat reply — there is no operator on the other end to hear you. You "
        "are writing the document itself, as a final artifact, ready to be "
        "saved as a Markdown or PDF file the operator will print or keep.\n"
        "</task>\n\n"
        "<output_rules priority='CRITICAL'>\n"
        "  1. Output ONLY the document body, in clean GitHub-flavoured Markdown.\n"
        "  2. The VERY FIRST line MUST be a single `# Document Title` heading.\n"
        "  3. After the title, write a 1–2 paragraph intro, then break the rest "
        "into `## Section` headings with substantive body paragraphs, "
        "bulleted lists, numbered steps, and tables where they fit.\n"
        "  4. MINIMUM length: 600 words for any non-trivial request. The "
        "operator's instruction sets the actual depth — match it. A 5-day "
        "plan means FIVE full days each with sections. A lab guide means "
        "the FULL guide top to bottom. A worksheet has actual questions, "
        "not just a frame around the topic.\n"
        "  5. ABSOLUTELY NEVER include any of the following — they will be "
        "stripped automatically and your reply will be regenerated:\n"
        "      - `[META: …]` tags or any bracketed metadata\n"
        "      - Preambles like 'Sure', 'Perfect', 'Here is your document', "
        "'Generating that now', 'Let me put this together'\n"
        "      - Stage directions or actions in asterisks/brackets "
        "(*pulls up template*, [opens binder])\n"
        "      - In-character narration about the act of writing\n"
        "      - Any acknowledgement that you are roleplaying or in voice\n"
        "  6. Persona voice is for VOCABULARY and DOMAIN EXPERTISE only — "
        "not for first-person narration. Write the document in standard "
        "informational / instructional voice unless the genre genuinely "
        "demands first-person (a personal journal, a memoir entry).\n"
        "</output_rules>\n"
        + (f"\n<voice_texture>{voice_block}\n</voice_texture>\n" if voice_block else "")
        + "\n<reminder>\n"
        "The first character of your reply MUST be `#`. No preamble. No "
        "META tag. No asterisks. Plan the sections silently, then write "
        "the full document.\n</reminder>\n"
    )


_DOC_META_RE = re.compile(r"\[META:[^\]]*\]\s*", re.IGNORECASE)
_ASTERISK_ACTION_RE = re.compile(r"\*[^*\n]{1,200}\*")


def _strip_persona_voice(text: str) -> str:
    """Strip in-character noise from a transcript line so it can be safely
    fed to the document author without poisoning the output style.

    Removes:
      - `[META: mood=…, progress=…]` blocks (in-character status tags)
      - `*pulls up template*` / `*nods*` asterisk-actions
      - Trailing/leading whitespace runs
    Leaves the substantive utterance intact so the document author can
    ground the artifact in what was actually discussed.
    """
    if not text:
        return text
    s = _DOC_META_RE.sub("", text)
    s = _ASTERISK_ACTION_RE.sub("", s)
    return re.sub(r"\s+", " ", s).strip()


def _sanitize_doc_body(raw: str) -> str:
    """Strip the four most common LLM mistakes from a generated document.

    1) `[META: mood=…, progress=…]` blocks leaked from the in-character prompt.
    2) Preamble lines BEFORE the first `#` heading — `Perfect.`, `*pulls up
       template*`, `Sure, here you go:` and friends. We do this by simply
       trimming everything up to (but not including) the first `#` at the
       start of a line.
    3) Asterisk-wrapped action narration on its own line — `*opens binder*`.
    4) Trailing chat-style sign-offs — `Let me know if you need more!`,
       `Hope this helps!`. We strip the last paragraph if it's both short
       (< 120 chars) and contains a tell-tale phrase.
    """
    if not raw:
        return raw
    # (1) META blocks anywhere.
    s = _DOC_META_RE.sub("", raw)
    # (2) Trim to first heading. If the LLM included no headings at all, we
    # leave the text alone so a one-paragraph artifact still has *something*
    # downloadable — the validator below will catch zero-content docs.
    m = re.search(r"^#\s+", s, re.MULTILINE)
    if m and m.start() > 0:
        s = s[m.start():]
    # (3) Pure asterisk-action lines.
    s = re.sub(r"^\s*\*[^*\n]{1,120}\*\s*$\n?", "", s, flags=re.MULTILINE)
    # (4) Chat-style trailing sign-off.
    chat_tail_re = re.compile(
        r"\n+[^\n]*(?:let me know|hope this helps|happy to|"
        r"feel free|need anything else|reach out)[^\n]*\s*$",
        re.IGNORECASE,
    )
    s = chat_tail_re.sub("\n", s)
    return s.strip() + "\n"


def _doc_body_looks_broken(body: str) -> bool:
    """Heuristic for "the LLM gave us a chat reply, not a document".

    Triggers a single retry with a stricter prompt. Flags any of:
      - shorter than 200 characters total
      - no Markdown heading anywhere
      - more than half the body is asterisk-actions or one-line dialogue
    """
    if not body or len(body) < 200:
        return True
    if not re.search(r"^#\s+", body, re.MULTILINE):
        return True
    asterisk_lines = len(re.findall(r"^\s*\*[^*\n]{1,200}\*\s*$", body, re.MULTILINE))
    total_lines = max(1, sum(1 for _ in body.splitlines() if _.strip()))
    return asterisk_lines / total_lines > 0.5


async def _recent_session_excerpt(session_id: str, last_n: int = 12) -> str:
    """Return the last N messages as a plain-text transcript snippet for the
    document generator. Keeps the artifact grounded in what the character &
    operator actually discussed, instead of a generic AI list.

    Each message is run through `_strip_persona_voice` so the LLM doesn't
    inherit META tags or asterisk-actions from the in-character transcript.
    Without this filter the model sees the persona's `[META: mood=focused,
    progress=85, intent=create comprehensive document now]` pattern and
    continues it instead of writing a document — the exact failure mode the
    user reported with the half-page PDF garbage.
    """
    cur = db.messages.find(
        {"session_id": session_id},
        {"_id": 0, "role": 1, "text": 1, "created_at": 1},
    ).sort("created_at", -1).limit(last_n)
    msgs = await cur.to_list(length=last_n)
    msgs.reverse()  # back to chronological
    lines = []
    for m in msgs:
        role = "Operator" if m["role"] == "user" else "Character"
        text = _strip_persona_voice((m.get("text") or "").strip())
        if text:
            lines.append(f"{role}: {text}")
    return "\n".join(lines)


def _render_markdown_to_pdf(md_text: str, title: str) -> bytes:
    """Lightweight Markdown → PDF using reportlab. Not a full Markdown engine
    (we don't need one) — just enough to render headings, bullets, bold,
    italic, and paragraphs cleanly. Anything fancier falls through as text."""
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    from reportlab.lib.enums import TA_LEFT

    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("H1", parent=styles["Heading1"], fontSize=22, spaceAfter=16, textColor="#050505")
    h2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=15, spaceAfter=10, textColor="#222")
    h3 = ParagraphStyle("H3", parent=styles["Heading3"], fontSize=13, spaceAfter=8, textColor="#444")
    body = ParagraphStyle("Body", parent=styles["BodyText"], fontSize=10.5, leading=15, alignment=TA_LEFT, spaceAfter=8)
    bullet = ParagraphStyle("Bullet", parent=body, leftIndent=18, bulletIndent=6, spaceAfter=4)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=0.7 * inch, rightMargin=0.7 * inch,
                            topMargin=0.7 * inch, bottomMargin=0.7 * inch, title=title or "Document")
    story: list = []
    in_para: list[str] = []

    def flush_paragraph():
        if in_para:
            text = " ".join(in_para)
            text = _md_inline_to_html(text)
            story.append(Paragraph(text, body))
            in_para.clear()

    for raw_line in (md_text or "").splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            flush_paragraph()
            story.append(Spacer(1, 6))
            continue
        if line.startswith("### "):
            flush_paragraph()
            story.append(Paragraph(_md_inline_to_html(line[4:].strip()), h3))
        elif line.startswith("## "):
            flush_paragraph()
            story.append(Paragraph(_md_inline_to_html(line[3:].strip()), h2))
        elif line.startswith("# "):
            flush_paragraph()
            story.append(Paragraph(_md_inline_to_html(line[2:].strip()), h1))
        elif re.match(r"^\s*[-*+]\s+", line):
            flush_paragraph()
            txt = re.sub(r"^\s*[-*+]\s+", "", line)
            story.append(Paragraph(f"• {_md_inline_to_html(txt)}", bullet))
        elif re.match(r"^\s*\d+[.)]\s+", line):
            flush_paragraph()
            txt = re.sub(r"^\s*\d+[.)]\s+", "", line)
            story.append(Paragraph(f"{_md_inline_to_html(txt)}", bullet))
        else:
            in_para.append(line.strip())
    flush_paragraph()
    if not story:
        story.append(Paragraph("(empty document)", body))
    doc.build(story)
    return buf.getvalue()


def _md_inline_to_html(s: str) -> str:
    """Minimal inline Markdown → reportlab-friendly HTML subset."""
    s = (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<!\*)\*(.+?)\*(?!\*)", r"<i>\1</i>", s)
    s = re.sub(r"`(.+?)`", r"<font face=\"Courier\">\1</font>", s)
    return s


@router.post("/documents/generate")
async def generate_document(body: DocumentGenerateIn, user: dict = Depends(get_current_user)):
    """Ask the character (in voice) to write a structured document."""
    fmt = (body.format or "markdown").lower()
    if fmt not in ("markdown", "pdf", "both"):
        raise HTTPException(status_code=400, detail="format must be markdown | pdf | both")

    sess = await _require_owned_session(body.session_id, user)
    persona = await _load_persona_for_session(sess)
    _require_documents_capable(persona)

    # Soft cap on per-user document inventory
    user_doc_count = await db.documents.count_documents(
        {"user_id": user["id"], "is_deleted": {"$ne": True}}
    )
    if user_doc_count >= MAX_GENERATED_DOCS_PER_USER:
        raise HTTPException(status_code=400, detail=f"You've hit the {MAX_GENERATED_DOCS_PER_USER}-document cap. Delete some to make room.")

    nsfw = bool(sess.get("nsfw"))
    scene = sess.get("default_scene") or persona.get("default_scene", "")
    persona_system = build_system_prompt(persona, nsfw=nsfw, scene=scene)
    sys_prompt = _generate_doc_system_prompt(persona, persona_system)

    excerpt = await _recent_session_excerpt(body.session_id)
    attachment_ctx = await _session_attachment_context(body.session_id)
    user_msg_parts = []
    if attachment_ctx:
        user_msg_parts.append(f"<attachments>\n{attachment_ctx}\n</attachments>")
    if excerpt:
        user_msg_parts.append(
            "<conversation_context>\n"
            "Reference only — these are recent turns from the session. Use "
            "them to GROUND the document in what was actually discussed. DO "
            "NOT reply to them, DO NOT continue the conversation. The "
            "operator is asking for a finished document, not a chat reply.\n\n"
            f"{excerpt}\n"
            "</conversation_context>"
        )
    if body.title:
        user_msg_parts.append(f"<title_hint>{body.title}</title_hint>")
    user_msg_parts.append(
        "<document_request priority='primary'>\n"
        f"{body.instruction.strip()}\n"
        "</document_request>\n\n"
        "Write the full document now. Remember: first character `#`, no "
        "preamble, no META, no asterisks, minimum 600 words."
    )
    user_msg = "\n\n".join(user_msg_parts)

    chat = LlmChat(
        api_key=EMERGENT_LLM_KEY,
        session_id=f"doc-{uuid.uuid4().hex[:8]}",
        system_message=sys_prompt,
    ).with_model("anthropic", "claude-sonnet-4-5-20250929").with_params(max_tokens=8000)
    try:
        markdown_body = await chat.send_message(UserMessage(text=user_msg))
    except Exception as e:
        logger.exception("[documents] LLM call failed")
        raise HTTPException(status_code=502, detail=f"Generation failed: {e}")

    markdown_body = _sanitize_doc_body((markdown_body or "").strip())

    # Self-healing retry — if the first pass came back as a chat reply
    # ("Perfect. *pulls up document template* Generating…") instead of an
    # actual document, hit the model once more with a tightening pep-talk.
    # Cost: one extra LLM call on the < 5% of generations that misfire.
    if _doc_body_looks_broken(markdown_body):
        logger.warning("[documents] first pass looked like a chat reply — retrying with stricter prompt")
        retry_chat = LlmChat(
            api_key=EMERGENT_LLM_KEY,
            session_id=f"doc-retry-{uuid.uuid4().hex[:8]}",
            system_message=(
                sys_prompt
                + "\n\n<retry_notice>\n"
                "YOUR PREVIOUS REPLY WAS REJECTED. It was too short, contained "
                "chat-style preamble, or had no Markdown headings. This is your "
                "second and final attempt. Output ONLY the document body — no "
                "narration, no acknowledgement of this instruction, no META "
                "block. First character MUST be `#`. Minimum 600 words.\n"
                "</retry_notice>"
            ),
        ).with_model("anthropic", "claude-sonnet-4-5-20250929").with_params(max_tokens=8000)
        try:
            retry_body = await retry_chat.send_message(UserMessage(text=user_msg))
            cleaned_retry = _sanitize_doc_body((retry_body or "").strip())
            if cleaned_retry and not _doc_body_looks_broken(cleaned_retry):
                markdown_body = cleaned_retry
            elif cleaned_retry:
                # Even the retry was iffy. Take whichever pass produced more
                # actual content so the user still gets a downloadable file.
                if len(cleaned_retry) > len(markdown_body):
                    markdown_body = cleaned_retry
        except Exception:
            logger.exception("[documents] retry pass failed — falling through with first-pass output")

    if not markdown_body or len(markdown_body.strip()) < 80:
        raise HTTPException(status_code=502, detail="The model returned an unusable document — try a more specific instruction.")

    # Derive the displayed title from the first H1 line if the model gave us one
    title = body.title.strip()
    if not title:
        m = re.search(r"^\s*#\s+(.+?)$", markdown_body, re.MULTILINE)
        title = (m.group(1) if m else "Generated document").strip()[:200]

    document_id = uuid.uuid4().hex
    base_name = _slugify(title)
    md_bytes = markdown_body.encode("utf-8")

    paths: dict = {}
    if fmt in ("markdown", "both"):
        p = make_path(kind="documents", owner_user_id=user["id"], ext="md")
        result = await asyncio.to_thread(put_object, p, md_bytes, "text/markdown")
        paths["markdown"] = result["path"]
    if fmt in ("pdf", "both"):
        pdf_bytes = _render_markdown_to_pdf(markdown_body, title)
        p = make_path(kind="documents", owner_user_id=user["id"], ext="pdf")
        result = await asyncio.to_thread(put_object, p, pdf_bytes, "application/pdf")
        paths["pdf"] = result["path"]

    row = {
        "id": document_id,
        "user_id": user["id"],
        "session_id": body.session_id,
        "persona_id": persona["id"],
        "persona_name": persona.get("name", ""),
        "title": title,
        "base_name": base_name,
        "markdown_body": markdown_body,
        "instruction": body.instruction.strip(),
        "format": fmt,
        "paths": paths,
        "is_deleted": False,
        "created_at": now_iso(),
    }
    await db.documents.insert_one(row)
    return {
        "id": document_id,
        "title": title,
        "base_name": base_name,
        "format": fmt,
        "markdown_body": markdown_body,
        "available_formats": list(paths.keys()),
        "created_at": row["created_at"],
    }


@router.get("/documents/{document_id}")
async def get_document(document_id: str, user: dict = Depends(get_current_user)):
    row = await db.documents.find_one(
        {"id": document_id, "user_id": user["id"], "is_deleted": {"$ne": True}},
        {"_id": 0, "paths": 0},  # don't leak storage paths
    )
    if not row:
        raise HTTPException(status_code=404, detail="Document not found")
    return row


@router.get("/sessions/{sid}/documents")
async def list_session_documents(sid: str, user: dict = Depends(get_current_user)):
    await _require_owned_session(sid, user)
    cur = db.documents.find(
        {"session_id": sid, "user_id": user["id"], "is_deleted": {"$ne": True}},
        {"_id": 0, "paths": 0, "markdown_body": 0},
    ).sort("created_at", -1).limit(50)
    return await cur.to_list(length=50)


@router.get("/documents/{document_id}/download")
async def download_document(document_id: str, format: str = "md", user: dict = Depends(get_current_user)):
    fmt = (format or "md").lower()
    if fmt == "markdown":
        fmt = "md"
    if fmt not in ("md", "pdf"):
        raise HTTPException(status_code=400, detail="format must be 'md' or 'pdf'")

    row = await db.documents.find_one(
        {"id": document_id, "user_id": user["id"], "is_deleted": {"$ne": True}},
        {"_id": 0},
    )
    if not row:
        raise HTTPException(status_code=404, detail="Document not found")

    key = "markdown" if fmt == "md" else "pdf"
    storage_path = (row.get("paths") or {}).get(key)
    if not storage_path:
        raise HTTPException(status_code=404, detail=f"This document doesn't have a {fmt.upper()} rendering")

    try:
        data, ct = await asyncio.to_thread(get_object, storage_path)
    except Exception as e:
        logger.exception("[documents] storage fetch failed for %s", storage_path)
        raise HTTPException(status_code=502, detail=f"Storage fetch failed: {e}")
    media = "text/markdown" if fmt == "md" else "application/pdf"
    fname = f"{row.get('base_name') or 'document'}.{fmt}"
    return Response(
        content=data,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.delete("/documents/{document_id}")
async def delete_document(document_id: str, user: dict = Depends(get_current_user)):
    res = await db.documents.update_one(
        {"id": document_id, "user_id": user["id"]},
        {"$set": {"is_deleted": True, "deleted_at": now_iso()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"ok": True}


# ============================================================================
# Re-exported for sl_routers.sessions to call when building LLM context
# ============================================================================
__all__ = ["router", "_session_attachment_context"]


# Expose under a public name without the leading underscore for cross-module callers.
session_attachment_context = _session_attachment_context
