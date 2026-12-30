"""Seed catalog for the ambient-music feature (Phase 3).

Populated once at startup — if the ``music_tracks`` collection is empty, we
insert the entries below so the operator has something to pick immediately.
Additional tracks can be added via ``POST /api/admin/music/tracks`` or by
uploading a file to ``POST /api/admin/music/upload``.

**Why no pre-loaded URLs?**
CC0 / Public-Domain audio hotlinking is fragile — Pixabay, Chosic, and most
free-music hosts block cross-origin ``<audio>`` streaming, and Wikimedia
Commons file paths change over time. Rather than ship broken sample URLs
that would frustrate operators on day one, we ship an empty catalog and a
first-class admin upload flow (``POST /api/admin/music/upload``) that lands
audio directly in the operator's own Emergent Object Storage — zero
hotlink risk, full license clarity.

Recommended CC0 / PD sources to source tracks from before uploading:
  * Wikimedia Commons — https://commons.wikimedia.org/wiki/Category:Audio_files_of_ambient_music
  * Free Music Archive (filter to CC0) — https://freemusicarchive.org/
  * Freesound (filter licence=CC0) — https://freesound.org/
  * Public-domain classical from Musopen — https://musopen.org/music/
"""
from __future__ import annotations

from typing import List, Dict


# Intentionally empty. See module docstring for rationale + recommended sources.
AMBIENT_STARTER_TRACKS: List[Dict] = []


async def seed_music_tracks_if_empty(db):
    """One-shot seed. Inserts starter tracks only when the collection is
    empty — a re-run after operator curation won't clobber their catalog.

    With ``AMBIENT_STARTER_TRACKS`` intentionally empty (see module
    docstring), this is a no-op today. The hook stays in place so future
    releases can drop in verified CC0 seeds without touching startup code.
    """
    try:
        existing = await db.music_tracks.count_documents({})
        if existing > 0:
            return 0
        if not AMBIENT_STARTER_TRACKS:
            return 0
        await db.music_tracks.insert_many(list(AMBIENT_STARTER_TRACKS))
        return len(AMBIENT_STARTER_TRACKS)
    except Exception:
        return 0


__all__ = ["AMBIENT_STARTER_TRACKS", "seed_music_tracks_if_empty"]
