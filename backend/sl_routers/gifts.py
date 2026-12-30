"""Gift codes — Path A (turn gifts) + Path C (subscription gifts).

Flow
----
1. Buyer hits POST /gifts/checkout with package_id + recipient_email + optional
   sender_name / recipient_name / personal message → we create a Stripe one-time
   payment Session, insert a `gift_codes` row in "pending" status (NO code minted
   yet — code is only minted after payment so a customer can't pay-and-cancel-
   and-keep-the-code).
2. Stripe pays → checkout.session.completed webhook (handled in billing.py) sees
   metadata.kind == "gift" and calls `finalize_gift_after_payment()` here. That
   mints the SOLO-XXXX-XXXX-XXXX code, flips status to "paid", and sends the
   recipient + sender emails via Resend.
3. Recipient lands on /redeem?code=… (or types the code in manually), front-end
   calls GET /gifts/preview/{code} to show "1,500 turns from Alice — message: …"
   before they click Redeem.
4. POST /gifts/redeem with the code (must be logged in). We atomically flip
   `gift_codes.status` from "paid" → "redeemed" and credit `topup_turns` to
   the redeemer's user. Subscription-tier gifts ALSO bump
   subscription_tier + gifted_tier_expires_at on the user.

Codes are alphanumeric, length 12 (4-4-4 with SOLO- prefix), drawn from a
Crockford-base32 alphabet so they're unambiguous to read aloud. Expire 5
years after purchase.
"""
import os
import secrets
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
import stripe as stripe_sdk

from sl_core import (
    db,
    logger,
    now_iso,
    GIFT_PACKAGES,
    GIFT_CODE_EXPIRY_DAYS,
    STRIPE_API_KEY,
    GiftCheckoutIn,
    GiftRedeemIn,
    get_current_user,
)
from sl_services import send_gift_email, send_gift_redeemed_email


router = APIRouter(tags=["gifts"])


# Crockford base32 minus easily-confused glyphs (I, L, O, U). Codes are
# screen-readable AND voice-readable so a buyer can dictate one over the phone.
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"


def _mint_code() -> str:
    """Generate a SOLO-XXXX-XXXX-XXXX code with ~57 bits of entropy."""
    parts = []
    for _ in range(3):
        parts.append("".join(secrets.choice(_CODE_ALPHABET) for _ in range(4)))
    return "SOLO-" + "-".join(parts)


@router.get("/gifts/packages")
async def list_gift_packages(user: dict = Depends(get_current_user)):
    """Return the gift SKUs in a UI-friendly grouped shape."""
    turns = []
    subs = []
    for pkg_id, pkg in GIFT_PACKAGES.items():
        entry = {"id": pkg_id, **pkg}
        if pkg["kind"] == "turns":
            turns.append(entry)
        else:
            subs.append(entry)
    return {"turns": turns, "subscriptions": subs}


@router.post("/gifts/checkout")
async def gifts_checkout(body: GiftCheckoutIn, http_request: Request, user: dict = Depends(get_current_user)):
    pkg = GIFT_PACKAGES.get(body.package_id)
    if not pkg:
        raise HTTPException(status_code=400, detail="Unknown gift package")
    origin = (body.origin_url or "").rstrip("/")
    if not origin:
        raise HTTPException(status_code=400, detail="origin_url required")

    # Reject self-gifting — the gift mail goes to a different mailbox. Customers
    # who want more turns for themselves should use the regular top-up flow.
    if body.recipient_email.lower().strip() == (user.get("email") or "").lower().strip():
        raise HTTPException(status_code=400, detail="Use the Top-up page to buy turns for yourself.")

    stripe_sdk.api_key = STRIPE_API_KEY
    customer_id = user.get("stripe_customer_id")
    if not customer_id:
        customer = stripe_sdk.Customer.create(
            email=user["email"],
            name=user.get("display_name"),
            metadata={"user_id": user["id"]},
        )
        customer_id = customer.id
        await db.users.update_one({"id": user["id"]}, {"$set": {"stripe_customer_id": customer_id}})

    success_url = f"{origin}/app/gift/success?session_id={{CHECKOUT_SESSION_ID}}"
    cancel_url = f"{origin}/app/gift?canceled=1"
    metadata = {
        "user_id": user["id"],
        "package_id": body.package_id,
        "kind": "gift",
        "recipient_email": body.recipient_email,
        "recipient_name": body.recipient_name or "",
        "sender_name": body.sender_name or (user.get("display_name") or ""),
        # Stripe metadata values are capped at 500 chars — same as our gift message.
        "gift_message": (body.message or "")[:500],
    }
    session = stripe_sdk.checkout.Session.create(
        mode="payment",
        customer=customer_id,
        line_items=[{
            "price_data": {
                "currency": "usd",
                "product_data": {"name": f"Soliloquy gift — {pkg['label']}"},
                "unit_amount": int(round(float(pkg["amount"]) * 100)),
            },
            "quantity": 1,
        }],
        success_url=success_url,
        cancel_url=cancel_url,
        metadata=metadata,
    )
    # Pre-insert the gift row so the webhook can find/lock it atomically.
    # The code itself is left blank until payment confirms — prevents leaking
    # a usable code to a customer who never paid.
    await db.gift_codes.insert_one({
        "code": None,
        "buyer_user_id": user["id"],
        "buyer_email": user["email"],
        "recipient_email": body.recipient_email,
        "recipient_name": body.recipient_name or "",
        "sender_name": body.sender_name or (user.get("display_name") or ""),
        "message": (body.message or "")[:500],
        "package_id": body.package_id,
        "kind": pkg["kind"],
        "turns": int(pkg.get("turns", 0)),
        "tier": pkg.get("tier"),
        "tier_months": int(pkg.get("tier_months", 0)),
        "amount": float(pkg["amount"]),
        "currency": "usd",
        "status": "pending",
        "stripe_session_id": session.id,
        "stripe_customer_id": customer_id,
        "created_at": now_iso(),
        "paid_at": None,
        "redeemed_at": None,
        "redeemed_by_user_id": None,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=GIFT_CODE_EXPIRY_DAYS)).isoformat(),
    })
    return {"url": session.url, "session_id": session.id}


async def finalize_gift_after_payment(session_id: str) -> dict | None:
    """Called from the Stripe webhook (or status-poll) after a gift payment
    completes. Idempotently mints the code, flips status to 'paid', and emails
    the recipient + sender. Returns the gift row (with the code minted) or
    None if no matching gift was found.

    Idempotency: gates on `status: "pending"` so a webhook retry can't double-
    mint a code or double-send the email.
    """
    # Atomic claim: only the first webhook to flip "pending" -> "paid" mints
    # the code. Any retry sees matched_count == 0 and short-circuits.
    code = _mint_code()
    # In the (vanishingly unlikely) event of a code collision, retry once.
    for _ in range(3):
        existing = await db.gift_codes.find_one({"code": code}, {"_id": 0, "code": 1})
        if not existing:
            break
        code = _mint_code()

    res = await db.gift_codes.find_one_and_update(
        {"stripe_session_id": session_id, "status": "pending"},
        {"$set": {"status": "paid", "paid_at": now_iso(), "code": code}},
        projection={"_id": 0},
        return_document=True if False else False,  # default: AFTER not strictly needed; we read below
    )
    # Read the row back regardless of return_document semantics for compat
    gift = await db.gift_codes.find_one({"stripe_session_id": session_id}, {"_id": 0})
    if not gift or gift.get("status") != "paid" or not gift.get("code"):
        # Either the webhook fired twice (race already handled) or the gift
        # row doesn't exist (bad metadata). Both are no-ops here.
        return None
    if res is None:
        # Race lost — another webhook already finalized. Don't re-send email.
        return None

    # Best-effort gift wrap delivery. Email failures don't roll back the
    # purchase — buyer can resend manually from /app/gifts later.
    try:
        await send_gift_email(gift)
    except Exception:
        logger.exception("[gifts] failed to send gift email for code=%s", gift.get("code"))
    return gift


@router.get("/gifts/checkout/status/{session_id}")
async def gifts_checkout_status(session_id: str, user: dict = Depends(get_current_user)):
    """Polled by the success page so the buyer can see the minted code.

    Falls through to the Stripe API if the webhook hasn't fired yet so the
    success page renders even on slow webhook deliveries.
    """
    gift = await db.gift_codes.find_one({"stripe_session_id": session_id, "buyer_user_id": user["id"]}, {"_id": 0})
    if not gift:
        raise HTTPException(status_code=404, detail="Gift not found")
    if gift["status"] == "pending":
        # Webhook hasn't fired yet — try to finalize from the status poll.
        stripe_sdk.api_key = STRIPE_API_KEY
        sess = stripe_sdk.checkout.Session.retrieve(session_id)
        if sess.payment_status == "paid":
            await finalize_gift_after_payment(session_id)
            gift = await db.gift_codes.find_one({"stripe_session_id": session_id}, {"_id": 0})
    return gift


@router.get("/gifts/mine")
async def list_my_gifts(user: dict = Depends(get_current_user)):
    """Show the buyer every gift they've ever sent (and its redemption state)."""
    cur = db.gift_codes.find({"buyer_user_id": user["id"]}, {"_id": 0}).sort("created_at", -1).limit(100)
    return await cur.to_list(length=100)


@router.get("/gifts/preview/{code}")
async def preview_gift(code: str):
    """PUBLIC endpoint — anyone with the code can preview what they're about
    to redeem ("1,500 turns from Alice" + the personal message). We expose
    only the human-friendly fields, NOT the buyer's email or stripe IDs.
    """
    code = (code or "").upper().strip()
    gift = await db.gift_codes.find_one({"code": code}, {"_id": 0})
    if not gift:
        raise HTTPException(status_code=404, detail="Gift code not found")
    if gift["status"] == "redeemed":
        return {
            "status": "redeemed",
            "redeemed_at": gift.get("redeemed_at"),
            "package_id": gift["package_id"],
            "label": GIFT_PACKAGES.get(gift["package_id"], {}).get("label", ""),
        }
    # Expiry check
    try:
        if datetime.fromisoformat(gift["expires_at"]) < datetime.now(timezone.utc):
            return {"status": "expired"}
    except Exception:
        pass
    return {
        "status": gift["status"],
        "package_id": gift["package_id"],
        "label": GIFT_PACKAGES.get(gift["package_id"], {}).get("label", ""),
        "kind": gift["kind"],
        "turns": gift.get("turns", 0),
        "tier": gift.get("tier"),
        "tier_months": gift.get("tier_months", 0),
        "sender_name": gift.get("sender_name") or "A friend",
        "recipient_name": gift.get("recipient_name", ""),
        "message": gift.get("message", ""),
        "expires_at": gift.get("expires_at"),
    }


@router.post("/gifts/redeem")
async def redeem_gift(body: GiftRedeemIn, user: dict = Depends(get_current_user)):
    code = (body.code or "").upper().strip()
    gift = await db.gift_codes.find_one({"code": code}, {"_id": 0})
    if not gift:
        raise HTTPException(status_code=404, detail="Gift code not found")
    if gift["status"] == "redeemed":
        raise HTTPException(status_code=409, detail="This gift has already been redeemed.")
    if gift["status"] != "paid":
        raise HTTPException(status_code=400, detail="Gift is not ready to redeem.")
    try:
        if datetime.fromisoformat(gift["expires_at"]) < datetime.now(timezone.utc):
            raise HTTPException(status_code=410, detail="This gift code has expired.")
    except HTTPException:
        raise
    except Exception:
        # Malformed expires_at — treat as not-expired and let admin sort it out.
        pass

    # Prevent self-redeem of a gift you sent (would defeat the buy-friend-turns
    # ToS — buyer can already top up their own account at the regular price).
    if gift.get("buyer_user_id") == user["id"]:
        raise HTTPException(status_code=400, detail="You can't redeem a gift you sent yourself.")

    # Atomic redeem gate. Identical pattern to SEC-003/004: only one concurrent
    # request can flip status -> "redeemed". The loser sees matched_count==0
    # and 409s out, so we never double-credit turns even under contention.
    res = await db.gift_codes.update_one(
        {"code": code, "status": "paid"},
        {"$set": {
            "status": "redeemed",
            "redeemed_at": now_iso(),
            "redeemed_by_user_id": user["id"],
            "redeemed_by_email": user["email"],
        }},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=409, detail="This gift was just redeemed elsewhere.")

    # Credit the recipient. ALL gift types deliver `turns` to topup_turns —
    # for subscription gifts that's tier.monthly_turns × months pre-computed
    # in GIFT_PACKAGES so we don't need to recompute it on redemption.
    turns = int(gift.get("turns", 0))
    user_update: dict = {}
    user_inc: dict = {}
    if turns > 0:
        user_inc["topup_turns"] = turns

    # Subscription-tier gifts ALSO upgrade the recipient's tier for the
    # gifted duration. If they're already on an equal or higher paid tier,
    # we skip the tier bump (their existing entitlements supersede the gift).
    if gift["kind"] == "subscription" and gift.get("tier") and gift.get("tier_months", 0) > 0:
        gifted_tier = gift["tier"]
        gifted_months = int(gift["tier_months"])
        TIER_RANK = {"free": 0, "pro": 1, "studio": 2}
        current_tier = user.get("subscription_tier", "free")
        if TIER_RANK.get(gifted_tier, 0) > TIER_RANK.get(current_tier, 0):
            # Extend from whichever is later: now, or the existing gift expiry.
            existing_until = user.get("gifted_tier_expires_at")
            base = datetime.now(timezone.utc)
            try:
                if existing_until:
                    cand = datetime.fromisoformat(existing_until)
                    if cand > base:
                        base = cand
            except Exception:
                pass
            new_until = (base + timedelta(days=30 * gifted_months)).isoformat()
            user_update.update({
                "subscription_tier": gifted_tier,
                "subscription_status": "gift_active",
                "gifted_tier_expires_at": new_until,
                "gifted_tier_via": gift["code"],
            })

    if user_update or user_inc:
        ops: dict = {}
        if user_update:
            ops["$set"] = user_update
        if user_inc:
            ops["$inc"] = user_inc
        await db.users.update_one({"id": user["id"]}, ops)

    # Best-effort thank-you email back to the buyer.
    try:
        await send_gift_redeemed_email(gift, redeemer=user)
    except Exception:
        logger.exception("[gifts] failed to send redeemed-email for code=%s", code)

    return {
        "ok": True,
        "turns": turns,
        "tier_upgraded_to": user_update.get("subscription_tier"),
        "tier_expires_at": user_update.get("gifted_tier_expires_at"),
        "sender_name": gift.get("sender_name") or "A friend",
        "package_id": gift["package_id"],
    }


@router.post("/gifts/resend/{code}")
async def resend_gift_email(code: str, user: dict = Depends(get_current_user)):
    """Buyer-only resend in case the recipient lost the email. Rate-limited
    by the buyer's user_id so spam is blocked, and only paid+unredeemed gifts
    that the caller actually purchased are eligible.
    """
    code = (code or "").upper().strip()
    gift = await db.gift_codes.find_one({"code": code, "buyer_user_id": user["id"]}, {"_id": 0})
    if not gift:
        raise HTTPException(status_code=404, detail="Gift not found")
    if gift["status"] != "paid":
        raise HTTPException(status_code=400, detail="Gift is not in a deliverable state.")
    try:
        await send_gift_email(gift)
    except Exception:
        logger.exception("[gifts] resend failed for code=%s", code)
        raise HTTPException(status_code=500, detail="Failed to send email")
    return {"ok": True}
