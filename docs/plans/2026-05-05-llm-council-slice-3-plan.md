# Knights of the Round Table — Slice 3 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add the multi-round debate loop. After Round 0 (first opinions, already working), the council enters a structured debate where each LLM sees the others' anonymized positions and votes on agreement. The loop ends on unanimous consensus, stagnation, or the safety cap. If no consensus, a configured "chair" LLM synthesizes a final answer.

**Architecture:** Extend the existing orchestrator with a debate loop. Add three new DB tables (`round_contributions`, `label_maps`, `synthesis`). New modules: `council/anonymizer.py`, `council/stagnation.py`, `council/synthesizer.py`, `council/parser.py`. Round 0 stays in `first_opinions` (raw answers, no structured fields). Round 1+ uses `round_contributions` with structured `{position, agree_with_consensus, dissent_reason, confidence, citations}` parsed from each LLM response.

**Tech Stack:** No new external deps. Uses stdlib `difflib.SequenceMatcher`, `json`, `re`.

**Reference:** `docs/plans/2026-05-04-llm-council-design.md`, `docs/plans/2026-05-04-llm-council-slice-2-plan.md`

**Snapshot points:** clean working state, all tests pass.

---

## Slice 3 scope

**In:**
- `round_contributions`, `label_maps`, `synthesis` DB tables.
- JSON-block parser (with retry on malformed).
- Anonymizer with per-round shuffled labels + "You" replacement.
- Stagnation detector via `difflib.SequenceMatcher` on `position` text.
- Peer-context builder for each member's debate-round prompt.
- Multi-round orchestrator with stop conditions: consensus / stagnation / cap=10 / user-cancelled.
- Synthesizer: chair LLM produces final answer + minority view when no consensus.
- Stop button: `POST /api/council/{id}/stop` sets a DB flag, orchestrator polls between rounds.
- Round-by-round UI: each round renders with anonymized labels (Member A, B, C…), "show real names" toggle reveals real models, structured-fields panel (vote / confidence / position / dissent reason).
- Synthesis rendering at the bottom of the session detail page.

**Out (deferred):**
- Settings UI page → next slice.
- File uploads → Slice 4 (was Slice 5 in the original numbering, but next after Settings UI).
- Cross-session memory → Slice 5.
- Export, search, devil's advocate, role assignments, system-prompt editor → Slice 6.

---

## Task 1: DB schema additions

**Files:**
- Modify: `knights/storage/db.py` — extend `SCHEMA`, add new dataclasses + CRUD methods
- Modify: `tests/test_storage_db.py` — add tests for new tables and CRUD

**Tables to add to `SCHEMA`:**

```sql
CREATE TABLE IF NOT EXISTS round_contributions (
    session_id TEXT NOT NULL,
    round_index INTEGER NOT NULL,
    member_id TEXT NOT NULL,
    label_this_round TEXT NOT NULL,
    position TEXT NOT NULL,
    agree_with_consensus INTEGER NOT NULL,
    dissent_reason TEXT,
    confidence INTEGER NOT NULL,
    citations TEXT NOT NULL,            -- JSON list
    full_content TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (session_id, round_index, member_id),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_rc_session_round ON round_contributions(session_id, round_index);

CREATE TABLE IF NOT EXISTS label_maps (
    session_id TEXT NOT NULL,
    round_index INTEGER NOT NULL,
    mapping TEXT NOT NULL,              -- JSON: {member_id: label}
    PRIMARY KEY (session_id, round_index),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS synthesis (
    session_id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    dissent_summary TEXT NOT NULL,
    chair_model TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
```

**Dataclasses to add:**

```python
@dataclass
class RoundContribution:
    session_id: str
    round_index: int
    member_id: str
    label_this_round: str
    position: str
    agree_with_consensus: bool
    dissent_reason: str
    confidence: int
    citations: list[str]
    full_content: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    created_at: str = field(default_factory=_now)


@dataclass
class Synthesis:
    session_id: str
    content: str
    dissent_summary: str
    chair_model: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    created_at: str = field(default_factory=_now)
```

**CRUD methods on `Database`:**

```python
def save_round_contribution(self, c: RoundContribution) -> None: ...
def list_round_contributions(self, session_id: str, round_index: int | None = None) -> list[RoundContribution]: ...
def save_label_map(self, session_id: str, round_index: int, mapping: dict[str, str]) -> None: ...
def get_label_map(self, session_id: str, round_index: int) -> dict[str, str] | None: ...
def save_synthesis(self, s: Synthesis) -> None: ...
def get_synthesis(self, session_id: str) -> Synthesis | None: ...
def set_session_cancelled(self, session_id: str) -> None: ...   # sets cancelled=1
def get_session_cancelled(self, session_id: str) -> bool: ...
def increment_session_rounds(self, session_id: str, total_rounds: int) -> None: ...
```

### Step-by-step (TDD)

1. Write failing tests in `tests/test_storage_db.py` for: schema tables exist; round_contribution CRUD; label_map CRUD; synthesis CRUD; cancelled flag.
2. Run → FAIL.
3. Add the SCHEMA, dataclasses, methods.
4. Run → all green; full suite ~46.
5. Snapshot.

---

## Task 2: JSON-block parser

**Files:**
- Create: `knights/council/parser.py`
- Create: `tests/test_council_parser.py`

**Spec:** Each LLM response in rounds 1+ is expected to start with a fenced JSON code block:

````
```json
{
  "position": "...",
  "agree_with_consensus": true,
  "dissent_reason": null,
  "confidence": 8,
  "citations": ["Member A's claim X is correct"]
}
```

Followed by free-form reasoning.
````

The parser:
- Returns a `ParsedContribution` dataclass with `position, agree_with_consensus, dissent_reason, confidence, citations, free_text`.
- On missing/malformed JSON: returns `ParsedContribution` with default-ish values + `parse_ok=False` so the orchestrator can retry once.

```python
@dataclass
class ParsedContribution:
    position: str
    agree_with_consensus: bool
    dissent_reason: str
    confidence: int
    citations: list[str]
    free_text: str
    parse_ok: bool


_BLOCK_RE = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL)
# Fallback: also accept a bare {...} JSON object at the start.
_BARE_RE = re.compile(r"^\s*(\{.*?\})\s*", re.DOTALL)


def parse_contribution(content: str) -> ParsedContribution:
    m = _BLOCK_RE.search(content) or _BARE_RE.search(content)
    if not m:
        return ParsedContribution(
            position="", agree_with_consensus=False,
            dissent_reason="parse_error", confidence=0,
            citations=[], free_text=content, parse_ok=False,
        )
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError:
        return ParsedContribution(
            position="", agree_with_consensus=False,
            dissent_reason="parse_error", confidence=0,
            citations=[], free_text=content, parse_ok=False,
        )
    free_text = (content[:m.start()] + content[m.end():]).strip()
    return ParsedContribution(
        position=str(data.get("position", "")),
        agree_with_consensus=bool(data.get("agree_with_consensus", False)),
        dissent_reason=str(data.get("dissent_reason") or ""),
        confidence=int(data.get("confidence", 0) or 0),
        citations=[str(x) for x in (data.get("citations") or [])],
        free_text=free_text,
        parse_ok=True,
    )
```

Tests cover: happy path; missing block; malformed JSON; bare JSON object (no fence); JSON with mixed nulls.

---

## Task 3: Anonymizer + label maps

**Files:**
- Create: `knights/council/anonymizer.py`
- Create: `tests/test_council_anonymizer.py`
- Modify: `knights/council/members.py` (or anonymizer.py) — add `replace_self_with_you` helper

**Spec:**

```python
def shuffle_labels(member_ids: list[str], seed: int | None = None) -> dict[str, str]:
    """Return {member_id: label} where labels are A, B, C, ...
    randomly assigned. seed lets tests pin the order."""
    labels = [chr(ord('A') + i) for i in range(len(member_ids))]
    if seed is not None:
        rng = random.Random(seed)
        rng.shuffle(labels)
    else:
        random.shuffle(labels)
    return dict(zip(member_ids, labels))


def render_peer_context(
    *,
    label_map: dict[str, str],          # {member_id: label}
    self_id: str,
    last_contributions: dict[str, dict],  # {member_id: {position, agree_with_consensus, dissent_reason, confidence}}
) -> str:
    """Build the 'Round N standings:' string with self replaced by 'You'."""
    lines = []
    # Self line first.
    if self_id in last_contributions:
        s = last_contributions[self_id]
        lines.append(
            f"You: {s['position']} (your last vote: "
            f"{'agree' if s['agree_with_consensus'] else 'disagree'}, "
            f"confidence {s['confidence']})"
        )
    for mid, label in sorted(label_map.items(), key=lambda kv: kv[1]):
        if mid == self_id:
            continue
        c = last_contributions.get(mid)
        if c is None:
            continue
        vote = "agree" if c["agree_with_consensus"] else "disagree"
        dissent = f", dissent: \"{c['dissent_reason']}\"" if c.get("dissent_reason") else ""
        lines.append(
            f"Member {label}: {c['position']} (vote: {vote}{dissent}, "
            f"confidence {c['confidence']})"
        )
    return "\n".join(lines)
```

Tests:
- `shuffle_labels` with same seed produces stable mapping; different seeds differ; all labels assigned exactly once.
- `render_peer_context` puts `You:` first, replaces self correctly, omits members with no contribution yet, formats vote and dissent.

---

## Task 4: Stagnation detector

**Files:**
- Create: `knights/council/stagnation.py`
- Create: `tests/test_council_stagnation.py`

**Spec:**

```python
from difflib import SequenceMatcher


def has_stagnated(
    current: dict[str, str],   # {member_id: position}
    previous: dict[str, str],
    *,
    threshold: float = 0.92,
) -> bool:
    """Return True iff every member's position is at or above the similarity
    threshold to their previous-round position. Members missing from either
    side are treated as 'changed' (not stagnated)."""
    if not current or not previous:
        return False
    if set(current) != set(previous):
        return False
    for mid, now in current.items():
        ratio = SequenceMatcher(None, now or "", previous.get(mid) or "").ratio()
        if ratio < threshold:
            return False
    return True
```

Tests:
- Identical positions → stagnated.
- All members differ → not stagnated.
- One member changed, one same → not stagnated.
- Empty maps → not stagnated.
- Threshold respected (e.g., 0.93 vs 0.92 boundary).

---

## Task 5: Update system prompt for debate

**Files:**
- Modify: `knights/council/prompts.py`
- Modify: `tests/test_prompts.py`

**What changes:** add a `build_debate_user_message(round_index, peer_context, query)` function that produces the per-round user message. The system prompt stays mostly the same but explicitly requests the JSON block for debate rounds.

```python
def build_debate_user_message(
    *,
    round_index: int,
    peer_context: str,
    original_query: str,
) -> str:
    return (
        f"Original question:\n{original_query}\n\n"
        f"Round {round_index} standings:\n{peer_context}\n\n"
        "Re-evaluate. Update your position if peers raised valid points; "
        "defend it with new arguments if not.\n\n"
        "Output a fenced JSON block first:\n"
        "```json\n"
        '{ "position": "...",\n'
        '  "agree_with_consensus": true|false,\n'
        '  "dissent_reason": null|"...",\n'
        '  "confidence": 1-10,\n'
        '  "citations": ["specific peer claim you reference, if any"] }\n'
        "```\n"
        "Then your reasoning.\n"
        "When disagreeing, cite the specific claim you disagree with: "
        "\"Member X's claim that ... is incorrect because ...\""
    )
```

Tests check the output contains `Round N standings:`, the JSON template, and the original query.

---

## Task 6: Run one debate round

**Files:**
- Modify: `knights/council/orchestrator.py` — add `run_debate_round`
- Create: `tests/test_orchestrator_debate.py`

**Spec:** `run_debate_round` runs all members for one debate round in parallel via `asyncio.gather`. For each member: build peer-context using `render_peer_context`, call `provider.stream(...)` with the system prompt and per-member user message, parse the JSON block, persist a `RoundContribution`. On parse failure, retry once with an explicit "previous response was malformed" hint. Returns the dict `{member_id: RoundContribution}` for the round.

```python
async def run_debate_round(
    *,
    ctx: OrchestratorContext,
    db: Database,
    session: Session,
    round_index: int,                                    # 1, 2, 3...
    member_map: dict[str, str],                          # {member_id: model_name}
    label_map: dict[str, str],                           # for this round
    last_contribs: dict[str, dict],                      # {member_id: dict-shaped contribution}
    providers: dict[str, Provider],                      # built once per session
    on_token: Callable[[str, int, str], None],           # (member_id, round_index, text)
    on_member_finished: Callable[[str, RoundContribution], None] | None = None,
) -> dict[str, RoundContribution]:
    ...
```

Tests use `FakeProvider` instances that yield scripted responses including a JSON block. Cover:
- Happy path: 2 members, both produce parseable JSON, both persisted.
- Parse failure on first attempt → retry succeeds → persisted.
- Parse failure even on retry → contribution persisted with `dissent_reason="parse_error"` and `agree_with_consensus=False`.

---

## Task 7: Synthesizer

**Files:**
- Create: `knights/council/synthesizer.py`
- Create: `tests/test_council_synthesizer.py`

**Spec:** Calls the chair LLM with un-anonymized final positions and the full debate transcript, asks for the synthesis + minority view, persists `Synthesis` row.

```python
async def synthesize(
    *,
    db: Database,
    session: Session,
    chair_provider: Provider,
    rounds: list[list[RoundContribution]],   # rounds[i] = contributions in round i+1
    first_opinions: list[FirstOpinion],
    on_token: Callable[[str], None],
) -> Synthesis:
    """Build a transcript prompt, ask the chair to synthesize, persist + return."""
    ...
```

The prompt:

```
The council did not reach unanimous agreement. Here is the full debate
(real model names):

[Round 0 — First Opinions]
- {model}: {first opinion content excerpt}
- ...

[Round 1] (...) [Round 2] (...) etc.

Final positions:
- {model}: {position} (vote: {agree/disagree}, confidence {conf})
- ...

Produce:
1. The best answer synthesizing the strongest points across the debate.
2. A "Minority view" section listing dissenting positions and why.
```

Test uses a FakeProvider as chair, asserts the persisted `Synthesis` row has the streamed text in `content` and a non-empty `dissent_summary` extracted from the response (we just save the whole answer as `content`, and parse a "Minority view:" trailing section into `dissent_summary` if present; otherwise `dissent_summary=""`).

---

## Task 8: Multi-round runner with stop conditions

**Files:**
- Modify: `knights/web/runner.py` `run_session`
- Modify: `tests/test_runner_multi_member.py` (existing parallel test still passes; add multi-round tests)
- Create: `tests/test_runner_debate.py`

**Spec:** After Round 0 (first opinions, current behavior), enter the debate loop:

```
for round_index in range(1, max_rounds + 1):
    # Check user-stop
    if db.get_session_cancelled(session.id):
        break
    # Build label map for this round, persist
    label_map = shuffle_labels(list(member_map.keys()))
    db.save_label_map(session.id, round_index, label_map)
    # Build last_contribs from previous round (or first_opinions for round 1)
    last = build_last_contribs(...)
    # Run all members
    contribs = await run_debate_round(...)
    # Stop conditions
    if all_agree(contribs):
        stop_reason = "consensus"
        break
    if round_index >= 2 and has_stagnated(positions(contribs), positions(prev_contribs)):
        stop_reason = "stagnated"
        break
    if round_index == max_rounds:
        stop_reason = "capped"
        break
    prev_contribs = contribs

if stop_reason != "consensus":
    synthesis = await synthesize(...)

emit session_finished
```

Stop reasons: `"consensus"`, `"stagnated"`, `"capped"`, `"cancelled"`, plus `"failed"` if all members fail.

For stagnation comparison, build "prev positions" from the contribution rows. Round 1 → no prev (no stagnation possible). Round 2+ → can stagnate.

For round 1's `last_contribs` input: each first_opinion is mapped to `{position: opinion.content, agree_with_consensus: False, dissent_reason: "", confidence: 5}` so the LLM has something to react to in the peer context.

`max_rounds` comes from `settings.council.max_rounds`.

Tests:
- 2 fake providers that ALWAYS agree → reaches consensus at round 1, no synthesis.
- 2 fake providers that always disagree (different positions every round) → caps out at max_rounds=3, synthesis runs.
- 2 fake providers with identical positions in rounds 1 and 2 → stagnation detected at round 2, synthesis runs.
- User stop → `cancelled` flag mid-run → loop exits, synthesis runs on partial data.

---

## Task 9: Stop button endpoint

**Files:**
- Modify: `knights/web/app.py` (add `POST /api/council/{id}/stop`)
- Modify: `tests/test_web_run.py` or new `tests/test_web_stop.py`

```python
@app.post("/api/council/{session_id}/stop")
async def stop_council(session_id: str) -> dict:
    s = db.get_session(session_id)
    if s is None:
        raise HTTPException(404)
    db.set_session_cancelled(session_id)
    return {"ok": True}
```

The orchestrator polls `db.get_session_cancelled` between rounds (already designed in Task 8).

Test posts /run, immediately posts /stop, asserts that within a short timeout the session status moves to a terminal state (`cancelled` or whatever stop_reason is set), and a `session_finished` or `session_failed` event is emitted on the SSE stream.

---

## Task 10: Round-by-round UI

**Files:**
- Modify: `knights/web/app.py` `session_detail` (load all rounds + label maps, build view-model)
- Modify: `knights/web/templates/session.html` (render N rounds with anonymized labels)
- Modify: `knights/web/static/app.css`

**View model passed to template:**

```python
{
    "session": ...,
    "first_opinions": [...],          # round 0
    "rounds": [                       # rounds 1..N
        {
            "index": 1,
            "label_map": {"m1": "B", "m2": "A"},   # for "show real names" toggle
            "contributions": [
                {
                    "member_id": "m1",
                    "label": "B",
                    "real_model": "claude-opus-4-7",
                    "position": "...", "vote": "agree", "confidence": 8,
                    "dissent_reason": "...",
                    "free_text": "...",
                },
                ...
            ],
        },
        ...
    ],
    "synthesis": ...,                 # or None
    "per_member": [...],
    "total_tokens_in": ..., "total_tokens_out": ...,
    "stop_reason": ...,
}
```

**Template additions:**

For each round, render a `<section class="round" data-round="N">` with:
- An h3 saying `Round N — Debate (anonymized)` with a "Show real names" toggle
- Tabs for each Member labeled by `label`. `data-real-model` and `data-member-id` attributes for the JS toggle.
- Inside each panel: vote badge, confidence pill, position, dissent reason if any, full reasoning.

Synthesis section at the bottom:
```html
{% if synthesis %}
<section class="synthesis">
  <h3>{% if session.stop_reason == "consensus" %}Consensus{% else %}Synthesis ({{ stop_reason }}){% endif %}</h3>
  <div class="synthesis-content">{{ synthesis.content }}</div>
  {% if synthesis.dissent_summary %}
  <div class="minority-view">
    <h4>Minority view</h4>
    <pre>{{ synthesis.dissent_summary }}</pre>
  </div>
  {% endif %}
</section>
{% endif %}
```

If `session.stop_reason == "consensus"`, the synthesis block may not exist; show the consensus position from the final round instead.

---

## Task 11: "Show real names" toggle

**Files:**
- Modify: `knights/web/templates/session.html` (add toggle button + JS)

```html
<button id="show-real-names" type="button">Show real names</button>
```

JS: when toggled on, replace each tab button's text from `Member {label}` to `{real_model}`. Off again → restore. Implement via `dataset.label` and `dataset.realModel`.

Tab buttons should already carry `data-label` and `data-real-model` from the template.

---

## Task 12: Stop button JS + live round rendering

**Files:**
- Modify: `knights/web/templates/session.html`
- Modify: SSE event handlers to add `round_started`, `round_finished`, `member_contribution_persisted` events

**SSE wire additions** (already partially specced in Slice 1):

```
event: round_started        data: {round}
event: round_finished       data: {round, stop_check: continue|consensus|stagnated|capped}
event: synthesis_token      data: {text}
```

For Slice 3 we add:
- `round_started` already pushed in Slice 1; reuse for each round.
- `round_finished` new — emit after each round_index ≥ 1 with stop_check.
- `synthesis_token` new — stream the chair's synthesis tokens.

The session.html JS should:
- On `round_started`: append a new placeholder `<section class="round">` with empty tab structure for the round's members.
- On `token` events with round > 0: route to the correct member's panel within that round.
- On `synthesis_token`: append to a synthesis section.
- Stop button: `document.getElementById('stop-btn').addEventListener('click', () => fetch('/api/council/{{ session.id }}/stop', {method: 'POST'}))`.

For Slice 3 keep it simpler: re-render the full page on a `round_finished` event by reloading. (Live partial-rendering is a Slice 6 polish.) Or:
- Stream tokens into a single "current round" panel per member.
- On `round_finished`, the structured fields (vote, confidence, position) become available — re-fetch the session detail HTML and replace the rounds container.

Pick the simpler path: full page reload on `round_finished` events. Tokens stream live within the active round only.

---

## Task 13: Wire SSE events from orchestrator

**Files:**
- Modify: `knights/web/runner.py` `run_session` debate loop

Push events:
- Before each debate round: `bus.push({"event": "round_started", "data": {"round": round_index}})`.
- During: tokens already flow via `on_token` callback (tag with `round_index`, not always 0).
- After each round: `bus.push({"event": "round_finished", "data": {"round": round_index, "stop_check": <reason or 'continue'>}})`.
- During synthesis: stream tokens via `synthesis_token` events.
- On session terminal: `session_finished` (consensus or otherwise normal) or `session_failed` (errors). Include `stop_reason` in the data.

---

## Task 14: Integration test — full debate flow

**Files:**
- Create: `tests/test_debate_e2e.py`

End-to-end test with two `FakeProvider` instances scripted to:
- Round 0: two distinct positions.
- Round 1: still disagreeing.
- Round 2: agreeing (both `agree_with_consensus = true`).

Assert:
- Sessions ends with `status == "consensus"`, `stop_reason == "consensus"`.
- DB has rows in `round_contributions` for rounds 1 and 2 for both members.
- DB has `label_maps` rows for rounds 1 and 2.
- No synthesis row (consensus reached).
- SSE stream emits round_started, tokens, round_finished events in order.

Second test with providers that never agree → caps at `max_rounds`, has a synthesis row, and the chair's content is non-empty.

---

## Task 15: Update example settings to make max_rounds easier to test

**Files:**
- Modify: `data/settings.toml.example` (already has `max_rounds = 10`)

No code change. This task is "verify nothing else needs updating" — boot the server with the new tables, confirm a fresh DB can be created without errors, run the suite.

---

## Slice 3 acceptance criteria

- [ ] `pytest -v` passes all tests (target ~55–60 depending on edge cases).
- [ ] Server boots, multi-round debate runs end-to-end with FakeProviders.
- [ ] Reaching consensus, hitting cap, hitting stagnation, and user-cancellation each end in the correct status + emit the right SSE events.
- [ ] DB persists all rounds + label maps + synthesis (when applicable).
- [ ] Anonymization: clicking "Show real names" reveals real model names; default state shows `Member A/B/...`.
- [ ] Stop button works: posting /stop during a run terminates within one round.

---

## Cross-cutting reminders

- @superpowers:test-driven-development applies throughout.
- After each task: `.venv/bin/python -m pytest -v` to confirm no regressions.
- The orchestrator is gaining real complexity. Keep `run_one`-style closures; don't push state into the bus.
- LLM JSON outputs are dirty in real life. The parser must be tolerant; the orchestrator retries once and degrades gracefully.
