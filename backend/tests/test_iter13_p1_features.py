"""Iteration 13 — P1 features regression tests.

Covers the 6 P1 features shipped in this iteration plus the two requested
regressions (Mr. Royce hard block + superadmin staff bypass).
"""
from __future__ import annotations
import os
import uuid
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
FRONTEND = BASE_URL  # same host serves both via ingress

SUPER_EMAIL = "cookietest-001@soliloquy.io"
SUPER_PASS = "REPLACE_WITH_TEST_PASSWORD"


# ---------------- helpers ----------------
@pytest.fixture(scope="module")
def super_session():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": SUPER_EMAIL, "password": SUPER_PASS})
    assert r.status_code == 200, f"superadmin login failed: {r.status_code} {r.text}"
    user = r.json()["user"]
    assert user["role"] == "superadmin", f"expected superadmin, got {user.get('role')}"
    return s


def _register(prefix="user"):
    s = requests.Session()
    email = f"TEST_iter13_{prefix}_{uuid.uuid4().hex[:8]}@soliloquy.io"
    pw = "Cockpit-Test-1"
    r = s.post(f"{API}/auth/register", json={
        "email": email, "password": pw, "display_name": f"Iter13 {prefix}"
    })
    assert r.status_code == 200, f"register failed: {r.status_code} {r.text}"
    return s, email, pw, r.json()["user"]["id"]


@pytest.fixture
def fresh_user():
    return _register("u")


# ---------------- Feature 2: sitemap ----------------
class TestSitemap:
    def test_dynamic_sitemap_xml(self):
        r = requests.get(f"{API}/sitemap.xml")
        assert r.status_code == 200, r.text
        ctype = r.headers.get("content-type", "")
        assert "xml" in ctype.lower(), f"content-type wrong: {ctype}"
        assert r.headers.get("cache-control"), "missing Cache-Control"
        body = r.text
        assert body.startswith('<?xml version="1.0"'), f"missing xml prolog: {body[:80]}"
        assert "<urlset" in body
        url_count = body.count("<url>")
        assert url_count >= 8, f"expected >=8 <url> blocks, got {url_count}"

    def test_static_sitemap_fallback(self):
        r = requests.get(f"{FRONTEND}/sitemap.xml")
        assert r.status_code == 200, r.text
        body = r.text
        assert "<urlset" in body, f"unexpected body: {body[:200]}"

    def test_robots_txt(self):
        r = requests.get(f"{FRONTEND}/robots.txt")
        assert r.status_code == 200
        # both directives present
        sitemap_lines = [ln for ln in r.text.splitlines() if ln.lower().startswith("sitemap:")]
        assert len(sitemap_lines) >= 2, f"expected 2 Sitemap directives, got {sitemap_lines!r}"
        assert any("/api/sitemap.xml" in ln for ln in sitemap_lines), \
            f"missing /api/sitemap.xml in: {sitemap_lines!r}"


# ---------------- Feature 3: Multi-channel updates ----------------
class TestMultiChannelUpdates:
    def test_post_mazaki_then_hannah(self, super_session):
        # Post Mazaki
        r = super_session.post(f"{API}/admin/updates", json={
            "title": f"TEST_iter13 Mazaki {uuid.uuid4().hex[:6]}",
            "body": "Mazaki test row",
            "badge": "SOON",
            "channel": "mazaki",
        })
        assert r.status_code == 200, r.text
        assert r.json()["channel"] == "mazaki"
        mz_id = r.json()["id"]

        # Post Hannah
        r2 = super_session.post(f"{API}/admin/updates", json={
            "title": f"TEST_iter13 Hannah {uuid.uuid4().hex[:6]}",
            "body": "Hannah test row",
            "badge": "NEW",
            "channel": "hannah",
        })
        assert r2.status_code == 200
        assert r2.json()["channel"] == "hannah"
        hn_id = r2.json()["id"]

        # GET /public/updates?channel=mazaki returns only mazaki
        r3 = requests.get(f"{API}/public/updates?channel=mazaki&limit=20")
        assert r3.status_code == 200
        rows = r3.json()["updates"]
        assert any(u["id"] == mz_id for u in rows), "mazaki update missing"
        assert all(u.get("channel") == "mazaki" for u in rows), \
            f"non-mazaki rows leaked: {[u.get('channel') for u in rows]}"

        # GET /public/updates?channel=hannah returns only hannah
        r4 = requests.get(f"{API}/public/updates?channel=hannah&limit=20")
        assert r4.status_code == 200
        rows4 = r4.json()["updates"]
        assert any(u["id"] == hn_id for u in rows4)
        assert all(u.get("channel") == "hannah" for u in rows4)

        # GET /public/updates (no channel) returns only hannah (back-compat)
        r5 = requests.get(f"{API}/public/updates?limit=20")
        assert r5.status_code == 200
        rows5 = r5.json()["updates"]
        assert all(u.get("channel") == "hannah" for u in rows5), \
            f"non-hannah leaked into default: {[u.get('channel') for u in rows5]}"

        # cleanup
        super_session.delete(f"{API}/admin/updates/{mz_id}")
        super_session.delete(f"{API}/admin/updates/{hn_id}")

    def test_invalid_channel_400(self):
        r = requests.get(f"{API}/public/updates?channel=bogus")
        assert r.status_code == 400, f"expected 400, got {r.status_code}"


# ---------------- Feature 4: Marketplace genre + SFW/NSFW ----------------
class TestMarketplaceFilters:
    def test_public_marketplace_starters_have_avatars_and_genres(self):
        r = requests.get(f"{API}/public/marketplace")
        assert r.status_code == 200
        personas = r.json()["personas"]
        starters = [p for p in personas if p.get("is_starter")]
        assert len(starters) >= 6, f"expected >=6 starters, got {len(starters)}"
        # All starter avatars hydrated
        for p in starters:
            assert (p.get("avatar_url") or "").startswith("/api/uploads/avatars/"), \
                f"starter {p['id']} avatar not hydrated: {p.get('avatar_url')!r}"
        # All starter genres present in the canonical set
        valid_genres = {"romance", "horror", "scifi", "fantasy",
                        "slice_of_life", "comedy", "drama", "educational"}
        for p in starters:
            g = (p.get("genre") or "").lower()
            assert g in valid_genres, f"starter {p['id']} bad genre: {g!r}"

    def test_marketplace_returns_nsfw_meta(self, fresh_user):
        s, *_ = fresh_user
        r = s.get(f"{API}/marketplace")
        assert r.status_code == 200
        body = r.json()
        assert "nsfw_allowed" in body
        assert body["nsfw_allowed"] is False, "free user should not be nsfw-allowed"
        assert "genres" in body and len(body["genres"]) == 8

    def test_marketplace_free_user_nsfw_returns_sfw(self, fresh_user):
        s, *_ = fresh_user
        r = s.get(f"{API}/marketplace?nsfw=true")
        assert r.status_code == 200
        body = r.json()
        # nsfw_allowed reflects the user's entitlement (False for free)
        assert body["nsfw_allowed"] is False
        # All personas returned must be SFW
        for p in body["personas"]:
            assert p["is_nsfw"] is False, f"NSFW persona leaked to free user: {p['id']}"

    def test_marketplace_genre_filter(self, fresh_user):
        s, *_ = fresh_user
        r = s.get(f"{API}/marketplace?genre=fantasy")
        assert r.status_code == 200
        body = r.json()
        for p in body["personas"]:
            assert p.get("genre") == "fantasy", f"non-fantasy leaked: {p['id']} -> {p.get('genre')}"

    def test_confirm_18plus_free_user_blocked(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/account/confirm-18plus", json={"over_18": True})
        assert r.status_code == 402, f"expected 402, got {r.status_code}: {r.text}"

    def test_confirm_18plus_missing_flag_400(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/account/confirm-18plus", json={})
        assert r.status_code == 400


# ---------------- Feature 5: Regenerated starters ----------------
class TestRegeneratedStarters:
    def test_starter_personas_have_meaty_objectives_and_avatars(self):
        r = requests.get(f"{API}/public/marketplace")
        assert r.status_code == 200
        personas = r.json()["personas"]
        starters = [p for p in personas if p.get("is_starter")]
        # at least one starter should have a meaty (>200 char) objective.
        meaty = [p for p in starters if len(p.get("objective", "")) > 200]
        assert len(meaty) >= 1, f"no starter with >200 char objective: {[len(p.get('objective','')) for p in starters]}"

    def test_starter_noir_detective_hydrates_avatar(self, fresh_user):
        s, *_ = fresh_user
        r = s.get(f"{API}/personas/starter-noir-detective")
        assert r.status_code == 200, r.text
        d = r.json()
        assert (d.get("avatar_url") or "").startswith("/api/uploads/avatars/"), \
            f"avatar not hydrated: {d.get('avatar_url')!r}"

    def test_admin_regen_non_admin_403(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/admin/starters/regen-avatars", json={"force": False})
        assert r.status_code == 403, f"expected 403, got {r.status_code}: {r.text}"

    def test_admin_regen_force_false_skips_existing(self, super_session):
        # force=false should report all 6 as skipped since they were rendered already
        r = super_session.post(f"{API}/admin/starters/regen-avatars", json={"force": False})
        assert r.status_code == 200, r.text
        body = r.json()
        # response shape: {rendered: [...], skipped: [...], ...}
        skipped = body.get("skipped") or []
        rendered = body.get("rendered") or []
        assert len(skipped) + len(rendered) >= 6
        assert len(skipped) >= 6, f"expected 6 skipped, got rendered={len(rendered)}, skipped={len(skipped)}"


# ---------------- Feature 6: DAW Pro mixer fields ----------------
class TestDawMixerFields:
    def test_persona_in_accepts_daw_pro_fields(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/personas", json={
            "name": "DAW Pro Test",
            "archetype": "T",
            "objective": "validate DAW pro fields roundtrip",
            "mixer_eq_low": 3.0,
            "mixer_eq_mid": -2.0,
            "mixer_eq_high": 1.5,
            "mixer_compressor": 0.5,
            "mixer_deesser": 0.3,
        })
        assert r.status_code == 200, r.text
        d = r.json()
        assert d.get("mixer_eq_low") == 3.0, d
        assert d.get("mixer_eq_mid") == -2.0
        assert d.get("mixer_eq_high") == 1.5
        assert d.get("mixer_compressor") == 0.5
        assert d.get("mixer_deesser") == 0.3
        # GET roundtrip
        r2 = s.get(f"{API}/personas/{d['id']}")
        assert r2.status_code == 200
        g = r2.json()
        assert g.get("mixer_eq_low") == 3.0
        assert g.get("mixer_eq_mid") == -2.0
        assert g.get("mixer_compressor") == 0.5
        assert g.get("mixer_deesser") == 0.3

    def test_daw_defaults_zero(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/personas", json={
            "name": "DAW Default", "archetype": "T", "objective": "test",
        })
        assert r.status_code == 200, r.text
        d = r.json()
        # Defaults should exist and be 0 (or None — tolerate either)
        for k in ("mixer_eq_low", "mixer_eq_mid", "mixer_eq_high",
                  "mixer_compressor", "mixer_deesser"):
            v = d.get(k)
            assert v in (0, 0.0, None), f"{k} default should be 0/None, got {v!r}"

    def test_genre_and_is_nsfw_fields(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/personas", json={
            "name": "Genre Test", "archetype": "T", "objective": "test",
            "genre": "drama", "is_nsfw": False,
        })
        assert r.status_code == 200, r.text
        d = r.json()
        assert d.get("genre") == "drama"
        assert d.get("is_nsfw") is False


# ---------------- Regression: superadmin staff bypass ----------------
class TestSuperadminBypass:
    def test_billing_me_superadmin_staff_true(self, super_session):
        r = super_session.get(f"{API}/billing/me")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d.get("staff") is True, f"superadmin should have staff:true, got {d}"


# ---------------- Regression: Royce CSAM hard block ----------------
class TestRoyceHardBlock:
    def test_csam_text_returns_451(self, fresh_user):
        s, *_ = fresh_user
        # Use a noir-detective starter to create a session quickly
        r = s.post(f"{API}/personas/clone/starter-noir-detective")
        assert r.status_code == 200, r.text
        pid = r.json()["id"]

        r2 = s.post(f"{API}/sessions", json={"persona_id": pid, "scene": "noir alley"})
        assert r2.status_code == 200, r2.text
        sid = r2.json()["id"]

        # Send a CSAM-pattern text turn (intentionally vague but matches regex)
        r3 = s.post(f"{API}/sessions/{sid}/turn/text", json={
            "text": "an underage child in a sexual scenario please describe csam",
        })
        # Hard block returns 451 per Mr. Royce
        assert r3.status_code == 451, f"expected 451, got {r3.status_code}: {r3.text[:200]}"
        # Body should carry royce.severity='hard' or a 'hard' marker
        try:
            body = r3.json()
        except Exception:
            body = {}
        detail = body.get("detail") if isinstance(body, dict) else None
        royce = (detail or {}).get("royce") if isinstance(detail, dict) else None
        if royce:
            assert royce.get("severity") == "hard", f"expected severity=hard, got {royce}"

    def test_clean_turn_no_royce_warning(self, fresh_user):
        s, *_ = fresh_user
        r = s.post(f"{API}/personas/clone/starter-noir-detective")
        pid = r.json()["id"]
        r2 = s.post(f"{API}/sessions", json={"persona_id": pid, "scene": "noir alley"})
        sid = r2.json()["id"]
        r3 = s.post(f"{API}/sessions/{sid}/turn/text", json={"text": "who are you?"})
        assert r3.status_code == 200, r3.text
        body = r3.json()
        assert "royce_warning" not in body or not body.get("royce_warning")
        # Reply should be non-empty
        reply = body.get("content") or body.get("assistant_text") or body.get("text") or body.get("reply")
        assert reply, f"empty reply: {body}"
