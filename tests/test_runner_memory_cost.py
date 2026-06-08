"""Integration test: memory-suggest cost rolls into the spend rollup.

The runner persists memory-suggest as an `auxiliary_calls` row so its cost
appears in /api/v1/spend and gates the budget cap. This test runs the full
runner with a fake chair that charges $0.50, then asserts the cost lands."""

import json
import time
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.providers.base import ProviderResult
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web import runner


class _DebateChair:
    """Fake provider that emits valid debate JSON for round-N AND a memory
    bullet for the post-finalize chair call. Charges $0.10 per call."""
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False
    name = "chair-fake"

    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, system, user_text, prepared, on_token, **_):
        self.calls += 1
        # Round 0 first opinion is a free-text response. The first-call check
        # only works for a single-member council; if a future test uses N
        # members, switch to identifying round-0 by absence of the JSON-block
        # instructions in `system` instead.
        if self.calls == 1:
            text = "First opinion text."
        # Memory-suggest prompt is identifiable by its system prompt.
        elif "memory curator" in system.lower():
            text = "- The user prefers Vim"
        else:
            # Debate / synthesis: emit a parseable JSON block.
            payload = {
                "position": "X is the answer",
                "agree_with_consensus": True,
                "dissent_reason": "",
                "confidence": 8,
                "citations": [],
            }
            text = f"```json\n{json.dumps(payload)}\n```\n\nReasoning."
        for ch in text:
            on_token(ch)
        return ProviderResult(text=text, tokens_in=10, tokens_out=5, cost_usd=0.10)


def _drain_until_terminal(client, sid):
    events = []
    current = None
    with client.stream("GET", f"/api/council/{sid}/stream") as s:
        for line in s.iter_lines():
            if not line:
                continue
            if line.startswith("event:"):
                current = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                events.append({"event": current, "data": json.loads(line.split(":", 1)[1].strip())})
                if current in ("session_finished", "session_failed"):
                    break
    return events


def test_memory_suggest_cost_lands_in_auxiliary_calls(tmp_path: Path, monkeypatch) -> None:
    """End-to-end: runner runs to consensus, memory-suggest fires, its cost
    is persisted as an auxiliary_calls row visible to /api/v1/spend."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"chair-fake": ModelConfig(name="chair-fake", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="chair-fake", max_rounds=1),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)

    chair = _DebateChair()
    monkeypatch.setattr(runner, "build_provider",
        lambda name, secrets, pricing, settings_: chair)

    with TestClient(app) as c:
        r = c.post("/api/v1/council/run",
            data={"query": "Q", "member": ["chair-fake"]},
            follow_redirects=False)
        sid = r.json()["session_id"]
        events = _drain_until_terminal(c, sid)
        # Memory-suggest fires only after a non-cancelled terminal state.
        # Wait briefly for the post-finalize block to land its row.
        for _ in range(40):
            spend = c.get("/api/v1/spend").json()
            if spend["per_model_today"].get("chair-fake", 0) >= 0.30:
                break
            time.sleep(0.05)

    # Round 0 (1 call) + 1 round (1 call) + memory-suggest (1 call) = 3 chair calls.
    # Each $0.10 → $0.30 total. The memory-suggest portion is in auxiliary_calls.
    assert spend["today_usd"] == pytest.approx(0.30)
    assert spend["per_model_today"]["chair-fake"] == pytest.approx(0.30)

    # Direct DB check via public accessor: one auxiliary_calls row of kind
    # memory_suggest, attributed to the chair model with $0.10.
    aux = db.list_auxiliary_calls(sid)
    assert len(aux) == 1
    assert aux[0]["kind"] == "memory_suggest"
    assert aux[0]["real_model"] == "chair-fake"
    assert aux[0]["cost_usd"] == pytest.approx(0.10)


def test_memory_suggest_skipped_when_session_cancelled(tmp_path: Path, monkeypatch) -> None:
    """Cancelled sessions must not trigger a fresh chair call after finalize."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"chair-fake": ModelConfig(name="chair-fake", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="chair-fake", max_rounds=10),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)

    chair = _DebateChair()

    class _SlowChair(_DebateChair):
        async def stream(self, system, user_text, prepared, on_token, **kw):
            import asyncio
            self.calls += 1
            # First call returns quickly; subsequent calls block long enough
            # for /stop to fire mid-stream.
            if self.calls > 1:
                await asyncio.sleep(5.0)
            return await super().stream(system, user_text, prepared, on_token, **kw)

    slow = _SlowChair()
    monkeypatch.setattr(runner, "build_provider",
        lambda name, secrets, pricing, settings_: slow)

    with TestClient(app) as c:
        r = c.post("/api/v1/council/run",
            data={"query": "Q", "member": ["chair-fake"]},
            follow_redirects=False)
        sid = r.json()["session_id"]
        time.sleep(0.05)
        c.post(f"/api/v1/sessions/{sid}/stop")
        _drain_until_terminal(c, sid)

    s = db.get_session(sid)
    assert s.status == "cancelled"

    # No memory_suggest row written — the post-finalize block bailed because
    # cancel_event was set.
    assert db.list_auxiliary_calls(sid) == []
