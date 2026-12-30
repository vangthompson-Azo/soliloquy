"""Document text extraction — PDF, DOCX, plain text, and images.

Used by the chat-attachments feature: when a user uploads a doc into a
session, we extract its text so the LLM can read it as context. For images,
we hand the bytes to Claude Sonnet 4.5's vision input (the LLM does the
"OCR" + understanding itself; we don't run a separate vision model).

All extractors return a string. Empty string == "couldn't extract" — caller
decides whether to treat that as an error or as "image-only, vision handles it".

Hard limits
-----------
Document text we feed into the LLM context is capped at MAX_EXTRACTED_CHARS
to avoid blowing through the context window on huge PDFs. Anything past the
cap is truncated with a notice the LLM can see ("... [N more pages omitted]").
"""
from __future__ import annotations

import io
import logging

logger = logging.getLogger("sl.docextract")

# Roughly 25k tokens for Claude's context budget. Tested with Sonnet 4.5 +
# our system-prompt overhead — leaves comfortable room for the conversation
# history and the response.
MAX_EXTRACTED_CHARS = 100_000


def extract_text_from_pdf(data: bytes) -> str:
    """Page-by-page text extraction. pdfplumber handles columns and tables
    better than pypdf for the kinds of files users typically share
    (resumes, syllabi, schedules, study guides)."""
    try:
        import pdfplumber
    except ImportError:
        logger.error("[docextract] pdfplumber not installed")
        return ""
    chunks: list[str] = []
    total = 0
    truncated_at_page: int | None = None
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for i, page in enumerate(pdf.pages):
                txt = (page.extract_text() or "").strip()
                if not txt:
                    continue
                if total + len(txt) > MAX_EXTRACTED_CHARS:
                    truncated_at_page = i + 1
                    break
                chunks.append(f"[page {i + 1}]\n{txt}")
                total += len(txt)
            if truncated_at_page is not None:
                remaining = len(pdf.pages) - truncated_at_page + 1
                chunks.append(f"\n... [{remaining} more pages omitted — file too long for full inline context]")
    except Exception as e:
        logger.exception("[docextract] pdf extraction failed: %s", e)
        return ""
    return "\n\n".join(chunks).strip()


def extract_text_from_docx(data: bytes) -> str:
    """Plain-text extraction from Word docs. Preserves paragraph breaks and
    table rows but drops styling (the LLM doesn't need fonts)."""
    try:
        from docx import Document  # python-docx
    except ImportError:
        logger.error("[docextract] python-docx not installed")
        return ""
    try:
        doc = Document(io.BytesIO(data))
        parts: list[str] = []
        total = 0
        for para in doc.paragraphs:
            t = (para.text or "").strip()
            if not t:
                continue
            if total + len(t) > MAX_EXTRACTED_CHARS:
                parts.append(f"\n... [content truncated — file too long for full inline context]")
                return "\n".join(parts).strip()
            parts.append(t)
            total += len(t)
        # Append tables as TSV-ish rows.
        for tbl in doc.tables:
            for row in tbl.rows:
                cells = [(c.text or "").strip() for c in row.cells]
                line = "\t".join(cells)
                if not line.strip():
                    continue
                if total + len(line) > MAX_EXTRACTED_CHARS:
                    parts.append(f"\n... [tables truncated]")
                    return "\n".join(parts).strip()
                parts.append(line)
                total += len(line)
        return "\n".join(parts).strip()
    except Exception as e:
        logger.exception("[docextract] docx extraction failed: %s", e)
        return ""


def extract_text_from_text(data: bytes) -> str:
    """`.txt` / `.md` / `.csv` — just decode + cap."""
    try:
        text = data.decode("utf-8", errors="replace")
    except Exception:
        return ""
    if len(text) > MAX_EXTRACTED_CHARS:
        text = text[:MAX_EXTRACTED_CHARS] + "\n\n... [content truncated — file too long]"
    return text.strip()


# MIME → extractor dispatcher. We trust the client-claimed mime tentatively
# but the upload route also re-sniffs the extension to defend against
# spoofed Content-Type headers. Images route to "" because Claude vision
# handles them at LLM-call time (we just store the bytes).
EXTRACTOR_BY_MIME = {
    "application/pdf": extract_text_from_pdf,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": extract_text_from_docx,
    "text/plain": extract_text_from_text,
    "text/markdown": extract_text_from_text,
    "text/csv": extract_text_from_text,
}

IMAGE_MIMES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"}


def is_extractable_text(mime: str) -> bool:
    return mime in EXTRACTOR_BY_MIME


def is_image(mime: str) -> bool:
    return mime in IMAGE_MIMES


def extract(data: bytes, mime: str) -> str:
    """Public single-entry-point. Returns extracted text or '' for non-text
    (images, unknown types). Caller decides whether '' is an error."""
    fn = EXTRACTOR_BY_MIME.get(mime)
    if fn is None:
        return ""
    return fn(data)


# Friendly extension whitelist for the upload endpoint's content-type check.
EXT_TO_MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
    "md": "text/markdown",
    "csv": "text/csv",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
}
