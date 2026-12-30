"""Billing: Stripe checkout, status, portal, webhook."""
import os

from fastapi import APIRouter, Depends, HTTPException, Request
import stripe as stripe_sdk

from sl_core import (
    db,
    logger,
    now_iso,
    month_key,
    PACKAGES,
    TIER_LIMITS,
    STRIPE_API_KEY,
    STRIPE_WEBHOOK_SECRET,
    get_current_user,
    get_referral_stripe_coupon_id,
    set_referral_stripe_coupon_id,
)


router = APIRouter(tags=["billing"])


# How much off the first month for a referred friend
REFERRAL_DISCOUNT_PERCENT_OFF = 15
REFERRAL_COUPON_LOOKUP_ID = "soliloquy_referral_15pct"


def ensure_referral_coupon() -> str | None:
    """Idempotently look up or create the referral coupon. Cached in sl_core.

    Returns the coupon ID or None if Stripe is unavailable.
    """
    cached = get_referral_stripe_coupon_id()
    if cached:
        return cached
    if not STRIPE_API_KEY:
        return None
    try:
        stripe_sdk.api_key = STRIPE_API_KEY
        # Stripe coupons can be filtered by metadata; iterate the most recent batch.
        coupons = stripe_sdk.Coupon.list(limit=100)
        for c in coupons.auto_paging_iter():
            if (c.get("metadata") or {}).get("soliloquy_lookup") == REFERRAL_COUPON_LOOKUP_ID and c.get("valid"):
                set_referral_stripe_coupon_id(c["id"])
                return c["id"]
        # Not found — create it. `duration=once` → only the first invoice is discounted.
        created = stripe_sdk.Coupon.create(
            percent_off=REFERRAL_DISCOUNT_PERCENT_OFF,
            duration="once",
            name="Friend-of-Soliloquy 15% off first month",
            metadata={"soliloquy_lookup": REFERRAL_COUPON_LOOKUP_ID},
        )
        set_referral_stripe_coupon_id(created["id"])
        return created["id"]
    except Exception as e:
        logger.warning("[stripe] could not ensure referral coupon: %s", e)
        return None


@router.get("/billing/me")
async def billing_me(user: dict = Depends(get_current_user)):
    from sl_core import is_staff
    staff = is_staff(user)
    tier = user.get("subscription_tier", "free")
    limits = TIER_LIMITS.get(tier, TIER_LIMITS["free"])
    if staff:
        # Staff bypass — present unlimited limits + can_* unlocks so the UI
        # doesn't show paywalls / upgrade nags to the platform owner & mods.
        limits = {
            "daily_personas": 9999,
            "monthly_turns": 9999999,
            "can_nsfw": True,
            "can_elevenlabs": True,
            "topup_discount": limits.get("topup_discount", 0.0),
        }
    mk = month_key()
    turns_used = user.get("monthly_turns_used", 0) if user.get("monthly_turns_month") == mk else 0
    from sl_core import today_iso
    today = today_iso()
    personas_today = user.get("daily_personas_count", 0) if user.get("daily_personas_date") == today else 0
    return {
        "tier": tier,
        "subscription_status": user.get("subscription_status", "inactive"),
        "limits": limits,
        "turns_used": turns_used,
        "topup_turns": int(user.get("topup_turns", 0)),
        "personas_today": personas_today,
        "nsfw_enabled": bool(user.get("nsfw_enabled")),
        "nsfw_consent_at": user.get("nsfw_consent_at"),
        "packages": PACKAGES,
        "staff": staff,
    }


@router.post("/billing/checkout")
async def billing_checkout(payload: dict, http_request: Request, user: dict = Depends(get_current_user)):
    pkg_id = payload.get("package_id")
    origin = (payload.get("origin_url") or "").rstrip("/")
    if pkg_id not in PACKAGES:
        raise HTTPException(status_code=400, detail="Unknown package")
    if not origin:
        raise HTTPException(status_code=400, detail="origin_url required")
    pkg = PACKAGES[pkg_id]
    # Studio-only top-ups are gated server-side — non-Studio users can't bypass
    # the UI by hitting this endpoint directly. Staff users (platform owner /
    # mods) bypass the gate so they can test the flow.
    if pkg.get("studio_only"):
        from sl_core import is_staff
        if not is_staff(user) and user.get("subscription_tier") != "studio":
            raise HTTPException(
                status_code=403,
                detail="This top-up is for Studio subscribers only. Upgrade to Studio to access ElevenLabs-grade top-ups.",
            )
    success_url = f"{origin}/app/settings?session_id={{CHECKOUT_SESSION_ID}}"
    cancel_url = f"{origin}/app/settings?canceled=1"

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

    metadata = {"user_id": user["id"], "package_id": pkg_id, "kind": pkg["kind"]}

    # 7-day free trial on subscriptions — Stripe handles the trial mechanics + auto-charge on day 7
    already_trialed = bool(user.get("trial_started_at"))

    if pkg["kind"] == "subscription":
        price_id = os.environ.get(pkg.get("price_id_env", ""))
        if not price_id:
            raise HTTPException(status_code=500, detail=f"Stripe Price ID not configured for {pkg_id}")
        sub_data: dict = {"metadata": metadata}
        # One trial per user, across all subscription plans
        if not already_trialed:
            sub_data["trial_period_days"] = 7

        # Referred friends get 15% off the first month via a one-time Stripe coupon.
        # `discounts` is mutually exclusive with `allow_promotion_codes` in a Checkout
        # Session, so we flip between the two paths based on whether a referral
        # discount actually applies.
        session_kwargs: dict = {
            "mode": "subscription",
            "customer": customer_id,
            "line_items": [{"price": price_id, "quantity": 1}],
            "success_url": success_url,
            "cancel_url": cancel_url,
            "metadata": metadata,
            "subscription_data": sub_data,
            "payment_method_collection": "always",
        }
        referral_coupon_id = None
        if user.get("referred_by") and not user.get("referral_discount_used"):
            referral_coupon_id = ensure_referral_coupon()
        if referral_coupon_id:
            session_kwargs["discounts"] = [{"coupon": referral_coupon_id}]
            session_kwargs["metadata"] = {**metadata, "referral_discount_applied": "1"}
        else:
            session_kwargs["allow_promotion_codes"] = True

        session = stripe_sdk.checkout.Session.create(**session_kwargs)
        amount_for_record = float(pkg["amount"])
    else:
        tier = user.get("subscription_tier", "free")
        discount = TIER_LIMITS.get(tier, TIER_LIMITS["free"])["topup_discount"]
        amount = round(float(pkg["amount"]) * (1.0 - discount), 2)
        session = stripe_sdk.checkout.Session.create(
            mode="payment",
            customer=customer_id,
            line_items=[{
                "price_data": {
                    "currency": "usd",
                    "product_data": {"name": f"Soliloquy — {pkg['label']}"},
                    "unit_amount": int(round(amount * 100)),
                },
                "quantity": 1,
            }],
            success_url=success_url,
            cancel_url=cancel_url,
            metadata=metadata,
        )
        amount_for_record = amount

    await db.payment_transactions.insert_one({
        "session_id": session.id,
        "user_id": user["id"],
        "package_id": pkg_id,
        "amount": amount_for_record,
        "currency": "usd",
        "payment_status": "pending",
        "status": "initiated",
        "mode": session.mode,
        "stripe_customer_id": customer_id,
        "created_at": now_iso(),
    })
    return {"url": session.url, "session_id": session.id}


@router.get("/billing/checkout/status/{session_id}")
async def billing_checkout_status(session_id: str, user: dict = Depends(get_current_user)):
    tx = await db.payment_transactions.find_one(
        {"session_id": session_id, "user_id": user["id"]}, {"_id": 0}
    )
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found")
    if tx["payment_status"] == "paid":
        return tx
    stripe_sdk.api_key = STRIPE_API_KEY
    sess = stripe_sdk.checkout.Session.retrieve(session_id)
    payment_status = sess.payment_status
    update_fields = {"status": sess.status, "payment_status": payment_status}
    if payment_status == "paid" and tx["payment_status"] != "paid":
        pkg = PACKAGES.get(tx["package_id"], {})
        update_fields.update({"paid_at": now_iso()})
        if pkg.get("kind") == "subscription":
            user_update = {
                "subscription_tier": pkg["tier"],
                "subscription_status": "active",
                "subscribed_at": now_iso(),
                "monthly_turns_used": 0,
                "monthly_turns_month": month_key(),
            }
            if getattr(sess, "subscription", None):
                user_update["stripe_subscription_id"] = sess.subscription
            await db.users.update_one({"id": user["id"]}, {"$set": user_update})
        elif pkg.get("kind") == "topup":
            # SEC-004 fix: atomic credit gate. The status-poll path and the
            # Stripe webhook can BOTH race to credit a single payment. We
            # flip a per-session `credited` flag in one atomic update; only
            # the request that actually flipped it (matched_count==1) credits
            # the turns. The other racer becomes a no-op.
            gate = await db.payment_transactions.update_one(
                {"session_id": session_id, "credited": {"$ne": True}},
                {"$set": {"credited": True, "credited_at": now_iso()}},
            )
            if gate.matched_count == 1:
                await db.users.update_one(
                    {"id": user["id"]}, {"$inc": {"topup_turns": int(pkg.get("turns", 0))}}
                )
    await db.payment_transactions.update_one({"session_id": session_id}, {"$set": update_fields})
    tx.update(update_fields)
    return tx

@router.post("/billing/portal")
async def billing_portal(payload: dict, user: dict = Depends(get_current_user)):
    customer_id = user.get("stripe_customer_id")
    if not customer_id:
        raise HTTPException(status_code=400, detail="No active subscription yet")
    origin = (payload.get("origin_url") or "").rstrip("/")
    if not origin:
        raise HTTPException(status_code=400, detail="origin_url required")
    stripe_sdk.api_key = STRIPE_API_KEY
    portal = stripe_sdk.billing_portal.Session.create(
        customer=customer_id,
        return_url=f"{origin}/app/settings",
    )
    return {"url": portal.url}


@router.post("/webhook/stripe")
async def stripe_webhook(http_request: Request):
    body = await http_request.body()
    sig = http_request.headers.get("Stripe-Signature", "")
    if not STRIPE_WEBHOOK_SECRET:
        logger.error("STRIPE_WEBHOOK_SECRET not configured — refusing to process webhook")
        raise HTTPException(status_code=500, detail="Webhook secret not configured")
    try:
        evt = stripe_sdk.Webhook.construct_event(body, sig, STRIPE_WEBHOOK_SECRET)
    except Exception as e:
        logger.warning("stripe webhook signature failed: %s", e)
        raise HTTPException(status_code=400, detail="Invalid signature")

    et = evt["type"]
    obj = evt["data"]["object"]
    logger.info("stripe webhook: %s", et)

    if et == "checkout.session.completed":
        meta = obj.get("metadata") or {}
        user_id = meta.get("user_id")
        package_id = meta.get("package_id")
        kind = meta.get("kind")

        # Gift kind has its own collection (`gift_codes`) and webhook branch —
        # the buyer's user already paid, but no turns are credited to them.
        # The gift code is minted and emailed to the recipient instead.
        if kind == "gift":
            try:
                from sl_routers.gifts import finalize_gift_after_payment
                await finalize_gift_after_payment(obj.get("id"))
            except Exception:
                logger.exception("[stripe] gift webhook finalization failed")
            return {"received": True}

        if not user_id or not package_id:
            return {"received": True}
        pkg = PACKAGES.get(package_id, {})
        await db.payment_transactions.update_one(
            {"session_id": obj.get("id")},
            {"$set": {"payment_status": "paid", "status": obj.get("status", "complete"), "paid_at": now_iso()}},
        )
        if kind == "subscription":
            # Stripe sets `subscription.status = 'trialing'` for trial period and 'active' after
            user_update = {
                "subscription_tier": pkg.get("tier", "free"),
                "subscription_status": "trialing",  # corrected by subsequent customer.subscription.updated webhook
                "subscribed_at": now_iso(),
                "monthly_turns_used": 0,
                "monthly_turns_month": month_key(),
            }
            existing = await db.users.find_one({"id": user_id}, {"trial_started_at": 1})
            if existing and not existing.get("trial_started_at"):
                user_update["trial_started_at"] = now_iso()
            if obj.get("subscription"):
                user_update["stripe_subscription_id"] = obj.get("subscription")
            # If this checkout consumed the one-time referral discount, mark it so
            # the user can't re-apply on a future subscription change.
            if (obj.get("metadata") or {}).get("referral_discount_applied") == "1":
                user_update["referral_discount_used"] = True
                user_update["referral_discount_used_at"] = now_iso()
            await db.users.update_one({"id": user_id}, {"$set": user_update})
        elif kind == "topup":
            # SEC-004 fix: atomic credit gate — same as the status-poll path.
            # Only the request that flipped `credited` from unset/false to
            # true performs the $inc. The other path is a no-op.
            gate = await db.payment_transactions.update_one(
                {"session_id": obj.get("id"), "credited": {"$ne": True}},
                {"$set": {"credited": True, "credited_at": now_iso()}},
            )
            if gate.matched_count == 1:
                await db.users.update_one(
                    {"id": user_id}, {"$inc": {"topup_turns": int(pkg.get("turns", 0))}}
                )

    elif et == "customer.subscription.updated":
        sub_id = obj.get("id")
        status = obj.get("status")
        cancel_at_period_end = obj.get("cancel_at_period_end", False)
        new_status = "active" if status == "active" else status
        await db.users.update_one(
            {"stripe_subscription_id": sub_id},
            {"$set": {"subscription_status": new_status, "subscription_cancel_at_period_end": bool(cancel_at_period_end)}},
        )

    elif et == "customer.subscription.deleted":
        sub_id = obj.get("id")
        await db.users.update_one(
            {"stripe_subscription_id": sub_id},
            {"$set": {"subscription_tier": "free", "subscription_status": "canceled", "stripe_subscription_id": None}},
        )

    elif et == "invoice.payment_succeeded":
        sub_id = obj.get("subscription")
        if sub_id:
            await db.users.update_one(
                {"stripe_subscription_id": sub_id},
                {"$set": {"monthly_turns_used": 0, "monthly_turns_month": month_key(), "subscription_status": "active"}},
            )

    elif et == "invoice.payment_failed":
        sub_id = obj.get("subscription")
        if sub_id:
            await db.users.update_one(
                {"stripe_subscription_id": sub_id},
                {"$set": {"subscription_status": "past_due"}},
            )

    return {"received": True}
