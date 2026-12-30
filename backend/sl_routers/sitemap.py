"""Dynamic XML sitemap for SEO.

Lists every public-facing URL on Soliloquy so search engines can crawl and
index the surface. Includes:
  - Static pages: landing, /try, /discover, /auth, legal pages
  - Public marketplace personas (community + featured) by id
  - Last 100 published customer updates (for freshness signals)

Cached for 10 minutes in-process so we don't hit Mongo on every crawl tick.

Mounted at `/api/sitemap.xml`. The static `/sitemap.xml` (under `frontend/public`)
links to this one via the `<sitemap>` directive in robots.txt; that way both
paths resolve to the same canonical document.
"""
from __future__ import annotations
import os
import time
from xml.sax.saxutils import escape

from fastapi import APIRouter
from fastapi.responses import Response

from sl_core import db, now_iso


router = APIRouter(tags=["seo"])


# Where Soliloquy actually lives on the public internet. Used to build the
# absolute URLs that Google requires. Falls back to the production domain so
# the file is still valid when SITEMAP_BASE_URL isn't configured.
def _base_url() -> str:
    raw = os.environ.get("SITEMAP_BASE_URL", "https://trysoliloquy.com").strip()
    return raw.rstrip("/")


# Static surface — keep in sync with /app/frontend/src/App.js routing.
_STATIC_PATHS: list[tuple[str, str, str]] = [
    # (path, changefreq, priority)
    ("/",                 "weekly",  "1.0"),
    ("/try",              "weekly",  "0.9"),
    ("/discover",         "daily",   "0.9"),
    ("/auth",             "monthly", "0.6"),
    ("/legal/privacy",    "yearly",  "0.5"),
    ("/legal/terms",      "yearly",  "0.5"),
    ("/legal/cookies",    "yearly",  "0.4"),
    ("/legal/ai",         "yearly",  "0.5"),
]


_CACHE: dict = {"body": None, "expires": 0.0}
_CACHE_TTL = 600  # 10 minutes — long enough to handle a sitemap-ping storm.


async def _build_sitemap_xml() -> str:
    base = _base_url()
    parts: list[str] = ['<?xml version="1.0" encoding="UTF-8"?>',
                        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    today = now_iso()[:10]

    def url_block(loc: str, lastmod: str, changefreq: str, priority: str) -> str:
        return (
            "  <url>"
            f"<loc>{escape(loc)}</loc>"
            f"<lastmod>{escape(lastmod)}</lastmod>"
            f"<changefreq>{changefreq}</changefreq>"
            f"<priority>{priority}</priority>"
            "</url>"
        )

    for path, cf, pri in _STATIC_PATHS:
        parts.append(url_block(f"{base}{path}", today, cf, pri))

    # Public community personas (only those flagged public). The id-based URL
    # mirrors /app/frontend/src/App.js route `/p/:personaId`.
    try:
        cursor = db.personas.find(
            {"is_public": True},
            {"_id": 0, "id": 1, "updated_at": 1, "created_at": 1},
        ).sort("updated_at", -1).limit(500)
        async for p in cursor:
            pid = p.get("id")
            if not pid:
                continue
            last = (p.get("updated_at") or p.get("created_at") or today)[:10]
            parts.append(url_block(f"{base}/p/{pid}", last, "weekly", "0.6"))
    except Exception:
        # Sitemap must never 500 even if Mongo wobbles — drop persona section.
        pass

    parts.append("</urlset>")
    return "\n".join(parts)


@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap_xml():
    now = time.time()
    if _CACHE["body"] and _CACHE["expires"] > now:
        body = _CACHE["body"]
    else:
        body = await _build_sitemap_xml()
        _CACHE["body"] = body
        _CACHE["expires"] = now + _CACHE_TTL
    return Response(
        content=body,
        media_type="application/xml",
        headers={"Cache-Control": "public, max-age=600"},
    )
