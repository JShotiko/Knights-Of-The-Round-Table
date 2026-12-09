<div align="center">

# ⚔️ Knights of the Round Table

### A local-first web app where multiple LLMs debate your question — anonymously — until they reach consensus.

Ask one question. Seven AI models answer in parallel, then **critique each other's reasoning across multiple rounds** with their identities hidden, so they argue from *substance, not brand*. They converge on a shared answer — or a "chair" model synthesizes the debate and reports the dissent.

[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Vue 3](https://img.shields.io/badge/Vue-3-42b883?logo=vuedotjs&logoColor=white)](https://vuejs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-strict-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Tests](https://img.shields.io/badge/tests-400%2B-success?logo=pytest&logoColor=white)](#-testing)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)

</div>

---

<div align="center">

![Knights of the Round Table — the New Council screen](docs/screenshots/home.png)

<sub>Seat any mix of models, give each a role, flip on the devil's advocate — then convene the council.</sub>

</div>

---

## Why this exists

A single LLM gives you a single, confident answer — including when it's confidently wrong. Asking several models the same question is better, but you're left manually comparing walls of text and you can't tell *why* they disagree.

**Knights of the Round Table** turns that into a structured deliberation:

1. **Parallel first opinions** — every selected model answers your question at once.
2. **Anonymized debate** — each round, models see their peers' positions under *shuffled, anonymous labels* ("Member A", "Member B"…) and must cite the specific claim they disagree with. They can't pander to a brand or recognize their own previous answer's framing.
3. **Convergence detection** — the council stops when it reaches **unanimous agreement**, when positions **stagnate** (everyone stops moving), or when it hits a round cap.
4. **Synthesis on disagreement** — if there's no consensus, a configurable **chair** model writes the strongest combined answer *and* a clean minority-view section.

You watch the whole thing stream live, token by token, and inspect every round afterward.

**Want to see one?** [Read a real, unedited council debate](docs/SHOWCASE.md) — three local 8B models pick three different laptops, attack each other's claims for three rounds, and a chair synthesizes the deadlock.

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
| 🛑 **Spend caps** | Optional daily and monthly USD budgets; new runs are refused once a cap is hit (resets at local midnight / month start). |
| 💬 **Mid-debate clarification** | Add context while the council is debating; it's injected into the next round and every round after it. |
| 🔁 **Rerun & export** | Re-run any past session with the same members, roles, temperatures and overrides, or export it to Markdown. |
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

## 📸 Screenshots

<table>
<tr>
<td width="50%"><img src="docs/screenshots/debate-round.png" alt="Anonymized debate round"><br><sub><b>Anonymized debate round</b> — peers appear as Member A / B / C with structured positions, votes, dissent, and citations.</sub></td>
<td width="50%"><img src="docs/screenshots/synthesis.png" alt="Chair synthesis"><br><sub><b>Chair synthesis</b> — when the council can't reach consensus, a chair model writes the combined answer and reports the dissent.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/screenshots/session-detail.png" alt="Session result"><br><sub><b>Session result</b> — verdict banner, every member's final position, and one-click export to Markdown.</sub></td>
<td width="50%"><img src="docs/screenshots/settings.png" alt="Model settings"><br><sub><b>Settings</b> — manage models, providers, vision, keys, and pricing entirely from the UI.</sub></td>
</tr>
</table>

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

**Backend** · Python 3.12+ · FastAPI · Uvicorn · asyncio · httpx · Pydantic v2 · SQLite (WAL + FTS5) · PyMuPDF / python-docx (file extraction)
**LLM SDKs** · `anthropic` · `openai` · `google-genai` · OpenAI-compatible HTTP for xAI / Groq / OpenRouter · Ollama (local)
**Frontend** · Vue 3 · TypeScript · Pinia · Vue Router · Vite
**Testing** · pytest · pytest-asyncio · vitest · vue-test-utils

---

## 🚀 Quickstart

> **Local only.** Knights has **no authentication** by design — run it on `127.0.0.1` and keep your API keys in `data/secrets.env` (gitignored). Never expose it to a public network. See [Security](#-security).

### Docker (fastest)

```bash
docker build -t knights .
docker run -d --name knights -p 127.0.0.1:7777:7777 -v "$PWD/data:/data" knights
# → open http://127.0.0.1:7777/
```

Add API keys and models from the in-app Settings UI (or drop a `secrets.env` into the mounted `data/` directory). To use a host-side Ollama from inside the container, set `OLLAMA_BASE_URL=http://host.docker.internal:11434/v1` in `data/secrets.env`.

### From source

```bash
# 1. Backend deps (Python 3.12+)
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# 2. Frontend deps + build the SPA
cd frontend && npm install && npm run build && cd ..

# 3. Configure
cp data/settings.toml.example data/settings.toml   # if missing
cp data/pricing.toml.example  data/pricing.toml     # if missing
cp data/secrets.env.example   data/secrets.env      # then add at least one API key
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

tests/                    # 400+ pytest tests (61 files)
evals/                    # council-vs-solo accuracy eval harness
docs/                     # design docs, screenshots, SHOWCASE.md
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

- **400+ backend tests** across 61 files cover the orchestration loop, anonymization, stop conditions, parsing of malformed model output, cost math, persistence, and every API route.
- Tests are **deterministic and offline** — no real LLM calls, so the suite runs anywhere in seconds.
- The suite passes on **Python 3.12, 3.13, and 3.14**.

---

## 🔬 Does the debate actually help?

The honest question for any multi-agent system. `evals/` ships a harness that measures it instead of asserting it: for a fixed set of objective questions (reasoning traps, arithmetic traps, wording tricks — things single models get confidently wrong), it runs every member **solo** and then the full **council**, through the real HTTP API, and grades both against expected answers.

```bash
# Server running, members enabled in Settings — fully local with Ollama:
python evals/run_eval.py --members "qwen3:8b,llama3.1:8b,deepseek-r1:8b" --chair "qwen3:8b"
```

It prints a per-member vs. council accuracy table and checkpoints results to JSONL, so an interrupted run resumes instead of re-spending tokens. See [`evals/README.md`](evals/README.md) for methodology and caveats.

---

## 🔒 Security

- **No auth by design** — intended for single-user localhost use. Binding `KNIGHTS_HOST` to a non-loopback address prints an explicit warning, because the write/delete endpoints are unauthenticated.
- **Cross-site requests are refused** — write requests from another website (`Origin` not localhost) get 403, and a foreign `Host` header gets 400, so a page open in your browser can't spend your API credit or read your sessions. To reach the app from another machine, set `KNIGHTS_HOST` to that machine-facing address (a `0.0.0.0` bind only accepts `127.0.0.1`/`localhost`).
- **Keys never leave your machine** — stored in `data/secrets.env` (gitignored, `chmod 0600`) and used only to call the providers you enable.
- **No telemetry.** The only outbound traffic is to the LLM APIs you choose.
- Untrusted file/image content is sanitized before it enters prompts.

---

## ❓ FAQ

<details open>
<summary><b>Why do the models see each other's answers <i>anonymously</i>?</b></summary>

<br>

This is the core idea. If a model knew a peer answer came from "GPT-5" or "Claude," it could defer to a reputation instead of evaluating the argument — or recognize and double down on its *own* previous answer. Anonymity forces every member to **argue from substance, not brand**.

The mechanics: each round, the anonymizer builds a *fresh* `member_id → label` map (e.g. `m1→C, m2→A, m3→B`) with a random shuffle, and replaces the reader's own entry with **"You"**. So a member sees *"You said X. Member A said Y. Member B said Z."* — and because labels are **reshuffled every round**, no model can track a persistent rival across the debate. The real mapping is stored for audit, surfaced by a **"show real names"** toggle in the UI.

</details>

<details>
<summary><b>Why a debate at all — why not just ask one model, or show all answers side by side?</b></summary>

<br>

A single model gives you one confident answer, including when it's confidently wrong. Asking several and reading them side by side is better, but it dumps the reconciliation work on *you* — and it never surfaces *why* they disagree. The debate makes the models do that work: they must engage each other's specific claims, defend or revise their positions, and the system measures whether they actually converge. You get a reasoned consensus (or a clearly-labeled disagreement), not a pile of essays.

</details>

<details>
<summary><b>How does the council decide when to stop debating?</b></summary>

<br>

After every round the orchestrator checks three stop conditions:

1. **Unanimous agreement** — every member votes that it agrees with the consensus.
2. **Stagnation** — positions stop moving (each member's answer is ≥ 0.92 textually similar to its previous round). More debate won't help, so it halts.
3. **Round cap** — a configurable `max_rounds` ceiling (default 10) so it can never loop forever or burn unbounded tokens.

</details>

<details>
<summary><b>What's the "chair," and when does it step in?</b></summary>

<br>

If the council hits the round cap or stagnates *without* reaching unanimous agreement, a configurable **chair model** reads the full transcript and writes the single strongest answer — plus a clean **minority-view section** that preserves the dissent rather than papering over it. If the members *do* reach consensus, there's no chair step; the agreed answer stands.

</details>

<details>
<summary><b>Won't the models just agree with each other (groupthink)?</b></summary>

<br>

Several design choices push against it: you can seat models with deliberately opposing **roles** (e.g. skeptic vs. advocate) and different **temperatures** to seed real disagreement; a member that disagrees is *required to cite the specific peer claim* it rejects, not just vibe-dissent; each contribution carries a **confidence score**; and the anonymization removes the authority bias that makes models cave to a "famous" peer. The council also won't stop early unless agreement is *genuine* (unanimous) or progress has truly **stagnated**.

</details>

<details>
<summary><b>Can the same model sit on the council more than once?</b></summary>

<br>

Yes — and it's a feature. You can add the same model multiple times with different **roles** and **temperatures**, e.g. one Claude seat as a cautious skeptic at temp 0.4 and another as a bold advocate at temp 1.2. Each seat gets a stable `member_id`, so they're tracked independently throughout the debate.

</details>

<details>
<summary><b>What roles can I give council members?</b></summary>

<br>

Each member can be assigned an optional **role** that nudges *how* it participates. The role text is appended to that member's system prompt:

| Role | What it tells the member to do |
|---|---|
| **Default** | No extra steer — argue neutrally on the merits. |
| **Skeptic** | Probe assumptions, demand evidence, and raise plausible counter-examples before agreeing. |
| **Advocate** | Argue strongly for the position it judges most likely correct, defending it with concrete reasons. |
| **Domain expert** | Bring specialized knowledge to bear and correct vague or imprecise claims with specifics. |

Mixing roles is how you engineer productive disagreement — e.g. seat a skeptic against an advocate so the council doesn't collapse into early agreement.

</details>

<details>
<summary><b>What's the "Devil's Advocate" toggle? (and how is it different from a role?)</b></summary>

<br>

The **Devil's Advocate** is a separate, per-session toggle — not one of the roles above. When enabled, one member is designated to *actively stress-test any forming consensus, even positions it finds compelling — to steelman the opposition rather than ratify it.*

Two design details make it work without sabotaging the debate:

- **It only kicks in from round 1 onward** (not during first opinions), so the council forms genuine initial positions before anyone starts poking holes.
- **The devil's advocate is excluded from the agreement check.** Because its *job* is to perpetually disagree, counting its vote would make unanimous consensus impossible — so the stop-condition logic ignores it. The council can still converge; the advocate just guarantees the consensus was pressure-tested first. (Requires at least 2 members.)

</details>

<details>
<summary><b>Is this actually more accurate — and is it worth the extra cost?</b></summary>

<br>

It's a **quality-over-speed** tool, not a replacement for a quick one-shot prompt. Multiple independent models plus adversarial critique tend to catch errors and unstated assumptions a single pass misses, and you see each member's confidence and any dissent so you can judge for yourself. The trade-off is honest: it costs more tokens and wall-clock time, so it's meant for *important* questions — architecture decisions, research, high-stakes calls — not "what's the capital of France." Every run reports its full token and USD cost.

</details>

<details>
<summary><b>Does any of my data leave my machine?</b></summary>

<br>

The app runs entirely on `localhost`. The *only* outbound traffic is the API calls to the LLM providers **you** enable — and you can avoid even that by running fully local with Ollama. Your API keys live in `data/secrets.env` (gitignored, `chmod 0600`) and are used solely to make those calls. There is **no telemetry**.

</details>

<details>
<summary><b>Can I run it for free / fully offline?</b></summary>

<br>

Yes. Point it at a local **Ollama** instance and the council runs with zero API keys and zero cost — every model call stays on your hardware. You can also mix local and hosted models in the same council.

</details>

<details>
<summary><b>How does it handle PDFs, documents, and images?</b></summary>

<br>

Uploaded **PDF / DOCX / HTML** files are extracted to text and shared with every member. For images, a **vision pre-pass** runs first: a vision-capable model describes each image, and that description is injected into the prompt — so even text-only models can reason over visual content.

</details>

<details>
<summary><b>Why "Knights of the Round Table"?</b></summary>

<br>

The Round Table had no head — every knight sat as an equal. That's exactly the model here: anonymized peers debating on equal footing, with no single voice automatically outranking the others.

</details>

---

## 🗺️ Roadmap

- [ ] **Continue from a previous council** — seed a new session with a past debate as context.
- [ ] **Unified answer schema** — one response format enforced across all models and rounds for consistent rendering.
- [x] ~~**Mid-debate clarification**~~ — shipped: inject user context between rounds.

---

## 📄 License

[MIT](./LICENSE) © 2026 [Shota Javakhishvili](https://github.com/JShotiko)

<div align="center">
<sub>Built as a study in multi-agent LLM orchestration, async Python, and production-minded full-stack engineering.</sub>
</div>
