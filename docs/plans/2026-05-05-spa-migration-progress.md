# SPA Migration — Resumable Progress Log

> **For Claude on resume:** read this top-to-bottom. The "Resume from here" section says exactly what to do next. Don't restart from scratch — pick up where it stopped.

**Goal:** Migrate the server-rendered Jinja UI to a Vite + Vue 3 SPA. FastAPI keeps existing HTML routes intact (so all 300 tests stay green) while we build JSON APIs alongside under `/api/v1/...`. The SPA is mounted at `/app/`. When all phases finish, `/` redirects to `/app/` and legacy templates/tests get retired.

**Toolchain:** Node 22 + npm 11 (already installed via nvm). Frontend lives in `frontend/`. Build with `cd frontend && npm run build` → outputs `frontend/dist/` which FastAPI mounts at `/app/`.

**Run it locally:**
```
cd frontend && npm install   # only on first checkout
cd frontend && npm run build
cd ..
.venv/bin/python -m knights.main
# Open http://127.0.0.1:7777/app/
```

For frontend dev with HMR (separate from FastAPI): `cd frontend && npm run dev` opens at `http://127.0.0.1:5173/app/` and proxies `/api/*` to the FastAPI process at :7777.

---

## Status: SPA migration COMPLETE — legacy templates retired

| Phase | What | Status |
|-------|------|--------|
| 0 | Pre-SPA UI polish (dark mode, info buttons, sidebar) | ✅ done |
| A | Frontend skeleton + Vue Home view | ✅ done |
| B | Settings tabs in Vue | ✅ done |
| B1 | Members refactor: same model can be added multiple times with different roles | ✅ done |
| C | Session Detail in Vue + live SSE | ✅ done |
| D | Cleanup: redirect `/` → `/app/`, remove unused htmx, write docs/RUNNING.md | ✅ done |
| E | Retire legacy Jinja templates + convert HTML tests to JSON shape | ✅ done |

## Phase E — Retire legacy templates (✅ complete)

**Done:**

- Removed all legacy Jinja routes from `knights/web/app.py` (≈400 lines deleted): `GET /sessions/{id}`, `GET /settings/{models,keys,council,pricing,memory}`, `POST /api/settings/...` form endpoints, legacy `POST /api/council/run` (form→303 redirect), legacy `POST /api/council/{id}/stop`. The only `/api/council/*` endpoint that remains is `GET /api/council/{id}/stream` (SSE), which is still used by the SPA's `useSSE` composable.
- Deleted `knights/web/templates/` directory (all `.html` + `.keep`).
- Removed `Jinja2Templates` import and `templates = Jinja2Templates(...)` setup from `app.py`.
- Converted ~10 test files from HTML assertions to JSON-shape assertions against `/api/v1/...`:
  - `test_web_run.py`, `test_web_rounds_ui.py`, `test_web_cost_footer.py`, `test_web_upload.py`, `test_runner_multi_member.py` — session-detail tests now hit `/api/v1/sessions/{id}` and assert against the JSON shape (`session.id`, `rounds[].label_map`, `synthesis.dissent_summary`, `per_member`, `member_id_to_model`, `session_files`, etc.)
  - `test_web_memory.py` — candidate save/discard now post to `/api/v1/memory/candidates/{id}/save|discard`
  - `test_web_settings_models.py`, `test_web_settings_keys.py`, `test_web_settings_keys_test.py`, `test_web_settings_council.py`, `test_web_settings_pricing.py`, `test_web_settings_memory.py`, `test_prompt_template_editor.py` — fully rewritten to use JSON v1 endpoints (already done in Phase D follow-up)
  - `test_web_settings_skeleton.py` — deleted (asserted legacy tab-structure HTML)
  - Various rerun/export/SSE tests — URL substitutions to `/api/v1/...`
- Test count: **289 passed** (was 302 — net −13 from removing legacy-HTML-only tests that don't have JSON equivalents, e.g. button-rendering, form-skeleton, prompt-template HTML editor).

**Verified:**
- App boot: `GET /` → 307 → `/app/`, `GET /app/` → 200, `GET /api/v1/sessions` → 200
- All 289 tests green
- No remaining references to `templates/`, `Jinja2Templates`, or legacy routes in `knights/` or `tests/`

## Phase B1 — Members refactor (✅ complete)

**Done:**

- Added `_parse_member_roles_temps(form, member)` helper at module scope in `knights/web/app.py`. Supports BOTH encodings:
  - **Parallel-array form** (new): `member`, `role`, `temp` are parallel lists. Used by the Vue SPA. Detected when `len(role_list) >= len(member)`.
  - **Per-name legacy form** (`role_for_<modelname>` / `temp_for_<modelname>`): kept as a fallback for legacy tests.
- Both encodings produce **member_id-keyed dicts** (`{m1: "skeptic", m2: "advocate"}`), so duplicate model entries carry distinct roles per slot.
- `knights/web/runner.py` no longer translates model_name → member_id; it uses `session.roles` / `session.temperatures` directly (they're already member_id-keyed).
- Updated `tests/test_roles.py::test_role_persisted_on_session` and `tests/test_temperatures.py::test_temp_persisted_on_session` to expect the new `{m1: ...}` shape.
- Vue `HomeView.vue` rewrote the members section: replaced the checkbox-per-model table with a member-rows list (model dropdown, role dropdown, temp input, [×] remove button per row, "+ Add member" at the bottom).
- Pre-populates one row per `default_in_council` model (or first model if none); "+ Add member" picks an unused model first, falls back to the first model.

**Verified:** all 300 tests still pass. Smoke test: `POST /api/v1/council/run` with two `claude-opus-4-7` entries (skeptic + advocate, temps 0.3 + 1.5) persists correctly:
```
enabled_members: ["claude-opus-4-7", "claude-opus-4-7"]
roles           : {"m1": "skeptic", "m2": "advocate"}
temperatures    : {"m1": 0.3, "m2": 1.5}
```

---

## Phase 0 — Pre-SPA polish (✅ complete)

- Dark mode via `[data-theme]` attribute, toggle in header, persists to `localStorage`, system-pref aware.
- Alpine.js sprinkles for info popovers + form reactivity (since replaced by Vue in `/app/`).
- Side-rail sessions list (sticky left sidebar) added to base.html via Jinja global.
- Info `?` buttons added to Home form fields and Settings (Models / Keys / Council / Pricing).

## Phase A — Frontend skeleton + Vue Home (✅ complete)

**Files added:**
- `frontend/package.json`, `vite.config.js`, `index.html`
- `frontend/src/main.js`, `App.vue`, `router.js`, `api.js`, `style.css`
- `frontend/src/composables/useTheme.js`
- `frontend/src/stores/sessions.js` (Pinia)
- `frontend/src/components/Sidebar.vue`, `InfoButton.vue`
- `frontend/src/views/HomeView.vue` (full Vue rewrite of New Council form)
- `frontend/src/views/SessionDetailView.vue` (placeholder linking to legacy `/sessions/{id}`)
- `frontend/src/views/SettingsView.vue` (placeholder linking to legacy `/settings`)

**JSON endpoints added (`knights/web/app.py`):**
- `GET /api/v1/models` — returns enabled models
- `GET /api/v1/sessions?q=...` — recent / search
- `POST /api/v1/council/run` — multipart, returns `{session_id}`

**Hoisted constants:** `MAX_FILE_BYTES`, `MAX_SESSION_BYTES` are now module-level.

**FastAPI mounts** the built SPA from `frontend/dist/` at `/app/` (only if the dir exists).

**Verified:** legacy `/` still returns 200, `/app/` returns 200, JSON APIs return shape, all 300 tests pass, build is 116 KB JS / 45 KB gzipped.

---

## Phase B — Settings tabs in Vue (✅ complete)

**Done:**
- Added all `/api/v1/settings/...` JSON endpoints to `knights/web/app.py` (parallel to existing HTML routes; tests still green):
  - `GET /api/v1/settings` — full settings + masked secrets + pricing rows + memory text + pending candidates
  - `POST /api/v1/settings/models/{name}/toggle`
  - `POST /api/v1/settings/models` (add, JSON body)
  - `POST /api/v1/settings/models/{name}/delete`
  - `POST /api/v1/settings/keys` (JSON body)
  - `POST /api/v1/settings/keys/test/{family}`
  - `POST /api/v1/settings/council` (JSON body)
  - `POST /api/v1/settings/pricing` (JSON body)
  - `GET /api/v1/memory`, `POST /api/v1/memory`
  - `POST /api/v1/memory/candidates/{id}/save` and `/discard`
- Added Pinia store `frontend/src/stores/settings.js`.
- Created Vue components under `frontend/src/views/settings/`:
  - `SettingsLayout.vue` — tab nav + child router-view
  - `SettingsModels.vue` — table + toggle/delete + add-model form
  - `SettingsKeys.vue` — 4 password inputs + masked + Test buttons (live result with token count)
  - `SettingsCouncil.vue` — full form including system_prompt_template editor
  - `SettingsPricing.vue` — multi-row table
  - `SettingsMemory.vue` — textarea + pending candidates list with save/discard
- Updated `frontend/src/router.js` to nested `/settings/:tab` children.
- Added an SPA catch-all in `app.py` so `/app/settings/models`, `/app/sessions/abc`, etc. all serve `index.html` and let Vue Router take over (assets at `/app/assets/...` still served as static).

**Verified:** all 300 Python tests pass. Manual smoke: `/app/`, `/app/settings/models`, `/app/sessions/abc` all return 200; `/api/v1/settings` returns full JSON; POST `/api/v1/settings/council` and toggle endpoints persist to `data/settings.toml`.

---

## Phase C — Session Detail with live SSE (✅ complete)

**Done:**

JSON endpoints added to `knights/web/app.py` (alongside existing HTML routes):
- `GET /api/v1/sessions/{session_id}` — full session shape: session row + first_opinions + rounds (with label_maps + structured contributions) + synthesis + session_files + member_id_to_model + per_member totals
- `POST /api/v1/sessions/{session_id}/stop`
- `POST /api/v1/sessions/{session_id}/rerun` — clones session config + files, returns JSON `{session_id}` of the new session
- SSE stream still served at `/api/council/{id}/stream` (existing endpoint, no change)

Frontend additions:
- `frontend/src/composables/useSSE.js` — wraps EventSource with declarative handler registration, auto-cleans on unmount
- `frontend/src/stores/session.js` — Pinia store: `session`, `firstOpinions`, `rounds`, `synthesis`, `sessionFiles`, `memberIdToModel`, `perMember`, `totalTokensIn/Out`, `memoryCandidates`, `synthesisStream`, `liveBuffers`. Actions: `load(sid)`, `reset()`, plus SSE event handlers `onToken/onSynthesisToken/onRoundFinished/onSessionFinished/onSessionFailed/onMemoryCandidates`.
- `frontend/src/views/session/Contribution.vue` — vote/confidence badges, position, dissent, citations, free text
- `frontend/src/views/session/Round.vue` — one debate round with member tabs (anonymized labels by default; reveals real model when `showRealNames`)
- `frontend/src/views/session/Synthesis.vue` — gradient panel, minority view, blinking cursor while live-streaming
- `frontend/src/views/session/CostFooter.vue` — per-member + totals
- `frontend/src/views/session/MemoryToast.vue` — pops in on `memory_candidates` SSE event; save/discard buttons; mounted at app-level in `App.vue` so it's visible from any route
- Replaced `frontend/src/views/SessionDetailView.vue` placeholder with the full implementation: header (status pill, Stop/Export/Re-run buttons), file list, round-0 tabs with live token streaming, debate rounds, synthesis, cost footer

SSE event mapping (in `SessionDetailView.vue`):
- `round_started` → no-op (rendered when finished)
- `token` → append to liveBuffers (round 0 streams into the round-zero tab; round ≥ 1 streams into the round panel buffer)
- `member_finished` → state updated by `round_finished`'s refetch
- `round_finished` → store.load(sid) — refetches the full session JSON to get persisted contribution rows with structured fields
- `synthesis_token` → append to synthesisStream (live stream renders with blinking cursor)
- `session_finished` → store.load(sid) + sidebar refresh + close SSE
- `session_failed` → set status='failed' + close SSE
- `synthesis_failed` → console.warn (synthesis section just stays empty)
- `memory_candidates` → push to store; toast appears

**Verified:** all 300 Python tests still pass. Smoke: `GET /api/v1/sessions/<id>` returns the full JSON shape; `/app/sessions/<id>` serves the SPA shell which boots the Vue view.

## Phase D — Cleanup (✅ done)

**Done:**

- `GET /` now returns `307 RedirectResponse` to `/app/`. Query string preserved (`/?q=postgres` → `/app/?q=postgres`).
- The old `home` route (rendering `home.html`) is gone. Legacy `home.html` template still on disk but no longer reachable via any route — kept as a backup; can be deleted later if desired.
- Tests updated:
  - `tests/test_web_home.py` — replaced with: redirect assertion, query-preserving redirect, `/api/v1/models` shape, `/api/v1/sessions` shape (4 tests).
  - `tests/test_search.py::test_home_search_form_renders_query` and `test_home_no_query_shows_recent` — converted to assert `/api/v1/sessions?q=...` JSON shapes (the SPA's actual data path).
  - `tests/test_web_upload.py::test_form_renders_file_input_and_mode_radio` — converted to assert root-redirect behavior.
  - `tests/test_app_state.py::test_live_settings_change_reflected_in_home_form` — switched to query `/api/v1/models` (where the SPA reads model state).
- Removed unused `<script src="https://unpkg.com/htmx.org@2.0.3">` from `knights/web/templates/base.html`. The SPA never used htmx; the legacy templates only loaded it but didn't actually use it for any feature.
- Created `docs/RUNNING.md` with build/run instructions, dev workflow (Vite HMR + FastAPI), URL map, architecture summary, reset commands, and curl smoke tests.

**NOT done (intentionally deferred):**
- Vitest harness for Vue components. Worth adding only if you want the SPA covered in CI.

**Test count:** 302 passed (5 home-page tests rewritten, 0 net deletions).

**Verified:**
- `GET /` → 307, location `/app/`
- `GET /?q=postgres` → 307, location `/app/?q=postgres`
- `GET /app/` → 200 (SPA shell)
- `curl -L /` → final URL `/app/`, status 200
- All 302 tests green
- Build is 124 KB JS / 48 KB gzipped

---

## Conventions

- All JSON endpoints live under `/api/v1/`. The only non-`/api/v1/` HTTP routes are: `GET /` → 307 to `/app/`, the SPA shell at `/app/*`, static assets at `/static/*` and `/app/assets/*`, and the SSE stream at `GET /api/council/{id}/stream`.
- Vue components: PascalCase filenames. Composition API with `<script setup>`. No TypeScript yet.
- Vue components currently untested (no Vitest harness).
