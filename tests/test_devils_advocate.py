import json
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.providers.base import ProviderResult
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web import runner


def test_da_text_appended_when_member_is_da() -> None:
    from knights.council.prompts import per_member_system_prompt
    out = per_member_system_prompt("BASE", role=None, is_devils_advocate=True)
    assert "BASE" in out
    assert "steelman" in out.lower() or "probe weaknesses" in out.lower()


def test_da_text_not_appended_when_not_da() -> None:
    from knights.council.prompts import per_member_system_prompt
    out = per_member_system_prompt("BASE", role=None, is_devils_advocate=False)
    assert "steelman" not in out.lower()
    assert out == "BASE"


def test_da_and_role_compose() -> None:
    from knights.council.prompts import per_member_system_prompt
    out = per_member_system_prompt(
        "BASE", role="skeptic", is_devils_advocate=True,
    )
    assert "BASE" in out
    assert "skeptic" in out.lower()
    assert "steelman" in out.lower() or "probe weaknesses" in out.lower()


@pytest.mark.asyncio
async def test_da_member_excluded_from_consensus_check(
    tmp_path: Path, monkeypatch
) -> None:
    """If DA disagrees but all others agree, the session should reach consensus."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "alpha": ModelConfig(name="alpha", provider="anthropic", enabled=True),
            "beta": ModelConfig(name="beta", provider="openai", enabled=True),
            "gamma": ModelConfig(name="gamma", provider="google", enabled=True),
        },
        council=CouncilDefaults(chair_model="alpha", max_rounds=2),
    )
    app = build_app(
        db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path,
    )

    # Make DA selection deterministic — runner uses random.choice on the
    # ordered list of member_ids; seeding here picks gamma (m3) for our 3-member
    # ordering. We don't need to assert WHICH member was DA; just that some
    # member dissenting due to the DA system prompt doesn't block consensus.
    import random as _r
    monkeypatch.setattr(_r, "choice", lambda seq: seq[-1])

    def make_provider(name):
        class _P:
            family = "fake"
            supports_native_pdf = False
            supports_native_images = False
            def __init__(self):
                self.name = name
                self._calls = 0
            async def stream(self, system, user_text, prepared, on_token,
                             temperature=None):
                self._calls += 1
                if self._calls == 1:
                    text = f"{name} round0"
                    for ch in text:
                        on_token(ch)
                    return ProviderResult(
                        text=text, tokens_in=1, tokens_out=1, cost_usd=0.0,
                    )
                # Round 1+: DA disagrees, others agree — detected by the
                # presence of the DA paragraph in the system prompt.
                is_da = "steelman" in system.lower()
                payload = {
                    "position": "consensus answer",
                    "agree_with_consensus": (not is_da),
                    "dissent_reason": "skeptical" if is_da else None,
                    "confidence": 8,
                    "citations": [],
                }
                text = f"```json\n{json.dumps(payload)}\n```\n\nReasoning."
                for ch in text:
                    on_token(ch)
                return ProviderResult(
                    text=text, tokens_in=1, tokens_out=1, cost_usd=0.0,
                )
        return _P()

    providers_by_name = {n: make_provider(n) for n in ("alpha", "beta", "gamma")}

    def factory(model_name, secrets, pricing, settings_):
        return providers_by_name[model_name]

    monkeypatch.setattr(runner, "build_provider", factory)

    with TestClient(app) as c:
        r = c.post(
            "/api/v1/council/run",
            data={
                "query": "Q",
                "member": ["alpha", "beta", "gamma"],
                "devils_advocate": "1",
                "role_for_alpha": "default",
                "role_for_beta": "default",
                "role_for_gamma": "default",
            },
            follow_redirects=False,
        )
        assert r.status_code == 200, (r.status_code, r.text)
        sid = r.json()["session_id"]
        with c.stream("GET", f"/api/council/{sid}/stream") as s:
            for line in s.iter_lines():
                if line.startswith("event:") and (
                    "session_finished" in line or "session_failed" in line
                ):
                    break

    s = db.get_session(sid)
    # Despite DA disagreeing, the session should reach consensus on the
    # other members' votes.
    assert s.status == "consensus"
    assert s.devils_advocate is True


def test_da_skipped_when_only_one_member(tmp_path: Path, monkeypatch) -> None:
    """Devil's advocate should not crash on a 1-member council."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True,
                                 default_in_council=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={},
                    data_dir=tmp_path)
    from tests.fakes.provider import FakeProvider
    monkeypatch.setattr(
        runner, "build_provider",
        lambda model_name, secrets, pricing, settings_:
            FakeProvider(name=model_name, scripted=["ok"]),
    )

    with TestClient(app) as c:
        r = c.post(
            "/api/v1/council/run",
            data={
                "query": "Q",
                "member": ["x"],
                "devils_advocate": "1",
                "role_for_x": "default",
            },
            follow_redirects=False,
        )
        assert r.status_code == 200

    sid = r.json()["session_id"]
    s = db.get_session(sid)
    # The devils_advocate flag is still recorded even though it's a no-op
    # for a 1-member council.
    assert s.devils_advocate is True
