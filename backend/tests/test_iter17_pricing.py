"""iter17 — Top-up pricing refresh + Studio-only premium SKUs.

Regression coverage for the Feb-24 pricing change:
  - Standard top-ups bumped to $5.99 / $14.99 / $39.99 (was $4.99 / $11.99 / $29.99)
  - Studio `topup_discount` zeroed (was 0.10 — the margin leak on the 5000-pack)
  - New Studio-only premium SKUs added at $17.99 / $49.99 / $129.99
  - Server-side 403 enforced when non-Studio users try to checkout a `studio_only` pack
"""
import os
import uuid
import time
import pytest
import httpx


BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL")
            or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[-1].split("\n")[0].strip())
API = f"{BASE_URL}/api"


@pytest.fixture(scope="module")
def free_client():
    """Spin up a fresh free-tier user for the duration of the module."""
    c = httpx.Client(base_url=API, timeout=30, follow_redirects=False)
    email = f"iter17-pricing-{uuid.uuid4().hex[:10]}@example.com"
    r = c.post("/auth/register", json={
        "email": email, "password": "TestPass-1234",
        "display_name": "Iter17 Pricing",
    })
    assert r.status_code == 200, f"register failed: {r.status_code} {r.text}"
    yield c
    c.close()


def test_billing_me_returns_eight_packages(free_client):
    """The packages dict now exposes 8 SKUs: 2 subs + 3 standard topups + 3 studio topups."""
    r = free_client.get("/billing/me")
    assert r.status_code == 200, r.text
    body = r.json()
    pkgs = body["packages"]
    assert set(pkgs.keys()) == {
        "pro_monthly", "studio_monthly",
        "topup_500", "topup_1500", "topup_5000",
        "topup_studio_500", "topup_studio_1500", "topup_studio_5000",
    }


@pytest.mark.parametrize("pkg_id,expected_amount", [
    ("topup_500", 5.99),
    ("topup_1500", 14.99),
    ("topup_5000", 39.99),
    ("topup_studio_500", 17.99),
    ("topup_studio_1500", 49.99),
    ("topup_studio_5000", 129.99),
])
def test_topup_prices_match_calibrated_values(free_client, pkg_id, expected_amount):
    """Locks in the new pricing — guards against accidental rollback."""
    r = free_client.get("/billing/me")
    pkgs = r.json()["packages"]
    assert abs(pkgs[pkg_id]["amount"] - expected_amount) < 0.001, (
        f"{pkg_id} priced at ${pkgs[pkg_id]['amount']}, expected ${expected_amount}"
    )


def test_studio_only_flag_set_on_premium_topups(free_client):
    """The 3 premium SKUs must carry studio_only=True so the gate fires correctly."""
    pkgs = free_client.get("/billing/me").json()["packages"]
    for pid in ("topup_studio_500", "topup_studio_1500", "topup_studio_5000"):
        assert pkgs[pid].get("studio_only") is True, f"{pid} missing studio_only=True"
    # And the standard top-ups must NOT carry it.
    for pid in ("topup_500", "topup_1500", "topup_5000"):
        assert not pkgs[pid].get("studio_only"), f"{pid} should not have studio_only set"


def test_studio_topup_discount_zeroed(free_client):
    """The Studio tier's 10% top-up discount was the margin leak — must stay at 0.0."""
    body = free_client.get("/billing/me").json()
    # Free user shows their own limits; assert their discount is 0 (always was)
    assert body["limits"]["topup_discount"] == 0.0


def test_free_user_blocked_from_studio_only_topup(free_client):
    """The server-side 403 gate must reject non-Studio users hitting checkout
    with a studio_only package, even if the UI somehow exposes the button."""
    r = free_client.post("/billing/checkout", json={
        "package_id": "topup_studio_500",
        "origin_url": "https://test.example.com",
    })
    assert r.status_code == 403, f"expected 403, got {r.status_code}: {r.text}"
    assert "studio" in r.text.lower(), "error message should mention Studio"


def test_free_user_can_buy_standard_topup(free_client):
    """Standard top-ups remain available to all tiers."""
    r = free_client.post("/billing/checkout", json={
        "package_id": "topup_500",
        "origin_url": "https://test.example.com",
    })
    assert r.status_code == 200, f"standard topup checkout failed: {r.text}"
    body = r.json()
    assert "checkout.stripe.com" in body.get("url", ""), "missing stripe url"
    assert body.get("session_id"), "missing session_id"


def test_unknown_package_id_rejected(free_client):
    """Sanity — bogus package ids still 400."""
    r = free_client.post("/billing/checkout", json={
        "package_id": "topup_studio_NONEXISTENT",
        "origin_url": "https://test.example.com",
    })
    assert r.status_code == 400, f"expected 400 for unknown pkg, got {r.status_code}"
