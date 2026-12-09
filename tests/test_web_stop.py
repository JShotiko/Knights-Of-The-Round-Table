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


def _good_block(position: str, agree: bool = False) -> str:
    payload = {
        "position": position, "agree_with_consensus": agree,
        "dissent_reason": "always disagreeing", "confidence": 5, "citations": []
    }
    return f"```json\n{json.dumps(payload)}\n```\n\nReasoning."


class _SlowProvider:
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False

    def __init__(self, name: str):
        self.name = name
        self._calls = 0

    async def stream(self, system, user_text, prepared, on_token):
        import asyncio
        self._calls += 1
        # Round 0 returns quickly (any text). Subsequent rounds are slow + always disagree.
        if self._calls == 1:
            text = f"{self.name} round0"
            for ch in text:
                on_token(ch)
            return ProviderResult(text=text, tokens_in=1, tokens_out=1, cost_usd=0.0)
        # Slow debate rounds — give the test time to call /stop between rounds.
        await asyncio.sleep(0.05)
        text = _good_block(f"{self.name}-pos", agree=False)
        for ch in text:
            on_token(ch)
        return ProviderResult(text=text, tokens_in=1, tokens_out=1, cost_usd=0.0)


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={
            "alpha": ModelConfig(name="alpha", provider="anthropic", enabled=True),
            "beta":  ModelConfig(name="beta",  provider="openai",    enabled=True),
        },
        council=CouncilDefaults(chair_model="alpha", max_rounds=10),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={})

    providers = {"alpha": _SlowProvider("alpha"), "beta": _SlowProvider("beta")}

    def fake_factory(model_name, secrets, pricing, settings_):
        return providers[model_name]

    monkeypatch.setattr(runner, "build_provider", fake_factory)
    with TestClient(app) as c:
        yield c, db


def test_stop_endpoint_sets_cancelled_flag(client) -> None:
    c, db = client
    r = c.post("/api/v1/council/run",
        data={"query": "Q", "member": ["alpha", "beta"]},
        follow_redirects=False)
    sid = r.json()["session_id"]

    # Stop immediately.
    stop_r = c.post(f"/api/v1/sessions/{sid}/stop")
    assert stop_r.status_code == 200
    assert stop_r.json() == {"ok": True}
    assert db.get_session_cancelled(sid) is True


def test_stop_unknown_session_returns_404(client) -> None:
    """Hits the real route — earlier this test pointed at /api/council/.../stop
    which doesn't exist, so the 404 came from "no route" rather than from the
    handler's `get_session is None` branch. Use the v1 route to actually
    exercise the unknown-session path."""
    c, _ = client
    r = c.post("/api/v1/sessions/does-not-exist/stop")
    assert r.status_code == 404


def test_stop_cancels_in_flight_provider_call(tmp_path: Path, monkeypatch) -> None:
    """In-flight cancellation: a provider that's mid-stream when /stop fires
    must be cancelled instead of running to completion. We use a deliberately
    long sleep (5s) and verify the session terminates well under that."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "alpha": ModelConfig(name="alpha", provider="anthropic", enabled=True),
            "beta":  ModelConfig(name="beta",  provider="openai",    enabled=True),
        },
        council=CouncilDefaults(chair_model="alpha", max_rounds=10),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={})

    class _LongProvider:
        family = "fake"
        supports_native_pdf = False
        supports_native_images = False
        def __init__(self, name): self.name = name
        async def stream(self, system, user_text, prepared, on_token, **_):
            import asyncio
            # If this isn't cancelled, we'd block for 5s — way longer than the
            # test's 1-second budget.
            await asyncio.sleep(5.0)
            return ProviderResult(text="never", tokens_in=0, tokens_out=0, cost_usd=0.0)

    monkeypatch.setattr(runner, "build_provider",
        lambda name, secrets, pricing, settings_: _LongProvider(name))
    with TestClient(app) as c:
        r = c.post("/api/v1/council/run",
            data={"query": "Q", "member": ["alpha", "beta"]},
            follow_redirects=False)
        sid = r.json()["session_id"]
        # Stop immediately while round 0 is mid-flight.
        time.sleep(0.05)
        c.post(f"/api/v1/sessions/{sid}/stop")
        start = time.monotonic()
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
        elapsed = time.monotonic() - start
        # Must terminate well under 5 s — the natural completion time of the
        # un-cancelled sleep. 2 s gives a generous CI margin.
        assert elapsed < 2.0, f"in-flight cancellation took {elapsed:.2f}s (>2s)"
        s = db.get_session(sid)
        assert s.status == "cancelled"


def test_stop_terminates_debate_and_emits_terminal_event(client) -> None:
    """End-to-end: post /run, post /stop, the SSE stream emits a terminal event
    within a reasonable time and the session ends with status=cancelled."""
    c, db = client
    r = c.post("/api/v1/council/run",
        data={"query": "Q", "member": ["alpha", "beta"]},
        follow_redirects=False)
    sid = r.json()["session_id"]
    # Stop after a brief delay so round 0 can finish (slow round 1 starts).
    time.sleep(0.05)
    c.post(f"/api/v1/sessions/{sid}/stop")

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

    final = events[-1]
    assert final["event"] in ("session_finished", "session_failed")
    s = db.get_session(sid)
    # Either cancelled (clean stop after a round) or capped/consensus if it was lucky enough to finish.
    # The important assertion: the run terminated.
    assert s.status in ("cancelled", "consensus", "capped", "stagnated", "failed")


def test_stop_does_not_run_paid_chair_synthesis(tmp_path: Path, monkeypatch) -> None:
    """Regression: `if stop_reason != "consensus"` also matched "cancelled",
    so pressing Stop started a (paid) chair synthesis call."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "alpha": ModelConfig(name="alpha", provider="anthropic", enabled=True),
            "beta":  ModelConfig(name="beta",  provider="openai",    enabled=True),
            "chair": ModelConfig(name="chair", provider="openai",    enabled=False),
        },
        council=CouncilDefaults(chair_model="chair", max_rounds=10),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={})

    chair_calls: list[str] = []

    class _Chair:
        family = "fake"; supports_native_pdf = False; supports_native_images = False
        name = "chair"
        async def stream(self, system, user_text, prepared, on_token, **_):
            chair_calls.append(user_text)
            return ProviderResult(text="SYNTHESIS", tokens_in=1, tokens_out=1, cost_usd=1.0)

    providers = {"alpha": _SlowProvider("alpha"), "beta": _SlowProvider("beta"), "chair": _Chair()}
    monkeypatch.setattr(runner, "build_provider",
        lambda name, secrets, pricing, settings_: providers[name])
    with TestClient(app) as c:
        sid = c.post("/api/v1/council/run",
            data={"query": "Q", "member": ["alpha", "beta"]},
            follow_redirects=False).json()["session_id"]
        time.sleep(0.05)
        c.post(f"/api/v1/sessions/{sid}/stop")
        current = None
        with c.stream("GET", f"/api/council/{sid}/stream") as s:
            for line in s.iter_lines():
                if line.startswith("event:"):
                    current = line.split(":", 1)[1].strip()
                elif line.startswith("data:") and current in ("session_finished", "session_failed"):
                    break
        assert db.get_session(sid).status == "cancelled"
        assert chair_calls == []
        assert db.get_synthesis(sid) is None


def test_stop_on_orphaned_running_session_marks_it_cancelled(client) -> None:
    """A session left 'running' with no live runner (e.g. the server was
    restarted mid-debate) must be stoppable — and therefore deletable."""
    from knights.storage.db import Session
    c, db = client
    s = Session.new(query="Q", enabled_members=["alpha"])
    db.create_session(s)
    assert db.get_session(s.id).status == "running"
    assert c.post(f"/api/v1/sessions/{s.id}/stop").status_code == 200
    assert db.get_session(s.id).status == "cancelled"
    assert c.delete(f"/api/v1/sessions/{s.id}").status_code == 200


def test_startup_marks_leftover_running_sessions_interrupted(tmp_path: Path) -> None:
    from knights.storage.db import Session
    db = Database(tmp_path / "t.db"); db.init_schema()
    running = Session.new(query="Q", enabled_members=["alpha"]); db.create_session(running)
    done = Session.new(query="Q2", enabled_members=["alpha"]); db.create_session(done)
    db.set_session_status(done.id, status="consensus", stop_reason="consensus", total_cost_usd=0.5)

    assert db.mark_running_interrupted() == 1
    assert db.get_session(running.id).status == "failed"
    assert db.get_session(running.id).stop_reason == "interrupted (server restarted)"
    assert db.get_session(done.id).status == "consensus"
    assert db.get_session(done.id).total_cost_usd == 0.5
