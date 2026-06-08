"""Tests for synthesis-failure persistence + SPA hydration.

Bug history: synthesis_error originally lived only in the SSE event, so
reopening a failed session showed no banner. R5-I1 added a persisted column
on `sessions`. This file locks in:
  1. The runner persists `synthesis_error` to the DB on chair failure.
  2. /api/v1/sessions/{id} returns it.
  3. The SSE event still fires (the persist step doesn't replace the event).
"""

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


class _ChairThatFailsAtSynthesis:
    """Round-0 + debate succeed; the chair raises only on the synthesis call
    (identified by the '... chair of an LLM council' system prompt)."""
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False
    name = "boom-chair"

    def __init__(self) -> None:
        self.calls = 0

    async def stream(self, system, user_text, prepared, on_token, **_):
        self.calls += 1
        # NOTE: this textual signature is coupled to _CHAIR_SYSTEM in
        # knights/council/synthesizer.py. If that prompt is edited so it no
        # longer contains "chair of an llm council", this branch stops firing
        # and the test passes vacuously (chair returns success forever, so
        # no synthesis_failed event is emitted). Update both files together.
        if "chair of an llm council" in system.lower():
            raise RuntimeError("chair api timeout — try again later")
        # Round 0 first opinion.
        if self.calls == 1:
            text = "First opinion."
        else:
            payload = {
                "position": "X", "agree_with_consensus": False,
                "dissent_reason": "always disagreeing",
                "confidence": 5, "citations": [],
            }
            text = f"```json\n{json.dumps(payload)}\n```\n\nReasoning."
        for ch in text:
            on_token(ch)
        return ProviderResult(text=text, tokens_in=5, tokens_out=5, cost_usd=0.0)


@pytest.fixture
def db_with_failed_synthesis(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"boom-chair": ModelConfig(name="boom-chair", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="boom-chair", max_rounds=1),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    chair = _ChairThatFailsAtSynthesis()
    monkeypatch.setattr(runner, "build_provider",
        lambda name, secrets, pricing, settings_: chair)

    with TestClient(app) as c:
        r = c.post("/api/v1/council/run",
            data={"query": "Q", "member": ["boom-chair"]},
            follow_redirects=False)
        sid = r.json()["session_id"]
        # Drain the stream and capture the events we care about.
        events = []
        current = None
        with c.stream("GET", f"/api/council/{sid}/stream") as s:
            for line in s.iter_lines():
                if not line:
                    continue
                if line.startswith("event:"):
                    current = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    events.append({"event": current, "data": json.loads(line.split(":", 1)[1].strip())})
                    if current in ("session_finished", "session_failed"):
                        break
        yield c, db, sid, events


def test_synthesis_failed_event_carries_message(db_with_failed_synthesis) -> None:
    _, _, _, events = db_with_failed_synthesis
    failed = [e for e in events if e["event"] == "synthesis_failed"]
    assert len(failed) == 1
    assert "chair api timeout" in failed[0]["data"]["message"]


def test_synthesis_error_persisted_on_session_row(db_with_failed_synthesis) -> None:
    """Reload the session — the persisted column must carry the message so
    the banner re-appears even after the user closes/reopens the page."""
    _, db, sid, _ = db_with_failed_synthesis
    s = db.get_session(sid)
    assert s.synthesis_error
    assert "chair api timeout" in s.synthesis_error


def test_session_detail_endpoint_returns_synthesis_error(db_with_failed_synthesis) -> None:
    """/api/v1/sessions/{id} surfaces the column to the SPA."""
    c, _, sid, _ = db_with_failed_synthesis
    body = c.get(f"/api/v1/sessions/{sid}").json()
    assert "chair api timeout" in body["session"]["synthesis_error"]


def test_synthesis_error_is_empty_for_successful_sessions(tmp_path: Path) -> None:
    """A session that synthesizes cleanly leaves the column at its default ''."""
    from knights.storage.db import Session as DBSession
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = DBSession.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    db.set_session_status(s.id, status="consensus", stop_reason="ok", total_cost_usd=0.0)
    assert db.get_session(s.id).synthesis_error == ""
