# Soliloquy AI — Security Audit Report (2026-02-26)

## Owner Summary
**Launch guidance**: FIX SOON → **NOW APPLIED** (see Remediation below).

Soliloquy's core money, login, moderation, and admin paths are soundly built — Stripe webhooks are signature-verified with anti-double-credit locks, passwords use bcrypt, sessions can be revoked, and the "hard" safety blocks (CSAM, weapons, real-world violence) genuinely cannot be turned off by any user setting.

The one issue worth fixing before scale was that the public avatar-serving link could fetch ANY file in the storage bucket (including users' uploaded documents and chat attachments) without login. Today that was shielded only because file links contain unguessable random IDs, so **no confirmed data was exposed** — but the access-control model was bypassable if any link ever leaked.

**Confidence**: MEDIUM — object-store exposure depended on link secrecy, which could not be fully ruled out from source alone.

---

## Findings

### SEC-001 [MEDIUM] [LIKELY] Unauthenticated passthrough to entire object store — **FIXED**
- **Evidence (pre-fix)**: `sl_routers/avatars.py:29-53` — `GET /api/avatars/obj/{path:path}` was public, blocked only `..`, then called `get_object(path)` on a fully caller-controlled key.
- **Attack path**: anonymous request → no auth + no prefix allowlist → streams any `soliloquy/{attachments,documents}/<uid>/<uuid>` object, bypassing the ownership checks in `documents.py:238-260,694-725`.
- **Boundary**: keys embed two UUID4 values and are stripped from API responses, so practical retrieval needed a leaked/guessed path; no confirmed cross-user read.
- **Remediation applied**: Route now rejects anything not prefixed with `soliloquy/avatars/`, and refuses to serve any object whose `Content-Type` isn't `image/*`. Verified with three curl probes:
  - `GET /api/avatars/obj/soliloquy/documents/user123/secret.pdf` → **404**
  - `GET /api/avatars/obj/soliloquy/avatars/shared/<uuid>.png` → **200** (legit avatar)
  - `GET /api/avatars/obj/soliloquy/avatars/../documents/leaked.pdf` → **404**
- **Standards**: Broken Object Level Authorization; OWASP A01:2025; API1:2023; CWE-639; ASVS v5.0.0-8.
- **Priority (was)**: P2.

### SEC-002 [LOW] [CONFIRMED] Login IP throttle bypassable via spoofed forwarded header — **FIXED**
- **Evidence (pre-fix)**: `sl_routers/auth.py:56-61` trusted the **leftmost** `X-Forwarded-For` value, which is client-supplied and trivially spoofable.
- **Attack path**: attacker sets arbitrary leftmost XFF → per-IP counter (`sl_rate_limit.py`) never accumulates. Per-email cap (10/15 min) still limited account-targeted guessing so account-level brute-force stayed bounded, but the IP limiter was ineffective.
- **Remediation applied**: `_client_ip()` now prefers Cloudflare's `cf-connecting-ip` header first (Cloudflare inserts and cannot be spoofed upstream); falls back to the **rightmost** `X-Forwarded-For` hop (the one our ingress inserts). The leftmost-most XFF value is ignored entirely.
- **Standards**: OWASP A07:2025; CWE-290; ASVS v5.0.0-2.2.1.
- **Priority (was)**: P3.

---

## Open Hardening Items (deferred, awaiting operator decision)
- **[P3] CORS localhost origins in prod** — `server.py:174-181` currently includes `http://localhost:3000` + `127.0.0.1` in `CORS_ORIGINS` with `allow_credentials=True`. Recommended: strip localhost origins from the deployed environment's `CORS_ORIGINS` env var. No code change needed.
- **[P3] `get_current_user` fails open on DB error** — `sl_core.py:481-491` treats an `auth_sessions` read exception as "session valid", weakening logout/password-change revocation during a MongoDB hiccup. Recommended: fail closed on DB errors during session-validity checks.

---

## Known-Safe Patterns Noted
- Stripe + Resend webhooks are signature-verified and fail-closed.
- Atomic `credited` / `redeemed` gates prevent double credit on gift redemption + top-ups.
- Ownership enforced on personas, sessions, documents, gifts, reels.
- Last-superadmin demotion is blocked at the API layer.
- JWT secret set from env (not the "dev" default); cookies flagged `Secure` + `HttpOnly` + `SameSite=Lax`.
- Forgot-password response is generic (no user-enumeration).
- HARD moderation categories (CSAM, weapons manufacturing, real-world violence) are never overridable — soft-only override gate + regex hard-block backstop.

---

## Coverage
- Auth / session / rate-limit
- RBAC / admin
- Stripe billing + webhook + credit gates
- Resend Svix webhook
- Persona / marketplace + moderation_overrides gating
- Documents / attachments + MIME/size caps
- Avatar upload / storage / path checks
- Sessions / SSE / voice quota
- Gift / referral flow
- CORS / cookies / secrets hygiene

---

## Verdict
**Status**: **PASS** post-fix (was CONDITIONAL PASS pre-fix).
**Reason**: All confirmed findings (1 MEDIUM, 1 LOW) remediated in this session and verified. Two P3 hardening items remain and are documented above for operator action.
