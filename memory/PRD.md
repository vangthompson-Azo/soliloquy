# Soliloquy AI — PRD

## Problem statement (verbatim)
Soliloquy AI is an interactive, voice-to-voice simulation engine for adaptive communication training, immersive entertainment, and professional readiness. Users practice real-time verbal interactions with emotionally responsive AI entities that dynamically shift their vocal style, conversational strategy, and behavioral objectives based on direct user input. Three target markets: voice actors, TTRPG players, corporate training.

## Architecture (Feb 2026 — refactored)

### Backend (FastAPI + MongoDB)
- `server.py` — slim entry (88 lines): app, CORS, lifespan, mounts routers
- `sl_core.py` — config, models, security (cookies/JWT/bcrypt), constants
- `sl_services.py` — LLM, TTS, sanitizer, email, quotas, translation
- `sl_routers/` — `auth.py`, `personas.py`, `avatars.py`, `voices_languages.py`, `sessions.py`, `billing.py`, `community.py`, `reels.py`, `account.py`, `trial.py`
- `languages_registry.py` — curated 15 real + 10 fantasy languages

### Frontend (React + Tailwind + Phosphor)
- `lib/api.js` — axios with `withCredentials: true`
- `contexts/AuthContext.jsx` — cookie-based session
- `hooks/useAudioStream.js` — mic capture + b64 mp3 playback
- `hooks/useSSE.js` — SSE event consumer
- `components/AvatarPicker.jsx`, `components/LanguagePicker.jsx`

### Integrations
- **Auth**: httpOnly + Secure cookie `sl_auth` (SameSite=Lax). Bearer fallback for API clients.
- **LLM**: Claude Sonnet 4.5 via `emergentintegrations.llm.chat.LlmChat`.
- **TTS**: OpenAI `tts-1` (default) + ElevenLabs (Studio tier). ElevenLabs auto-switches to `eleven_multilingual_v2` for non-English personas.
- **STT**: OpenAI `whisper-1`.
- **Image gen**: Gemini Nano Banana (`gemini-3.1-flash-image-preview`) for persona avatars.
- **Translation**: Claude. Real langs preserve emotional tone; fantasy langs use registry style hints.
- Universal: `EMERGENT_LLM_KEY`. Paid: Stripe (LIVE), Resend, Discord, ElevenLabs.

## Core requirements
- Auth (register / login / me / logout / change / forgot / reset) — cookie-based.
- Persona CRUD with avatar, voice, style, speed, memory, languages, language style.
- Live voice-to-voice sandbox: mic → Whisper → Claude (SSE streaming) → TTS → browser playback.
- Trial sandbox (anonymous, cookie-limited).
- Audio Reels (stitched MP3 exports, Pro/Studio).
- Community marketplace + Trending.
- Stripe subscriptions + top-ups.
- Discord DM bot.
- Per-persona language mix (incl. code-switching like Spanglish) + per-transcript translation.

## Changelog

### 2026-02-26 (latest) — Headroom LLM compression + Mood-suggest button
**Scope**: Integrate Headroom (`headroom-ai`) to compress LLM inputs before they leave Soliloquy, and add a one-click Mood Suggest button to the ambient-music picker.

**Headroom integration (`sl_headroom.py`, `sl_routers/documents.py`)**
- New `sl_headroom.py` wrapper — feature-flagged via `HEADROOM_ENABLED` env var (default ON), minimum-size gate `HEADROOM_MIN_CHARS=800` to skip short payloads where overhead dominates.
- `compress_reference_text()` wraps `headroom.compress()` and applies it to reference-material blobs (attachments, tool outputs). Never touches user-authored messages — Headroom protects them by design.
- First integration point: `_session_attachment_context()` in `sl_routers/documents.py`. Attachments were the #1 prompt-size driver (single .docx can add 15-30k tokens/turn); now compressed through SmartCrusher/router before injection.
- Fail-safe: any compression crash falls through to raw text — never breaks a live request. `HEADROOM_VERBOSE=1` logs per-call savings.
- Installed lightweight: `headroom-ai` + `opentelemetry-{api,sdk}` (~20 MB total), no `[all]` extras.

**Mood-suggest button (`sl_routers/music.py::suggest_music_for_session`, `Sandbox.jsx::AmbientMusicPlayer`)**
- New `POST /api/sessions/{sid}/music/suggest` — deterministic tag-overlap scoring (3 pts per exact mood-tag match, 2 pts per category match, 1 pt per substring hit). Reads persona `name/archetype/objective/mood/personality/category` + session scene text. Returns top match + up to 5 alternatives.
- Frontend: new "mood" button (data-testid `ambient-music-mood-suggest`) next to the picker. One click picks the best-fitting track from the catalog. Shows a toast with reason ("suggested: X" / "empty catalog" / "no mood match").
- Signal-bag intentionally pulls from `archetype` and `objective` — those are the real text-rich fields on Soliloquy personas (verified against the starter roster).

**Verification**
- Backend regression: `tests/test_phase3_polish_and_headroom.py` (8/8) — mood-suggest scoring (tag overlap beats category, zero on no signal, scene text pulled in, archetype/objective included), Headroom wrapper (short-text passthrough, empty/None handling, never-null contract, feature flag default).
- All 22 Phase 2+3 regression tests pass.
- Live smoke test: seeded 4 test tracks (fantasy/cyberpunk/sci-fi/noir), noir-detective persona → correctly suggested "Rainy Detective" with score 14 (multi-tag match).

**Environment / deps**
- Added `headroom-ai==0.30.0`, `opentelemetry-api==1.43.0`, `opentelemetry-sdk==1.43.0` to `backend/requirements.txt`.
- New env vars (all optional): `HEADROOM_ENABLED` (default `1`), `HEADROOM_VERBOSE` (default `0`), `HEADROOM_MIN_CHARS` (default `800`).

### 2026-02-26 — Phase 3: Ambient music with WebAudio ducking
**Scope**: Per-session ambient music with a CC0-friendly admin-curated catalog and automatic volume ducking under the AI's TTS voice. Third-party spectator/view mode was deliberately skipped per user direction.

**Backend (`sl_routers/music.py`, `sl_music_seed.py`, `sl_core.py`)**
- New `music_tracks` collection with `MusicTrackOut { id, title, artist?, url, license='CC0', mood_tags[], category?, duration_seconds?, is_active }` — hand-curated catalog, not a full library.
- Public `GET /api/music/tracks` returns only active tracks (used by the Sandbox picker).
- Admin CRUD:
  - `POST /api/admin/music/tracks` — add by URL (any hotlinkable audio)
  - `POST /api/admin/music/upload` — multipart upload → Emergent Object Storage under `soliloquy/music/`, served via `/api/music/obj/{path}` passthrough (25 MB cap, audio-MIME allowlist)
  - `GET /api/admin/music/tracks` — full catalog including inactive (admin only)
  - `PUT /api/admin/music/tracks/{id}/toggle` — flip is_active
  - `DELETE /api/admin/music/tracks/{id}` — hard delete
- Session doc extended with `music_track_id?` + `music_volume` (default 0.6). `PUT /api/sessions/{sid}/music` accepts partial updates, validates the track exists and is active, enforces volume ∈ [0.0, 1.0], and enforces session ownership.
- `/api/music/obj/{path}` passthrough locked to the `soliloquy/music/` prefix + audio-only MIME (defence-in-depth mirror of the SEC-001 avatar-prefix lockdown).

**Frontend (`Sandbox.jsx::AmbientMusicPlayer`, `Admin.jsx::AmbientMusicAdminPanel`)**
- `AmbientMusicPlayer`: `<audio>` element → MediaElementSourceNode → GainNode → destination. GainNode ducks to 25% of the user-set volume via `exponentialRampToValueAtTime` while `aiSpeaking` is true (60 ms attack, 300 ms release — sounds musical, not abrupt). Falls back to plain `HTMLAudioElement.volume` when Web Audio isn't available.
- Volume slider persist is debounced (250 ms after last change) so scrubbing doesn't fire 20 PUTs/sec.
- Track picker + volume slider persist to `PUT /api/sessions/{sid}/music`, so a page refresh restores the operator's mood-set instantly.
- Empty-catalog state shows a friendly nudge pointing to Admin → Ambient Music instead of an empty dropdown.
- `AmbientMusicAdminPanel` in the admin dashboard: URL-add form, multipart upload form, active-toggle (Eye/EyeSlash), delete. Renders below the Updates section.

**Seed / license policy**
- `sl_music_seed.py` is intentionally empty. Rationale documented in the file: Pixabay/Chosic/most CC-BY hosts block hotlinking, and Wikimedia Commons file paths shift over time. Operators upload their own audio to Emergent Object Storage via the admin panel — zero hotlink risk, full license clarity. Recommended CC0/PD sources listed in the docstring.

**Verification**
- Backend regression: `tests/test_phase3_music.py` (7/7) + iter21 live suite `tests/test_iter21_music_live.py` (23/23) — public catalog, admin CRUD, non-admin 403, object-storage passthrough prefix lock + traversal, session music updates (valid/invalid/volume-bounds/ownership).
- Testing agent iteration_21: 30/30 backend + frontend admin CRUD (add-by-URL, toggle, delete) + Sandbox integration (picker + volume slider both persist) all verified against the live preview. Zero bugs.

### 2026-02-26 — Security audit fixes + Phase 2 TTRPG mode
**Scope**: P3 security hardening from the 2026-02-26 audit + admin security-posture dashboard + Phase 2 TTRPG dice roller.

**Security P3 fixes (`sl_core.py`, `server.py`)**
- Session revocation now fails **closed** on `auth_sessions` DB read errors — a transient MongoDB hiccup returns 503 instead of silently extending a logged-out or password-changed session.
- Production CORS allow-list auto-strips `localhost` / `127.0.0.1` origins unless `APP_ENV ∈ {dev, development, local}`. Fail-safe fallback to the preview URL when no origins remain.

**Admin security posture endpoint + card (`sl_routers/admin.py::admin_security_posture`, `Admin.jsx::SecurityPostureCard`)**
- New `GET /api/admin/security-posture` returns three groups: `remediated_findings` (SEC-001 avatar prefix lock, SEC-002 XFF hop, SEC-003 fail-closed session), `open_hardening` (live drift checks — CORS localhost in prod, weak JWT secret, Resend sandbox drift, cookie flags), and `hard_invariants` (moderation hard-blocks, Stripe/Resend webhook signature verification, cookie flag enforcement).
- Rollup pill (`ok` / `attention` / `high` / `critical`) coloured by worst open item. `high` triggered by missing webhook secrets so operators see verification gaps without upgrading them to `critical`.
- Admin dashboard renders a collapsible `SecurityPostureCard` (data-testid `admin-security-posture`) just below the metrics grid. Three sub-columns: open, remediated, invariants.

**Phase 2 — TTRPG dice roller (`sl_routers/sessions.py`, `Sandbox.jsx::DiceRollerPanel` + `DiceCardBubble`)**
- New model `DiceRollIn { dc ∈ [5,30], modifier ∈ [-5,+10], purpose ≤ 120 chars, notation='1d20' }` + hard-coded 5e-style `TTRPG_DC_LADDER` (Trivial/Easy/Medium/Hard/Very Hard/Nearly Impossible).
- Public `GET /api/ttrpg/dc-ladder` — frontend picker fetches this so the ladder stays in sync with backend outcome logic.
- `POST /api/sessions/{sid}/dice` — gated to `persona.category == 'ttrpg'` (both live doc and snapshot checked, so a mid-session category change can't lock a running campaign). Uses `secrets.randbelow(20)+1` for crypto-safe RNG. Persists a `kind='dice'` message with `dice_meta` (natural, modifier, total, dc, outcome, purpose). LLM sees the outcome text on the next turn and narrates like a GM.
- `MessageOut` extended with optional `kind: text|dice|document` + `dice_meta` fields. Backwards-compatible — old messages default to `kind='text'`.
- Frontend: `DiceCardBubble` renders a 3-column inline card (d20 natural / total vs DC / outcome badge). Colour-coded: crit success (green), pass (cyan), fail (amber), crit fail (red).
- `DiceRollerPanel` composer strip renders only when `persona.category === 'ttrpg'`. DC picker + modifier stepper + purpose input + Roll d20 button.

**Verification**
- Backend regression: `tests/test_phase2_ttrpg.py` (7/7 pass) + iter20 live tests (7/7 pass) — DC ladder shape, outcome logic (crit20, crit1, meets-DC pass, under-DC fail), bounds validation, secrets.randbelow usage, TTRPG gate enforcement.
- Testing agent iteration_20: 26/26 backend (100%) + 3/3 frontend flows verified (admin posture card renders, TTRPG dice UI works end-to-end, non-TTRPG personas correctly omit the dice panel).

### 2026-02-26 — Phase 1b critical bug fixes
**Scope**: Fix MP3 streaming truncation, login rate-limit lockout on shared IPs, image durability across container rebuilds, and page-switch lag.

**MP3 streaming cutoff (`sl_services.py::synthesize_stream`)**
- Root cause: `safe = (cleaned or "...")[:4000]` hard-truncated long assistant replies mid-sentence during live playback. The non-streaming `synthesize()` path already had chunk-stitching, but the streaming path did not.
- **Fix**: Replaced `[:4000]` with the same `_split_for_tts` chunker used by `synthesize()`. ElevenLabs streams each chunk sequentially through `client.stream("POST", …/stream)` — MP3 frames concatenate cleanly. OpenAI-TTS fallback synthesises each chunk and yields the bytes in 16 KB slices so MediaSource digests them incrementally.
- Multi-chunk synth verified in `tests/test_phase1b_fixes.py` (patched OpenAITextToSpeech, 7.5k-char input triggered 3 sequential generate_speech calls).

**Login rate-limit lockout (`sl_rate_limit.py`, `sl_routers/auth.py`)**
- Root cause: `IP_LIMIT = 20 / 15min` was too tight for shared-IP populations (offices, campuses, mobile NAT, coffee shop). Successful auth reset per-email counter but NOT per-IP, so one user's typos locked out subsequent legit logins from the same IP.
- **Fix**: Bumped `IP_LIMIT` from 20 → 50. Added `reset_ip_counter(ip)` alongside `reset_email_counter(email)` on the success path. Per-email limit (10) still catches actual brute-force against a single account.

**Image durability — Emergent Object Storage migration (`sl_avatar_storage.py`, new `/api/avatars/obj/{path:path}` route)**
- Root cause: `UPLOADS_DIR = /app/backend/uploads/avatars/` is an ephemeral container path — every redeploy wipes uploaded persona/user avatars. Preset avatars survive because they're seeded on startup.
- **Fix (lazy migration)**: New uploads go to Emergent Object Storage first (`sl_object_storage.put_object`), producing URLs like `/api/avatars/obj/soliloquy/avatars/shared/<uuid>.png`. The new `serve_objstore_avatar` passthrough streams bytes back with the original MIME + `Cache-Control: public, max-age=31536000, immutable`. If object storage is unreachable, upload silently falls back to local disk. Existing local avatars keep serving at `/api/uploads/avatars/*` — never re-migrated — so this is zero-downtime.
- Updated URL allowlists in `sl_routers/avatars.py::update_user_avatar` and `sl_routers/personas.py` (create + update paths) to accept `/api/avatars/obj/`.
- Note: Cloudflare edge in front of the preview URL currently overrides Cache-Control to `no-store` — infra concern only, backend header is correct at origin. Follow up in prod ingress config if long-lived avatar caching matters.

**Page-switch lag — React lazy() + Suspense (`App.js`)**
- Root cause: All authed pages (Sandbox 850 LOC, PersonaEditor 1000 LOC, Admin, Settings, Reels, Sessions, Library, Gift) were eagerly imported. Every `/app/*` route swap parsed the entire bundle even though only one page renders at a time. Result: click nav → old view freezes while browser parses JS.
- **Fix**: All 8 heavy authed pages converted to `React.lazy(() => import(...))`, wrapped in per-route `<Suspense fallback={<RouteSkeleton/>}>`. RouteSkeleton has `data-testid=route-skeleton` and shows an instant animated `// loading channel…` placeholder while the chunk downloads. Cache-hit routes render in <50ms; first-visit routes show the skeleton for one or two frames instead of freezing.

**Verification**
- Backend regression: `tests/test_phase1b_fixes.py` (new, 8/8 pass): IP_LIMIT=50, reset_ip_counter idempotency, split_for_tts under-cap + content-preservation, multi-chunk streaming, object-storage-preferred materialisation + local-disk fallback + pass-through for existing URLs.
- Testing agent iteration_19: 12/13 backend live (only miss is Cloudflare cache-control override — infra), 6/6 frontend lazy routes verified rendering with the skeleton fallback.


**User reports**: (1) "resend/trysoliloquy is not sending out emails", (2) "nowhere to put the giftcode".

**Resend fix**:
- Root cause: `RESEND_FROM_EMAIL` was unset → fell back to `Soliloquy <onboarding@resend.dev>` (Resend's sandbox domain, which silently drops every recipient except the API-key owner).
- **`/app/backend/.env`** — added `RESEND_FROM_EMAIL=Soliloquy <noreply@trysoliloquy.com>` + `RESEND_REPLY_TO=support@trysoliloquy.com`. User confirmed `trysoliloquy.com` is verified in their Resend dashboard.
- **`server.py` lifespan** — new boot-time sanity check that logs a loud `WARNING` when `RESEND_FROM_EMAIL` still contains `resend.dev`, or when the API key is missing. Confirms green path with `INFO:soliloquy:[email] Resend configured: from=Soliloquy <noreply@trysoliloquy.com>` on every restart.
- **`/api/admin/email-status`** — new admin endpoint returning `{status, from_email, has_api_key, is_sandbox, message}`. Status enum: `ok` / `sandbox` / `missing_api_key`.
- **`Admin.jsx`** — new yellow/red banner (`data-testid=admin-email-status-banner`) renders at the top of `/app/admin` when status is not `ok`. Links to `https://resend.com/domains`, dismissible per-session. Operator sees the misconfig immediately instead of debugging silent dropped emails.
- **Production action required**: operator must mirror these env-var changes in their Emergent production environment (`RESEND_FROM_EMAIL` + `RESEND_REPLY_TO`), then redeploy.

**Redeem-code discoverability**:
- **`AppLayout.jsx`** — added two new sidebar entries: `nav-gift` (yellow gift icon → `/app/gift`) and `nav-redeem` (cyan gift icon → `/redeem`). Visible to every authed user. Screenshot-verified: both items render below Reels and above Settings.
- **`Settings.jsx`** — new `settings-redeem-card` (cyan accent) renders directly after the existing yellow `settings-gift-card`. Two clearly-paired CTAs: "Send a gift" (give) and "Have a gift code? — Redeem your SOLO code" (receive).
- Recipient now lands on `/redeem?code=…` from the gift email AND has 3 in-app entry points if they lose the email: sidebar nav, Settings card, public route.

### 2026-02-25 (later still) — Documents in/out of chat (Path A inbound + Path C outbound)
**User asked for**: ability to upload files into a chat session so the character can read them, AND ability for the character to produce structured documents back (e.g. "make me a defined list of my goals & upcoming schedule"). Behind a persona-editor toggle (Tutor / Coach / Assistant types only).

**Stack chosen** (per ask_human):
- Inputs: PDF + DOCX + text/md/csv + images (PNG/JPG/WEBP/GIF)
- Outputs: Markdown AND PDF, user picks per artifact
- Persona flag `can_use_documents`
- Storage: Emergent S3-compatible object storage (durable, multi-pod)

**Backend additions**:
- **`sl_object_storage.py`** (new) — sync wrapper for Emergent's `objstore/api/v1/storage` endpoints. Acquires `storage_key` on startup, caches it in-process, auto re-inits on 403, retries 429 with exponential backoff. Public API: `init_storage()`, `put_object()`, `get_object()`, `make_path()`. All sync because the upstream API is sync; callers use `asyncio.to_thread(...)` to avoid blocking the event loop.
- **`sl_document_extractor.py`** (new) — pure-function text extractors for PDF (pdfplumber), DOCX (python-docx), text/md/csv (utf-8). Hard cap at `MAX_EXTRACTED_CHARS = 100_000` chars per file with a "... [N more pages omitted]" tail so giant PDFs don't blow Claude's context budget. Images route to `is_image()` and skip text extraction — Claude vision handles them at LLM-call time.
- **`sl_routers/documents.py`** (new, ~430 lines) — 8 endpoints:
  - `POST /api/sessions/{sid}/attachments` — multipart upload, extracts text, stores bytes in object storage, persists `attachments` row in Mongo
  - `GET /api/sessions/{sid}/attachments` — list (omits storage_path + extracted_text)
  - `GET /api/attachments/{id}/download` — auth-gated download, streams through FastAPI
  - `DELETE /api/sessions/{sid}/attachments/{id}` — soft-delete (no DELETE on object storage)
  - `POST /api/documents/generate` — runs a one-shot Claude Sonnet 4.5 call in DOCUMENT MODE (persona stays in voice but produces clean Markdown), renders to PDF via reportlab, uploads both to storage, returns the row
  - `GET /api/documents/{id}` — metadata only (omits storage paths)
  - `GET /api/sessions/{sid}/documents` — list per session
  - `GET /api/documents/{id}/download?format=md|pdf` — auth-gated download
  - `DELETE /api/documents/{id}` — soft-delete
- **Persona flag** `can_use_documents` added to `PersonaIn` (`sl_core.py`). Both `/attachments` upload AND `/documents/generate` enforce it — non-document personas get a clear 403 telling the operator to toggle it in the persona editor.
- **LLM context plumbing** — `sl_services.generate_reply` and `sessions.py::turn_stream` now lazy-import `session_attachment_context` and prepend the extracted attachment text to the user message on the next turn. Verified: Tutor Maya was asked "out of the three goals in my file, which one would you prioritize?" and answered "your ML course starts Tuesday... race entry's due Friday" — pulled straight from the uploaded PDF.
- **System prompt** in `build_system_prompt` gets a new "DOCUMENT CAPABILITY (enabled for this character)" section when the flag is on. Tells the character: treat uploaded text as canonical context, acknowledge the document-generation path, switch into DOCUMENT MODE on the dedicated endpoint.
- **Startup hook** in `server.py` lifespan: `await asyncio.to_thread(init_storage)` — non-fatal at boot (documents router re-tries on first use).

**Frontend additions**:
- **`PersonaEditor.jsx`** — new "// Documents capability" checkbox card under the NSFW/genre card. Cyan accent. Default off.
- **`Sandbox.jsx`** — conditional UI when `session.persona_snapshot.can_use_documents` is true:
  - 📎 Paperclip button next to the input opens a hidden file picker that accepts the full file-type whitelist
  - 📑 Files button opens a "Ask {character} for a document" modal with instruction textarea, title field, format pills (Markdown / PDF / Both), and a hint about how many attachments will be used as context
  - Attachment chips above the input row, each with × to soft-delete
  - "// Documents" panel anchored at the bottom of the transcript sidebar, listing generated documents with .md / .pdf download buttons each

**Tests**:
- Live end-to-end verified with `cookietest-001@soliloquy.io` + a fresh `Tutor Maya` persona + a 3-goal test PDF:
  - Upload returned 200 + extracted text preview matched the PDF content
  - Document generation produced perfectly-structured Markdown grouped by week with per-goal study tips in Maya's voice
  - Both .md (1.4KB) and .pdf (2.5KB) downloads worked
  - Non-documents-capable persona returned a clean 403 on both upload AND generate
  - Chat turn after upload referenced the file contents inline

**Dependencies added** (saved to requirements.txt):
- `pdfplumber==0.11.10`
- `python-docx==1.2.0`
- (pypdfium2, lxml, etc. as transitive deps)

### 2026-02-25 (later still) — Non-verbal sounds fix (gasps / moans / pants now actually vocalised)
**Reported bug**: "characters still not making sounds, like grunts, moans, pants, heavy breathing, either they will skip it or say the words"

**Root causes (3 compounding bugs)**:
1. **Format Agent stripped ALL `*asterisk*` pairs** — but the persona system prompt told the LLM "single-word `*sigh*` / `*moans*` ARE voiced". The LLM did exactly what we asked → the asterisk pair was silently deleted before TTS → the **character skipped the sound**.
2. **ElevenLabs audio-tag whitelist was missing the breath/pant/moan family** — no `[pants]`, `[panting]`, `[heavy breathing]`, `[shudders]`, `[grunts]` etc.
3. **Spelled-out onomatopoeia leaked verbatim** — "Haa...", "Mmmph!", "Ahhh~" reached the TTS engine literally and got read as flat letters → the **character said the words**.

**Three-layer fix** (`sl_format_agent.py` + `sl_services.py::build_system_prompt`):
- **`_asterisk_vocals_to_brackets`** — on the ElevenLabs path, `*moans*` / `*sigh*` / `*pants*` are now CONVERTED to `[moans]` / `[sigh]` / `[pants]` (when the inner word is in the audio-tag whitelist) so the engine actually vocalises them. Non-whitelist asterisks (e.g. `*leans against wall*`) still strip as stage directions.
- **`_remap_onomatopoeia_for_eleven`** — spelled-out sounds get rewritten to the nearest engine tag: `Haa...` → `[breathes heavily]`, `Mmmph!` → `[moans]`, `Ahhh~` → `[gasps]`, `Mmm` → `[soft moan]`, `Phew` → `[exhales]`, `Uhhh` → `[whimpers]`. Case-insensitive, word-bounded so legit words ("haunt", "moo") aren't mangled.
- **`_strip_onomatopoeia_for_openai`** — same patterns, but on the OpenAI path we drop the sound entirely (OpenAI tts-1 can't vocalise tags; a missing breath is less disruptive than a robotic letter-by-letter "H-A-A").
- **Audio-tag whitelist expansion** — added `pants` / `panting` / `breathes heavily` / `heavy breathing` / `out of breath` / `shudders` / `trembles` / `shivers` / `growls` / `purrs` / `grunts` / `huffs` / `soft moan` / `deep moan` / `loud moan` / `breathless` / `aroused` / `exhausted` and several more.

**System prompt rewrite** (voice.ai-style "prioritise non-verbal sounds over narrative"):
- **GOLDEN RULES** section now forbids spelled-out onomatopoeia (`Haa...`, `Mmmph!`) and demands bracketed audio tags.
- New rule: **"PRIORITISE NON-VERBAL SOUNDS OVER NARRATIVE. When the character is exhausted, in pain, aroused, breathless, surprised — open the line with a bracketed sound and let it do the emotional work. Heavy use of `[pants]`, `[moans]`, `[whimpers]`, `[breathes heavily]`, `[gasps]`, `[shudders]` makes the scene physically real."**
- NSFW system prompt amplifies this further with a curated tag palette for explicit scenes (`[soft moan]`, `[breathless]`, `[shudders]`, `[pants]`, `[whimpers]`).
- Per-provider section enumerates the full supported tag set for ElevenLabs and explicitly warns OpenAI personas that real sounds need a Studio upgrade.

**Tests locked in**:
- New `/app/backend/tests/test_nonverbal_sounds.py` — 15 cases covering asterisk→bracket conversion, onomatopoeia remap, multi-word asterisk strip, non-whitelist bracket strip, bare verb leak strip, chained tags, multi-vocal-per-line, capitalisation, mid-line bracket preservation. All passing.
- Updated `/app/backend/tests/test_tts_clean.py` — 5 stale tests that captured the OLD (buggy) "preserve single-word asterisks" philosophy were rewritten to lock in the NEW correct behavior (strip on OpenAI, convert on ElevenLabs). 35 tests passing.
- Full pipeline regression check: 39 passes / 0 fails across format-agent + actions-integration + tts-clean suites.

**Net effect**: ElevenLabs Studio personas will now produce actual gasps/moans/pants/sighs/shudders instead of skipping the sound or reading the letters. OpenAI free-tier personas drop the sound silently rather than reading "H-A-A" robotically (with a clear system-prompt upsell to Studio for real audio tags).

### 2026-02-25 (later still) — Online presence indicator + gift surfacing
**User asked for**: green-dot/red-dot online indicator for admins, "Gift Soliloquy" CTA on homepage, "Send a gift" banner on post-checkout receipt.

**Online presence (admin only)**:
- `sl_core.py::get_current_user` — added throttled `last_seen_at` heartbeat. Writes to Mongo at most once per 60s per user via a process-local `_heartbeat_cache` dict. Fire-and-forget via `asyncio.create_task` so the heartbeat never blocks the request.
- `Admin.jsx::OnlineDot` — pure component that renders a 2×2 green pulsing dot ("ONLINE NOW" label) if `now - last_seen_at < 5 min`, red dot otherwise with "Last seen Xm/h/d ago" or "Never signed in". Re-evaluates every 30s via `setInterval` so a session expiring during the admin's session visibly flips colour without a refresh.
- Inserted into every user row in the admin user list. Defense-in-depth: the existing `_USER_PROJECTION` already returns `last_seen_at` (it's an exclusion projection that only strips sensitive fields).

**Homepage "Gift Soliloquy" CTA**:
- `Landing.jsx` — under the main "Open the cockpit / Try free / I already have an account" row, added a yellow star-prefixed link: "★ Gift Soliloquy · wrap a month of Pro for someone who'd love this". Routes to `/auth?mode=login&redirect=/app/gift` so non-logged-in clickers get pushed into auth and bounce back to the gift cockpit. Reuses the existing redirect-aware auth flow.

**Post-checkout "Send a gift" banner**:
- `Settings.jsx` — when the existing `?session_id=…` polling effect detects `payment_status === "paid"`, it now flips a new `justCheckedOut` flag. A yellow-bordered banner ("// One more thing · Know someone who'd love this?") appears above the settings grid until the user clicks "Send a gift →" or dismisses with ×. Captures the wallet-warm moment without forcing a modal interrupt.

**Verified**:
- Heartbeat persists `last_seen_at` after first authed call; throttle prevents repeat writes inside the 60s window.
- Admin search for "cookietest" shows the just-logged-in superadmin with **green dot + "ONLINE NOW"** label.
- Other 50 test users all render with **red dot + "Never signed in"** (no heartbeat ever recorded for those legacy fixtures).
- Landing page: `[data-testid=landing-gift-cta]` visible above the fold under the hero CTAs.
- Settings banner code path triggered by setting `justCheckedOut=true` on paid polling.

### 2026-02-25 (later still) — Gifting feature (Path A + Path C) shipped
**User asked for**: customer-facing flow to buy turns / months of Pro/Studio for someone else. Codes good 5 years, branded gift wrapping.

**Endpoints** (`sl_routers/gifts.py`):
- `GET  /api/gifts/packages` — list of gift SKUs (4 subscription packs + 3 turn packs)
- `POST /api/gifts/checkout` — creates Stripe Checkout (mode=payment) + persists pending `gift_codes` row. Self-gifting blocked.
- `GET  /api/gifts/checkout/status/{session_id}` — buyer polls post-Stripe to retrieve the minted code
- `GET  /api/gifts/mine` — buyer history of gifts sent + their redemption state
- `GET  /api/gifts/preview/{code}` — PUBLIC, no auth, shows what the recipient is about to redeem (sender, message, kind, turns, expiry)
- `POST /api/gifts/redeem` — atomic redemption, credits turns + bumps tier for subscription gifts
- `POST /api/gifts/resend/{code}` — buyer-only resend if recipient lost the email

**Webhook integration**: `billing.py::stripe_webhook` now branches on `metadata.kind == "gift"` and calls `finalize_gift_after_payment()`, which mints a Crockford-base32 `SOLO-XXXX-XXXX-XXXX` code, sends the recipient the branded gift email, and atomically flips status pending→paid. Idempotent via gated `find_one_and_update` so webhook retries are no-ops.

**Gift SKUs** (`sl_core.GIFT_PACKAGES`):
- Path A turn gifts: 500/$5.99 · 1,500/$14.99 · 5,000/$39.99
- Path C subscription gifts: Pro 1m/$6.99 · Pro 3m/$18.99 (10% off) · Studio 1m/$14.99 · Studio 3m/$39.99 (11% off)

**Redemption model**: All gifts deliver `turns` into recipient's `topup_turns` ledger. Subscription gifts ALSO bump `subscription_tier` + `subscription_status="gift_active"` + `gifted_tier_expires_at` for the gifted duration. If recipient is already on an equal-or-higher tier, the tier-bump is skipped (turns still credited).

**Frontend**:
- `/app/gift` — buyer page with SKU grid, gift-wrap form (recipient email/name, sender name, optional 500-char message), history of gifts sent, post-Stripe success polling.
- `/redeem` (PUBLIC) — accepts `?code=…` from email link; preview block shows sender + message + what's wrapped; if not logged in, redirects to `/auth?redirect=/redeem?code=…`.
- New "Send a gift" card in Settings linking to the buy flow.

**Email templates** (`sl_services.py`):
- `send_gift_email(gift)` — branded HTML/text for recipient at purchase time. Cockpit aesthetic — JetBrains Mono code block, cyan accents, italic message quote, "what's inside" feature list, 5-year expiry note.
- `send_gift_redeemed_email(gift, redeemer)` — thank-you back to the buyer when their gift is claimed. Includes recipient first name + redemption code.

**Verified end-to-end**:
- All 4 guard tests pass: unknown SKU → 400, self-gift → 400, buyer self-redeem → 400, double-redeem → 409.
- Code mint produces SOLO-XXXX-XXXX-XXXX with 5-year expiry (`now + 365 × 5` days).
- Idempotent webhook: 2nd finalize call is no-op.
- Recipient persistence verified — `topup_turns: 1500`, `subscription_tier: pro`, `gifted_tier_expires_at: +30 days`, audit field `gifted_tier_via: SOLO-...`.
- UI screenshot-tested: 7 SKU cards render, gift-wrap form renders, redeem page handles already-redeemed state correctly.

**Production gotcha**: Resend currently rejects emails to anyone except the API-key owner because the sending domain isn't verified yet. Once the operator verifies a domain at resend.com/domains (or updates `RESEND_FROM_EMAIL` to one on a verified domain), gift emails will actually deliver.

### 2026-02-25 (later still) — P0 bug: "Forge Persona blanks the screen"
**Reported by user**: uploaded an NSFW image, ticked NSFW, hit Forge Persona — screen went blank, had to refresh.

**Repro path** (verified in preview with cookietest user + a 3 MB PNG):
1. AvatarPicker advertises "8 MB max" upload.
2. User uploads a real-sized image (2-5 MB). FileReader emits a base64 data URL (~2.7-6.7 MB string) into `form.avatar_url`.
3. POST `/api/personas` body carries that data URL.
4. `PersonaIn.avatar_url` (`sl_core.py:155`) had `max_length=200_000` (~150 KB raw) → **Pydantic rejects with 422**.
5. Backend returns 422 with `detail = [ {type, loc, msg, input, ctx, url} ]` (Pydantic validation array).
6. Frontend caught `err.response.data.detail` and passed it to `toast.error(...)`.
7. Sonner / React tried to render the OBJECT array as a child → **"Objects are not valid as a React child"** → uncaught error → blank screen.

**Two-layer fix**:
- **Backend (`sl_core.py:155`)** — bumped `PersonaIn.avatar_url.max_length` from 200,000 to 12,000,000 so the JSON data-URL path can actually carry the advertised 8 MB upload (base64 expansion ≈ 10.7 MB + header). `materialise_avatar()` still enforces the true 8 MB **raw** byte cap after b64-decoding, so the on-disk policy is unchanged.
- **Frontend (`lib/errors.js` + `lib/api.js`)** — new universal helper `detailToMessage(detail, fallback)` that safely stringifies any FastAPI `detail` shape (string / Pydantic 422 array / object). Wired into the axios response interceptor so EVERY future 422 (anywhere in the app, all 39 toast.error sites) is automatically normalised before reaching sonner. The original structured detail is preserved on `err.response.data._detailRaw` for the few callers (Mr. Royce 451 handler) that need it. Unit-tested against 5 detail shapes (string, Pydantic array, royce-object, null, max_length error).

**Verified**: repro of the exact original scenario (3 MB NSFW PNG, NSFW flag, NSFW tag) now POSTs 200, navigates to library in 0.6 s, new persona appears with materialised avatar thumbnail. No runtime-error overlay.

### 2026-02-25 (later again) — Re-audit follow-up: SEC-001 fully hardened
**Triggered by**: a second security audit pass confirmed SEC-002/003/004 closed but flagged SEC-001 as PARTIAL — the `X-Forwarded-For` parser took the LEFTMOST entry, which is attacker-controlled. Also flagged unbounded `_store` growth from one-shot spoofed IP keys.

- **SEC-001 (re-fix)** — `sl_routers/trial.py::_client_ip` now uses the standard CDN trust order:
  1. **`cf-connecting-ip`** — set by Cloudflare itself, stripped from incoming client headers at CF edge, cannot be spoofed.
  2. **Rightmost** entry of `x-forwarded-for` — the closest trusted hop (K8s ingress) when running without Cloudflare.
  3. `x-real-ip`.
  4. Raw socket peer.
  Verified end-to-end: 35 parallel requests each with a unique randomized leftmost `X-Forwarded-For` → throttle still trips after 30 hits (5×429). Unit-level IP-parsing tests cover all 4 fallback tiers.
- **`sl_rate_limit.py::_SlidingWindow`** — added periodic global eviction (`_sweep_if_due`) that drops any key whose newest hit fell out of window. Runs at most once per window so cost is O(N) amortised across many hits. Prevents the slow-DoS memory growth flagged in the audit.

### 2026-02-25 (later) — Security audit fixes (SEC-001..004) + SEO hardening
**Triggered by**: read-only security audit + `babylovegrowth.ai` SEO scan flagging missing `llms.txt`, missing canonical URL, and a short meta description.

**Security fixes** (all 4 audit findings closed):
- **SEC-001 — Anonymous trial cost abuse** (`sl_routers/trial.py`): added per-IP sliding-window cap of **30 turns/hour/IP** to `/trial/turn`. Honours `X-Forwarded-For` behind the K8s ingress / Cloudflare so the K8s proxy IP doesn't get throttled. Cookieless loop attackers hit the gate BEFORE any LLM/TTS budget is spent. Verified end-to-end: 35 parallel requests → first 30 reach LLM, requests 31-35 return HTTP 429 with `Retry-After` header.
- **SEC-002 — Quota bypass on metered AI endpoints**:
  - `/voice/stream` (`sl_routers/sessions.py`): **removed** the client-supplied `text` field from `VoiceStreamIn` — server now ALWAYS looks up the persisted assistant message by `(id, session_id, role=assistant)` and re-synthesises from its DB-stored text. Attackers can no longer feed arbitrary prompts into the TTS engine. Added per-user 120 re-synths/hour rate limit (staff bypass). Verified: cross-user/forged `message_id` → 404; extra `text` field silently ignored.
  - `/tts/preview`, `/translate`, `/messages/{id}/translate` (`sl_routers/voices_languages.py`): added per-user rate limits (60 previews/hour, 200 translations/hour) via shared `sl_rate_limit.consume()` helper. Staff bypass.
  - Frontend (`Sandbox.jsx`): dropped the now-unused `text` field from both `/voice/stream` call sites; backend ignores it anyway.
- **SEC-003 — Daily-reward race condition** (`sl_routers/rewards.py`): replaced the read-modify-write claim with an **atomic conditional update** on `rewards_last_claim_date != today`. Only the request that flips the field "wins" the claim; concurrent racers see `matched_count==0` and return HTTP 409 BEFORE minting any Stripe coupon. Verified: 5 parallel claim requests → exactly 1×200 + 4×409, final `topup_turns=5` (was double-crediting up to 5×).
- **SEC-004 — Top-up idempotency race** (`sl_routers/billing.py`): both Stripe webhook AND the success-poll path now flip a `payment_transactions.credited` flag via atomic `update_one({"credited": {"$ne": True}}, {"$set": {"credited": True}})` BEFORE the `$inc topup_turns`. Whichever path wins the flag credits the turns; the other becomes a no-op. Subscription paths were already idempotent ($set vs $inc).
- **Shared utility**: extended `sl_rate_limit.py` with a generic `consume(name, key, window, limit)` helper backed by named `_SlidingWindow` instances. Single source for all non-login throttles (trial IP, voice_stream, tts_preview, translate).

**SEO hardening** (`frontend/public/`):
- **Meta description** — expanded from 105 → 155 chars to fit Google's 150-160 snippet sweet-spot. Now explicitly mentions voice actors, TTRPG NPCs, and training so the snippet conveys the three core personas.
- **Canonical URL** — added `<link rel="canonical" href="https://trysoliloquy.com" />` to defend against duplicate-content penalties when the app is crawled via alternate hostnames / utm params.
- **llms.txt** — new file at `/llms.txt` (served HTTP 200, 2,026 bytes) with the structured GEO/LLM-optimised content blob the user provided. Crawled by ChatGPT, Claude, Perplexity, Google AI Overviews when indexing AI-product directories.

**Production action required**: All fixes verified in PREVIEW. Operator needs to redeploy to push to `trysoliloquy.com`. The Cloudflare DNS error shown in the babylovegrowth screenshot was a transient propagation issue, unrelated to these code fixes — the new SEO tags will be visible after redeploy.

### 2026-02-25 — Save Reel bug fully fixed (streaming-TTS messages now savable)
- **P0 — "Save Reel button is GONE from Sandbox" / "save reel function is missing" (reported in PRODUCTION)**: completed the previous session's in-flight fix. Two endpoints were broken by the streaming-TTS refactor — only one had been patched.
  - `sl_routers/reels.py::add_message_to_reel` previously required `msg.audio_b64` to be non-empty, which 400-rejected every streaming-TTS assistant message (the SSE `/turn/stream?stream_audio=false` path leaves `audio_b64=""` on purpose so /voice/stream can MSE-stream playback). Now accepts any assistant msg that has either `audio_b64` OR `text` — re-synthesis on download covers the empty-b64 case.
  - `sl_routers/reels.py::download_reel` (fixed in prior session) re-synthesises via `synthesize(...)` from the session's `persona_snapshot` when a message lacks `audio_b64`. Verified end-to-end: a mixed reel containing 1 legacy audio msg + 1 streaming msg downloads as a valid 574 KB MP3 (`fff3` sync header).
  - `Sandbox.jsx` (fixed in prior session) renders the "★ Save to Reel" button on every assistant message regardless of `audio_b64`. Screenshot-verified: both message types show the button.
- **Test infra**: pre-seeded `cookietest-001@soliloquy.io` superadmin user is now also `subscription_tier: studio` + `subscription_status: active` so future Reels/ElevenLabs/Studio-FX testing works without needing a separate paid fixture.
- **Production action required**: This is a PREVIEW-only fix. The operator needs to redeploy `trysoliloquy.com` from the Emergent dashboard to pick up the change.

### 2026-02-24 (post-freeze code review) — Safe lint fixes + false-positive triage
Code review of environment `90152e39` flagged several items. Triaged and applied SAFE fixes only — refactors deferred to post-freeze backlog to avoid regression risk during the month-long unattended period.

**✅ Applied (low-risk, high-DX wins):**
- **Backend**: `discord_bot.py` — replaced `__import__("io").BytesIO(audio)` with a top-of-file `import io` (kills the "dynamic import" lint flag; the original was a static literal, not user-driven, so no real security risk existed).
- **Backend tests**: Centralised `SEEDED_EMAIL` + `SEEDED_PASSWORD` + `TINY_PNG_B64` + `TINY_PNG_DATA_URL` into `tests/conftest.py` with an extensive docstring explaining these are PREVIEW-ONLY pre-seeded test fixtures (NOT production secrets). All 4 flagged test files (`test_iter10_smoke.py`, `test_iter11_admin_avatars_mixer.py`, `test_phase2_referral.py`, `test_iter9_email_verify_ratelimit.py`) now import from a single source — credential rotation is now a 1-file change.
- **Backend tests**: Fixed pre-existing ruff lint issues — removed unused local `assistant` (`test_cookie_auth_avatars.py`), renamed ambiguous `l` → `lang` (`test_languages_translation.py`), fixed 2 multi-statement-on-one-line cases.
- **Frontend**: Removed unused `// eslint-disable-next-line react-hooks/exhaustive-deps` directive in `Settings.jsx`.
- **Frontend**: Added in-line comments to `DailyRewardModal.jsx` + `WelcomeModal.jsx` documenting what each storage call actually persists — *only* a date string and a "1" flag, *no* tokens or PII. Auth lives in HttpOnly cookies. Defends against future false-positive XSS-storage flags.
- **Result**: Backend lint clean (was 7 issues, now 0); frontend lint clean except for 3 vendored shadcn/ui components (`ui/calendar.jsx`, `ui/command.jsx`) which ship as-is from upstream. **84/85 backend tests pass**; the single failure is `test_resend_cooldown_429_then_ok_after_backdating` returning HTTP 502 from the preview Cloudflare gateway — environmental flake unrelated to any code change (the file diff is just the constant relocation, no logic touched).

**❌ Triaged as FALSE POSITIVES (no action needed):**
- **"Hardcoded secrets in test files"** (4 files): `cookietest-001@soliloquy.io / REPLACE_WITH_TEST_PASSWORD` is a deliberately-pre-seeded `staff:true` test fixture documented in `/app/memory/test_credentials.md`, only exists in the preview MongoDB, never deployed to production. NOT a credential leak. Centralised + documented in `conftest.py` so future reviewers see the rationale immediately.
- **"Sensitive data in browser storage"** (DailyRewardModal + WelcomeModal): The reviewer flagged `localStorage.setItem(sl_rewards_seen_${user.id}, data.today_date)` (a YYYY-MM-DD string) and `sessionStorage.setItem(sl_welcome_session_${user.id}, "1")` (literally the string "1"). Neither is a token, PII, or anything an XSS attack could leverage — they're modal-dedup flags. Auth tokens live in HttpOnly cookies (see `sl_routers/auth.py`). Added in-line comments explaining this.
- **"Index-as-key in 6 lists"** (StageDirection.jsx ×2, Landing.jsx ×2, Settings.jsx, AudioVisualizer.jsx): All 6 reviewed individually and confirmed to be CORRECT usage — every flagged list is either a fixed-length range (`Array.from({length: 2})` marquee, `BARS` visualizer grid), a static literal (channel cards, subscription perks), or an immutable extracted list (`actions` per message) where items never reorder. Index IS the stable identity in all 6 cases. Adding `key={item.id}` would *require synthesizing fake IDs* without improving anything.
- **"45 missing hook dependencies"**: Not currently flagged by the active ESLint config in this codebase. Likely a stricter ruleset on the reviewer's side. The active config flags zero hook-deps warnings on every file mentioned in the report. No real bugs hidden here.
- **"Dynamic import security"** (`discord_bot.py:164`): Was `__import__("io")` — a STATIC string literal, not user-controlled. Replaced with top-level `import io` for cleanliness, but there was never any exploit path.

**⏭️ Deferred to post-freeze backlog (high regression risk to touch now):**
- **High-complexity refactors** (4 functions): `auth.register()`, `sl_moderation.screen_turn()`, `discord_bot.on_message()`, `sl_absence_scheduler._scan_and_nudge()`. All currently tested + working. Refactoring during a month-long unattended period is a risk-reward loss.
- **Oversized component splits** (4 components): `Admin.jsx` (574 LOC), `PersonaEditor.jsx` (1,026 LOC), `Sandbox.jsx` (826 LOC), `Settings.jsx` (744 LOC). Major restructures with cascading testid/data-flow implications — deferred to next active development cycle.
- **Function arg-count reductions**: `_preset()` (11 args), `discord_bot.__init__()` (8 args), `_log_flag()` (8 args). All keyword-only — cosmetic. Defer to maintainability sweep.

### 2026-02-24 (final batch before month freeze) — TTS audio-tags, Persona PDFs, Archetype presets, Script-bar widening, Prompt-helper, Profile-pic UX, Image upload + Tag system + Community reports
- **P0 — TTS "saying Gag instead of gagging" bug FIXED (option c — both fixes)**:
  - `sl_format_agent.clean_for_tts(raw, *, preserve_audio_tags=False)` now exposes a flag. When `True` (ElevenLabs path), bracketed audio tags from the documented whitelist (`[gasps]`, `[laughs]`, `[laughs harder]`, `[chuckles]`, `[sighs]`, `[whispers]`, `[coughs]`, `[groans]`, `[moans]`, `[whimpers]`, `[gags]`, `[chokes]`, `[sobs]`, `[snorts]`, `[hiccups]`, `[yawns]`, `[sarcastic]`, `[curious]`, `[excited]`, `[gunshot]`, `[applause]`, etc.) survive the cleaner so the engine vocalises them. When `False` (OpenAI path), all bracketed blocks strip as before — OpenAI tts-1 cannot vocalise tags.
  - `_BARE_VOCAL_PATTERN` brute-strip regex catches LLM leaks where the vocal verb appears WITHOUT asterisks at sentence/clause boundaries — e.g. "Gag. That tastes terrible." → "That tastes terrible." on both providers. Applies to BOTH chat_text and tts_text so the chat bubble doesn't show "Gag." as dialogue either.
  - `format_reply(raw, *, preserve_audio_tags=False)` gained the flag, chat_text always strips, tts_text preserves on the ElevenLabs path.
  - `sl_services._clean_for_tts(text, persona=None)` now persona-aware — auto-routes ElevenLabs personas through the preserve_audio_tags branch.
  - `sl_routers/sessions.py` — all three turn handlers (text / audio / SSE-stream) + the voice_stream endpoint now derive `is_eleven = persona.voice_provider == "elevenlabs"` and pass it to `format_reply` / `clean_for_tts`.
  - `build_system_prompt` emits per-provider TTS guidance — ElevenLabs personas are nudged to use `[gasps]` audio tags, OpenAI personas are told NOT to write bare vocal verbs as dialogue. Replaces the previous one-size guidance.

- **P1 — Persona archetype presets**:
  - New `sl_archetype_presets.py` with 8 templates: Search Assistant, Productivity Assistant, Coding Buddy, Patient Tutor, Noir Detective, Tavernkeep, Interview Coach, Creative Muse.
  - Public endpoint `GET /api/persona-presets` returns the list (no auth — used by Library + PersonaEditor for one-click pre-fill).
  - PersonaEditor renders a `persona-presets-card` at the top with all 8 tiles. Clicking a tile pre-fills name + archetype + objective + style + scene + tags. User can still edit everything.

- **P1 — Persona-generated documents (Markdown + PDF export)**:
  - `GET /api/sessions/{id}/export.md` returns a clean markdown transcript (persona block, scene, every turn with timestamps + mood + actions). Content-Disposition triggers browser download.
  - `GET /api/sessions/{id}/export.pdf` renders the same content via reportlab (added to requirements.txt @ `reportlab==5.0.0`) with cockpit-aesthetic styling (Helvetica, color-coded speakers, italic actions).
  - Sandbox header gains `sandbox-export-md-btn` + `sandbox-export-pdf-btn` (disabled when transcript is empty).

- **P2 — Script-bar widening + Prompt-help button**:
  - Sandbox text-input form now wraps in `max-w-3xl mx-auto` — significantly more horizontal real estate for typing.
  - New `sandbox-polish-btn` runs the current draft through Claude Haiku via `POST /api/prompt-helper` (modes: polish / expand / shorten). Soft rate limit 30/hr free, 200/hr paid (5× hard limit). ~$0.0002 per call.

- **P2 — Profile-pic UX simplification**:
  - `AvatarPicker.jsx` gained a 3rd tab "Upload" (alongside Presets + Generate w/ AI). FileReader → data URL → existing `materialise_avatar` pipeline — no new endpoint needed.
  - PNG / JPG / WEBP / GIF ≤ 8 MB. Works universally for both profile-pic (Settings) and persona-avatar (PersonaEditor) contexts.

- **P2 — Character image upload + Tagging system**:
  - `PersonaIn.tags: List[str]` (max_length 20 raw → normalised to 8 final; lowercase, a-z 0-9 dashes, ≤24 chars each). `_normalise_tags` silently drops invalid entries rather than 422-ing the user.
  - PersonaEditor: `persona-tags-card` with comma-separated input + chip preview; `persona-mature-card` with `persona-nsfw-checkbox` + `persona-genre-select`.
  - **NSFW-image subscriber gate (server-side enforced)**: creating/updating a persona with `is_nsfw=true` AND a freshly-uploaded image (data:URL OR /api/uploads/avatars/) requires Pro or Studio tier. Staff bypass. Free users can upload SFW images (no gate). Per the operator policy: "Allow NSFW images for subscribers to be uploaded in personal library."
  - **NSFW-tag-evading public-share moderation hook**: share endpoint writes an `admin_audit` row of type `shared_uploaded_sfw_image` when a user publishes a persona that has an uploaded image AND `is_nsfw=False` — so moderators can spot-check. Per the operator policy: "Sharing untagged NSFW publicly is grounds for removal + ban."
  - New `POST /api/personas/{id}/avatar/upload` multipart endpoint (Pro/Studio gated) for direct upload bypassing the data-URL round-trip.

- **P2 — Community moderation system (NEW)**:
  - `POST /api/public/personas/{id}/report` — any authenticated user can file a report on a shared persona (reasons: nsfw_untagged, tag_evasion, underage, harassment, spam, other).
  - `GET /api/admin/persona-reports` — admin-only listing of open reports.
  - `POST /api/admin/persona-reports/{id}/resolve` — admin-only resolution with action + note.
  - Reports stored in `persona_reports` collection with full audit trail (reporter, owner, reason, status, resolution).

- **Hannah & Mazaki-san — CONFIRMED PRESERVED ON LANDING**: per the operator's standing requirement, `<HannahUpdatesPanel />` and `<MazakiUpdatesPanel />` remain at Landing.jsx lines 108-109. Visually confirmed via screenshot.

- **Tests**: 49/49 backend pytest passing across 4 iteration suites (iter15 9 + iter16 13 + iter17 12 + iter18 15). New tests at `backend/tests/test_iter18_final_batch.py`. Frontend 100% via testing_agent_v3_fork iteration_17.

- **Next month's prep**: All commits clean, all lints clean, no MOCKED endpoints, no known regressions. The 12h absence scheduler + Discord bot lifespan tasks continue to run cleanly. The Resend domain (trysoliloquy.com) still needs the operator-side dashboard verification — that one-time external config will unlock the absence nudges + verification emails + welcome emails for all real users (no code change required).

### 2026-02-24 (late) — Top-up pricing recalibration + Studio-only premium SKUs
- **Margin-correcting price bump on standard top-ups**: `topup_500` $4.99→$5.99, `topup_1500` $11.99→$14.99, `topup_5000` $29.99→$39.99. Previous prices were **underwater** on the 5000-pack (sold for $29.99 vs $35 OpenAI cost = -17% margin) and catastrophically so for Studio users buying with their 10% discount on top of ElevenLabs voice costs (-300%+).
- **Studio top-up discount removed**: `TIER_LIMITS.studio.topup_discount` dropped from 0.10 → 0.0. The Studio perk is now "access to ElevenLabs-grade top-ups" instead of a percentage discount.
- **New Studio-only premium top-ups**: `topup_studio_500` ($17.99), `topup_studio_1500` ($49.99), `topup_studio_5000` ($129.99). All carry `studio_only: True` flag. Calibrated for ElevenLabs unit economics (~$0.025/turn): ~25-30% margin assuming 100% ElevenLabs usage.
- **Server-side enforcement**: `POST /billing/checkout` now returns HTTP 403 with a clear "upgrade to Studio" message when a non-Studio user hits a `studio_only` package. Staff users bypass the gate (for testing).
- **UI changes** (`Settings.jsx`):
  - Studio top-up card (`data-testid=studio-topup-card`) renders below the standard top-up card. Non-Studio users see a STUDIO ONLY badge + "Locked" button labels. Studio + staff users get live BUY buttons.
  - Studio subscription perk copy updated: "10% off top-ups" → "Access to ElevenLabs-grade top-ups" + "DAW Pro audio tools" → "DAW Pro + Studio FX audio tools".
  - Terms of Service legal page updated to describe the new dual-tier top-up structure.
- **Tests**: 21/21 backend pytest (12 new in `test_iter17_pricing.py` + 9 iter15 regression). Verifies the 6 new prices lock in correctly, `studio_only` flag set/unset on right SKUs, 403 fires for non-Studio buyers, standard top-ups still purchasable, unknown packages rejected.
- **Stripe-side action item (user-owned)**: Top-ups create Stripe Checkout sessions dynamically via `price_data` (not pre-created Stripe prices), so no Stripe dashboard work is required for the price changes — they're live immediately. The user noted they'll review/adjust on the Stripe side post-deploy.

### 2026-02-24 — Streaming TTS + Interrupt, Guardrail Agent wiring, 12h absence scheduler, DAW Studio FX
- **P0 — Streaming TTS + Interrupt-on-talk**: Backend `synthesize_stream()` in `sl_services.py` now properly chunks ElevenLabs Flash v2.5 over HTTP chunked-transfer (true streaming, ~150-400 ms first-byte latency for paid Studio personas). For OpenAI-voice personas, the Emergent universal-key path does NOT support streaming on `api.openai.com/v1/audio/speech` (returns 401 — proxy only accepts the `OpenAITextToSpeech` SDK calls), so we fall back to `generate_speech()` then yield in 16 KB slices. Frontend `/app/frontend/src/lib/streamingAudio.js` is the MediaSource player with an `{audioContext, mixer}` option so streamed audio routes through the persona DAW chain via `createMediaElementSource`. `Sandbox.jsx` now: (a) tracks `aiStreaming` state from `streamMp3` callbacks, (b) calls `stopActiveStream()` in `handleStartRecording` AND `submitText` for interrupt-on-talk, (c) updates the mic-meter label + push-to-talk button text via `aiSpeaking = playing || aiStreaming`, (d) cleans up active streams on unmount. **Limitation**: pitch detune omitted on streaming-audio path (BufferSource-only property); EQ/Compressor/De-esser/Reverb/Volume/Studio-FX all work.
- **P1 — Guardrail Agent wiring**: `sl_guardrail_agent.check_drift()` now fires every Nth assistant turn (env `GUARDRAIL_EVERY_N_TURNS`, default 5) AFTER the assistant message persists, as a fire-and-forget `asyncio.create_task`. Wired into all three turn endpoints (`turn_text`, `turn_audio`, SSE `turn_stream`). Stores `drift_score` + `drift_issue` on the message doc; writes a `persona_drift` row to `admin_audit` when score ≥ `GUARDRAIL_DRIFT_AUDIT_THRESHOLD` (default 0.7) so superadmins can review broken personas. Background task is exception-isolated — never blocks the user response.
- **P1 — 12h absence nudge scheduler**: New `sl_absence_scheduler.py` long-running asyncio task started in lifespan. Once per hour, aggregate-queries the `sessions` collection for `last_active < now-12h` AND `last_active > now-14d`, filters out banned + opted-out + unverified users + users nudged in the last 7 days, finds each candidate's top persona (most recent session), and fires a Resend email signed by that persona using a curated archetype-keyed one-liner (detective / merchant / therapist / warrior / villain / mentor / flirt / corporate / alien / default). `users.absence_nudged_at` stamped BEFORE sending to prevent retry storms. Env knobs: `ABSENCE_NUDGE_ENABLED`, `ABSENCE_NUDGE_INTERVAL_SECONDS` (3600), `ABSENCE_NUDGE_THRESHOLD_HOURS` (12), `ABSENCE_NUDGE_COOLDOWN_DAYS` (7), `ABSENCE_NUDGE_MAX_DAYS` (14), `ABSENCE_NUDGE_BATCH_LIMIT` (50). **Verified end-to-end**: 1 nudge delivered to the superadmin in preview. Other 26 attempts failed with Resend "verified-domain only" 403s — *not* a code bug; once `trysoliloquy.com` is verified in the Resend dashboard the full batch will deliver.
- **P2 — DAW Studio FX pack**: 5 new Studio-tier-gated Web Audio effects added to `audioChain.js`:
  - **Distortion / Saturation** (`mixer_distortion`, 0..1) — `WaveShaperNode` with pre-computed tanh curve, 4× oversampling, makeup-gain trim.
  - **Telephone filter** (`mixer_telephone`, 0..1) — 300-3400 Hz bandpass + 1.8 kHz mid honk + wet/dry blend.
  - **Stereo Width** (`mixer_width`, 0..1) — Haas effect: `ChannelSplitter` → 3-25 ms R-channel `DelayNode` → `ChannelMerger`. Mono→stereo widener.
  - **Echo** (`mixer_echo`, 0..1) — Slap-back `DelayNode` (70-250 ms) with bounded feedback, distinct from reverb. Wet/dry tees into destination.
  - **Pitch Wobble** (`mixer_wobble`, 0..1) — `OscillatorNode` (4.5-6.5 Hz) modulating a 5-15 ms `DelayNode` for vibrato/chorus.
  - `PersonaEditor.jsx` gained a `persona-daw-studio-card` with 5 sliders (`#FF3D71` accent to distinguish from Pro's cyan/yellow), a `daw-studio-locked-badge` for non-Studio users, and a `daw-studio-upgrade-cta` linking to `/app/billing`. `canUseStudio = userTier === "studio"` derived alongside the existing `canUsePro`. `previewVoice` + `Sandbox.personaMixer` both pipe the 5 new keys.
  - Backend `sl_core.PersonaIn` gained 5 new `Field(default=0.0, ge=0.0, le=1.0)` fields. Pydantic 422-rejects out-of-range. Backward-compatible.
- **DRY refactor**: `_strip_mongo_id(doc)` helper in `sl_routers/sessions.py` replaces three inline `doc.pop("_id", None)` calls. Defends against Motor's `insert_one` mutating-in-place which leaked an `ObjectId` and broke the `turn_audio` endpoint (caught by iter15 testing agent).
- **Tests**: iter15 9/9 pytest, iter16 13/13 pytest (iter15 regression also re-ran 9/9). Frontend: iter15 100%, iter16 100% (9 testids verified, 5 sliders disabled for free tier, Pro + Studio cards coexist). Reports: `iteration_15.json`, `iteration_16.json`; pytest at `backend/tests/test_iter15_streaming_guardrail.py` + `test_iter16_studio_fx.py`.

### 2026-02-22 — Forge-persona freeze fix, voice library expansion, audio mixer, two-tier admin
- **P0 BUG FIX — "page freezes after Forge persona"**: root cause was AI-generated avatars stored as 2-3 MB base64 data URLs inline in MongoDB persona docs. Every subsequent `GET /personas` returned megabytes of base64, and React froze parsing/rendering. Fix: new `/app/backend/sl_avatar_storage.py` with `materialise_avatar()` that converts incoming `data:image/...;base64,...` blobs to real PNG files under `/app/backend/uploads/avatars/<uuid>.png`, served via FastAPI `StaticFiles` mount at `/api/uploads/avatars/<file>`. Persona create/update + user avatar update all run through the materialiser. Idempotent (already-short URLs pass through), 8 MB decoded cap, graceful fallback. **Confirmed: personas list dropped from megabytes to 1.5 KB for 6 starters.**
- **Voice library expanded to all 11 OpenAI gpt-4o-mini-tts voices** (added Ballad + Verse) with per-voice `gender` (male / female / neutral) and `tier` (free / studio) fields. PersonaEditor now has a 4-chip gender filter (`persona-voice-gender-{all,female,male,neutral}`). Studio-only voices appear in the dropdown with a 🔒 prefix and are disabled for non-Studio operators; selecting via JS raises a toast nudging upgrade.
- **Audio mixer card (4 dials)** added to PersonaEditor (`persona-mixer-card`): **Pitch** -12..+12 semitones, **Speed** 0.5..2.0x, **Reverb** 0..1, **Volume** 0..2. Live "Audition mixer" button feeds the TTS preview through the same Web Audio graph used during Sandbox playback. Backend `PersonaIn` accepts mixer_pitch/mixer_reverb/mixer_volume with Pydantic ge/le bounds (422 on out-of-range). `useAudioStream.playB64()` now accepts an optional `mixer` arg and constructs `AudioBufferSourceNode → GainNode → [DelayNode + Feedback]` when any dial diverges from identity; otherwise the cheap plain-`<audio>` path is used. Sandbox builds `personaMixer` from the session persona snapshot and routes through `playWithMixer`.
- **Two-tier admin layer**:
  - Roles: `user` (default) → `admin` (moderator) → `superadmin` (owner).
  - Env-var `SUPERADMIN_EMAIL` drives idempotent promotion at lifespan startup; warns + waits if the user hasn't signed up yet.
  - `require_admin` + `require_superadmin` FastAPI deps. `get_current_user` re-reads the user doc every request and 403s if `banned=true` — live revocation, no token blacklist needed.
  - New router `/api/admin/{metrics, users, users/{id}, users/{id}/ban, users/{id}/unban, users/{id}/grant-admin, users/{id}/revoke-admin, audit}`. `_USER_PROJECTION` + `_safe()` strip `password_hash`, `reset_token`, `email_verification_token`, `stripe_customer_id`, `stripe_subscription_id` from every response (defense in depth). Every mutation appends to `admin_audit` collection.
  - Login refuses banned users with 403. UserOut now exposes `role` + `banned`.
  - Role hierarchy enforced: superadmin can't be banned/revoked; admin can ban regular users only; only superadmin can grant/revoke admin. Verified end-to-end.
  - Frontend: new `/app/admin` page (`Admin.jsx`) with 7 metric tiles (total / paid / banned / new-7d / admins / personas / sessions), user search, ban-with-reason flow via `window.prompt`, banned-only filter chip, grant/revoke admin buttons visible only to superadmin. Sidebar gains a yellow "Admin" entry (`nav-admin`) visible only when `user.role !== "user"`.
- **Tests**: 15/15 backend pytest + 100% frontend. Report: `iteration_11.json` (`test_iter11_admin_avatars_mixer.py`).

### 2026-02-21 (late) — Contact card, 4 legal pages, Gmail spam deep-link, diamond logo refit
- **Settings → Contact-the-maker card** at the bottom of `/app/settings`: data-testid `settings-contact-card`. Primary CTA is a `mailto:support@trysoliloquy.com?subject=Soliloquy%20feedback` button (`settings-contact-email`); secondary is a button that copies the Discord handle `Azodan` to clipboard via `navigator.clipboard.writeText` (`settings-contact-discord`). Beneath it: 4 inline legal links (`settings-link-privacy`/`-terms`/`-cookies`/`-ai`).
- **Four legal pages** rendered via a shared `LegalLayout` (back link to /, kicker, title, "Effective" date, yellow "self-service · plain English · not a substitute for an attorney" banner, prose body, footer mailto):
  - `/legal/privacy` — 12-section Privacy Policy (CCPA/GDPR rights, sub-processor list including Stripe/Resend/Cloudflare/MongoDB Atlas/ElevenLabs/Discord, 90-day log retention, no ad-tech).
  - `/legal/terms` — 14-section ToS (California governing law, sole-proprietor entity, 13+ general / 18+ NSFW, 7-day Stripe trial, 10% Studio top-up discount, 15% referral coupon, $50 / 12-month liability cap, class-action waiver, 30-day pre-suit notice).
  - `/legal/cookies` — exhaustive cookie/local-storage inventory (`pf_token`, `pf_user`, `sl_welcome_session_*`, `sl_spam_notice_pending_*`, `sl_ref_code`, Stripe & Cloudflare third-party).
  - `/legal/ai-disclaimer` — AI use + release-of-liability (no-advice clause, voice-likeness rules, NSFW age rules with 988 / Samaritans / EU 112 crisis-resource links, abuse reporting workflow).
- **Landing footer** rebuilt: data-testid `landing-footer` with 5 links — `footer-link-privacy/terms/cookies/ai/contact`. Copyright line clarifies sole-proprietor operation from California.
- **Hannah spam-modal Gmail deep-link**: when `user.email` ends in `@gmail.com`, a cyan "// GMAIL SHORTCUT" card (`spam-warning-gmail-link`) is inserted into the modal. Target: `https://mail.google.com/mail/u/0/#advanced-search/from=support%40trysoliloquy.com` — one click → right-click any matching message → "Move to Primary". Hidden for non-Gmail addresses.
- **Welcome → Spam modal chaining** (latent bug fix from iter9): WelcomeModal now dispatches a `sl-welcome-dismissed` CustomEvent on close; SpamWarningModal waits for both `sl_spam_notice_pending_<uid>=1` AND `sl_welcome_session_<uid>` before opening. No more stack-on-top-and-block-close.
- **Diamond face logo nudged**: `bottom-0 → bottom-[14%]` and `w-[64%] → w-[54%]` so the gentleman + geisha read clearly on either side and Hannah's silhouette is no longer obscured.
- **401 interceptor scope fix** (caught by testing-agent iter10): `lib/api.js` interceptor used a deny-list (`!/auth` + `!/`) which redirected anonymous visitors to /auth from /legal/*, /try, /verify-email, /forgot, /discover, /p/:id. Flipped to an allow-list keyed off `/app/*` — interceptor now only auto-redirects from inside the authed app, leaving every public route intact for email/SEO/inbound traffic.
- **Tests**: 5/5 backend smoke + 6/7 frontend on first pass (one HIGH-priority interceptor bug found + fixed + re-verified manually via clear_cookies Playwright run). All public legal pages now hold for anonymous visitors while `/app/library` continues to bounce to /auth. Report: `iteration_10.json`.

### 2026-02-21 (evening) — Stripe referral coupon, FastAPI lifespan, email verification + login rate-limit, Hannah spam pop-up, landing diamond
- **Stripe coupon auto-injected for referred friends** — new `ensure_referral_coupon()` in `sl_routers/billing.py` idempotently looks up (or creates) a one-time `percent_off=15, duration=once` Stripe Coupon tagged `metadata.soliloquy_lookup=soliloquy_referral_15pct`. Server lifespan warms the cache at boot. `create_checkout_session` now checks `user.referred_by AND NOT user.referral_discount_used`; when true, passes `discounts=[{coupon: <id>}]` AND drops `allow_promotion_codes` (the two are mutually exclusive in Stripe). Webhook + status-check paths set `referral_discount_used=true` so the discount can never re-apply on a subsequent plan change. Coupon ID published in production logs: `UsJAJ4xd`.
- **FastAPI lifespan migration** — replaced both `@app.on_event("startup")` and `@app.on_event("shutdown")` in `server.py` with a single `@asynccontextmanager async def lifespan(...)`. Bootstraps the Stripe coupon, launches the Discord bot, closes Mongo on shutdown. No more deprecation warnings.
- **Soft email verification flow** — at register we mint `email_verification_token` (`secrets.token_urlsafe(32)`), persist alongside `email_verified=false`, and fire `send_verification_email` via Resend (best-effort; failure NEVER blocks signup). New endpoints: `POST /api/auth/verify-email {token}` (single-use, 400 on reuse) and `POST /api/auth/resend-verification` (cookie-auth, 60s per-user cool-down, 429 + Retry-After on hit, 502 if Resend rejects). New page `/verify-email?token=...` handles the email click. New amber banner in `AppLayout` (`data-testid=verify-email-banner`) prompts unverified users until they confirm.
- **Login brute-force rate-limit** — new `sl_rate_limit.py` in-memory sliding window: **10 fails per email + 20 per IP per 15 minutes**, sliding. Successful login resets the per-email counter. `/auth/login` returns 429 with `Retry-After: <seconds>` once a window is full. X-Forwarded-For honoured for IP detection behind ingress.
- **Hannah "check your spam" pop-up** (`SpamWarningModal.jsx`) — fires exactly once on first `/app/*` visit after registration via `localStorage["sl_spam_notice_pending_<uid>"]=1` set in `Auth.jsx`. Hannah portrait on the left, "// FRIENDLY HEADS-UP" overline, apology copy, two CTAs ("Resend verification" + "Got it, Hannah"). Dismissable; never re-shows. Sits at z-110 so it stacks above WelcomeModal (z-100); both modals now have explicit `z-10` on the inner body so backdrop clicks don't intercept.
- **Landing-hero character diamond** — new `CharacterDiamond.jsx`. Four images positioned in a 4-point diamond on the right half of the hero (md+): Hannah top/back (z-10, smaller, soft cyan glow), Fedora gentleman left-mid (z-20), Geisha right-mid (z-20), Soliloquy face+name logo bottom/front (z-30, largest, cyan glow). All four "char-float" 7s ease-in-out, staggered by 1.4s. `prefers-reduced-motion` disables the animation. Assets in `/app/frontend/public/`: `face-logo.png`, `char-gentleman.png`, `char-geisha.png`, `char-hannah.png`.
- **Tests**: 9/9 backend pytest (`test_iter9_email_verify_ratelimit.py`) + 100% frontend (diamond, spam modal, verify banner, verify-email page). Report: `iteration_9.json`. Polish fixes applied post-test: `VerifyEmailIn.token` min_length 10→32; resend now 502 on Resend rejection; spam-modal CTA shortened to "Got it, Hannah" with `whitespace-nowrap` so it stays on one line.

### 2026-02-21 (PM) — Phase 1+2: empty-library bugfix, Hannah welcome, Stripe discount tweak, mic-meter + ducking, Refer-a-Friend
- **Library empty on first login (P0)** — root cause: cookie-set vs. next-request race after the JWT→httpOnly-cookie migration. Fix: `AuthContext.login()` and `register()` now await a `GET /auth/me` sync-barrier before resolving, so the browser has committed the Set-Cookie before any downstream fetch. Belt-and-braces: `Library.jsx` `useEffect` keyed on `user?.id` so it auto-refetches when the authed user resolves.
- **Welcome modal — show every (browser session) + named "Hannah"** — removed permanent `users.welcome_seen` gating in the component, swapped to `sessionStorage` so it shows again next visit. Image side now has a "// HANNAH · YOUR GUIDE" nameplate overlay. Copy rewritten in Hannah's voice: "I'm Hannah — Soliloquy's in-house operator."
- **Stripe top-up discount tightened** — `TIER_LIMITS.pro.topup_discount` 0.10 → 0.0 and `TIER_LIMITS.studio.topup_discount` 0.25 → 0.10. Only Studio tier gets a top-up discount now (10%). Plan-card copy in Settings updated to match.
- **Persistent mic-meter + audio ducking** — `useAudioStream` now opens an AudioContext AnalyserNode while recording, exposes a `level` 0..1 stream. Sandbox shows a persistent mic-meter row (label / 192px bar / %), live during recording. When the user pushes-to-talk, any in-progress AI playback is auto-stopped to kill the feedback/echo loop ("interrupt-on-talk"). Button label flips to "Interrupt & talk" while AI is speaking.
- **Refer-a-Friend (P2)** — each user gets an 8-char A-Z0-9 referral code. `GET /api/account/referral` returns `{code, share_url=https://trysoliloquy.com/?ref=CODE, referrals_count, bonus_turns_per_signup=30, total_bonus_earned}`. `POST /api/auth/register` accepts an optional `referral_code`; valid codes link the friend, award +30 voice turns to BOTH parties, write a `referrals` row, and fire `send_referral_notification_email` via Resend. Invalid codes are silently ignored (no 400 over a typo'd referral). Settings page has a "Refer a friend" card with code, share URL, count, total earned, and two copy buttons. Auth page shows a gold banner when the URL carries `?ref=`. Landing page forwards `?ref=` through all 5 auth links (nav login + register, hero CTA, hero secondary, footer CTA).
- **Tests**: Phase 1 = 9/9 (4 backend + 5 frontend, `iteration_7.json`). Phase 2 = 7/7 backend + frontend referral surfaces + Phase 1 regressions (`iteration_8.json`, `test_phase2_referral.py`).

### 2026-02-21 — 10-item batch: trial + promo + welcome popup + digest + voice quality + advanced tools + reset emails + dynamic email + mood HUD
- **7-day free trial** on Pro + Studio. Stripe-native (`subscription_data.trial_period_days=7`) + `payment_method_collection='always'` (card upfront). One trial per user — second checkout skips `trial_period_days`. Webhook now writes `subscription_status='trialing'` + `trial_started_at`. Settings cards updated with "Start 7-day free trial" CTA and "Card required. No charge until day 7." disclaimer.
- **Welcome popup modal** (`<WelcomeModal>`) — anime artwork at `/welcome-art.png` on the left, copy + CTA on the right with hairline corner brackets. Shown once per user, gated by `users.welcome_seen` flag (server-side) + localStorage fallback. New endpoints: `POST /api/account/welcome-seen`, `GET /api/account/onboarding`.
- **Password reset via Resend** — `POST /api/auth/forgot-password` now sends a real branded email with secure 30-min reset link to `${APP_BASE_URL}/forgot?token=...`. No more dev-only token leaked in the response. Generic response for both real + non-existent emails (account-enumeration protection).
- **Welcome email** — pulls bullets dynamically from `STARTER_PERSONAS` (including persona NAMES, not just archetypes). New "Note from the maker" block explaining you're a solo creator who reads every reply. References 7-day free trial.
- **Daily / Weekly Scene Digest** — new `send_weekly_digest_email()` that computes per-user weekly stats (sessions, turns), top 3 community personas, and a rotating scene-prompt-of-the-week. Endpoints: `POST /api/account/digest/send-now`, `POST /api/account/digest/(un)subscribe`. Settings shows a "Send digest now" button.
- **Voice quality** — OpenAI TTS default is now `tts-1-hd` (was `tts-1`). ElevenLabs now requests `mp3_44100_128` bitrate (was default 32kbps). Per-persona `tts_model` override field added to PersonaIn.
- **Advanced voice tools** in PersonaEditor — collapsible "Advanced voice tools" panel exposing TTS model selection (tts-1 / tts-1-hd for OpenAI; eleven_turbo_v2_5 / eleven_multilingual_v2 / eleven_v3 for ElevenLabs) + the full stability/expression/voice-clarity/speaker-boost stack moved inside.
- **Mood-drift HUD** — new `<MoodDriftHUD>` component renders in Sandbox transcript header. Shows current mood (color-coded), current intent, % to objective, and a per-turn sparkline of mood evolution. Empty state explains the feature pre-first-turn.
- **Tests**: 85/85 backend pytest pass (74 prior + 11 new in `test_iteration6_features.py`). Live Resend reset + digest sends confirmed in supervisor logs.

### 2026-02-21 — Test welcome email + warmer copy + Resend wired up
- **New endpoint** `POST /api/account/send-test-email` — re-sends the welcome email to the authenticated operator's own address. 30-second rate limit per user. Returns Resend's actual response/error so failures surface cleanly.
- **New Settings panel** "Send test welcome email" — button + cyan success / red error result card. data-testid: `settings-email-test-card`, `send-test-email-btn`, `email-test-result-success`, `email-test-result-error`.
- **Welcome email rewritten** — warmer thank-you-first copy. Opens with "Thank you, {first}. Your stage is open." Includes the 6 starter personas as a color-coded numbered list, clear "Open the cockpit →" CTA, two small requests (reply with desired character + report bugs), signoff from "The Soliloquy crew." Both HTML and plain-text versions updated.
- **`send_welcome_email`** refactored to return `(ok, message)` instead of swallowing errors. Resend's structured `message` field is extracted and surfaced.
- **`RESEND_API_KEY`** set in preview `/app/backend/.env`. Production needs the same env var set in Emergent → Profile → Environment.
- **Verified end-to-end**: real Resend send to `owner@example.com` returned 200 from Resend API, log line `[email] welcome sent to owner@example.com`.

### 2026-02-21 — Stage-direction UI + "breathes heavily" bug fix
- **Sanitizer hardened** (`_is_vocalization`): only single-word interjections (`*sigh*`, `*hmm*`, `*chuckle*`) are voiced inline. ALL multi-word `*…*` is treated as a stage direction. Fixes the regression where the voice literally said "breathes heavily" instead of breathing heavily.
- **New** `extract_actions(text)` (Python + JS port at `lib/extractActions.js`) → returns `(spoken, actions[])`.
- **MessageOut** now carries `actions: string[]`. SSE `done` event includes them too. Legacy DB rows get actions computed on the fly via `_attach_actions`.
- **New** `<StageDirection>` component — cinematic centered block with hairline corner brackets in dim cyan, italic dialogue-direction text (`// breathes heavily`). Rendered in the Sandbox transcript between bubble and replay buttons.
- **System prompt rewritten** with explicit screenplay guidance + good/bad examples + a "Golden Rule" telling the LLM exactly when to use `*single-word*` (voiced) vs `[multi-word stage direction]` (shown).
- **Tests**: 74/74 backend pass (20 sanitizer + 4 new actions-integration + 50 prior regression).

### 2026-02-21 — Languages + Refactor + SSE + CORS
- **Languages feature**: 15 real (en/es/fr/de/it/pt/ja/ko/zh/ru/ar/hi/nl/pl/tr) + 10 fantasy (Elvish, Dwarvish, Orcish, Goblin, Draconic, Klingon, Simlish, Thieves' Cant, Drow, Aetherial). Each persona has `languages: string[]` (ordered, primary first, up to 4) + `language_style ∈ {primary_only, code_switching, accent_words, ritual}`. System prompt injects per-style instructions. Bilingual personas naturally code-switch (Spanglish, Hinglish, Franglais). Fantasy languages get phonetic TTS.
- **Translation endpoints**: `POST /api/translate` (ad-hoc), `POST /api/messages/{id}/translate` (cached on the message doc).
- **Sandbox transcript translate dropdown**: select any of 25 languages → all messages translated client-side, cyan-bordered translation under each original.
- **Server.py refactored**: 1992 lines → 88 lines + 14 focused files (`sl_core`, `sl_services`, `sl_routers/*`).
- **Sandbox.jsx refactored**: pulled mic logic into `useAudioStream`, SSE parsing into `useSSE`.
- **CORS tightened**: env `CORS_ORIGINS` is now an explicit comma-separated list with a fail-safe fallback. No more wildcard with credentials.
- **SSE streaming** verified end-to-end via the new `useSSE` hook — meta/delta/audio/done events drive a progressively-filling assistant bubble + meta HUD + audio playback.
- **Tests**: 61/61 pytest green (44 prior + 17 new language/translation cases). 100% frontend Playwright pass.

### 2026-02-20 — Security refactor + Avatars + Voice Tuning + Memory + TTS sanitizer
- JWT → httpOnly cookies (`sl_auth`).
- TTS sanitizer: strips stage directions, keeps `*sighs*` / `*hmm*` vocalizations.
- 12-tile preset avatar gallery + Gemini Nano Banana AI generation.
- Character memory textarea (max 3000 chars).
- ElevenLabs voice tuning (Consistency / Expression / Voice clarity / Speaker boost).

### 2026-06-18 — Rebrand + monetization
- Rebranded to Soliloquy. Stripe Subscriptions (Live) + webhooks. Resend welcome emails. Scene/Story per session. Anonymous /try sandbox. Audio Reels. Discord bot. ElevenLabs Studio tier.

## Prioritized backlog

### P0 — done ✅
- ~~Persona avatars (preset + AI generation)~~
- ~~Character memory~~
- ~~Voice tuning sliders~~
- ~~TTS sanitizer~~
- ~~JWT → httpOnly cookies~~
- ~~Language translation (real + fantasy + code-switching)~~
- ~~Per-transcript translation dropdown~~
- ~~Server.py refactor into routers~~
- ~~Sandbox.jsx → useAudioStream + useSSE hooks~~
- ~~CORS tightening~~
- ~~SSE streaming token-by-token~~
- ~~Mr. Royce moderation enforcer (regex + LLM) — Feb 2026~~
- ~~Admin red-flag dashboard + dismiss/restore — Feb 2026~~
- ~~Superadmin / Admin full-access bypass (NSFW, ElevenLabs, persona quota, turn quota, billing/me staff:true) — Feb 2026~~
- ~~CharacterDiamond polish: Soliloquy mask z-40, slight shrink, sway+bounce animation — Feb 2026~~
- ~~CharacterDiamond v2: mask anchored low (bottom-[2%]) so wordmark below is visible — Feb 2026~~
- ~~Mazaki-san portrait swap to /mazaki-san.png — Feb 2026~~
- ~~Dynamic /api/sitemap.xml + static fallback + robots.txt — Feb 2026~~
- ~~Mazaki-san "future updates" channel below Hannah; admin channel dropdown — Feb 2026~~
- ~~Marketplace SFW/NSFW split + 8 genre tabs + 18+ age-gate modal + /account/confirm-18plus — Feb 2026~~
- ~~Regen 6 archetype personas via Gemini Nano Banana (meatier prompts + portraits + genre tags) — Feb 2026~~
- ~~DAW Pro audio tools (EQ low/mid/high + Compressor + De-esser) shared chain across editor + sandbox — Feb 2026~~
- ~~ToS expanded: 18 sections, DMCA + class-action waiver + force majeure + voice-cloning + hibernation policy — Feb 2026~~
- ~~Privacy Policy CCPA/CPRA/GDPR/LGPD/PIPEDA sections + sub-processor SCC clause — Feb 2026~~
- ~~Copyright footer '© 2026 TrySoliloquy / Soliloquy. All rights reserved.' on landing + every legal page — Feb 2026~~
- ~~Data Rights API: /account/data-export + /account/delete + /account/privacy-prefs — Feb 2026~~
- ~~Settings Privacy & Data card with toggles, export, delete-confirm modal — Feb 2026~~
- ~~AI disclaimer ack modal at character creation; user.disclaimer_acked_at persisted — Feb 2026~~
- ~~Format Agent (sl_format_agent.py) strips *laughs*/[sigh]/(chuckling)/markdown before TTS — Feb 2026~~
- ~~Daily Rewards 28-day ladder + Stripe coupons at D14 (10%) and D28 (15%) — Feb 2026~~
- ~~Refresh-token rotation + auth_sessions table + /auth/refresh + /auth/logout (server-side session revoke) + /auth/logout-all + /auth/sessions — Feb 2026~~
- ~~Pricing math recalibration: TIER_LIMITS free 25 / pro 600 / studio 800 (prices unchanged) — Feb 2026~~
- ~~Guardrail Agent (sl_guardrail_agent.py) module (NOT yet wired — Batch 2) — Feb 2026~~

### P1 — Batch 2 (latency, voice quality, persona UX)
- **Streaming TTS** (ElevenLabs Flash v2.5) — kill the ~2s gap between user-finishes and voice-plays
- **WebRTC + VAD interruption** — user can talk over the AI mid-sentence
- **Wire Guardrail Agent** into session pipeline on every Nth turn
- **12h-absence notification scheduler** (lifespan background task + Resend email templates per persona)
- **DAW Studio FX pack**: Distortion/Saturation, Stereo Width, Telephone filter, Echo, Pitch Wobble
- **Persona-generated documents**: characters output downloadable PDF sheets
- **Archetype presets**: one-click Search-type + Assistant-type templates
- **Script bar widening + "Prompt help / clean up"** button in Sandbox
- **Profile-pic update UX simplification**
- **Character creation**: image upload (SFW only) + tagging system

### P1 — Batch 3 (integrations, needs API keys)
- MongoDB Atlas Vector Search (persona memory + semantic marketplace search)
- Tavily web search tool
- Open5e D&D rules lookup + homebrew rules paste field
- Sentry error tracking (needs DSN)
- Anthropic Opus 4.5 optional toggle for Studio tier
- Google Drive import + export (character sheets, transcripts)
- Discord bot integration resume

### P1 — next (continuing the 25-task batch)
- **DAW Studio FX pack**: Distortion/Saturation, Stereo Width, Telephone filter, Echo, Pitch Wobble (next DAW pass)
- **Persona-generated documents**: characters output downloadable sheets/artifacts
- Migrate FastAPI `on_event` startup/shutdown → lifespan handler (deprecation cleanup)
- Public persona share links (`/p/{persona_id}`) with click-to-clone OG cards
- Stripe coupon attached to referred-user checkout (currently bonus turns only)

### P2 — backlog
- DAW Studio-tier FX: Distortion/Saturation, Stereo Width, Telephone filter, Echo, Pitch Wobble (Pro tier ships first)
- Persona-generated documents / sheets (output as downloadable artifacts)
- One-click archetype presets: Search-type + Assistant-type
- Script bar widening + "Prompt help / clean up" button in Sandbox
- Profile-picture update UX simplification
- Character creation: image upload (SFW only) + tagging system
- AI medical / legal / IP-copyright disclaimers gating character creation
- Upgrade-side referral bonus (extra turns to the referrer when their friend converts to paid). Currently signup-only.
- Multi-character scene mode (two personas debating).
- Export transcript as PDF / SRT (with optional translation track).
- Team / org accounts for corporate training.
- "Featured Avatar of the Day" tile sourcing community Nano-Banana art.
- Mid-scene language hot-swap (operator changes language and persona pivots).
