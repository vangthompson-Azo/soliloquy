"""Iteration 20 — Live integration tests for:
  * /api/admin/security-posture (superadmin gate + shape)
  * /api/ttrpg/dc-ladder (public)
  * POST /api/sessions/{sid}/dice (TTRPG persona only, validation bounds)
  * SEC-001 avatars/obj/ prefix lock (documents/anything → 404)
"""
from __future__ import annotations

import os
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL", "https://adaptive-dialogue.preview.emergentagent.com").rstrip("/")
API = f"{BASE}/api"

EMAIL = "cookietest-001@soliloquy.io"
PASSWORD = "REPLACE_WITH_TEST_PASSWORD"


@pytest.fixture(scope="module")
def admin_session():
    s = requests.Session()
    r = s.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=30)
    assert r.status_code == 200, f"login failed {r.status_code} {r.text[:200]}"
    return s


@pytest.fixture(scope="module")
def anon_session():
    return requests.Session()


# ---------------------------------------------------------------------------
# /api/admin/security-posture
# ---------------------------------------------------------------------------
def test_security_posture_admin_200(admin_session):
    r = admin_session.get(f"{API}/admin/security-posture", timeout=30)
    assert r.status_code == 200, r.text[:300]
    d = r.json()
    assert "generated_at" in d and isinstance(d["generated_at"], str)
    assert "rollup" in d
    assert "remediated_findings" in d and isinstance(d["remediated_findings"], list)
    ids = {x.get("id") for x in d["remediated_findings"]}
    assert {"SEC-001", "SEC-002", "SEC-003"}.issubset(ids), f"missing SEC ids, got {ids}"
    assert "open_hardening" in d and isinstance(d["open_hardening"], list)
    assert "hard_invariants" in d and isinstance(d["hard_invariants"], list)
    assert len(d["hard_invariants"]) >= 4


def test_security_posture_anon_403_or_401(anon_session):
    r = anon_session.get(f"{API}/admin/security-posture", timeout=30)
    assert r.status_code in (401, 403), f"expected 401/403 got {r.status_code}"


# ---------------------------------------------------------------------------
# /api/ttrpg/dc-ladder — public
# ---------------------------------------------------------------------------
def test_dc_ladder_public(anon_session):
    r = anon_session.get(f"{API}/ttrpg/dc-ladder", timeout=30)
    assert r.status_code == 200, r.text[:200]
    data = r.json()
    # accept either {ladder:[..]} or [..]
    ladder = data.get("ladder", data) if isinstance(data, dict) else data
    dcs = [row["dc"] for row in ladder]
    assert dcs == [5, 10, 15, 20, 25, 30]
    labels = [row["label"] for row in ladder]
    assert labels[0].lower().startswith("trivial")


# ---------------------------------------------------------------------------
# Dice roll: TTRPG persona → success; non-TTRPG → 400; validation → 422
# ---------------------------------------------------------------------------
def _find_persona(session, want_ttrpg: bool):
    r = session.get(f"{API}/personas", timeout=30)
    assert r.status_code == 200, r.text[:200]
    personas = r.json()
    for p in personas:
        cat = p.get("category") or p.get("persona", {}).get("category")
        if want_ttrpg and cat == "ttrpg":
            return p
        if not want_ttrpg and cat and cat != "ttrpg":
            return p
    # fallback: use known ids
    if want_ttrpg:
        for p in personas:
            if p.get("id", "").startswith("starter-cheerful-villager") or p.get("id", "").startswith("starter-elf-merchant"):
                return p
    else:
        for p in personas:
            if p.get("id", "") == "starter-cfo-skeptic":
                return p
    return None


def _create_session(session, persona_id):
    r = session.post(f"{API}/sessions", json={"persona_id": persona_id}, timeout=30)
    assert r.status_code in (200, 201), f"session create failed {r.status_code} {r.text[:300]}"
    return r.json()["id"]


def test_dice_roll_ttrpg_persona_success(admin_session):
    p = _find_persona(admin_session, want_ttrpg=True)
    assert p, "no ttrpg persona found in /api/personas"
    sid = _create_session(admin_session, p["id"])
    r = admin_session.post(
        f"{API}/sessions/{sid}/dice",
        json={"dc": 15, "modifier": 3, "purpose": "acrobatics"},
        timeout=30,
    )
    assert r.status_code == 200, r.text[:300]
    msg = r.json()
    assert msg.get("kind") == "dice"
    meta = msg.get("dice_meta") or {}
    assert 1 <= meta["natural"] <= 20
    assert meta["total"] == meta["natural"] + 3
    assert meta["dc"] == 15
    assert meta["outcome"] in {"critical_success", "pass", "fail", "critical_fail"}

    # verify persisted
    r2 = admin_session.get(f"{API}/sessions/{sid}/messages", timeout=30)
    assert r2.status_code == 200, r2.text[:200]
    kinds = [m.get("kind") for m in r2.json()]
    assert "dice" in kinds


def test_dice_roll_non_ttrpg_persona_400(admin_session):
    p = _find_persona(admin_session, want_ttrpg=False)
    assert p, "no non-ttrpg persona found"
    sid = _create_session(admin_session, p["id"])
    r = admin_session.post(
        f"{API}/sessions/{sid}/dice",
        json={"dc": 15, "modifier": 0, "purpose": "test"},
        timeout=30,
    )
    assert r.status_code == 400, f"expected 400 got {r.status_code} {r.text[:200]}"
    assert "ttrpg" in r.text.lower()


def test_dice_validation_bounds(admin_session):
    p = _find_persona(admin_session, want_ttrpg=True)
    sid = _create_session(admin_session, p["id"])
    for payload in [
        {"dc": 3, "modifier": 0},
        {"dc": 35, "modifier": 0},
        {"dc": 15, "modifier": -10},
        {"dc": 15, "modifier": 20},
    ]:
        r = admin_session.post(f"{API}/sessions/{sid}/dice", json=payload, timeout=30)
        assert r.status_code == 422, f"payload {payload} expected 422 got {r.status_code}"


# ---------------------------------------------------------------------------
# SEC-001 prefix lock — /api/avatars/obj/soliloquy/documents/* → 404
# ---------------------------------------------------------------------------
def test_avatars_obj_documents_prefix_blocked(anon_session):
    r = anon_session.get(f"{API}/avatars/obj/soliloquy/documents/anything.pdf", timeout=30, allow_redirects=False)
    assert r.status_code == 404, f"expected 404 for non-avatar prefix, got {r.status_code}"
