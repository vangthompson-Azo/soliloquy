"""Avatar storage: materialise base64 data: URLs into durable files.

Two backends, one API:

  1. **Emergent Object Storage** (preferred) — survives container restarts and
     rebuilds. New uploads are written here first. URL format:
     ``/api/avatars/obj/<obj-key>``  and served by ``sl_routers.avatars`` via
     a passthrough route that streams bytes from the object store.

  2. **Local disk** (fallback + legacy) — files under
     ``/app/backend/uploads/avatars/<uuid>.<ext>``, served via FastAPI's
     StaticFiles mount at ``/api/uploads/avatars/<file>``. Kept working for
     legacy avatars persisted before the object-storage migration, and used
     as a fallback when the object store is unreachable.

Lazy migration policy:
  * Existing local URLs are NEVER moved — they continue to serve from disk.
  * Any avatar written from here on tries object storage first; local disk
    only takes over if the upstream store errors.
"""
from __future__ import annotations

import base64
import re
import uuid
from pathlib import Path
from typing import Optional

from sl_core import logger


UPLOADS_DIR = Path(__file__).resolve().parent / "uploads" / "avatars"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

# Served URL prefix (Kubernetes ingress rewrites /api/* → backend:8001 and
# StaticFiles at /api/uploads will then serve from UPLOADS_DIR).
SERVED_PREFIX = "/api/uploads/avatars"

# Object-storage-backed URL prefix. Served by the passthrough route in
# sl_routers/avatars.py.
OBJSTORE_SERVED_PREFIX = "/api/avatars/obj"

_DATA_URL_RE = re.compile(
    r"^data:image/(?P<ext>png|jpeg|jpg|webp|gif);base64,(?P<b64>.+)$",
    re.IGNORECASE | re.DOTALL,
)

# Hard cap so a malicious or runaway request can't fill the disk.
MAX_BYTES = 8 * 1024 * 1024  # 8 MB decoded


_MIME_BY_EXT = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "jpg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
}


def _put_objstore(raw: bytes, ext: str) -> Optional[str]:
    """Upload bytes to Emergent Object Storage. Returns the served URL or
    None if the upload failed for any reason (keeps callers on the local-disk
    fallback path so avatar UX never regresses).
    """
    try:
        # Local imports so the module load doesn't crash if object storage
        # is misconfigured — we prefer graceful degradation over a hard fail.
        import asyncio
        from sl_object_storage import put_object, make_path
        mime = _MIME_BY_EXT.get(ext.lower(), "application/octet-stream")
        path = make_path(kind="avatars", owner_user_id="shared", ext=ext)
        # `put_object` is sync (wraps a requests call). We're called from
        # both sync and async paths; use asyncio.to_thread when there's a
        # running loop, else call directly.
        try:
            asyncio.get_running_loop()
            in_async = True
        except RuntimeError:
            in_async = False
        if in_async:
            # Fire the sync upload in a thread and wait synchronously via
            # a fresh event loop. `materialise_avatar` is called from async
            # request handlers, so blocking briefly is fine — the upload is
            # bounded to ~120s and we already do this pattern for docs.
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                fut = pool.submit(put_object, path, raw, mime)
                res = fut.result(timeout=90)
        else:
            res = put_object(path, raw, mime)
        canonical_path = (res or {}).get("path") or path
        return f"{OBJSTORE_SERVED_PREFIX}/{canonical_path}"
    except Exception:
        logger.warning("[avatars] object-storage upload failed; falling back to local disk", exc_info=True)
        return None


def materialise_avatar(avatar_url: Optional[str]) -> Optional[str]:
    """Convert a data: URL into a short served URL. Pass-through for non-data inputs.

    Idempotent: feeding the function a previously-materialised URL returns it unchanged.
    Returns None / empty unchanged so callers don't need to special-case missing avatars.

    Preferred storage backend is Emergent Object Storage (durable across
    deploys). Falls back to local disk if the object store is unreachable.
    """
    if not avatar_url:
        return avatar_url
    if not avatar_url.startswith("data:image/"):
        return avatar_url
    m = _DATA_URL_RE.match(avatar_url)
    if not m:
        # Unrecognized data URL — drop it rather than persist garbage
        logger.warning("[avatars] dropping unrecognized data: URL avatar (len=%d)", len(avatar_url))
        return ""
    ext = m.group("ext").lower()
    if ext == "jpg":
        ext = "jpeg"
    try:
        raw = base64.b64decode(m.group("b64"), validate=True)
    except Exception:
        logger.exception("[avatars] base64 decode failed; dropping avatar")
        return ""
    if len(raw) > MAX_BYTES:
        logger.warning("[avatars] avatar too large (%d bytes), dropping", len(raw))
        return ""

    # Try Emergent Object Storage first — survives container rebuilds.
    served = _put_objstore(raw, ext)
    if served:
        return served

    # Legacy local-disk fallback — still safe, just non-durable.
    fname = f"{uuid.uuid4().hex}.{ext}"
    out = UPLOADS_DIR / fname
    try:
        out.write_bytes(raw)
    except Exception:
        logger.exception("[avatars] write failed for %s", out)
        return ""
    return f"{SERVED_PREFIX}/{fname}"


def save_uploaded_avatar(payload: bytes, content_type: str) -> str:
    """Persist raw upload bytes to the avatar directory and return the served
    URL. Caller is responsible for auth / size / SFW checks — this function
    only validates the bytes are a recognised image MIME and ≤ MAX_BYTES.

    Prefers Emergent Object Storage; local disk on fallback.
    """
    if not payload:
        raise ValueError("empty upload")
    if len(payload) > MAX_BYTES:
        raise ValueError(f"image too large ({len(payload)} > {MAX_BYTES} bytes)")
    ct = (content_type or "").lower().split(";")[0].strip()
    mime_to_ext = {
        "image/png": "png",
        "image/jpeg": "jpeg",
        "image/jpg": "jpeg",
        "image/webp": "webp",
        "image/gif": "gif",
    }
    ext = mime_to_ext.get(ct)
    if not ext:
        raise ValueError(f"unsupported MIME type: {ct!r}")

    served = _put_objstore(payload, ext)
    if served:
        return served

    fname = f"{uuid.uuid4().hex}.{ext}"
    out = UPLOADS_DIR / fname
    try:
        out.write_bytes(payload)
    except Exception:
        logger.exception("[avatars] upload write failed for %s", out)
        raise
    return f"{SERVED_PREFIX}/{fname}"


__all__ = [
    "materialise_avatar",
    "save_uploaded_avatar",
    "UPLOADS_DIR",
    "SERVED_PREFIX",
    "OBJSTORE_SERVED_PREFIX",
]
