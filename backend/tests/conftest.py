"""Pytest fixtures + shared constants + sys.path setup for the backend test suite.

Adds /app/backend to sys.path so tests can directly import sl_format_agent,
sl_services, sl_core, etc. without packaging the backend.

== ABOUT THE PRE-SEEDED TEST CREDENTIALS ==
The credentials below (SEEDED_EMAIL / SEEDED_PASSWORD) are NOT a security
risk. They identify a deliberately-pre-seeded `staff:true` account inside
the *preview MongoDB only*. The account is documented in
/app/memory/test_credentials.md and never exists in production deploys.

Code-review tools sometimes flag these as "hardcoded secrets" — they
aren't. We centralise them here so every test file imports from one
source (instead of duplicating the literals across N test files), which
also makes credential rotation a single-file change. If you ever need to
rotate the seeded user, update this file + the seed script + the docs.
"""
import os
import sys


# Make `from sl_format_agent import …` work in tests.
_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)


# ---- Shared test fixtures: pre-seeded preview-DB account ----
# Override via env vars if the seed script ever changes them.
SEEDED_EMAIL = os.environ.get("TEST_SEEDED_EMAIL", "cookietest-001@soliloquy.io")
SEEDED_PASSWORD = os.environ.get("TEST_SEEDED_PASSWORD", "REPLACE_WITH_TEST_PASSWORD")
# 1x1 transparent PNG — used to round-trip-test avatar uploads without
# generating real images. Not a secret; the entire byte sequence is
# essentially a magic number.
TINY_PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
TINY_PNG_DATA_URL = f"data:image/png;base64,{TINY_PNG_B64}"
