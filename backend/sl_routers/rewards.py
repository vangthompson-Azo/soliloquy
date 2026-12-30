"""Daily-login rewards.

Streak ladder, day-of-cycle indexed 1..28:

  D1   →  +5  voice turns        D8   →  +5
  D2   →  +5                     D9   →  +5
  D3   →  +10                    D10  →  +10
  D4   →  +10                    D11  →  +10
  D5   →  +15                    D12  →  +15
  D6   →  +15                    D13  →  +15
  D7   →  +50  (week-1 finale)   D14  →  +30  + 10% off coupon
  ───────────────────────────────────────────────────────────
  D15  →  +5                     D22  →  +10
  D16  →  +5                     D23  →  +10
  D17  →  +10                    D24  →  +15
  D18  →  +10                    D25  →  +15
  D19  →  +15                    D26  →  +20
  D20  →  +15                    D27  →  +20
  D21  →  +100 (week-3 finale)   D28  →  +100 + 15% off coupon

After D28 the cycle resets to D1.

Behaviour:
- Eligible to claim once per UTC calendar day.
- Missing a day resets the streak to D1 the next time you log in.
- Coupons (D14, D28) mint a real Stripe `PromotionCode` (one-time use, 30-day expiry)
  and store the code on the reward document. The frontend surfaces the code so
  the operator can apply it on checkout or in the Stripe portal.
"""
from __future__ import annotations
import os
import uuid
import secrets
from datetime import datetime, timezone, timedelta

import stripe as stripe_sdk
from fastapi import APIRouter, Depends, HTTPException

from sl_core import db, logger, now_iso, today_iso, get_current_user


router = APIRouter(tags=["rewards"])

stripe_sdk.api_key = os.environ.get("STRIPE_API_KEY")


# Day-of-cycle (1..28) → reward dict.
_REWARDS: dict[int, dict] = {
    1:  {"turns":   5},
    2:  {"turns":   5},
    3:  {"turns":  10},
    4:  {"turns":  10},
    5:  {"turns":  15},
    6:  {"turns":  15},
    7:  {"turns":  50, "milestone": "week_1"},
    8:  {"turns":   5},
    9:  {"turns":   5},
    10: {"turns":  10},
    11: {"turns":  10},
    12: {"turns":  15},
    13: {"turns":  15},
    14: {"turns":  30, "coupon_pct": 10, "milestone": "week_2"},
    15: {"turns":   5},
    16: {"turns":   5},
    17: {"turns":  10},
    18: {"turns":  10},
    19: {"turns":  15},
    20: {"turns":  15},
    21: {"turns": 100, "milestone": "week_3"},
    22: {"turns":  10},
    23: {"turns":  10},
    24: {"turns":  15},
    25: {"turns":  15},
    26: {"turns":  20},
    27: {"turns":  20},
    28: {"turns": 100, "coupon_pct": 15, "milestone": "week_4"},
}


def _utc_date(dt: datetime | None = None) -> str:
    d = dt or datetime.now(timezone.utc)
    return d.strftime("%Y-%m-%d")


def _next_day(streak: int, last_iso: str | None, today: str) -> tuple[int, str]:
    """Decide tomorrow's streak based on yesterday's last claim.

    Returns `(new_streak_day, status)` where status is:
      - "first"      no prior claim, this is the user's first one
      - "continued"  they claimed yesterday → bump streak
      - "reset"      they missed a day → start over at D1
      - "already"    they already claimed today → no-op
    """
    if not last_iso:
        return 1, "first"
    if last_iso == today:
        return streak, "already"
    yesterday = (datetime.strptime(today, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    if last_iso == yesterday:
        # Continued. Wrap 28 → 1.
        return (streak % 28) + 1, "continued"
    return 1, "reset"


def _peek_reward(day: int) -> dict:
    """Reward for a given day-of-cycle. Defensive: clamps to 1..28."""
    if day < 1:
        day = 1
    elif day > 28:
        day = ((day - 1) % 28) + 1
    return {"day": day, **_REWARDS[day]}


async def _mint_coupon_code(user: dict, pct: int) -> str | None:
    """Create a one-time Stripe promotion code worth `pct` % off. Returns the
    redeemable code string (e.g. 'SOLI-7-DAY-ABCDE'). Returns None on any
    Stripe failure so the rest of the reward still grants.
    """
    if not stripe_sdk.api_key:
        return None
    code = f"SL{pct}-{secrets.token_urlsafe(6).upper().replace('_','').replace('-','')[:8]}"
    try:
        coupon = stripe_sdk.Coupon.create(
            percent_off=pct,
            duration="once",
            name=f"Soliloquy daily-login {pct}% reward",
            max_redemptions=1,
            redeem_by=int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp()),
            metadata={"source": "daily_login_reward", "soliloquy_user_id": user.get("id", ""), "pct": str(pct)},
        )
        promo = stripe_sdk.PromotionCode.create(
            coupon=coupon.id,
            code=code,
            max_redemptions=1,
            expires_at=int((datetime.now(timezone.utc) + timedelta(days=30)).timestamp()),
            metadata={"source": "daily_login_reward", "soliloquy_user_id": user.get("id", "")},
        )
        return promo.code
    except Exception:
        logger.exception("[rewards] Stripe coupon mint failed for pct=%s", pct)
        return None


@router.get("/account/rewards")
async def get_rewards(user: dict = Depends(get_current_user)):
    """Returns the current ladder state + today's reward + claim availability."""
    today = today_iso()
    streak = int(user.get("rewards_streak_day", 0))
    last_claim = user.get("rewards_last_claim_date")
    # What WOULD they get if they claimed right now?
    next_day, status = _next_day(streak, last_claim, today)
    can_claim = status != "already"
    todays_reward = _peek_reward(next_day) if can_claim else None
    # Show the upcoming week ladder for UI display
    week_start = ((next_day - 1) // 7) * 7 + 1
    ladder = [_peek_reward(d) for d in range(week_start, min(week_start + 7, 29))]
    # Coupon history (most recent first)
    coupons = await db.daily_rewards.find(
        {"user_id": user["id"], "coupon_code": {"$exists": True, "$ne": None}},
        {"_id": 0, "coupon_code": 1, "coupon_pct": 1, "claimed_at": 1, "day": 1, "coupon_expires_at": 1},
    ).sort("claimed_at", -1).limit(10).to_list(10)
    return {
        "streak_day": streak,
        "last_claim_date": last_claim,
        "today_date": today,
        "can_claim": can_claim,
        "claim_status": status,
        "todays_reward": todays_reward,
        "ladder": ladder,
        "coupons": coupons,
    }


@router.post("/account/rewards/claim")
async def claim_reward(user: dict = Depends(get_current_user)):
    """Claim today's reward. Idempotent within a UTC day.

    SEC-003 fix: previously two concurrent requests could both pass the
    "already claimed?" check (read-modify-write race) and grant the reward
    twice — including duplicate Stripe promotion codes on milestone days. We
    now use an atomic conditional update on `rewards_last_claim_date != today`
    as the gate: only ONE request can win the update; the loser sees
    matched_count==0 and returns 409. Stripe coupon mint runs only after the
    gate, so the second request never spends a Stripe API call.
    """
    today = today_iso()
    streak = int(user.get("rewards_streak_day", 0))
    last_claim = user.get("rewards_last_claim_date")
    new_day, status = _next_day(streak, last_claim, today)
    if status == "already":
        raise HTTPException(status_code=409, detail="Today's reward already claimed. Come back tomorrow.")

    reward = _peek_reward(new_day)
    turns = int(reward.get("turns", 0))
    pct = int(reward.get("coupon_pct", 0))

    # Atomic gate: only the FIRST concurrent request flips
    # `rewards_last_claim_date` to today. Any concurrent racer sees
    # matched_count==0 and bails before minting a duplicate coupon.
    gate_res = await db.users.update_one(
        {"id": user["id"], "rewards_last_claim_date": {"$ne": today}},
        {"$set": {
            "rewards_streak_day": new_day,
            "rewards_last_claim_date": today,
        }},
    )
    if gate_res.matched_count == 0:
        raise HTTPException(status_code=409, detail="Today's reward already claimed. Come back tomorrow.")

    # We own today's claim — safe to credit turns + mint the coupon now.
    coupon_code = None
    coupon_expires_at = None
    if pct > 0:
        coupon_code = await _mint_coupon_code(user, pct)
        if coupon_code:
            coupon_expires_at = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()

    if turns > 0:
        await db.users.update_one({"id": user["id"]}, {"$inc": {"topup_turns": turns}})

    # Persist a row in daily_rewards for audit + future analytics.
    row = {
        "id": str(uuid.uuid4()),
        "user_id": user["id"],
        "user_email": user.get("email"),
        "day": new_day,
        "milestone": reward.get("milestone"),
        "turns": turns,
        "coupon_pct": pct or None,
        "coupon_code": coupon_code,
        "coupon_expires_at": coupon_expires_at,
        "claimed_at": now_iso(),
        "claim_status": status,
    }
    try:
        await db.daily_rewards.insert_one(row)
    except Exception:
        logger.exception("[rewards] could not persist claim row")
    row.pop("_id", None)
    return {"ok": True, "claim": row}
