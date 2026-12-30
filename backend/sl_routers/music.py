"""Ambient-music routes (Phase 3).

Public catalog + player-side track/volume update + admin CRUD. Tracks are
lightweight metadata records; audio bytes live on Pixabay's CDN or (when
the operator uploads their own) in Emergent Object Storage.

The frontend Web Audio pipeline handles ducking during AI speech — the
backend just persists ``music_track_id`` + ``music_volume`` on the session
so a page refresh restores the operator's scene mood.
"""
from __future__ import annotations

import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from pydantic import BaseModel

from sl_core import (
    db,
    logger,
    now_iso,
    MusicTrackOut,
    MusicTrackIn,
    SessionMusicIn,
    get_current_user,
)


router = APIRouter(tags=["music"])


def _clean_track(doc: dict) -> dict:
    """Strip Mongo internals before returning to clients."""
    doc.pop("_id", None)
    return doc


# ---------- Public catalog ----------
@router.get("/music/tracks")
async def list_music_tracks():
    """Every active ambient track available for session picking.

    Public route (no auth) — the frontend fetches this once per Sandbox
    load to populate the music-picker dropdown. Inactive tracks are hidden
    so operator curation removes them from the picker without breaking
    existing session references.
    """
    cursor = db.music_tracks.find({"is_active": True}).sort("category", 1)
    tracks = []
    async for t in cursor:
        tracks.append(MusicTrackOut(**_clean_track(t)))
    return {"tracks": tracks}


# ---------- Mood auto-suggest ----------
def _score_track_for_persona(track: dict, persona: dict, scene: str) -> int:
    """Simple tag-overlap scoring: 3 pts per exact mood-tag match, 2 pts per
    category match, 1 pt per keyword-in-tag substring hit. Higher = better.
    Deterministic — same inputs always produce the same rank, so operators
    can reason about why a track was suggested.
    """
    signal_bag = []
    for field in ("category", "mood", "personality", "archetype", "objective", "name"):
        v = persona.get(field)
        if isinstance(v, str) and v.strip():
            signal_bag.append(v.lower())
    if scene:
        signal_bag.append(scene.lower())
    # Also mine the short bio/description for keywords like "dark",
    # "cyberpunk", "medieval", "space" — those tend to line up with track
    # mood-tags directly.
    for field in ("description", "background", "tags"):
        v = persona.get(field)
        if isinstance(v, str) and v.strip():
            signal_bag.append(v.lower())
        elif isinstance(v, list):
            signal_bag.extend([str(x).lower() for x in v if x])
    signal_text = " ".join(signal_bag)

    score = 0
    for tag in track.get("mood_tags") or []:
        tag_l = str(tag).lower().strip()
        if not tag_l:
            continue
        # Exact word match on the tag — high signal
        if f" {tag_l} " in f" {signal_text} " or signal_text.startswith(tag_l) or signal_text.endswith(tag_l):
            score += 3
        elif tag_l in signal_text:
            score += 1
    cat = str(track.get("category") or "").lower().strip()
    if cat and cat in signal_text:
        score += 2
    return score


@router.post("/sessions/{session_id}/music/suggest")
async def suggest_music_for_session(session_id: str, user: dict = Depends(get_current_user)):
    """Auto-suggest an ambient track that fits the session's persona + scene.

    Reads the persona snapshot + current scene text and scores every active
    track by tag/category overlap. Returns the best match plus the top 5
    candidates so the frontend can offer alternatives without another
    round-trip. If the catalog is empty or no track scores > 0, returns
    ``{track: null, ...}`` and the frontend just falls back to the manual
    picker.
    """
    sess = await db.sessions.find_one({"id": session_id, "user_id": user["id"]}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")
    persona = sess.get("persona_snapshot") or {}
    scene = sess.get("scene") or ""

    tracks = []
    async for t in db.music_tracks.find({"is_active": True}):
        t.pop("_id", None)
        tracks.append(t)
    if not tracks:
        return {"track": None, "candidates": [], "reason": "empty_catalog"}

    scored = [
        {"track": t, "score": _score_track_for_persona(t, persona, scene)}
        for t in tracks
    ]
    scored.sort(key=lambda x: (-x["score"], x["track"]["title"].lower()))
    top = scored[0]
    if top["score"] == 0:
        return {"track": None, "candidates": [], "reason": "no_tag_match"}

    return {
        "track": top["track"],
        "score": top["score"],
        "candidates": [
            {"track": s["track"], "score": s["score"]}
            for s in scored[:5] if s["score"] > 0
        ],
        "reason": "matched",
    }


# ---------- Player-side session update ----------
@router.put("/sessions/{session_id}/music")
async def update_session_music(
    session_id: str,
    body: SessionMusicIn,
    user: dict = Depends(get_current_user),
):
    """Set the ambient track and/or volume for a session.

    Either field may be omitted for a partial update. Passing
    ``music_track_id=""`` (or explicit ``None``) clears the track. Volume is
    the pre-ducking gain (0.0-1.0); the frontend Web Audio graph multiplies
    it by 0.25 while the AI is speaking.
    """
    sess = await db.sessions.find_one({"id": session_id, "user_id": user["id"]}, {"_id": 0})
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found")

    update: dict = {}
    if body.music_track_id is not None:
        tid = (body.music_track_id or "").strip()
        if tid:
            # Validate the track exists and is active — reject stale IDs so
            # the frontend can't silently reference a track the operator
            # just deactivated.
            track = await db.music_tracks.find_one({"id": tid, "is_active": True}, {"_id": 0})
            if not track:
                raise HTTPException(status_code=404, detail="Music track not found or inactive")
            update["music_track_id"] = tid
        else:
            update["music_track_id"] = None
    if body.music_volume is not None:
        update["music_volume"] = float(body.music_volume)

    if not update:
        return {"ok": True, "unchanged": True}
    update["last_active"] = now_iso()
    await db.sessions.update_one({"id": session_id}, {"$set": update})
    return {"ok": True, **update}


# ---------- Admin CRUD ----------
async def _require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") not in ("admin", "superadmin"):
        raise HTTPException(status_code=403, detail="Admin only")
    return user


class MusicTrackToggleIn(BaseModel):
    is_active: bool


@router.post("/admin/music/tracks", response_model=MusicTrackOut)
async def admin_add_music_track(body: MusicTrackIn, _admin: dict = Depends(_require_admin)):
    """Add a music track to the catalog.

    The URL must be a directly-playable audio resource. If the operator has
    audio bytes to host themselves, they should first POST them to
    ``/api/admin/music/upload`` (which drops them into Emergent Object
    Storage) and submit the returned URL here.
    """
    import uuid
    if not re.match(r"^https?://", body.url):
        raise HTTPException(status_code=400, detail="URL must be http(s)")
    tid = f"amb-{uuid.uuid4().hex[:12]}"
    doc = {
        "id": tid,
        "title": body.title.strip(),
        "artist": (body.artist or "").strip() or None,
        "url": body.url.strip(),
        "license": (body.license or "CC0").strip(),
        "mood_tags": [t.strip() for t in (body.mood_tags or []) if t and t.strip()],
        "category": (body.category or "").strip() or None,
        "duration_seconds": body.duration_seconds,
        "is_active": True,
        "created_at": now_iso(),
    }
    await db.music_tracks.insert_one(doc)
    return MusicTrackOut(**_clean_track(doc))


@router.get("/admin/music/tracks")
async def admin_list_music_tracks(_admin: dict = Depends(_require_admin)):
    """Full catalog including inactive entries — for the admin UI."""
    cursor = db.music_tracks.find({}).sort("category", 1)
    return {"tracks": [_clean_track(t) async for t in cursor]}


@router.put("/admin/music/tracks/{track_id}/toggle")
async def admin_toggle_music_track(
    track_id: str,
    body: MusicTrackToggleIn,
    _admin: dict = Depends(_require_admin),
):
    """Flip a track's ``is_active`` flag — hides/shows it in the public
    picker without deleting the row."""
    res = await db.music_tracks.update_one(
        {"id": track_id},
        {"$set": {"is_active": bool(body.is_active)}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Track not found")
    return {"ok": True, "is_active": bool(body.is_active)}


@router.delete("/admin/music/tracks/{track_id}")
async def admin_delete_music_track(track_id: str, _admin: dict = Depends(_require_admin)):
    """Hard-delete a track. Any session referencing it will silently drop
    the reference on next update — no cascade needed."""
    res = await db.music_tracks.delete_one({"id": track_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Track not found")
    return {"ok": True}


@router.post("/admin/music/upload")
async def admin_upload_music(
    file: UploadFile = File(...),
    title: str = Form(...),
    artist: Optional[str] = Form(None),
    category: Optional[str] = Form(None),
    mood_tags: Optional[str] = Form(None),  # comma-separated
    license: str = Form("CC0"),
    _admin: dict = Depends(_require_admin),
):
    """Upload an audio file directly, land it in Emergent Object Storage,
    and register it as a track in one call.

    Accepts mp3, ogg, wav, m4a. 25 MB cap — ambient loops are typically
    2-5 MB, generously covers long single-take pieces without letting the
    catalog balloon.
    """
    ct = (file.content_type or "").lower()
    ext_map = {
        "audio/mpeg": "mp3",
        "audio/mp3": "mp3",
        "audio/ogg": "ogg",
        "audio/wav": "wav",
        "audio/x-wav": "wav",
        "audio/mp4": "m4a",
        "audio/m4a": "m4a",
        "audio/x-m4a": "m4a",
    }
    ext = ext_map.get(ct)
    if not ext:
        raise HTTPException(status_code=400, detail=f"Unsupported audio MIME: {ct!r}")

    payload = await file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="Empty upload")
    max_bytes = 25 * 1024 * 1024
    if len(payload) > max_bytes:
        raise HTTPException(status_code=413, detail="Audio file too large (max 25 MB)")

    # Land in Emergent Object Storage under a dedicated music/ prefix.
    import asyncio
    import uuid
    try:
        from sl_object_storage import put_object
        path = f"soliloquy/music/{uuid.uuid4().hex}.{ext}"
        res = await asyncio.to_thread(put_object, path, payload, ct or f"audio/{ext}")
        canonical_path = (res or {}).get("path") or path
    except Exception:
        logger.exception("[music] object-storage upload failed")
        raise HTTPException(status_code=502, detail="Music upload failed — object storage unreachable")

    audio_url = f"/api/music/obj/{canonical_path}"

    tid = f"amb-{uuid.uuid4().hex[:12]}"
    doc = {
        "id": tid,
        "title": title.strip(),
        "artist": (artist or "").strip() or None,
        "url": audio_url,
        "license": (license or "CC0").strip(),
        "mood_tags": [t.strip() for t in (mood_tags or "").split(",") if t.strip()],
        "category": (category or "").strip() or None,
        "duration_seconds": None,
        "is_active": True,
        "created_at": now_iso(),
    }
    await db.music_tracks.insert_one(doc)
    return MusicTrackOut(**_clean_track(doc))


# ---------- Object-storage passthrough for uploaded tracks ----------
@router.get("/music/obj/{path:path}")
async def serve_music_obj(path: str):
    """Stream a music track that was uploaded via ``/admin/music/upload``.

    Locked to the ``soliloquy/music/`` prefix — same defence-in-depth
    posture as the avatar passthrough (SEC-001) so this route can never
    be repurposed to leak documents or other objects.
    """
    if not path or ".." in path:
        raise HTTPException(status_code=400, detail="Invalid path")
    if not path.startswith("soliloquy/music/"):
        raise HTTPException(status_code=404, detail="Music not found")
    try:
        import asyncio
        from sl_object_storage import get_object
        payload, ctype = await asyncio.to_thread(get_object, path)
    except Exception:
        logger.exception("[music] objstore fetch failed for %s", path)
        raise HTTPException(status_code=404, detail="Music not found")
    if ctype and not ctype.startswith("audio/"):
        raise HTTPException(status_code=404, detail="Music not found")
    from fastapi.responses import Response
    return Response(
        content=payload,
        media_type=ctype or "audio/mpeg",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
