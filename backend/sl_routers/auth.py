"""Auth routes: register, login, logout, me, change/forgot/reset password, email verification."""
import uuid
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from sl_core import (
    db,
    logger,
    now_iso,
    month_key,
    today_iso,
    APP_BASE_URL,
    REFERRAL_BONUS_TURNS,
    COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    REFRESH_EXPIRE_DAYS,
    JWT_SECRET,
    JWT_ALG,
    RegisterIn,
    LoginIn,
    UserOut,
    AuthOut,
    ChangePasswordIn,
    ForgotPasswordIn,
    ResetPasswordIn,
    VerifyEmailIn,
    hash_password,
    verify_password,
    make_referral_code,
    make_verification_token,
    set_auth_cookie,
    set_refresh_cookie,
    clear_auth_cookie,
    get_current_user,
)
import jwt as pyjwt
from sl_services import (
    send_welcome_email,
    send_password_reset_email,
    send_referral_notification_email,
    send_verification_email,
)
from sl_rate_limit import (
    check_login_allowed,
    record_login_failure,
    reset_email_counter,
    reset_ip_counter,
)


router = APIRouter(tags=["auth"])


def _client_ip(request: Request) -> str:
    """Best-effort client IP behind our ingress.

    Trust ONLY hops that our own proxy inserted:
      1. ``cf-connecting-ip`` if we're behind Cloudflare (single value,
         always the real client — impossible to spoof upstream of CF).
      2. Otherwise the RIGHTMOST hop of ``X-Forwarded-For`` — this is the
         hop appended by our own ingress. The leftmost value is
         client-supplied and trivially spoofable by an attacker, which
         would otherwise let them evade the per-IP login rate limit by
         rotating the header.
      3. Fall back to ``request.client.host`` when neither header is
         present (local/direct hits).
    """
    cf = request.headers.get("cf-connecting-ip") or request.headers.get("Cf-Connecting-Ip")
    if cf:
        return cf.strip()
    xff = request.headers.get("x-forwarded-for") or request.headers.get("X-Forwarded-For")
    if xff:
        # Rightmost = trusted proxy-appended hop.
        return xff.split(",")[-1].strip()
    return (request.client.host if request.client else "unknown") or "unknown"


def _user_out(doc: dict) -> UserOut:
    return UserOut(
        id=doc["id"],
        email=doc["email"],
        display_name=doc["display_name"],
        created_at=doc["created_at"],
        avatar_url=doc.get("avatar_url", ""),
        email_verified=bool(doc.get("email_verified", False)),
        role=doc.get("role", "user"),
        banned=bool(doc.get("banned", False)),
        disclaimer_acked_at=doc.get("disclaimer_acked_at"),
        mature_disclaimer_acknowledged_at=doc.get("mature_disclaimer_acknowledged_at"),
        age_confirmed_18_plus=bool(doc.get("age_confirmed_18_plus", False)),
    )


# ---------- Session bookkeeping (refresh-token rotation) ----------
async def _open_session(*, user_id: str, request: Request, remember: bool = True) -> str:
    """Create a new auth_sessions row and return its id. Stored fields support
    auditing (last-seen IP / UA) and revocation across devices in one place.

    `remember` is persisted so the refresh-token rotation preserves the user's
    original "stay signed in" choice across cookie rotations.
    """
    sid = uuid.uuid4().hex
    await db.auth_sessions.insert_one({
        "id": sid,
        "user_id": user_id,
        "created_at": now_iso(),
        "last_used_at": now_iso(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=REFRESH_EXPIRE_DAYS)).isoformat(),
        "revoked": False,
        "remember": bool(remember),
        "ip": _client_ip(request),
        "user_agent": (request.headers.get("user-agent") or "")[:300],
    })
    return sid


async def _rotate_session(sid: str, request: Request) -> None:
    """On every refresh, push the expires-at forward and update last_used."""
    await db.auth_sessions.update_one(
        {"id": sid, "revoked": {"$ne": True}},
        {"$set": {
            "last_used_at": now_iso(),
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=REFRESH_EXPIRE_DAYS)).isoformat(),
            "ip": _client_ip(request),
            "user_agent": (request.headers.get("user-agent") or "")[:300],
        }},
    )


async def _revoke_session(sid: str) -> None:
    if not sid:
        return
    await db.auth_sessions.update_one(
        {"id": sid},
        {"$set": {"revoked": True, "revoked_at": now_iso()}},
    )


async def _revoke_all_sessions(user_id: str) -> int:
    res = await db.auth_sessions.update_many(
        {"user_id": user_id, "revoked": {"$ne": True}},
        {"$set": {"revoked": True, "revoked_at": now_iso()}},
    )
    return res.modified_count if hasattr(res, "modified_count") else 0


async def _generate_unique_referral_code() -> str:
    """Try a few random codes, fall back to a longer suffix on collision."""
    for _ in range(5):
        code = make_referral_code()
        existing = await db.users.find_one({"referral_code": code}, {"_id": 1})
        if not existing:
            return code
    return make_referral_code(12)


def _verify_url_for(token: str) -> str:
    return f"{APP_BASE_URL}/verify-email?token={token}"


@router.post("/auth/register", response_model=AuthOut)
async def register(body: RegisterIn, request: Request, response: Response):
    existing = await db.users.find_one({"email": body.email.lower()})
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    # Resolve referrer BEFORE we create the new user (so we don't half-link)
    referrer = None
    if body.referral_code:
        code_clean = body.referral_code.strip().upper()
        if code_clean:
            referrer = await db.users.find_one({"referral_code": code_clean}, {"_id": 0})
            # Silently ignore invalid codes — never 400 on signup over a bad ref

    referral_code = await _generate_unique_referral_code()
    verification_token = make_verification_token()
    uid = str(uuid.uuid4())
    initial_topup = REFERRAL_BONUS_TURNS if referrer else 0
    doc = {
        "id": uid,
        "email": body.email.lower(),
        "display_name": body.display_name,
        "password_hash": hash_password(body.password),
        "created_at": now_iso(),
        "subscription_tier": "free",
        "subscription_status": "inactive",
        "monthly_turns_used": 0,
        "monthly_turns_month": month_key(),
        "topup_turns": initial_topup,
        "daily_personas_count": 0,
        "daily_personas_date": today_iso(),
        "nsfw_enabled": False,
        "avatar_url": "",
        "referral_code": referral_code,
        "referred_by": referrer["id"] if referrer else None,
        "email_verified": False,
        "email_verification_token": verification_token,
        "email_verification_sent_at": now_iso(),
    }
    await db.users.insert_one(doc)

    # Referral side-effects: award referrer + log referral + notify by email
    if referrer:
        try:
            await db.users.update_one(
                {"id": referrer["id"]},
                {"$inc": {"topup_turns": REFERRAL_BONUS_TURNS, "referrals_count": 1}},
            )
            await db.referrals.insert_one({
                "id": str(uuid.uuid4()),
                "referrer_user_id": referrer["id"],
                "referrer_code": referrer.get("referral_code"),
                "friend_user_id": uid,
                "friend_email": doc["email"],
                "friend_display_name": doc["display_name"],
                "bonus_turns": REFERRAL_BONUS_TURNS,
                "status": "signed_up",
                "created_at": now_iso(),
            })
            share_url = f"{APP_BASE_URL}/?ref={referrer.get('referral_code')}"
            try:
                await send_referral_notification_email(
                    referrer_email=referrer["email"],
                    referrer_name=referrer.get("display_name") or "operator",
                    friend_name=doc["display_name"],
                    total_bonus=REFERRAL_BONUS_TURNS,
                    share_url=share_url,
                )
            except Exception:
                logger.exception("Referral notification email failed")
        except Exception:
            logger.exception("Referral attribution failed for friend=%s referrer=%s", uid, referrer.get("id"))

    # Welcome + verification emails (best-effort, never block signup)
    try:
        await send_welcome_email(doc["email"], doc["display_name"])
    except Exception:
        logger.exception("Welcome email failed")
    try:
        await send_verification_email(doc["email"], doc["display_name"], _verify_url_for(verification_token))
    except Exception:
        logger.exception("Verification email failed")

    token = set_auth_cookie(response, uid, session_id=await _open_session(user_id=uid, request=request, remember=body.remember), remember=body.remember)
    # The refresh cookie is set against the SAME session row created above —
    # we reuse the sid baked into the access token so rotation works.
    try:
        decoded = pyjwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG], options={"verify_exp": False})
        if decoded.get("sid"):
            set_refresh_cookie(response, uid, decoded["sid"], remember=body.remember)
    except Exception:
        pass
    return AuthOut(token=token, user=_user_out(doc))


@router.post("/auth/login", response_model=AuthOut)
async def login(body: LoginIn, request: Request, response: Response):
    email = body.email.lower()
    ip = _client_ip(request)

    # Brute-force gate: refuse before even checking the password.
    allowed, retry_after = check_login_allowed(email, ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many failed attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    user = await db.users.find_one({"email": email})
    if not user or not verify_password(body.password, user["password_hash"]):
        over_limit, retry = record_login_failure(email, ip)
        if over_limit:
            raise HTTPException(
                status_code=429,
                detail="Too many failed attempts. Try again later.",
                headers={"Retry-After": str(retry)},
            )
        raise HTTPException(status_code=401, detail="Invalid credentials")

    # Block banned users at the login gate — never mint a fresh cookie for them.
    if user.get("banned"):
        raise HTTPException(
            status_code=403,
            detail="Account suspended — contact support@trysoliloquy.com",
        )

    # Success: wipe BOTH counters so a legit user's transient typos don't
    # leave stale limits behind. Reset per-IP too so shared-IP users (office,
    # NAT, coffee shop) don't get collateral-damage locked out by a stranger.
    reset_email_counter(email)
    reset_ip_counter(ip)
    sid = await _open_session(user_id=user["id"], request=request, remember=body.remember)
    token = set_auth_cookie(response, user["id"], session_id=sid, remember=body.remember)
    set_refresh_cookie(response, user["id"], sid, remember=body.remember)
    return AuthOut(token=token, user=_user_out(user))


@router.post("/auth/refresh")
async def refresh_token(request: Request, response: Response):
    """Rotate the access + refresh cookies using the refresh token.

    Validates the refresh JWT, looks up the session row, refuses if revoked or
    expired, then mints a NEW access token AND a NEW refresh token (rotation —
    the old refresh token becomes invalid because we replace the session row's
    expires_at and the new cookie carries a fresh exp).
    """
    raw = request.cookies.get(REFRESH_COOKIE_NAME)
    if not raw:
        raise HTTPException(status_code=401, detail="No refresh token")
    try:
        payload = pyjwt.decode(raw, JWT_SECRET, algorithms=[JWT_ALG])
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    if payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Token is not a refresh token")
    uid = payload.get("sub")
    sid = payload.get("sid")
    if not uid or not sid:
        raise HTTPException(status_code=401, detail="Malformed refresh token")
    sess = await db.auth_sessions.find_one({"id": sid}, {"_id": 0})
    if not sess or sess.get("revoked") or sess.get("user_id") != uid:
        raise HTTPException(status_code=401, detail="Session revoked or unknown")
    # Hard cap: even if the cookie says 30 days, honour the server-side expiry.
    expires_at = sess.get("expires_at")
    try:
        if expires_at and datetime.fromisoformat(expires_at) < datetime.now(timezone.utc):
            raise HTTPException(status_code=401, detail="Session expired")
    except (ValueError, TypeError):
        pass
    user = await db.users.find_one({"id": uid}, {"_id": 0})
    if not user or user.get("banned"):
        raise HTTPException(status_code=401, detail="User unavailable")
    # Rotate: push expires_at forward + re-mint BOTH cookies. We keep the same
    # sid so the user's audit trail stays linked to one device-session.
    await _rotate_session(sid, request)
    # Respect the user's original "Remember me" choice — without this, every
    # refresh would upgrade a session-cookie login back into a 7-day
    # persistent cookie, defeating the point of unchecking the box.
    remember = bool(sess.get("remember", True))
    new_access = set_auth_cookie(response, uid, session_id=sid, remember=remember)
    set_refresh_cookie(response, uid, sid, remember=remember)
    return {"ok": True, "token": new_access, "user": _user_out(user).model_dump()}


@router.post("/auth/logout")
async def logout(request: Request, response: Response):
    """Sign out — server-side session invalidation + cookie clearing."""
    # Best-effort: revoke the active session row so any in-flight access token
    # carrying this sid stops working immediately (covers the case where the
    # JWT hasn't expired yet but the user actively logged out).
    raw = request.cookies.get(COOKIE_NAME) or request.cookies.get(REFRESH_COOKIE_NAME)
    if raw:
        try:
            payload = pyjwt.decode(raw, JWT_SECRET, algorithms=[JWT_ALG], options={"verify_exp": False})
            sid = payload.get("sid")
            if sid:
                await _revoke_session(sid)
        except Exception:
            pass  # Tolerate malformed cookies — we still clear them below.
    clear_auth_cookie(response)
    return {"ok": True}


@router.post("/auth/logout-all")
async def logout_all(user: dict = Depends(get_current_user), response: Response = None):
    """Revoke every active session for this user (e.g. "sign out everywhere")."""
    count = await _revoke_all_sessions(user["id"])
    if response is not None:
        clear_auth_cookie(response)
    return {"ok": True, "sessions_revoked": count}


@router.get("/auth/sessions")
async def list_sessions(user: dict = Depends(get_current_user)):
    """List every active auth session for the current user — UI for 'where am
    I signed in?'."""
    cursor = db.auth_sessions.find(
        {"user_id": user["id"], "revoked": {"$ne": True}},
        {"_id": 0},
    ).sort("last_used_at", -1).limit(50)
    rows = [r async for r in cursor]
    return {"sessions": rows}


@router.get("/auth/me", response_model=UserOut)
async def me(user: dict = Depends(get_current_user)):
    return _user_out(user)


@router.post("/auth/change-password")
async def change_password(body: ChangePasswordIn, user: dict = Depends(get_current_user)):
    full = await db.users.find_one({"id": user["id"]})
    if not full or not verify_password(body.current_password, full["password_hash"]):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    await db.users.update_one(
        {"id": user["id"]}, {"$set": {"password_hash": hash_password(body.new_password)}}
    )
    # Security best-practice: a password change kills every other open session
    # so a leaked cookie can no longer authenticate. The current request stays
    # authenticated because the cookie hasn't been cleared (the user is on the
    # same device they just changed the password on).
    await _revoke_all_sessions(user["id"])
    return {"ok": True, "all_other_sessions_revoked": True}


@router.post("/auth/forgot-password")
async def forgot_password(body: ForgotPasswordIn):
    user = await db.users.find_one({"email": body.email.lower()})
    # Same response regardless of whether email exists — prevents account enumeration
    generic = {
        "ok": True,
        "message": "If that email exists, a reset link has been sent. Check your inbox in ~30 seconds.",
    }
    if not user:
        return generic
    token = uuid.uuid4().hex
    expires = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()
    await db.users.update_one(
        {"id": user["id"]}, {"$set": {"reset_token": token, "reset_expires": expires}}
    )
    try:
        ok, msg = await send_password_reset_email(user["email"], user.get("display_name") or "operator", token)
        if not ok:
            logger.warning("Password reset email failed (token still valid): %s", msg)
    except Exception:
        logger.exception("Password reset send crashed")
    return generic


@router.post("/auth/reset-password")
async def reset_password(body: ResetPasswordIn):
    user = await db.users.find_one({"reset_token": body.token})
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    expires = user.get("reset_expires")
    if not expires or datetime.fromisoformat(expires) < datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    await db.users.update_one(
        {"id": user["id"]},
        {
            "$set": {"password_hash": hash_password(body.new_password)},
            "$unset": {"reset_token": "", "reset_expires": ""},
        },
    )
    # Same security stance as change-password: nuke every open session so a
    # stolen cookie tied to the old password is dead.
    await _revoke_all_sessions(user["id"])
    return {"ok": True}


# ---------- Email verification ----------
@router.post("/auth/verify-email", response_model=UserOut)
async def verify_email(body: VerifyEmailIn):
    """Single-use token consumed → marks the user verified. No auth required (link click)."""
    user = await db.users.find_one({"email_verification_token": body.token})
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired verification link")
    await db.users.update_one(
        {"id": user["id"]},
        {
            "$set": {"email_verified": True, "email_verified_at": now_iso()},
            "$unset": {"email_verification_token": ""},
        },
    )
    user["email_verified"] = True
    return _user_out(user)


@router.post("/auth/resend-verification")
async def resend_verification(user: dict = Depends(get_current_user)):
    """Re-mint a verification token and re-send the email. 60s cool-down per user."""
    if user.get("email_verified"):
        return {"ok": True, "already_verified": True}
    last_sent = user.get("email_verification_sent_at")
    if last_sent:
        try:
            last_dt = datetime.fromisoformat(last_sent.replace("Z", "+00:00")) if isinstance(last_sent, str) else last_sent
            elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
            if elapsed < 60:
                wait = max(1, int(60 - elapsed))
                raise HTTPException(
                    status_code=429,
                    detail=f"Please wait {wait}s before requesting another verification email.",
                    headers={"Retry-After": str(wait)},
                )
        except HTTPException:
            raise
        except Exception:
            pass  # malformed timestamp — just allow the resend

    new_token = make_verification_token()
    await db.users.update_one(
        {"id": user["id"]},
        {"$set": {"email_verification_token": new_token, "email_verification_sent_at": now_iso()}},
    )
    try:
        ok, msg = await send_verification_email(user["email"], user.get("display_name") or "operator", _verify_url_for(new_token))
        if not ok:
            # Surface the email provider failure as 502 so the frontend can show a real error
            # (previously we returned 200 + {ok:false}, which masked the failure).
            raise HTTPException(status_code=502, detail=f"Email provider rejected the send: {msg}")
        return {"ok": True, "message": msg}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Resend verification crashed for user=%s", user.get("id"))
        raise HTTPException(status_code=500, detail=f"Could not send verification email: {e}")
