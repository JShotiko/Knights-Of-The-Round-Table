"""A member whose provider keeps failing must not block consensus, must not
leak its error text (which names real models) to its peers, and a round in
which *every* member fails must fail the session instead of "stagnating"."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from knights.council.anonymizer import render_peer_context
from knights.providers.base import ProviderResult
from knights.storage.db import Database
from knights.storage.settings import CouncilDefaults, ModelConfig, Settings
from knights.web import runner
from knights.web.app import build_app


def _block(position: str, agree: bool) -> str:
    payload = {"position": position, "agree_with_consensus": agree,
               "dissent_reason": None, "confidence": 8, "citations": []}
    return f"```json\n{json.dumps(payload)}\n```\n\nReasoning."


class _Scripted:
    """Pops one scripted reply per call; an Exception entry is raised. Records
    every user message so tests can inspect what peers were shown."""
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False

    def __init__(self, name: str, scripts: list):
        self.name = name
        self._scripts = list(scripts)
        self.seen: list[str] = []

    async def stream(self, system, user_text, prepared, on_token, **_):
        self.seen.append(user_text)
        item = self._scripts.pop(0) if self._scripts else RuntimeError("out of script")
        if isinstance(item, Exception):
            raise item
        return ProviderResult(text=item, tokens_in=1, tokens_out=1, cost_usd=0.001)


def _run(tmp_path: Path, monkeypatch, providers: dict[str, _Scripted], max_rounds: int = 3):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={n: ModelConfig(name=n, provider="openai", enabled=True) for n in providers},
        council=CouncilDefaults(chair_model="alpha", max_rounds=max_rounds),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={})
    monkeypatch.setattr(runner, "build_provider",
                        lambda name, secrets, pricing, s: providers[name])
    with TestClient(app) as c:
        sid = c.post("/api/v1/council/run",
                     data={"query": "Best language?", "member": list(providers)},
                     follow_redirects=False).json()["session_id"]
        current = None
        with c.stream("GET", f"/api/council/{sid}/stream") as s:
            for line in s.iter_lines():
                if line.startswith("event:"):
                    current = line.split(":", 1)[1].strip()
                elif line.startswith("data:") and current in ("session_finished", "session_failed"):
                    break
    return db, sid


_LEAK = RuntimeError("Error code: 429 - Rate limit reached for gpt-4o in organization org-SECRET")


def test_dead_member_does_not_block_consensus(tmp_path: Path, monkeypatch) -> None:
    providers = {
        "alpha": _Scripted("alpha", ["Rust", _block("Rust", True)]),
        "beta": _Scripted("beta", ["Rust", _block("Rust", True)]),
        "gamma": _Scripted("gamma", ["Go", _LEAK, _LEAK, _LEAK]),
    }
    db, sid = _run(tmp_path, monkeypatch, providers)
    s = db.get_session(sid)
    assert s.status == "consensus"
    assert db.get_synthesis(sid) is None  # no paid chair call


def test_provider_error_text_never_reaches_peers(tmp_path: Path, monkeypatch) -> None:
    # gamma fails in round 0 AND round 1; alpha/beta disagree so round 2 runs.
    providers = {
        "alpha": _Scripted("alpha", ["Rust", _block("Rust", False), _block("Rust", True)]),
        "beta": _Scripted("beta", ["Go", _block("Go", False), _block("Rust", True)]),
        "gamma": _Scripted("gamma", [_LEAK, _LEAK, _LEAK]),
    }
    _run(tmp_path, monkeypatch, providers)
    for p in ("alpha", "beta"):
        for prompt in providers[p].seen:
            assert "gpt-4o" not in prompt and "org-SECRET" not in prompt


def test_every_member_failing_mid_debate_fails_the_session(tmp_path: Path, monkeypatch) -> None:
    providers = {
        "alpha": _Scripted("alpha", ["Rust", _LEAK, _LEAK, _LEAK]),
        "beta": _Scripted("beta", ["Go", _LEAK, _LEAK, _LEAK]),
    }
    db, sid = _run(tmp_path, monkeypatch, providers)
    s = db.get_session(sid)
    assert s.status == "failed"
    assert db.get_synthesis(sid) is None


def test_peer_context_hides_failed_member_details() -> None:
    out = render_peer_context(
        label_map={"m1": "A", "m2": "B"},
        self_id="m1",
        last_contributions={
            "m1": {"position": "", "agree_with_consensus": False,
                   "dissent_reason": "provider_error: gpt-4o 429", "confidence": 0},
            "m2": {"position": "", "agree_with_consensus": False,
                   "dissent_reason": "provider_error: claude overloaded", "confidence": 0},
        },
    )
    assert "gpt-4o" not in out and "claude" not in out
    assert "Member B: (no response this round)" in out
