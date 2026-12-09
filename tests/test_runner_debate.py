import asyncio
import json
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.providers.base import PreparedInput, ProviderResult
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web import runner


def _good_block(position: str, agree: bool, conf: int = 7, dissent: str | None = None) -> str:
    payload = {
        "position": position, "agree_with_consensus": agree,
        "dissent_reason": dissent, "confidence": conf, "citations": []
    }
    return f"```json\n{json.dumps(payload)}\n```\n\nReasoning."


class _ScriptProvider:
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False

    def __init__(self, name: str, scripts: list[str]):
        self.name = name
        self._scripts = list(scripts)

    async def stream(self, system, user_text, prepared, on_token):
        text = self._scripts.pop(0) if self._scripts else ""
        for ch in text:
            on_token(ch)
        return ProviderResult(text=text, tokens_in=10, tokens_out=20, cost_usd=0.001)


def _make_app(tmp_path: Path, monkeypatch, alpha_scripts: list[str], beta_scripts: list[str], max_rounds: int = 3):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "alpha": ModelConfig(name="alpha", provider="anthropic", enabled=True),
            "beta":  ModelConfig(name="beta",  provider="openai",    enabled=True),
        },
        council=CouncilDefaults(chair_model="alpha", max_rounds=max_rounds),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={})

    providers = {"alpha": _ScriptProvider("alpha", alpha_scripts),
                 "beta":  _ScriptProvider("beta",  beta_scripts)}

    def fake_factory(model_name, secrets, pricing, settings_):
        return providers[model_name]

    monkeypatch.setattr(runner, "build_provider", fake_factory)
    return app, db


def _consume_until_finished(client: TestClient, sid: str) -> list[dict]:
    events: list[dict] = []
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


def test_consensus_path_round_1(tmp_path: Path, monkeypatch) -> None:
    """Both members agree in round 1 -> status=consensus, no synthesis."""
    alpha_scripts = [
        "Round 0: Postgres",
        _good_block("Postgres", True, 9),
    ]
    beta_scripts = [
        "Round 0: Postgres",
        _good_block("Postgres", True, 9),
    ]
    app, db = _make_app(tmp_path, monkeypatch, alpha_scripts, beta_scripts)
    with TestClient(app) as client:
        r = client.post("/api/v1/council/run",
            data={"query": "Best DB?", "member": ["alpha", "beta"]},
            follow_redirects=False)
        sid = r.json()["session_id"]
        events = _consume_until_finished(client, sid)

    assert events[-1]["event"] == "session_finished"
    assert events[-1]["data"]["status"] == "consensus"
    s = db.get_session(sid)
    assert s.status == "consensus"
    assert s.stop_reason == "consensus"
    assert s.total_rounds == 1
    assert db.get_synthesis(sid) is None


def test_agree_votes_on_different_answers_are_not_consensus(tmp_path: Path, monkeypatch) -> None:
    """Both vote agree but hold different answers -> keep debating."""
    alpha_scripts = [
        "Round 0: Rust",
        _good_block("Rust", True, 8),
        _good_block("Rust", True, 9),
    ]
    beta_scripts = [
        "Round 0: Go",
        _good_block("Go", True, 8),
        _good_block("Rust", True, 9),
    ]
    app, db = _make_app(tmp_path, monkeypatch, alpha_scripts, beta_scripts)
    with TestClient(app) as client:
        r = client.post("/api/v1/council/run",
            data={"query": "Best language?", "member": ["alpha", "beta"]},
            follow_redirects=False)
        sid = r.json()["session_id"]
        events = _consume_until_finished(client, sid)

    debate_rounds = [e["data"] for e in events
                     if e["event"] == "round_finished" and e["data"]["round"] >= 1]
    assert [r["stop_check"] for r in debate_rounds] == ["continue", "consensus"]
    s = db.get_session(sid)
    assert s.status == "consensus"
    assert s.total_rounds == 2


def test_capped_path_with_synthesis(tmp_path: Path, monkeypatch) -> None:
    """Members never agree AND positions keep evolving (no stagnation);
    cap=2 forces synthesis."""
    alpha_scripts = [
        "Round 0: A",
        _good_block("A1: structural arguments", False, 8, dissent="prefer A1"),
        _good_block("A2: completely different angle on A", False, 8, dissent="prefer A2"),
        "Synthesis answer.\n\nMinority view:\nbeta wanted B.",   # chair (alpha) is reused
    ]
    beta_scripts = [
        "Round 0: B",
        _good_block("B1: ergonomics matter", False, 7, dissent="prefer B1"),
        _good_block("B2: cost-benefit reframed", False, 7, dissent="prefer B2"),
    ]
    app, db = _make_app(tmp_path, monkeypatch, alpha_scripts, beta_scripts, max_rounds=2)
    with TestClient(app) as client:
        r = client.post("/api/v1/council/run",
            data={"query": "A or B?", "member": ["alpha", "beta"]},
            follow_redirects=False)
        sid = r.json()["session_id"]
        events = _consume_until_finished(client, sid)

    finished = events[-1]
    assert finished["event"] == "session_finished"
    assert finished["data"]["status"] == "capped"
    s = db.get_session(sid)
    assert s.status == "capped"
    assert s.total_rounds == 2
    syn = db.get_synthesis(sid)
    assert syn is not None
    assert "Synthesis answer" in syn.content
    assert "beta wanted B" in syn.dissent_summary


def test_stagnation_path_with_synthesis(tmp_path: Path, monkeypatch) -> None:
    """Members give the same position in rounds 1 and 2 → stagnation triggers
    before the cap; synthesis runs."""
    alpha_scripts = [
        "Round 0: A",
        _good_block("Identical alpha position", False, 6, dissent="prefer A"),
        _good_block("Identical alpha position", False, 6, dissent="still A"),
        # Chair (alpha) synthesis call — this is the 4th call to alpha.
        "Synthesis from stagnation.\n\nMinority view:\nbeta still on B.",
    ]
    beta_scripts = [
        "Round 0: B",
        _good_block("Identical beta position", False, 6, dissent="prefer B"),
        _good_block("Identical beta position", False, 6, dissent="still B"),
    ]
    # max_rounds=10 — stagnation at round 2 should fire well before the cap.
    app, db = _make_app(tmp_path, monkeypatch, alpha_scripts, beta_scripts, max_rounds=10)
    with TestClient(app) as client:
        r = client.post("/api/v1/council/run",
            data={"query": "A or B?", "member": ["alpha", "beta"]},
            follow_redirects=False)
        sid = r.json()["session_id"]
        events = _consume_until_finished(client, sid)

    finished = events[-1]
    assert finished["event"] == "session_finished"
    assert finished["data"]["status"] == "stagnated"
    s = db.get_session(sid)
    assert s.status == "stagnated"
    # Should have stopped at round 2 (positions identical to round 1).
    assert s.total_rounds == 2
    syn = db.get_synthesis(sid)
    assert syn is not None
    assert "Synthesis from stagnation" in syn.content
