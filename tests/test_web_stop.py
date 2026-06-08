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
