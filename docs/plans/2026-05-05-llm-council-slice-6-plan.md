# Knights of the Round Table — Slice 6 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Final polish — cross-session memory, full-text search, Markdown export, session re-run, devil's advocate mode, per-member role assignments + temperature overrides, system-prompt template editor.

**Architecture:** Memory lives at `data/memory.md` and injects into every council session's system prompt. After each session, a small "auto-suggest" LLM call proposes candidate memory entries → stored in `memory_candidates` table → UI toast offers save/discard. SQLite FTS5 virtual table indexes sessions for cross-session search on the `/sessions` page. Re-run clones the session config (query + members + files + flags) and starts a new run. Devil's advocate is a per-run toggle that picks one random member to steelman opposition; their vote is informational, not consensus-blocking. Role assignments + temperature are per-member overrides on the New Council form. System prompt template editor adds a Settings tab that overrides `_BASE` in `prompts.py`.

**Tech Stack:** No new external deps. Uses SQLite FTS5 (built into stdlib `sqlite3` since Python 3.11+ on most builds — confirm at build time).

**Reference:** `docs/plans/2026-05-04-llm-council-design.md`, all prior slice plans.

**Snapshot points:** clean working state, all tests pass.

---

## Slice 6 scope

**In:**
- **Cross-session memory** — `data/memory.md` injected into system prompt; auto-suggest after sessions; Memory tab in Settings.
- **FTS5 search** — SQLite virtual table; `/sessions` page gets a search box.
- **Markdown export** — `GET /api/sessions/{id}/export` returns full transcript.
- **Re-run** — `POST /api/sessions/{id}/rerun` creates a new session with the same config and starts it.
- **Devil's advocate** — per-run checkbox; selected member excluded from consensus.
- **Per-member roles** — per-LLM dropdown: default / skeptic / advocate / domain-expert; appended to system prompt.
- **Per-member temperature** — per-LLM input override; threaded into provider call.
- **System prompt template editor** — Settings tab; placeholder-aware.

**Out (deferred / declined):**
- Variant overrides (different model variants per member) — covered by adding distinct models in Settings.
- Backup/restore zip of `data/` — left for the user to do manually.
- Live partial-rendering of debate rounds (currently does single reload on session_finished) — acceptable as-is.
- OpenAI Files API native PDF (Slice 5 deferred this; staying deferred).

---

## Task 1: `data/memory.md` reader + writer + injection

**Files:**
- Create: `knights/storage/memory.py` — `load_memory(path)`, `save_memory(path, text)`
- Modify: `knights/web/runner.py` — load memory from disk and pass to `build_system_prompt(memory=...)`
- Modify: `knights/web/deps.py` — `AppState` exposes `memory_path` helper (or just compute at load time)
- Create: `tests/test_storage_memory.py`

```python
# knights/storage/memory.py
from pathlib import Path

def load_memory(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(errors="replace")

def save_memory(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    import os
    os.replace(tmp, path)
```

In `runner.run_session`, replace the hardcoded `memory=""` with `memory=load_memory(state.data_dir / "memory.md")`. Pass `state` (or its `data_dir`) into `run_session` — the route already passes through `db/settings/secrets/pricing`, add `data_dir` as a kwarg.

Tests cover round-trip + missing-file fallback.

---

## Task 2: `memory_candidates` DB table + CRUD

**Files:**
- Modify: `knights/storage/db.py` — add table, `MemoryCandidate` dataclass, `save_memory_candidate`, `list_memory_candidates(status=None)`, `update_candidate_status(id, status)`
- Modify: `tests/test_storage_db.py` — append CRUD tests

```sql
CREATE TABLE IF NOT EXISTS memory_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',  -- 'pending' | 'saved' | 'discarded'
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_mc_status ON memory_candidates(status);
```

---

## Task 3: Auto-suggest memory after session end

**Files:**
- Create: `knights/council/memory_suggest.py` — `propose_memories(*, session, transcript, chair_provider) -> list[str]`
- Modify: `knights/web/runner.py` — after `session_finished`, call `propose_memories` and persist candidates as `pending`
- Create: `tests/test_council_memory_suggest.py`

The chair LLM gets a small prompt: "From this session's debate, propose 0–3 short durable facts about the user worth remembering for future sessions. Output one per line, prefixed with `- `, or 'none' if nothing meaningful." Parse lines starting with `- `; persist each as a `MemoryCandidate(session_id=..., content=..., status='pending')`.

The runner emits a `memory_candidates` SSE event with `{candidates: [{id, content}, ...]}` so the UI can show a save/discard toast on the session detail page.

If the chair call fails, log a warning and continue (no session failure).

---

## Task 4: Memory candidate save/discard endpoints

**Files:**
- Modify: `knights/web/app.py` — `POST /api/memory/candidates/{id}/save` and `POST /api/memory/candidates/{id}/discard`
- Modify: `knights/web/templates/session.html` — JS toast renderer when SSE memory_candidates event arrives
- Create: `tests/test_web_memory.py`

Save action: append the candidate's content to `data/memory.md` (with a `- ` bullet prefix and a trailing newline), then `update_candidate_status(id, 'saved')`. Discard: `update_candidate_status(id, 'discarded')`. Both return JSON `{ok: true}`.

The session detail page's existing JS handles `memory_candidates` SSE events: pop a small toast UI with each candidate's text and `[Save] [Discard]` buttons. Click → fetch the appropriate endpoint → remove the toast.

---

## Task 5: Memory tab in Settings

**Files:**
- Modify: `knights/web/app.py` — `_render_settings` adds memory tab; `POST /settings/memory` saves textarea content
- Modify: `knights/web/templates/settings.html` (add Memory tab nav)
- Create: `knights/web/templates/settings_memory.html` (markdown textarea + pending candidates list)
- Create: `tests/test_web_settings_memory.py`

Tab shows:
- A `<textarea>` containing the current `memory.md` text. Save button POSTs to `/settings/memory`.
- Below: a list of `pending` `memory_candidates` with save/discard buttons (so the user can review past unaddressed candidates from the Settings page, not just the toast).

---

## Task 6: FTS5 search across sessions

**Files:**
- Modify: `knights/storage/db.py` — create FTS5 virtual table + triggers to keep it in sync
- Modify: `knights/web/app.py` — `/sessions` route accepts `?q=...` query
- Modify: `knights/web/templates/home.html` (or create `sessions.html`) — search box on the All Sessions page; render results
- Create: `tests/test_search.py`

```sql
CREATE VIRTUAL TABLE IF NOT EXISTS sessions_fts USING fts5(
    session_id UNINDEXED,
    title,
    query,
    content,            -- concatenated first_opinions + synthesis content
    tokenize = 'porter unicode61'
);
```

Plus triggers (or manual upsert calls in `save_first_opinion`/`save_synthesis`) to keep FTS5 in sync. Manual upsert is simpler; do that.

`/sessions?q=foo` runs `SELECT session_id FROM sessions_fts WHERE sessions_fts MATCH ?` and returns the matching sessions ordered by `rank`. Without `q`, returns the existing recent-sessions list.

If FTS5 is unavailable in the SQLite build, fall back to plain `LIKE '%foo%'`. Detect at startup with `conn.execute("PRAGMA module_list").fetchall()` checking for `'fts5'`.

---

## Task 7: Markdown export

**Files:**
- Create: `knights/web/export.py` — `render_markdown(*, session, first_opinions, rounds, synthesis, label_maps, session_files)`
- Modify: `knights/web/app.py` — `GET /api/sessions/{id}/export` returns `text/markdown`
- Create: `tests/test_web_export.py`

Markdown structure:

```markdown
# {title}

**Query:** {query}
**Status:** {status} · **Stop reason:** {stop_reason}
**Date:** {created_at}
**Members:** {comma-separated real model names}
**Total cost:** ${total_cost}

## Attached files
- {original_name} ({mime}, {size_bytes} bytes)

## Round 0 — First Opinions

### {real_model_1}
{content}

### {real_model_2}
{content}

## Round 1
**Label map:** {member_id} → {label}, ...

### {real_model} (Member {label})
- Vote: {agree/disagree} · Confidence: {confidence}
- Position: {position}
- Dissent: {dissent_reason}
- Citations: {bullet list}

{free_text}

...

## Synthesis (or Consensus)
{content}

### Minority view
{dissent_summary}
```

Returned with `Content-Disposition: attachment; filename="<session-title>.md"`.

---

## Task 8: Session re-run

**Files:**
- Modify: `knights/web/app.py` — `POST /api/sessions/{id}/rerun`
- Modify: `knights/web/templates/session.html` (add Re-run button at the bottom)
- Create: `tests/test_web_rerun.py`

Re-run:
1. Loads the original session.
2. Creates a NEW session with the same `query`, `enabled_members`, `normalize_mode`, `devils_advocate`, `chair_model`.
3. Copies `session_files` rows (and re-uses the existing files on disk — they're idempotent).
4. Schedules the new session's `run_session` and redirects to its detail page.

Optional model override via form fields (`?member=...&member=...`) — for v1, accept the same members; an "Edit and re-run" link goes back to the home form pre-filled.

---

## Task 9: Devil's advocate mode

**Files:**
- Modify: `knights/web/templates/home.html` (add checkbox)
- Modify: `knights/web/app.py` — `run_council` reads `devils_advocate: str = Form("")`
- Modify: `knights/storage/db.py` (already has `devils_advocate` column on sessions; just persist it)
- Modify: `knights/web/runner.py` — when `session.devils_advocate` is true, randomly pick a member id at the start of round 1; that member's system prompt gets an extra paragraph; the consensus check ignores their `agree_with_consensus` value
- Modify: `knights/council/orchestrator.py` `run_debate_round` — accept an optional `devils_advocate_member_id` and pass it into the per-member system prompt builder
- Create: `tests/test_devils_advocate.py`

The DA paragraph appended:
```
Your additional duty in this council: actively probe weaknesses in any
forming consensus, even positions you agree with. Steelman opposition.
```

In the runner, after building member_map, pick `da_member = random.choice(list(member_map.keys())) if session.devils_advocate else None`. Pass `da_member` to `run_debate_round`. The orchestrator's `run_one(member_id)` checks `if member_id == da_member: system_prompt += "\n\n" + DA_BLOCK`.

In the runner's consensus check:
```python
non_da_contribs = [c for mid, c in contribs_dict.items() if mid != da_member]
all_agree = all(c.agree_with_consensus for c in non_da_contribs) and len(non_da_contribs) > 0
```

---

## Task 10: Per-member role assignments

**Files:**
- Modify: `knights/web/templates/home.html` — per-member role dropdown
- Modify: `knights/web/app.py` — `run_council` reads `role[]` lists keyed by member name
- Modify: `knights/storage/db.py` — add `roles` JSON column on `sessions` (or new `session_member_roles` table)
- Modify: `knights/web/runner.py` — pass per-member roles into `run_debate_round`
- Modify: `knights/council/orchestrator.py` — `run_debate_round` accepts `roles: dict[str, str]` and appends role text to each member's system prompt
- Create: `tests/test_roles.py`

Role text additions (appended to system prompt for that member):
- `default` — no addition
- `skeptic` — "You are the council's skeptic. Probe assumptions and demand evidence."
- `advocate` — "You are the council's advocate. Argue strongly for the most likely-correct position."
- `domain-expert` — "You are the council's domain expert. Bring specialized knowledge to bear and correct vague claims."

Form field encoding: parallel lists `member_role[]` aligned with `member[]`.

---

## Task 11: Per-member temperature override

**Files:**
- Modify: `knights/web/templates/home.html` — per-member temperature input
- Modify: `knights/web/app.py` — read `member_temp[]` as parallel list (float, default 1.0)
- Modify: `knights/storage/db.py` — add `temperatures` JSON column on `sessions`
- Modify: each provider's `stream()` to accept an optional `temperature` arg
- Modify: `knights/council/orchestrator.py` `_provider_call` — pass `temperature` from per-member dict
- Create: `tests/test_temperatures.py`

For each provider:
- Anthropic: pass `temperature=temp` to `client.messages.stream(...)` (already supports it)
- OpenAI/Grok: pass `temperature=temp` to `client.chat.completions.create(...)`
- Gemini: include `temperature` in the `config` dict

Form encoding: parallel `member_temp[]` aligned with `member[]`. Default 1.0 if blank.

---

## Task 12: System prompt template editor

**Files:**
- Modify: `knights/storage/settings.py` — `Settings` gains `system_prompt_template: str` (or store separately in `settings.toml` under `[council]`)
- Modify: `knights/council/prompts.py` — `build_system_prompt` accepts the template; falls back to `_BASE`
- Modify: `knights/web/runner.py` — pass `state.settings.council.system_prompt_template` into `build_system_prompt`
- Modify: `knights/web/templates/settings_council.html` (add textarea below other settings)
- Modify: `knights/web/app.py` — `save_council` accepts `system_prompt_template: str`
- Create: `tests/test_prompt_editor.py`

Placeholders: `{memory}` for the memory block. Document above the textarea: "Use `{memory}` where the user-memory block should be inserted; defaults are restored if blank."

---

## Task 13: Wire `memory` into peer-context for debate rounds (carry-over)

**Files:**
- Modify: `knights/web/runner.py` — pass `memory` and `system_prompt_template` to `build_system_prompt` once when building `OrchestratorContext`
- Verify: existing tests still pass

This is mostly a sanity check that Tasks 1, 9, 10, 12 all share the same prompt-build pipeline.

---

## Task 14: Boot check + final suite verification

- Fresh DB: server boots, all tables incl. `memory_candidates` and `sessions_fts`.
- Memory roundtrip: edit memory.md via Settings → restart → memory still there.
- Search roundtrip: create session, search for query keyword, see it.
- Export roundtrip: download .md, eyeball it.

Full suite green: target ~245-260 tests after Slice 6.

---

## Slice 6 acceptance criteria

- [ ] `pytest -v` passes all tests.
- [ ] `data/memory.md` is loaded into every session's system prompt.
- [ ] After each session, candidate memories appear in the SSE stream and on session detail.
- [ ] Memory tab in Settings: edit, save, list pending candidates.
- [ ] `/sessions?q=foo` returns matching sessions via FTS5 (or LIKE fallback).
- [ ] `GET /api/sessions/{id}/export` downloads a Markdown file.
- [ ] `POST /api/sessions/{id}/rerun` creates a new session and starts it.
- [ ] Devil's advocate checkbox: when enabled, one member's vote doesn't block consensus.
- [ ] Per-member roles + temperature: form accepts them, runner passes them through, providers honor them.
- [ ] System prompt template editor: edit template, save, next session uses it.

---

## Cross-cutting reminders

- @superpowers:test-driven-development applies throughout.
- After each task: `.venv/bin/python -m pytest -v` to confirm no regressions.
- This slice modifies the system prompt builder several ways (memory, role, DA paragraph, custom template). Keep the precedence order documented: `template (or _BASE) + memory + role + DA`.
- FTS5 may not be available in some SQLite builds. Detect and degrade gracefully.
- Memory.md is plain text; don't write user content unescaped into HTML elsewhere. Settings tab uses a `<pre>` or textarea, no risk.
