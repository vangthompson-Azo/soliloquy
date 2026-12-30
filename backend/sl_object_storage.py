"""Emergent object storage — thin sync wrapper over the integrations API.

Why this module exists
----------------------
Avatars and persona JSON live on local disk via `sl_avatar_storage.py`. That's
fine for content that gets re-generated on every deploy. User-uploaded chat
attachments (PDFs, DOCX, transcripts) MUST survive container restarts and be
reachable from any pod, so they go to Emergent's S3-compatible object store.

API contract (from the integrations playbook)
---------------------------------------------
- Single `EMERGENT_LLM_KEY` env var. No separate bucket credentials.
- `POST /storage/init` returns a session-scoped `storage_key`. Cache it
  process-locally and re-init on 403.
- `PUT /storage/objects/{path}` uploads bytes with a Content-Type header.
- `GET /storage/objects/{path}` returns bytes + Content-Type.
- No DELETE / RENAME / PRESIGNED-URL endpoints — soft-delete in MongoDB and
  always stream downloads through our own FastAPI route.

This wrapper is sync because the underlying API is sync. The async backend
calls `await asyncio.to_thread(...)` when invoking these helpers to avoid
blocking the event loop on slow uploads.
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from typing import Tuple

import requests


logger = logging.getLogger("sl.objstore")

STORAGE_URL = "https://integrations.emergentagent.com/objstore/api/v1/storage"
APP_PREFIX = "soliloquy"

_storage_key: str | None = None
_init_lock = threading.Lock()


def _emergent_key() -> str:
    key = os.environ.get("EMERGENT_LLM_KEY") or ""
    if not key:
        raise RuntimeError("EMERGENT_LLM_KEY is not set — object storage cannot init")
    return key


def init_storage(force: bool = False) -> str:
    """Acquire (or refresh) the process-wide storage key. Idempotent."""
    global _storage_key
    with _init_lock:
        if _storage_key and not force:
            return _storage_key
        resp = requests.post(
            f"{STORAGE_URL}/init",
            json={"emergent_key": _emergent_key()},
            timeout=30,
        )
        resp.raise_for_status()
        _storage_key = resp.json()["storage_key"]
        logger.info("[objstore] storage_key acquired (len=%d)", len(_storage_key or ""))
        return _storage_key


def _do_request(method: str, path: str, *, headers: dict, data: bytes | None = None, attempt: int = 0):
    """One request with automatic 403 → re-init retry and 429 backoff."""
    url = f"{STORAGE_URL}/objects/{path}"
    headers = {**headers, "X-Storage-Key": init_storage()}
    timeout = 120 if method == "PUT" else 60
    r = requests.request(method, url, headers=headers, data=data, timeout=timeout)
    if r.status_code == 403 and attempt == 0:
        # Storage key expired — re-init once and retry.
        init_storage(force=True)
        return _do_request(method, path, headers=headers, data=data, attempt=1)
    if r.status_code == 429 and attempt < 3:
        time.sleep(2 ** attempt)
        return _do_request(method, path, headers=headers, data=data, attempt=attempt + 1)
    r.raise_for_status()
    return r


def put_object(path: str, data: bytes, content_type: str = "application/octet-stream") -> dict:
    """Upload bytes to `path`. Caller owns path uniqueness — see `make_path()`.

    Returns the storage API's response dict, which contains the canonical
    `path` we must store in MongoDB (NEVER reconstruct it client-side).
    """
    r = _do_request(
        "PUT",
        path,
        headers={"Content-Type": content_type or "application/octet-stream"},
        data=data,
    )
    out = r.json()
    # API contract is `{"path": ..., "size": ..., "etag": ...}` — we trust
    # the returned path verbatim so any normalisation the API does is honoured.
    return out


def get_object(path: str) -> Tuple[bytes, str]:
    """Stream the object back. Returns (bytes, content_type)."""
    r = _do_request("GET", path, headers={})
    return r.content, r.headers.get("Content-Type", "application/octet-stream")


def make_path(*, kind: str, owner_user_id: str, ext: str) -> str:
    """Standardised path template.

    Example: `soliloquy/uploads/u-abc123/9f4a-...-12cd.pdf`

    Layout matches the playbook recommendation: app-prefix → kind → owner →
    UUID basename. NO original filename in the path (kept in MongoDB only).
    """
    ext = (ext or "bin").lower().strip(".")
    return f"{APP_PREFIX}/{kind}/{owner_user_id}/{uuid.uuid4().hex}.{ext}"
