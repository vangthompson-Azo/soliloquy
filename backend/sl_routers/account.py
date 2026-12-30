"""Account: NSFW consent / toggle + Discord link flow + email diagnostics + referrals."""
import os
import secrets
import string
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException

from sl_core import (
    db,
    logger,
    now_iso,
    TIER_LIMITS,
    RESEND_API_KEY,
    RESEND_FROM_EMAIL,
    APP_BASE_URL,
    REFERRAL_BONUS_TURNS,
    get_current_user,
    make_referral_code,
)
from sl_services import send_welcome_email, send_weekly_digest_email


router = APIRouter(tags=["account"])


@router.get("/account/voice-debug")
async def voice_debug(user: dict = Depends(get_current_user)):
    """Inspect the user's own personas to diagnose "every voice sounds the same".

    Returns each user-owned persona with its voice config + whether the
    server-side ElevenLabs / OpenAI TTS dispatch will pick up the
    personalisation. Common root causes this surfaces:

      - `voice_provider` stuck on "openai" while the operator thought they
        were using ElevenLabs (UI didn't save it, or persona predates the
        provider switch).
      - `voice_id` empty while `voice_provider="elevenlabs"` → backend falls
        back to ElevenLabs' default "21m00Tcm4TlvDq8ikWAM" (Rachel) for
        every persona.
      - `voice` (OpenAI voice) set to the same value across personas.

    Cheap to call (no LLM round-trip, just a Mongo scan of the user's
    persona docs). Returned even for the free tier so support can debug.
    """
    elevenlabs_enabled = bool(os.environ.get("ELEVENLABS_API_KEY", "").strip())
    rows = await db.personas.find(
        {"user_id": user["id"]},
        {
            "_id": 0,
            "id": 1, "name": 1,
            "voice": 1, "voice_provider": 1, "voice_id": 1,
            "stability": 1, "similarity_boost": 1, "style_strength": 1,
            "mixer_pitch": 1, "mixer_reverb": 1, "mixer_volume": 1,
            "mixer_eq_low": 1, "mixer_eq_mid": 1, "mixer_eq_high": 1,
            "mixer_compressor": 1, "mixer_deesser": 1,
            "mixer_distortion": 1, "mixer_telephone": 1,
            "mixer_width": 1, "mixer_echo": 1, "mixer_wobble": 1,
        },
    ).to_list(200)
    diagnostics = []
    for r in rows:
        prov = (r.get("voice_provider") or "openai").lower()
        vid = (r.get("voice_id") or "").strip()
        warnings = []
        if prov == "elevenlabs" and not elevenlabs_enabled:
            warnings.append("Server has no ELEVENLABS_API_KEY → falling back to OpenAI TTS")
        if prov == "elevenlabs" and not vid:
            warnings.append("voice_provider=elevenlabs but voice_id is empty → using ElevenLabs default voice (Rachel)")
        if prov == "openai" and not r.get("voice"):
            warnings.append("OpenAI provider but voice is empty → defaulting to 'onyx'")
        mixer_active = any(
            abs(float(r.get(k) or 0)) > 0.01
            for k in (
                "mixer_pitch", "mixer_eq_low", "mixer_eq_mid", "mixer_eq_high",
                "mixer_compressor", "mixer_deesser", "mixer_distortion",
                "mixer_telephone", "mixer_width", "mixer_echo", "mixer_wobble",
            )
        ) or float(r.get("mixer_reverb") or 0) > 0.001 or abs(float(r.get("mixer_volume") if r.get("mixer_volume") is not None else 1) - 1) > 0.01
        diagnostics.append({
            "id": r.get("id"),
            "name": r.get("name"),
            "voice_provider": prov,
            "voice": r.get("voice") or "(empty)",
            "voice_id": vid or "(empty)",
            "mixer_active": bool(mixer_active),
            "warnings": warnings,
        })
    return {
        "elevenlabs_server_enabled": elevenlabs_enabled,
        "total_personas": len(diagnostics),
        "personas": diagnostics,
    }


# ---- Welcome popup tracking + onboarding flags ----
@router.post("/account/welcome-seen")
async def welcome_seen(user: dict = Depends(get_current_user)):
    """Mark the welcome modal as seen so it doesn't show again on next login."""
    await db.users.update_one({"id": user["id"]}, {"$set": {"welcome_seen_at": now_iso()}})
    return {"ok": True}


@router.post("/account/ack-disclaimer")
async def ack_disclaimer(user: dict = Depends(get_current_user)):
    """Mark that this user has read & accepted the AI Disclaimer + Terms.

    Required once per user before they can create or edit a persona. We stamp
    the user doc with the current timestamp so we have a legal audit trail of
    when each operator opted in.
    """
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {
            "disclaimer_acked_at": now_iso(),
            "disclaimer_version": "2026-02-24",
        }},
    )
    return {"ok": True, "acked_at": now_iso()}
    await db.users.update_one({"id": user["id"]}, {"$set": {"welcome_seen": True}})
    return {"ok": True}


@router.get("/account/onboarding")
async def onboarding_status(user: dict = Depends(get_current_user)):
    """Return flags the frontend needs on first-paint to decide what UX to show."""
    return {
        "welcome_seen": bool(user.get("welcome_seen")),
        "digest_unsubscribed": bool(user.get("digest_unsubscribed")),
        "subscription_status": user.get("subscription_status", "inactive"),
        "subscription_tier": user.get("subscription_tier", "free"),
        "trial_started_at": user.get("trial_started_at"),
    }


# ---- Weekly digest (lazy-cron: send if not sent in 7 days) ----
@router.post("/account/digest/send-now")
async def digest_send_now(user: dict = Depends(get_current_user)):
    """Manually send (or re-send) the weekly digest to the operator. Useful for testing."""
    if user.get("digest_unsubscribed"):
        raise HTTPException(status_code=400, detail="You're unsubscribed from the weekly digest")
    ok, msg = await send_weekly_digest_email(user)
    if not ok:
        raise HTTPException(status_code=502, detail=msg)
    await db.users.update_one(
        {"id": user["id"]}, {"$set": {"last_digest_sent_at": now_iso()}}
    )
    return {"ok": True, "to": user["email"], "from": RESEND_FROM_EMAIL}


@router.post("/account/digest/unsubscribe")
async def digest_unsubscribe(user: dict = Depends(get_current_user)):
    await db.users.update_one({"id": user["id"]}, {"$set": {"digest_unsubscribed": True}})
    return {"ok": True}


@router.post("/account/digest/resubscribe")
async def digest_resubscribe(user: dict = Depends(get_current_user)):
    await db.users.update_one({"id": user["id"]}, {"$set": {"digest_unsubscribed": False}})
    return {"ok": True}


# ---- Email diagnostics ----
@router.post("/account/send-test-email")
async def send_test_email(user: dict = Depends(get_current_user)):
    """Re-send the welcome email to the current operator's own address.

    Used to verify Resend domain/DKIM/SPF setup end-to-end after the user flips
    RESEND_FROM_EMAIL to their own domain.

    Lightweight rate-limit: 1 send per 30 seconds per user (just to avoid
    accidental rapid clicks from blasting the inbox).
    """
    last = user.get("last_test_email_at")
    if last:
        try:
            elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds()
            if elapsed < 30:
                wait = int(30 - elapsed)
                raise HTTPException(status_code=429, detail=f"Slow down — try again in {wait}s")
        except HTTPException:
            raise
        except Exception:
            pass

    configured = bool(RESEND_API_KEY)
    ok, message = await send_welcome_email(user["email"], user.get("display_name") or "operator")

    await db.users.update_one(
        {"id": user["id"]}, {"$set": {"last_test_email_at": now_iso()}}
    )

    if not ok and configured:
        # Real Resend rejection — return 502 with the exact message
        raise HTTPException(status_code=502, detail=message)

    return {
        "ok": ok,
        "to": user["email"],
        "from": RESEND_FROM_EMAIL,
        "resend_configured": configured,
        "note": (
            message if ok
            else "RESEND_API_KEY is NOT set — the send was logged but no real email was dispatched. "
                 "Set the env var in Emergent → Profile → Environment → backend."
        ),
    }


# ---- NSFW ----
@router.post("/account/nsfw-consent")
async def nsfw_consent(body: dict, user: dict = Depends(get_current_user)):
    if not body.get("over_18") or not body.get("accept_terms"):
        raise HTTPException(status_code=400, detail="Must confirm 18+ and accept terms")
    tier = user.get("subscription_tier", "free")
    is_admin = user.get("role") in ("admin", "superadmin")
    if not is_admin and not TIER_LIMITS.get(tier, TIER_LIMITS["free"])["can_nsfw"]:
        raise HTTPException(status_code=402, detail="NSFW is a Pro / Studio feature. Upgrade to enable.")
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {
            "nsfw_enabled": True,
            "nsfw_consent_at": now_iso(),
            # Latch the 18+ confirmation independently so the marketplace
            # NSFW gate can read it without re-prompting through the
            # /nsfw-consent flow every time.
            "age_confirmed_18_plus": True,
            "age_confirmed_at": now_iso(),
        }},
    )
    return {"ok": True, "nsfw_enabled": True, "age_confirmed_18_plus": True}


@router.post("/account/confirm-18plus")
async def confirm_18_plus(body: dict, user: dict = Depends(get_current_user)):
    """Lightweight age-confirmation endpoint used by the marketplace NSFW tab.

    This is a SEPARATE gate from the full NSFW consent (which also flips the
    sandbox-level `nsfw_enabled` flag). It lets a Pro/Studio user browse the
    NSFW marketplace slice without flipping the in-app NSFW mode.
    """
    if not body.get("over_18"):
        raise HTTPException(status_code=400, detail="Must confirm 18+")
    tier = user.get("subscription_tier", "free")
    is_admin = user.get("role") in ("admin", "superadmin")
    if not is_admin and not TIER_LIMITS.get(tier, TIER_LIMITS["free"])["can_nsfw"]:
        raise HTTPException(status_code=402, detail="NSFW browsing requires Pro or Studio")
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {
            "age_confirmed_18_plus": True,
            "age_confirmed_at": now_iso(),
            "nsfw_consent_at": user.get("nsfw_consent_at") or now_iso(),
        }},
    )
    return {"ok": True, "age_confirmed_18_plus": True}


@router.post("/account/nsfw-toggle")
async def nsfw_toggle(body: dict, user: dict = Depends(get_current_user)):
    enabled = bool(body.get("enabled"))
    if enabled:
        tier = user.get("subscription_tier", "free")
        is_admin = user.get("role") in ("admin", "superadmin")
        if not is_admin and not TIER_LIMITS.get(tier, TIER_LIMITS["free"])["can_nsfw"]:
            raise HTTPException(status_code=402, detail="NSFW requires Pro or Studio")
        if not user.get("nsfw_consent_at"):
            raise HTTPException(status_code=400, detail="Consent required first. Call /account/nsfw-consent.")
    await db.users.update_one({"id": user["id"]}, {"$set": {"nsfw_enabled": enabled}})
    return {"ok": True, "nsfw_enabled": enabled}


@router.post("/account/acknowledge-mature-disclaimer")
async def acknowledge_mature_disclaimer(body: dict, user: dict = Depends(get_current_user)):
    """Operator explicitly acknowledges the mature-content disclaimer.

    Setting this flag opens the WIDER consensual-fiction bypass family in
    Mr. Royce (CNC, dubcon, BDSM, forced-themes, kink play) — content
    legal between fictional adults but otherwise tripped by the LLM
    screener as "non-consent". HARD categories (CSAM, real-world targeted
    violence, weapon manufacturing, doxxing, self-harm instructions) are
    not affected; they are never bypassable.

    The body MUST include `acknowledged: true` AND the requesting user
    must already have `age_confirmed_18_plus = True`. Without an active
    age confirmation the disclaimer click is rejected — protects against
    accidentally giving consensual-fiction headroom to an unverified
    account.
    """
    if not body.get("acknowledged"):
        # Allow revocation when client passes acknowledged:false.
        await db.users.update_one(
            {"id": user["id"]},
            {"$unset": {"mature_disclaimer_acknowledged_at": "", "mature_disclaimer_version": ""}},
        )
        return {"ok": True, "acknowledged": False}
    if not user.get("age_confirmed_18_plus"):
        raise HTTPException(status_code=400, detail="Confirm 18+ first before acknowledging the mature-content disclaimer.")
    # Versioning lets us force a re-acknowledgement if the disclaimer text
    # is ever updated. Current version baked into the frontend constant.
    version = (body.get("version") or "1").strip()[:8]
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {
            "mature_disclaimer_acknowledged_at": now_iso(),
            "mature_disclaimer_version": version,
        }},
    )
    return {"ok": True, "acknowledged": True, "version": version}


# ---- Discord link flow ----
@router.post("/account/discord/link-code")
async def discord_link_code(user: dict = Depends(get_current_user)):
    code = "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))
    await db.discord_link_codes.delete_many({"user_id": user["id"]})
    await db.discord_link_codes.insert_one({
        "code": code,
        "user_id": user["id"],
        "created_at": now_iso(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(),
    })
    bot_name = os.environ.get("DISCORD_BOT_USERNAME", "your Soliloquy bot")
    return {
        "code": code,
        "expires_in_seconds": 600,
        "instructions": f"DM {bot_name} the message: /link {code}",
    }


@router.delete("/account/discord/unlink")
async def discord_unlink(user: dict = Depends(get_current_user)):
    await db.users.update_one({"id": user["id"]}, {"$set": {"discord_id": None}})
    return {"ok": True}


# ---- Refer-a-Friend ----
async def _ensure_referral_code(user: dict) -> str:
    """Lazy-backfill: if a pre-existing user doesn't have a referral_code yet, mint one."""
    code = user.get("referral_code")
    if code:
        return code
    # Generate unique code (collision-safe)
    for _ in range(5):
        new_code = make_referral_code()
        existing = await db.users.find_one({"referral_code": new_code}, {"_id": 1})
        if not existing:
            break
    else:
        new_code = make_referral_code(12)
    await db.users.update_one({"id": user["id"]}, {"$set": {"referral_code": new_code}})
    return new_code


@router.get("/account/referral")
async def referral_status(user: dict = Depends(get_current_user)):
    """Returns the operator's referral code, share URL, and signup count."""
    code = await _ensure_referral_code(user)
    count = await db.referrals.count_documents({"referrer_user_id": user["id"]})
    bonus = int(user.get("referrals_count", 0)) * REFERRAL_BONUS_TURNS
    # Surface the canonical APP_BASE_URL share link (works regardless of which preview/prod the user is on)
    share_url = f"{APP_BASE_URL}/?ref={code}"
    return {
        "code": code,
        "share_url": share_url,
        "referrals_count": int(count),
        "bonus_turns_per_signup": REFERRAL_BONUS_TURNS,
        "total_bonus_earned": int(count) * REFERRAL_BONUS_TURNS,
    }
