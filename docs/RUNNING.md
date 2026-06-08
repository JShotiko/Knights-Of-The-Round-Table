# Running Knights of the Round Table

A local FastAPI backend + Vite/Vue 3 SPA frontend. Single-process, single-user.

## First-time setup

```bash
# Python deps (uses the existing .venv)
.venv/bin/pip install -e ".[dev]"

# Frontend deps
cd frontend && npm install && cd ..

# Build the SPA into frontend/dist/
cd frontend && npm run build && cd ..

# Configure
# Copy the examples if you haven't:
cp data/settings.toml.example data/settings.toml   # if missing
cp data/pricing.toml.example  data/pricing.toml    # if missing

# Add at least one API key to data/secrets.env (chmod 0600 on save):
#   ANTHROPIC_API_KEY=sk-ant-...
#   OPENAI_API_KEY=sk-...
#   GEMINI_API_KEY=...
#   XAI_API_KEY=...
```

## Run

```bash
.venv/bin/python -m knights.main
# Open http://127.0.0.1:7777/   (root redirects to the SPA at /app/)
```

Environment variables:
- `KNIGHTS_HOST` (default `127.0.0.1`) — bind address
- `KNIGHTS_PORT` (default `7777`)
- `KNIGHTS_DATA` (default `./data`) — data directory containing settings.toml, secrets.env, pricing.toml, memory.md, sessions.db, uploads/

## Dev workflow (frontend HMR)

Run two processes in separate terminals:

```bash
# Terminal 1 — FastAPI backend
.venv/bin/python -m knights.main
# (serves /api/v1/* and SSE at /api/council/{id}/stream)

# Terminal 2 — Vite dev server with HMR
cd frontend && npm run dev
# Vite proxies /api/* and /static to :7777 (see frontend/vite.config.js)
# Open http://127.0.0.1:5173/app/
```

When you ship, run `npm run build` to update `frontend/dist/` — FastAPI serves the built bundle from `/app/`.

## Tests

```bash
.venv/bin/python -m pytest
# 302 tests at the time of writing.
```

## URL map

### SPA (primary UI)
- `/` — 307 redirect to `/app/`
- `/app/` — Vue Home (New Council form)
- `/app/sessions/<id>` — Vue Session Detail (live SSE during running sessions)
- `/app/settings/{models|keys|council|pricing|memory}` — Vue Settings tabs

### JSON API consumed by the SPA
- `GET /api/v1/models`
- `GET /api/v1/sessions?q=...`
- `GET /api/v1/sessions/<id>`
- `POST /api/v1/council/run` (multipart)
- `POST /api/v1/sessions/<id>/stop` and `/rerun`
- `GET /api/v1/settings`
- `POST /api/v1/settings/{models|keys|council|pricing}` (JSON bodies)
- `POST /api/v1/settings/models/<name>/{toggle|delete}`
- `POST /api/v1/settings/keys/test/<family>`
- `GET /api/v1/memory`, `POST /api/v1/memory`
- `POST /api/v1/memory/candidates/<id>/{save|discard}`

### Server-rendered legacy routes (fallback; same behavior)
- `/sessions/<id>` — legacy Jinja session detail (still works if you bookmark it)
- `/settings/...` — legacy Jinja settings UI
- `/api/council/{id}/stream` — SSE event stream (used by both SPA and legacy)
- `/api/council/{id}/stop` — POST to cancel a running session
- `/api/sessions/{id}/export` — Markdown download
- `/api/sessions/{id}/rerun` — clones session, redirects to legacy detail page

The legacy routes are kept as a safety net — if anything in the SPA breaks, you can paste a session URL prefixed with `/sessions/` (instead of `/app/sessions/`) and get the original Jinja page. They can be retired later by rewriting ~150 HTML-asserting tests to JSON-shape assertions.

## Architecture summary

```
.
├── knights/                # Python backend
│   ├── council/            # orchestrator, anonymizer, prompts, parser, synthesizer, stagnation
│   ├── files/              # PyMuPDF normalize, native passthrough, sanitize, builder
│   ├── providers/          # base.py, claude, openai, gemini, grok + registry
│   ├── storage/            # db (SQLite + FTS5), settings, pricing, memory
│   ├── web/                # FastAPI app, runner, SSE, deps, legacy templates+static
│   └── main.py             # uvicorn entry point
├── frontend/               # Vite + Vue 3 SPA
│   ├── src/
│   │   ├── components/     # Sidebar, InfoButton, MemoryToast (in views/session/)
│   │   ├── composables/    # useTheme, useSSE
│   │   ├── stores/         # Pinia: sessions (sidebar list), settings, session (per-detail)
│   │   ├── views/          # HomeView, SessionDetailView, settings/, session/
│   │   ├── api.js          # fetch wrapper for /api/v1/*
│   │   ├── main.js, App.vue, router.js, style.css
│   ├── vite.config.js
│   ├── index.html
│   └── dist/               # built output, mounted by FastAPI at /app/
├── data/                   # gitignored — settings, secrets, sessions.db, uploads
└── tests/                  # 302 pytest tests
```

## Resetting state

```bash
# Wipe sessions DB + uploads (keeps settings/secrets/pricing)
rm -f data/sessions.db data/sessions.db-wal data/sessions.db-shm
rm -rf data/uploads

# Wipe everything (start fresh)
rm -f data/sessions.db data/sessions.db-wal data/sessions.db-shm
rm -rf data/uploads
rm -f data/memory.md data/secrets.env
cp data/settings.toml.example data/settings.toml
cp data/pricing.toml.example  data/pricing.toml
```

## Useful curl smokes

```bash
# Models
curl -s http://127.0.0.1:7777/api/v1/models | jq

# Recent sessions
curl -s http://127.0.0.1:7777/api/v1/sessions | jq

# Search
curl -s 'http://127.0.0.1:7777/api/v1/sessions?q=postgres' | jq

# Submit a one-shot council
curl -s -X POST http://127.0.0.1:7777/api/v1/council/run \
  -F "query=What is the best DB?" \
  -F "member=claude-opus-4-7" -F "role=skeptic"  -F "temp=0.5" \
  -F "member=claude-opus-4-7" -F "role=advocate" -F "temp=1.2" \
  -F "normalize_mode=normalize" \
  -F "files=@/path/to/some.pdf"

# SSE stream
curl -N http://127.0.0.1:7777/api/council/<session-id>/stream
```
