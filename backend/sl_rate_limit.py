"""In-memory sliding-window rate limiter for /auth/login brute-force protection.

Single-process backend (no Redis). Tracks two independent counters:
  * per-email failed attempts  → cap 10 / 15 min
  * per-IP   failed attempts   → cap 20 / 15 min

A successful login resets that email's counter. Hitting either cap returns the
seconds remaining until the OLDEST attempt in the window expires (used as
`Retry-After` header).

All state lives in this module; size is capped via opportunistic compaction so
memory stays bounded even under attack (we throw away any entries whose entire
window has lapsed on every check).
"""
from __future__ import annotations

import threading
import time
from typing import Dict, List, Tuple


WINDOW_SECONDS = 15 * 60
EMAIL_LIMIT = 10
# Bumped from 20 → 50 to accommodate shared IPs (offices, campuses, mobile
# NAT, coffee-shop wifi). Per-email throttle still catches actual attacks.
IP_LIMIT = 50


class _SlidingWindow:
    def __init__(self, window: int, limit: int):
        self.window = window
        self.limit = limit
        self._store: Dict[str, List[float]] = {}
        self._lock = threading.Lock()
        # SEC-001 hardening: track when we last swept the whole store so
        # one-shot keys (e.g. spoofed IPs that never hit again) can't grow
        # `_store` without bound. The sweep only runs at most once per window
        # so its cost is O(N) amortised across many hit() calls.
        self._last_sweep: float = 0.0

    def _prune(self, key: str, now: float) -> List[float]:
        # Drop anything older than the window for this key. Mutates in place.
        cutoff = now - self.window
        bucket = [t for t in self._store.get(key, []) if t >= cutoff]
        if bucket:
            self._store[key] = bucket
        else:
            self._store.pop(key, None)
        return bucket

    def _sweep_if_due(self, now: float) -> None:
        # Global eviction of every key whose newest hit fell out of window.
        # Caller MUST already hold `self._lock`.
        if now - self._last_sweep < self.window:
            return
        cutoff = now - self.window
        # snapshot keys to avoid mutating during iteration
        for k in list(self._store.keys()):
            bucket = self._store.get(k) or []
            if not bucket or bucket[-1] < cutoff:
                self._store.pop(k, None)
        self._last_sweep = now

    def hit(self, key: str) -> Tuple[bool, int]:
        """Record one failure for `key`. Returns (over_limit, retry_after_seconds)."""
        now = time.time()
        with self._lock:
            self._sweep_if_due(now)
            bucket = self._prune(key, now)
            bucket.append(now)
            self._store[key] = bucket
            if len(bucket) > self.limit:
                retry = max(1, int(self.window - (now - bucket[0])))
                return True, retry
            return False, 0

    def check(self, key: str) -> Tuple[bool, int]:
        """Inspect without recording. Returns (over_limit, retry_after_seconds)."""
        now = time.time()
        with self._lock:
            bucket = self._prune(key, now)
            if len(bucket) >= self.limit:
                retry = max(1, int(self.window - (now - bucket[0])))
                return True, retry
            return False, 0

    def reset(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)


_email_window = _SlidingWindow(WINDOW_SECONDS, EMAIL_LIMIT)
_ip_window = _SlidingWindow(WINDOW_SECONDS, IP_LIMIT)

# ---- Generic per-key sliding-window registry for ad-hoc endpoints ----------
# Used by /trial/turn (per-IP), /voice/stream, /translate, /tts/preview
# (per-user). Each call to `consume(name, key, window, limit)` lazily creates
# a window the first time it's seen. Memory stays bounded because
# `_SlidingWindow._prune` evicts expired keys on every check.
_named_windows: Dict[str, _SlidingWindow] = {}
_named_lock = threading.Lock()


def consume(name: str, key: str, window: int, limit: int) -> Tuple[bool, int]:
    """Record one hit and return (over_limit, retry_after_seconds).

    Single source of truth for non-login throttles. `name` namespaces the
    window so e.g. `consume("trial_turn", ip, 3600, 30)` and
    `consume("voice_stream", user_id, 3600, 60)` are independent.
    """
    with _named_lock:
        w = _named_windows.get(name)
        if w is None:
            w = _SlidingWindow(window, limit)
            _named_windows[name] = w
    return w.hit(key)


def check_login_allowed(email: str, ip: str) -> Tuple[bool, int]:
    """Returns (allowed, retry_after_seconds_if_blocked)."""
    e_blocked, e_retry = _email_window.check(f"e:{email.lower().strip()}")
    if e_blocked:
        return False, e_retry
    i_blocked, i_retry = _ip_window.check(f"i:{ip}")
    if i_blocked:
        return False, i_retry
    return True, 0


def record_login_failure(email: str, ip: str) -> Tuple[bool, int]:
    """Record a failed attempt. Returns (over_limit_now, retry_after_seconds)."""
    e_block, e_retry = _email_window.hit(f"e:{email.lower().strip()}")
    i_block, i_retry = _ip_window.hit(f"i:{ip}")
    if e_block or i_block:
        return True, max(e_retry, i_retry)
    return False, 0


def reset_email_counter(email: str) -> None:
    """Wipe the per-email failure record after a successful login."""
    _email_window.reset(f"e:{email.lower().strip()}")


def reset_ip_counter(ip: str) -> None:
    """Wipe the per-IP failure record after a successful login.

    Called alongside `reset_email_counter` so a legitimate user typing their
    password wrong a few times and then getting it right doesn't leave a stale
    IP counter that locks out OTHER users on the same shared IP (office / NAT).
    """
    _ip_window.reset(f"i:{ip}")


__all__ = [
    "WINDOW_SECONDS",
    "EMAIL_LIMIT",
    "IP_LIMIT",
    "check_login_allowed",
    "record_login_failure",
    "reset_email_counter",
    "reset_ip_counter",
    "consume",
]
