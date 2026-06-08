# Knights of the Round Table — LLM Council Design

**Date:** 2026-05-04
**Status:** Approved, ready for implementation planning

## Summary

A local web app that submits a single user query (with optional file uploads) to multiple LLMs in parallel, collects "first opinions," then runs an anonymized multi-round debate where the LLMs critique each other's answers and try to reach unanimous agreement. If they don't, a configured "chair" LLM produces a synthesis with a minority-view section.

The app runs locally, persists everything (sessions, files, settings, cross-session memory) across restarts, and is built so adding new LLM providers later is a single-file change.

## Goals

- Get higher-quality answers to important questions by leveraging multi-LLM disagreement and convergence.
- Run entirely on local hardware; user-owned API keys; no telemetry.
- Be extensible to new LLM providers without restructuring code.
- Provide a fast, streaming UI so the user can read members' responses live and inspect every round of debate.

## Non-goals (v1)

- Multi-user / authentication.
- Cloud deployment, Docker, mobile UI.
- Plugin entry-point system for providers (a file drop-in is enough).
- Style-normalization of peer responses (strong system-prompt instructions + label shuffling are used instead).

## Tech stack

- **Backend:** Python 3.14, FastAPI, Uvicorn, asyncio, httpx.
- **LLM SDKs:** `anthropic`, `openai`, `google-genai`, plus `httpx` for xAI/Grok via its OpenAI-compatible endpoint.
- **Files:** PyMuPDF (PDF → text + page renders), Pillow.
- **Frontend:** Jinja2 templates + HTMX + vanilla JS `EventSource` for SSE streaming. No build step.
- **Storage:** SQLite (stdlib `sqlite3`, WAL mode) + filesystem for uploads + plain files for memory and settings.

## Architecture

### Module layout

```
knights/
  providers/         claude.py, openai.py, gemini.py, grok.py, base.py (Provider protocol)
  council/           orchestrator.py, anonymizer.py, synthesizer.py, stagnation.py, prompts.py
  files/             normalize.py, passthrough.py
  storage/           db.py, uploads.py, memory.py, settings.py
  web/               app.py (FastAPI), routes/, templates/, static/, sse.py
  main.py            uvicorn entry point
data/                (gitignored) sessions.db, uploads/<session-id>/, memory.md, settings.toml, secrets.env, pricing.toml
tests/
pyproject.toml
```

Adding a new LLM = create one file in `providers/`, implement the `Provider` protocol, register it in `providers/__init__.py`'s registry dict.

### End-to-end flow for one council run

1. User submits query + files + selected LLMs + normalization toggle via the web UI.
2. Web layer creates a `session` row, writes files to `data/uploads/<session-id>/`, opens an SSE connection.
3. File pipeline runs once: native passthrough OR PyMuPDF normalization → produces a `PreparedInput` shared by all providers.
4. Council orchestrator (async):
   - **Round 0 (first opinions):** `asyncio.gather` calls all enabled providers in parallel with original query + prepared input + cross-session memory. Streams tokens to SSE tagged with real model name.
   - **Round N (debate):** anonymizer shuffles labels, builds peer-context for each LLM (everyone's last position with shuffled labels + agree/disagree votes), parallel `asyncio.gather`, parses structured `{position, agree_with_consensus, dissent_reason, confidence, citations}`.
   - Stop condition checks after each round.
   - Synthesis if no unanimous agreement.
5. Memory hook: small post-session call proposes 0–N candidate memories. UI shows them with save/discard buttons.
6. UI displays final consensus + full transcript + cost/token totals + export-to-Markdown button.

### Concurrency

One FastAPI worker; `asyncio` for parallelism. One in-flight council run at a time per session; a global `cancelled` flag in the orchestrator allows clean cancellation.

## Council orchestration algorithm

### Data structures (Pydantic)

```python
class FirstOpinion:
    member_id: str          # stable per-session ID, e.g. "m1"
    real_model: str         # "claude-opus-4-7"
    content: str
    tokens_in: int; tokens_out: int; cost_usd: float

class RoundContribution:
    member_id: str
    round_index: int        # 1, 2, 3...
    position: str           # the member's current answer
    agree_with_consensus: bool
    dissent_reason: str | None
    confidence: int         # 1-10
    citations: list[str]    # specific peer-claim references when disagreeing
```

### Anonymization

- Each LLM has a stable `member_id` (`m1`, `m2`, ...) for storage and the UI.
- For each round, the anonymizer creates a fresh `member_id → label` map (e.g. `m1→C, m2→A, m3→B`) using `random.shuffle`.
- When building peer-context for member `mX`, that round's label map is used and `mX`'s own entry is replaced with "You" so the LLM sees "You said X. Member A said Y. Member B said Z."
- The mapping is stored in `label_maps` table for audit ("show real names" toggle in UI).

### System prompt skeleton

```
You are a member of an LLM council. Other members are anonymous; you are also
anonymous to them. Do NOT reveal which model you are or speculate about which
model wrote any peer response. Argue from substance, not style.

Each round, output a JSON block matching this schema:
{ "position": "...", "agree_with_consensus": true/false,
  "dissent_reason": "...", "confidence": 1-10, "citations": [...] }
followed by your free-form reasoning.

When disagreeing, cite the specific claim you disagree with: "Member B's
claim that X is incorrect because Y."
```

The system prompt is editable in Settings (system prompt template editor) with documented placeholders.

### Round 0 — First opinions

- Build prompt: cross-session memory + system prompt + user query + prepared input (text + images).
- `asyncio.gather` all providers; stream tokens to SSE; parse the JSON block from each finished response.
- Persist `FirstOpinion` rows; tab view becomes browsable as soon as each finishes.

### Round N (≥ 1) — Debate

Per-member peer-context (shuffled labels, that round's map):

```
Round 3 standings:
You: <your last position> (your last vote: agree, conf 7)
Member A: <A's last position> (vote: disagree, "I think X because Y", conf 8)
Member B: <B's last position> (vote: agree, conf 6)

Re-evaluate. Update your position if peers raised valid points; defend it
with new arguments if not. Output the JSON block then your reasoning.
```

`asyncio.gather`, parse JSON, persist `RoundContribution` rows.

### Stop conditions (evaluated after each round)

1. **Consensus:** every member sets `agree_with_consensus = true`. Stop.
2. **Stagnation:** every member's `position` is semantically equivalent to their previous round's `position`. Cheap signal: `SequenceMatcher` ratio > 0.92 on the `position` field. Threshold configurable.
3. **Cap:** round count == 10. Stop.
4. **User stop button:** orchestrator polls a `cancelled` flag; if set, finishes the in-flight gather (don't kill mid-call to keep accounting clean), then halts.

### Synthesis

When stop reason ≠ consensus, the configured "chair" LLM (defaults to one enabled member) gets *un-anonymized* final positions plus the full debate transcript and a prompt:

> The council did not reach unanimous agreement. Read all final positions and the debate. Produce: (1) the best answer synthesizing the strongest points, (2) a 'Minority view' section listing dissenting positions and why.

Output stored as `Synthesis`, displayed alongside a "no consensus" banner.

### Devil's advocate mode

When toggled on, before round 1 a random member's system prompt gets an extra paragraph: "Your additional duty: actively probe weaknesses in any forming consensus, even positions you agree with. Steelman opposition." This member is excluded from the consensus check (their `agree_with_consensus` is informational, not blocking).

### Failure handling

- Provider call fails: retry once with backoff. Second failure → drop member from this round only, log to UI, continue with remaining members.
- Malformed JSON block: retry once asking explicitly to fix; if still bad, parse what we can, default vote to "disagree" with `dissent_reason="parse_error"`.
- Only 1 member left: skip remaining rounds, jump to synthesis.
- All members fail: mark session `failed`.

## Provider abstraction

```python
class Provider(Protocol):
    name: str
    family: str                     # "anthropic" | "openai" | "google" | "xai"
    supports_native_pdf: bool
    supports_native_images: bool

    async def stream(
        self,
        system: str,
        user_text: str,
        prepared: PreparedInput,
        on_token: Callable[[str], None],
    ) -> ProviderResult:
        ...
```

Per-provider notes:
- `claude.py` — official `anthropic` SDK, async streaming, native image + PDF blocks.
- `openai.py` — `openai` SDK async streaming. PDFs via Files API (upload once per session, reuse `file_id` across rounds).
- `gemini.py` — `google-genai` SDK, inline images, inline PDF.
- `grok.py` — OpenAI-compatible endpoint via `httpx`. Images yes; PDF unreliable → in native mode, skip PDFs for Grok with a UI warning; in normalized mode, no problem.

Token/cost accounting: each provider returns `(tokens_in, tokens_out, cost_usd)` looked up from a `pricing.toml` file editable in Settings.

## File handling

```python
class PreparedInput:
    text_chunks: list[str]    # extracted PDF text + plain-text uploads
    images: list[bytes]       # PNG bytes — page renders + uploaded jpg/png
    raw_files: list[Path]     # populated only in native passthrough mode
```

### Mode 1 — Normalize (default, fair comparison)

- For each PDF: PyMuPDF extracts text per page → `text_chunks`. Each page rendered to PNG at 150 DPI → `images`.
- For each jpg/png: bytes loaded into `images`.
- Every provider receives the same `text_chunks + images`.

### Mode 2 — Native passthrough

- `raw_files` populated; each provider's `stream()` checks `supports_native_pdf` and attaches natively (Files API for OpenAI, document content block for Claude, inline_data for Gemini).
- Providers without native support (Grok for PDFs): warn-and-skip by default.

### Safeguards

- PDFs > 50 pages in normalize mode trigger a UI warning before submit (estimated cost shown).
- Per-provider request-size caps checked pre-send; oversized requests get text-only fallback with a logged note.

## Storage

### SQLite schema (`data/sessions.db`, WAL mode)

```sql
sessions
  id TEXT PRIMARY KEY (uuid)
  created_at TEXT
  title TEXT (auto-generated from first query, user-editable)
  query TEXT
  normalize_mode TEXT  -- 'normalize' | 'native'
  enabled_members TEXT (JSON list of model names)
  devils_advocate INTEGER (0/1)
  chair_model TEXT
  status TEXT  -- 'running' | 'consensus' | 'stagnated' | 'capped' | 'cancelled' | 'failed'
  stop_reason TEXT
  total_rounds INTEGER
  total_cost_usd REAL
  cancelled INTEGER (0/1)

session_files
  session_id, filename, original_name, mime, size_bytes, path

first_opinions
  session_id, member_id, real_model, content, tokens_in, tokens_out, cost_usd, created_at

round_contributions
  session_id, round_index, member_id, label_this_round,
  position, agree_with_consensus, dissent_reason, confidence,
  citations (JSON), full_content, tokens_in, tokens_out, cost_usd, created_at

label_maps
  session_id, round_index, mapping (JSON: member_id → label)

synthesis
  session_id, content, dissent_summary, tokens_in, tokens_out, cost_usd, chair_model

memory_candidates
  id, session_id, content, status ('pending'|'saved'|'discarded'), created_at
```

Indexes on `session_id`, `created_at`, and an FTS5 virtual table over `sessions.query + first_opinions.content + synthesis.content` for cross-session search.

### Uploads

Stored at `data/uploads/<session-id>/<filename>`. Filenames sanitized. Deleted only when the session is deleted.

### Settings files

1. **`data/settings.toml`** — models, council defaults, chair model, stagnation threshold, max rounds, default normalize mode. User-editable.
2. **`data/secrets.env`** — API keys, chmod 0600, never written to SQLite, never in exports, masked in UI after save.
3. **`data/pricing.toml`** — model → $ per 1M tokens.

### Cross-session memory (`data/memory.md`)

- Plain Markdown. One bullet per fact. Top-of-file timestamp.
- Loaded into every council session as the first part of each member's system prompt (same content for all members).
- Auto-suggest after each session: a small synthesizer call proposes 0–N candidate memories → stored in `memory_candidates` → UI toast at session end with [Save] / [Discard] per candidate. Saved entries appended to `memory.md`.
- Memory tab in Settings: full Markdown editor + manual add/edit/delete + "preview as injected" view.

## Web UI & streaming

### Routes

```
GET  /                            Home: New Council form + recent sessions sidebar
GET  /sessions                    All sessions (search, filter, delete)
GET  /sessions/{id}               Session detail (live during run, archive after)
GET  /settings                    Models, API keys, council defaults, memory editor, pricing, prompt template
POST /api/council/run             Create session, kick off orchestrator
GET  /api/council/{id}/stream     SSE event stream
POST /api/council/{id}/stop       Set cancelled=1
POST /api/sessions/{id}/rerun     Clone session config, new run with optional model overrides
GET  /api/sessions/{id}/export    Markdown transcript download
POST /api/memory/candidates/{id}  save | discard
```

### Home — New Council form

- Big text area for the query.
- Drag-and-drop multi-file upload (jpg, png, pdf, txt, md). Thumbnails.
- Toggles: **Normalize files** (default on) ⇄ **Native passthrough**. **Devil's advocate** (off). **Chair model** (dropdown).
- Council member checkboxes; per-member role dropdown (default / skeptic / advocate / domain expert) and temperature/model-variant override. Minimum 2 members enforced.
- Live cost estimate based on token count of query + selected files.
- Sidebar: recent sessions list with FTS search box.

### Session detail (live)

```
┌─────────────────────────────────────────────────────────────┐
│  [← back]  "How should we structure auth?"   [Stop] [Export]│
│  Status: Round 2 in progress · 3 members · $0.18 spent      │
├─────────────────────────────────────────────────────────────┤
│  ROUND 0 — First Opinions                                   │
│  [Tab: claude-opus-4-7] [Tab: gpt-5] [Tab: gemini-2.5-pro]  │
│  ROUND 1 — Debate (anonymized)                              │
│  [Tab: Member A] [Tab: Member B] [Tab: Member C]            │
│  ROUND 2 — Debate (currently streaming)                     │
├─────────────────────────────────────────────────────────────┤
│  CONSENSUS / SYNTHESIS                                      │
│  Banner: ✓ Consensus reached  OR  ⚠ No consensus —          │
│  synthesized by chair (gpt-5)  + Minority view section      │
└─────────────────────────────────────────────────────────────┘
[Memory candidates toast] "Save 2 facts about you?" [Save] [Discard]
```

Tabs in each round are clickable while streaming continues elsewhere. Each tab shows vote (✓agree / ✗dissent), confidence, position, full reasoning. "Show real names" toggle in page header reveals real model names everywhere; off by default.

### SSE event protocol

```
event: round_started      data: {round}
event: token              data: {member_id, round, text}
event: member_finished    data: {member_id, round, vote, confidence, cost}
event: round_finished     data: {round, stop_check: continue|consensus|stagnated|capped}
event: synthesis_token    data: {text}
event: session_finished   data: {status, total_cost, memory_candidates: [...]}
event: error              data: {member_id?, message}
```

HTMX swaps DOM nodes as round-finished events arrive. Tokens stream into the active tab via a small `<script>` listening to EventSource.

### Settings page tabs

- **Models** — list, enable/disable, edit, "Add model" form (provider + model id + defaults).
- **API keys** — paste keys, masked after save, "test connection" button per provider.
- **Council** — max rounds (10), stagnation threshold (0.92), default chair, default normalize mode, default devil's advocate.
- **Memory** — markdown editor + pending candidates list.
- **Pricing** — editable table of model → $/1M in/out.
- **System prompt template** — edit with placeholders documented; reset to default.

## Error handling

| Failure | Behavior |
|---|---|
| Provider API timeout (60s) | One retry with backoff. Second failure → drop member from this round, log to UI, continue. |
| Malformed JSON block | One retry asking to fix; if still bad → parse what we can; default vote to "disagree" with `dissent_reason="parse_error"`. |
| Missing/invalid API key | Run-time self-check; UI shows red badge on the model in New Council form. |
| Only 1 member left mid-debate | Skip remaining rounds, jump to synthesis. |
| All members fail | Mark session `failed`. |
| User clicks Stop | `cancelled=1` flag; finish in-flight gather; halt. Synthesis runs on partial data with a "stopped early" banner. |
| Server crashes mid-run | On startup, mark `running` sessions as `failed` with stop_reason="server_restarted". User can re-run from session detail. |
| File upload too large | Reject at upload. Soft caps: 50 MB/file, 200 MB/session (configurable). |
| Context window exceeded | Pre-flight token estimate; refuse with friendly message suggesting "split the PDF" or "use native mode for that provider." |

## Security

- Bind to `127.0.0.1` only by default. LAN binding requires explicit toggle in `settings.toml` + warning.
- API keys in `data/secrets.env` (chmod 0600 on macOS). Never in SQLite, never in exports, masked in UI.
- File-upload paths sanitized; uploads served only via authenticated routes; never executed.
- No telemetry; only outbound calls are to LLM providers.
- `data/` gitignored from project start.

## Testing strategy

- **Unit tests:** anonymization (label-shuffle correctness, "You" replacement), stagnation detector (similarity edge cases), JSON-block parser (malformed inputs), file normalizer (PDF→text+images, image-only PDFs, password-protected).
- **Provider tests:** `FakeProvider` (deterministic, scriptable) used in most council orchestration tests — no network.
- **Integration test:** full council with fake providers through real SSE → asserts stop conditions trigger correctly.
- **Manual smoke test** before each milestone: real Claude + GPT call.
- No live-LLM tests in CI (flaky and costs money). A "live smoke" script run before releases.

## Build sequence (vertical slices)

Each slice ends with the app fully working at that capability — no half-built states.

1. **Slice 1 — Single-shot, single-LLM minimum.** FastAPI scaffold, settings/secrets, one provider (Claude), text-only query, no rounds, just first opinion + storage. End-to-end SSE working.
2. **Slice 2 — Multi-LLM first opinions.** Add OpenAI, Gemini, Grok. Parallel `asyncio.gather`. Tab view in UI.
3. **Slice 3 — Debate loop.** Anonymization, peer context, structured JSON block, stagnation detection, cap=10, synthesis.
4. **Slice 4 — Files.** PyMuPDF normalize + native passthrough toggle.
5. **Slice 5 — Memory.** Cross-session memory injection + auto-suggest candidates + Memory tab.
6. **Slice 6 — Polish.** Search (FTS), export, re-run, role/temperature/devil's advocate, system prompt editor, cost dashboard, stop button, tests rounded out.

## Open questions / future work

- Whether to add a "fact-check pass" where one member is asked to verify peer claims against external search (would need a search tool).
- Whether the chair should be auto-rotated per session for fairness.
- A "compare councils" view that runs the same query through different council compositions side-by-side.
- These are all v2 candidates.
