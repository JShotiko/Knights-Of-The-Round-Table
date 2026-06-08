<div align="center">

# ⚔️ Knights of the Round Table

### A local-first web app where multiple LLMs debate your question — anonymously — until they reach consensus.

Ask one question. Seven AI models answer in parallel, then **critique each other's reasoning across multiple rounds** with their identities hidden, so they argue from *substance, not brand*. They converge on a shared answer — or a "chair" model synthesizes the debate and reports the dissent.

[![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Vue 3](https://img.shields.io/badge/Vue-3-42b883?logo=vuedotjs&logoColor=white)](https://vuejs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Tests](https://img.shields.io/badge/tests-300%2B-success?logo=pytest&logoColor=white)](#testing)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)

</div>

---

> [!NOTE]
> **Demo** — _replace this block with a screenshot or GIF of a live debate._
>
> <!-- ![Knights of the Round Table — live debate](docs/screenshots/demo.gif) -->
>
> _The best capture is the moment all members are streaming round-1 critiques side by side._

---

## Why this exists

A single LLM gives you a single, confident answer — including when it's confidently wrong. Asking several models the same question is better, but you're left manually comparing walls of text and you can't tell *why* they disagree.

**Knights of the Round Table** turns that into a structured deliberation:

1. **Parallel first opinions** — every selected model answers your question at once.
2. **Anonymized debate** — each round, models see their peers' positions under *shuffled, anonymous labels* ("Member A", "Member B"…) and must cite the specific claim they disagree with. They can't pander to a brand or recognize their own previous answer's framing.
3. **Convergence detection** — the council stops when it reaches **unanimous agreement**, when positions **stagnate** (everyone stops moving), or when it hits a round cap.
4. **Synthesis on disagreement** — if there's no consensus, a configurable **chair** model writes the strongest combined answer *and* a clean minority-view section.

You watch the whole thing stream live, token by token, and inspect every round afterward.

---

## ✨ Features

| | |
|---|---|
| 🤖 **7 LLM providers, one interface** | Claude, OpenAI, Gemini, Grok (xAI), Groq, OpenRouter, and local **Ollama** — adding another is a single new file. |
| 🎭 **Roles & temperatures** | Seat the *same* model multiple times with different roles (e.g. skeptic vs. advocate) and temperatures to engineer productive disagreement. |
| 🕵️ **Anonymized rounds** | Labels are reshuffled every round and stored for audit; a "show real names" toggle reveals who was who. |
| ⚡ **Live token streaming** | Server-Sent Events stream every member's output in real time — first opinions and each debate round. |
| 🧠 **Cross-session memory** | After a session, the council proposes durable memories you can save; future debates are seeded with them. |
| 🖼️ **Files & vision** | Upload PDF / DOCX / HTML; a vision pre-pass describes images so even text-only models can reason over them. |
| 💰 **Cost & token accounting** | Per-call and per-session token + USD cost tracking, driven by an editable pricing table. |
| 🔍 **Full-text search** | Every session is persisted to SQLite (WAL + FTS5) and searchable from the sidebar. |
| 💾 **Local-first, your keys** | Runs entirely on your machine. Bring your own API keys; no telemetry, no cloud, nothing leaves your box except the model calls you choose to make. |

---

## 🧩 How the council works

```mermaid
sequenceDiagram
    actor User
    participant Orchestrator
    participant M1 as Member A 🤖
    participant M2 as Member B 🤖
    participant M3 as Member C 🤖
    participant Chair as Chair ⚖️

    User->>Orchestrator: Question + files + selected models
    Note over Orchestrator,M3: Round 0 — First Opinions (parallel)
    par fan-out
        Orchestrator->>M1: original question + memory
        Orchestrator->>M2: original question + memory
        Orchestrator->>M3: original question + memory
    end
    M1-->>User: streams answer
    M2-->>User: streams answer
    M3-->>User: streams answer

    loop Rounds 1..N (labels reshuffled each round)
        Note over Orchestrator,M3: Each member sees peers anonymized + must cite disagreements
        par fan-out
            Orchestrator->>M1: peers' positions (A/B/C) + votes
            Orchestrator->>M2: peers' positions (A/B/C) + votes
            Orchestrator->>M3: peers' positions (A/B/C) + votes
        end
        M1-->>Orchestrator: {position, agree?, dissent, confidence, citations}
        Note over Orchestrator: Stop if unanimous · stagnated (≥0.92 similar) · max rounds
    end

    alt Unanimous agreement
        Orchestrator-->>User: ✅ Consensus answer
    else No consensus
        Orchestrator->>Chair: full transcript
        Chair-->>User: ⚖️ Synthesis + minority view
    end
```

Each debate round, every member returns a structured contribution the orchestrator can reason about:

```jsonc
{
  "position": "...",              // the member's current answer
  "agree_with_consensus": false,  // drives the stop condition
  "dissent_reason": "...",        // why it still disagrees
  "confidence": 7,                // 1–10
  "citations": ["Member B's claim that X is wrong because Y"]
}
```

---

## 🏗️ Architecture

A clean, layered backend with a Vue 3 SPA on top. Provider-specific code is isolated behind a `Provider` protocol so models and vendors swap without touching business logic.

```mermaid
flowchart TD
    subgraph FE["🖥️ Frontend — Vue 3 + Pinia + TypeScript (Vite)"]
        UI["Home · Session Detail · Settings"]
    end

    subgraph WEB["🌐 Web — FastAPI"]
        API["REST API /api/v1/*"]
        SSE["SSE stream /api/council/:id/stream"]
        RUN["Session runner"]
    end

    subgraph COUNCIL["🧠 Council"]
        ORCH["Orchestrator (asyncio fan-out)"]
        ANON["Anonymizer"]
        PARSE["Parser"]
        STAG["Stagnation detector"]
        SYN["Synthesizer (chair)"]
        VIS["Vision pre-pass"]
    end

    subgraph PROV["🔌 Providers (registry)"]
        P["Claude · OpenAI · Gemini · Grok · Groq · Ollama · OpenRouter"]
    end

    subgraph STORE["💾 Storage"]
        DB[("SQLite — WAL + FTS5")]
        MEM["memory.md"]
        SET["settings.toml · pricing.toml · secrets.env"]
        FILES["uploads/"]
    end

    UI <-->|fetch| API
    UI <-->|EventSource| SSE
    API --> RUN --> ORCH
    ORCH --> ANON & PARSE & STAG & VIS
    ORCH --> P
    RUN --> SYN --> P
    RUN <--> DB
    ORCH --> MEM
    WEB --> SET
    RUN --> FILES
```

**Design principles**

- **Pluggable providers** — implement the `Provider` protocol in one file, register it in the factory, done.
- **Bounded async concurrency** — providers are fanned out with `asyncio.gather`; network calls are timed out; a cancel event lets the user stop a run mid-stream cleanly.
- **Validated boundaries** — Pydantic models at every I/O edge; model output is parsed into a strict schema, never trusted raw for control flow.
- **Everything persists** — sessions, every round, label maps, costs, memory, and uploads survive restarts.

---

## 🛠️ Tech stack

**Backend** · Python 3.14 · FastAPI · Uvicorn · asyncio · httpx · Pydantic v2 · SQLite (WAL + FTS5) · PyMuPDF / python-docx (file extraction)
**LLM SDKs** · `anthropic` · `openai` · `google-genai` · OpenAI-compatible HTTP for xAI / Groq / OpenRouter · Ollama (local)
**Frontend** · Vue 3 · TypeScript · Pinia · Vue Router · Vite
**Testing** · pytest · pytest-asyncio · vitest · vue-test-utils

---

## 🚀 Quickstart

> **Local only.** Knights has **no authentication** by design — run it on `127.0.0.1` and keep your API keys in `data/secrets.env` (gitignored). Never expose it to a public network. See [Security](#-security).

```bash
# 1. Backend deps
python3.14 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# 2. Frontend deps + build the SPA
cd frontend && npm install && npm run build && cd ..

# 3. Configure
cp data/settings.toml.example data/settings.toml   # if missing
cp data/pricing.toml.example  data/pricing.toml     # if missing

# Add at least one API key to data/secrets.env:
#   ANTHROPIC_API_KEY=sk-ant-...
#   OPENAI_API_KEY=sk-...
#   GEMINI_API_KEY=...
#   XAI_API_KEY=...
# (Or run fully offline with Ollama — no key needed.)

# 4. Run
.venv/bin/python -m knights.main
# → open http://127.0.0.1:7777/
```

**Environment variables:** `KNIGHTS_HOST` (default `127.0.0.1`), `KNIGHTS_PORT` (default `7777`), `KNIGHTS_DATA` (default `./data`).

### Frontend dev (hot reload)

```bash
# Terminal 1 — backend
.venv/bin/python -m knights.main
# Terminal 2 — Vite HMR (proxies /api to :7777)
cd frontend && npm run dev   # → http://127.0.0.1:5173/app/
```

---

## ⚙️ Configuration

Everything is file-based and lives in `data/` (gitignored):

| File | Purpose |
|---|---|
| `settings.toml` | Enabled models, council defaults (max rounds, chair model), system-prompt template, vision model. |
| `pricing.toml` | Per-model token pricing used for cost accounting. |
| `secrets.env` | API keys (written `chmod 0600`). Never committed. |
| `memory.md` | Cross-session memories the council may draw on. |
| `sessions.db` | SQLite store: sessions, opinions, rounds, label maps, costs. |

Models, keys, council behavior, pricing, and memory are all editable from the in-app **Settings** UI.

---

## 📂 Project structure

```
knights/                  # Python backend
├── providers/            # base.py (Provider protocol) + claude, openai, gemini,
│                         #   grok, groq, ollama, openrouter + registry
├── council/              # orchestrator, anonymizer, parser, stagnation,
│                         #   synthesizer, prompts, vision, memory_suggest
├── files/                # PDF/DOCX/HTML extraction + image handling
├── storage/              # db (SQLite+FTS5), settings, pricing, memory
├── web/                  # FastAPI app, session runner, SSE, export
└── main.py               # uvicorn entry point

frontend/                 # Vue 3 + TypeScript SPA (Vite)
└── src/                  # views, components, Pinia stores, composables, api client

tests/                    # 300+ pytest tests (64 files)
docs/                     # design docs + screenshots
```

---

## 🧪 Testing

The project ships with **more test code than application code** — a deliberate choice for something that orchestrates paid, non-deterministic APIs.

```bash
# Backend (offline; all provider calls mocked)
.venv/bin/python -m pytest

# Frontend
cd frontend && npm test
```

- **300+ backend tests** across 64 files cover the orchestration loop, anonymization, stop conditions, parsing of malformed model output, cost math, persistence, and every API route.
- Tests are **deterministic and offline** — no real LLM calls, so the suite runs anywhere in seconds.

---

## 🔒 Security

- **No auth by design** — intended for single-user localhost use. Binding `KNIGHTS_HOST` to a non-loopback address prints an explicit warning, because the write/delete endpoints are unauthenticated.
- **Keys never leave your machine** — stored in `data/secrets.env` (gitignored, `chmod 0600`) and used only to call the providers you enable.
- **No telemetry.** The only outbound traffic is to the LLM APIs you choose.
- Untrusted file/image content is sanitized before it enters prompts.

---

## 🗺️ Roadmap

- [ ] **Continue from a previous council** — seed a new session with a past debate as context.
- [ ] **Mid-debate clarification** — inject user context between rounds.
- [ ] **Unified answer schema** — one response format enforced across all models and rounds for consistent rendering.

---

## 📄 License

[MIT](./LICENSE) © 2026 [Shota Javakhishvili](https://github.com/JShotiko)

<div align="center">
<sub>Built as a study in multi-agent LLM orchestration, async Python, and production-minded full-stack engineering.</sub>
</div>
