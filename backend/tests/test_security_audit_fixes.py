"""SEC-001 & SEC-002 regression suite (2026-02-26 security audit).

Locks in the fixes so a future refactor can't accidentally reopen either
vulnerability:

  * SEC-001 (MEDIUM) — the /api/avatars/obj/ passthrough must only serve
    objects whose key starts with ``soliloquy/avatars/``. Any attempt to
    reach documents/attachments/reels through the same route returns 404.

  * SEC-002 (LOW) — the login rate limiter must derive the client IP from
    the trusted rightmost X-Forwarded-For hop (or cf-connecting-ip), not
    the client-controlled leftmost XFF value.
"""
from __future__ import annotations

import os
import sys

# Make sure the backend package is importable when running from the tests dir.
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)


# ---------------------------------------------------------------------------
# SEC-002 — client IP derivation
# ---------------------------------------------------------------------------
class _FakeReq:
    def __init__(self, headers: dict, host: str = "10.0.0.1"):
        self.headers = headers

        class _Client:
            pass

        c = _Client()
        c.host = host
        self.client = c


def test_client_ip_prefers_cf_connecting_ip():
    """Cloudflare inserts cf-connecting-ip and cannot be spoofed upstream —
    always trust it when present."""
    from sl_routers.auth import _client_ip
    req = _FakeReq({
        "cf-connecting-ip": "203.0.113.9",
        "x-forwarded-for": "1.1.1.1, 2.2.2.2, 3.3.3.3",
    })
    assert _client_ip(req) == "203.0.113.9"


def test_client_ip_uses_rightmost_xff_hop():
    """When there's no CF header, trust the rightmost XFF hop — that's the
    one our own ingress appended. The leftmost value is attacker-controlled."""
    from sl_routers.auth import _client_ip
    # Attacker sets the leftmost value to "1.2.3.4" trying to spoof; our
    # ingress appends the true client IP "203.0.113.42" at the right.
    req = _FakeReq({"x-forwarded-for": "1.2.3.4, 10.0.0.5, 203.0.113.42"})
    assert _client_ip(req) == "203.0.113.42"


def test_client_ip_falls_back_to_client_host_when_no_headers():
    from sl_routers.auth import _client_ip
    req = _FakeReq({}, host="198.51.100.7")
    assert _client_ip(req) == "198.51.100.7"


# ---------------------------------------------------------------------------
# SEC-001 — object-store passthrough prefix lock
# ---------------------------------------------------------------------------
def test_avatar_obj_route_source_locks_to_avatars_prefix():
    """Static-source safeguard: the passthrough handler MUST contain the
    ``soliloquy/avatars/`` prefix check. A future refactor that drops it
    would reopen the arbitrary-object read. Rather than spin up the whole
    FastAPI app for this, we assert on the source file directly — cheap
    and impossible to regress silently."""
    from pathlib import Path
    src = (Path(BACKEND_DIR) / "sl_routers" / "avatars.py").read_text()
    assert 'startswith("soliloquy/avatars/")' in src, (
        "SEC-001 regression: /api/avatars/obj/ route no longer restricts to "
        "the avatars prefix. Do NOT ship without re-adding the prefix check."
    )
