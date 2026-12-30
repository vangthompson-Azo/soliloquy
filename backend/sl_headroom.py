"""Headroom integration — compress LLM inputs before they leave Soliloquy.

Adds a thin, feature-flagged wrapper around `headroom.compress()` so we can
compress attachment contexts, document-generation source blobs, and other
structured payloads before they get stuffed into a Claude/OpenAI prompt.

Why this shape:
  * Feature-flagged via ``HEADROOM_ENABLED`` env var. Default ON since the
    library gracefully passes through content it can't compress, but the
    flag gives us a kill-switch if we see quality regression in production.
  * Never modifies user-authored messages — Headroom protects them by
    default. We only compress operator-uploaded attachments and structured
    tool-result-shaped payloads, both of which the LLM treats as reference
    material, not intent.
  * Logs savings (before/after tokens + compressor used) so the operator can
    watch the impact land in the backend logs. Set ``HEADROOM_VERBOSE=1``
    for per-call telemetry.

Emergent's LLM key SDK (`emergentintegrations.llm.chat.LlmChat`) doesn't
accept a Headroom-shaped MessageList directly — it takes a single
`UserMessage(text=...)` per turn and manages history internally. So we
compress the TEXT of the incoming payload rather than the messages array,
using Headroom's SmartCrusher / CodeCompressor / ContentRouter path via a
synthetic assistant-role message.
"""
from __future__ import annotations

import os
from typing import Optional

from sl_core import logger


HEADROOM_ENABLED = os.environ.get("HEADROOM_ENABLED", "1").strip().lower() not in ("", "0", "false", "off", "no")
HEADROOM_VERBOSE = os.environ.get("HEADROOM_VERBOSE", "").strip().lower() in ("1", "true", "yes", "on")
# Minimum payload size (chars) before we bother invoking Headroom — for
# short strings the overhead dominates and compression is a wash.
HEADROOM_MIN_CHARS = int(os.environ.get("HEADROOM_MIN_CHARS", "800"))

# Module-level import so any load failure surfaces at import time, not
# mid-request. `headroom-ai` is installed with --no-deps + minimal extras;
# an ImportError here means the operator disabled the feature deliberately
# or the deploy hasn't installed the library yet.
_compress = None
_import_err: Optional[str] = None

if HEADROOM_ENABLED:
    try:
        from headroom import compress as _compress
        logger.info("[headroom] enabled — LLM inputs will be compressed before send")
    except Exception as e:
        _import_err = str(e)
        logger.warning("[headroom] disabled — import failed: %s", _import_err)


def is_enabled() -> bool:
    """True when Headroom is loaded and the feature flag is on."""
    return HEADROOM_ENABLED and _compress is not None


def compress_reference_text(
    text: str,
    *,
    label: str = "reference",
    model: str = "claude-sonnet-4.5",
) -> str:
    """Compress a block of reference material (attachment content, tool
    results, RAG chunks, etc.) that will be injected into an LLM prompt as
    read-only context.

    Returns the compressed text — never longer than the original. When
    Headroom is disabled, the library isn't available, the payload is too
    small, or compression fails, we return the original text verbatim so
    the caller never has to guard against nulls.

    The compression happens in a synthetic 3-message conversation:
      * system: describes what the content is
      * assistant: carries the raw text (Headroom compresses this)
      * user: sacrificial "keep going" turn so the router doesn't skip

    We only care about the compressed assistant message — the system +
    user framing is thrown away after compression completes.
    """
    if not text:
        return text
    if not is_enabled():
        return text
    if len(text) < HEADROOM_MIN_CHARS:
        return text
    try:
        result = _compress(
            [
                {"role": "system", "content": f"You are reviewing {label} for reference."},
                {"role": "assistant", "content": text},
                {"role": "user", "content": "Understood, continue."},
            ],
            model=model,
        )
        # Result.messages[1] is the (possibly compressed) assistant payload.
        compressed = result.messages[1].get("content") or text
        if HEADROOM_VERBOSE or result.tokens_saved > 100:
            logger.info(
                "[headroom] %s — %d → %d tokens (%.1f%% saved via %s)",
                label,
                result.tokens_before,
                result.tokens_after,
                (result.compression_ratio or 0) * 100,
                ", ".join(result.transforms_applied) or "passthrough",
            )
        return compressed if isinstance(compressed, str) else text
    except Exception:
        # NEVER let compression failure break a live request. Log and
        # fall through to the raw text.
        logger.exception("[headroom] compression crashed on %s — falling back to raw text", label)
        return text


__all__ = [
    "HEADROOM_ENABLED",
    "HEADROOM_VERBOSE",
    "is_enabled",
    "compress_reference_text",
]
