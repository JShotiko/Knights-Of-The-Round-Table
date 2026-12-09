import pytest
from pathlib import Path
from knights.council.orchestrator import OrchestratorContext, run_debate_round
from knights.providers.base import PreparedInput, ProviderResult
from knights.storage.db import Database, Session


class _ScriptedProvider:
    """Provider that yields a scripted response, optionally failing the
    first call and succeeding on the second."""
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False

    def __init__(self, name: str, responses: list[str], delay: float = 0.0):
        self.name = name
        self._responses = list(responses)
        self._delay = delay

    async def stream(self, system, user_text, prepared, on_token):
        text = self._responses.pop(0) if self._responses else ""
        for ch in text:
            on_token(ch)
        return ProviderResult(text=text, tokens_in=10, tokens_out=20, cost_usd=0.001)


def _good_block(position: str, agree: bool, conf: int, dissent: str | None = None) -> str:
    import json as _j
    payload = {
        "position": position, "agree_with_consensus": agree,
        "dissent_reason": dissent, "confidence": conf, "citations": []
    }
    return f"```json\n{_j.dumps(payload)}\n```\n\nReasoning."


@pytest.mark.asyncio
async def test_run_debate_round_persists_contributions(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    session = Session.new(query="Q?", enabled_members=["x", "y"])
    db.create_session(session)
    ctx = OrchestratorContext(db=db, system_prompt="be brief")

    providers = {
        "m1": _ScriptedProvider("x", [_good_block("posX", True, 8)]),
        "m2": _ScriptedProvider("y", [_good_block("posY", False, 6, "wrong")]),
    }

    received: list[tuple[str, int, str]] = []
    out = await run_debate_round(
        ctx=ctx,
        session=session,
        round_index=1,
        member_map={"m1": "x", "m2": "y"},
        label_map={"m1": "A", "m2": "B"},
        last_contribs={
            "m1": {"position": "p0", "agree_with_consensus": False, "dissent_reason": "", "confidence": 5},
            "m2": {"position": "p0b", "agree_with_consensus": False, "dissent_reason": "", "confidence": 5},
        },
        providers=providers,
        on_token=lambda mid, r, t: received.append((mid, r, t)),
    )

    assert set(out) == {"m1", "m2"}
    assert out["m1"].position == "posX"
    assert out["m1"].agree_with_consensus is True
    assert out["m1"].label_this_round == "A"
    assert out["m2"].position == "posY"
    assert out["m2"].dissent_reason == "wrong"

    rows = db.list_round_contributions(session.id, round_index=1)
    assert {r.member_id for r in rows} == {"m1", "m2"}
    assert any((mid, r, t) for mid, r, t in received if mid == "m1")


@pytest.mark.asyncio
async def test_run_debate_round_retries_once_on_parse_failure(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    session = Session.new(query="Q?", enabled_members=["x"])
    db.create_session(session)
    ctx = OrchestratorContext(db=db, system_prompt="be brief")

    # First response: garbage. Second response: valid.
    providers = {
        "m1": _ScriptedProvider("x", ["totally not json", _good_block("recovered", True, 7)]),
    }
    out = await run_debate_round(
        ctx=ctx, session=session, round_index=1,
        member_map={"m1": "x"}, label_map={"m1": "A"},
        last_contribs={"m1": {"position": "p", "agree_with_consensus": False, "dissent_reason": "", "confidence": 5}},
        providers=providers,
        on_token=lambda *a: None,
    )
    assert out["m1"].position == "recovered"
    assert out["m1"].agree_with_consensus is True
    # Both attempts were billed, so both count.
    assert out["m1"].cost_usd == pytest.approx(0.002)
    assert (out["m1"].tokens_in, out["m1"].tokens_out) == (20, 40)


@pytest.mark.asyncio
async def test_run_debate_round_persists_parse_error_after_two_failures(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    session = Session.new(query="Q?", enabled_members=["x"])
    db.create_session(session)
    ctx = OrchestratorContext(db=db, system_prompt="be brief")

    providers = {
        "m1": _ScriptedProvider("x", ["garbage 1", "garbage 2"]),
    }
    out = await run_debate_round(
        ctx=ctx, session=session, round_index=1,
        member_map={"m1": "x"}, label_map={"m1": "A"},
        last_contribs={"m1": {"position": "p", "agree_with_consensus": False, "dissent_reason": "", "confidence": 5}},
        providers=providers,
        on_token=lambda *a: None,
    )
    assert out["m1"].agree_with_consensus is False
    assert out["m1"].dissent_reason == "parse_error"


@pytest.mark.asyncio
async def test_run_debate_round_handles_provider_exception(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    session = Session.new(query="Q?", enabled_members=["x", "y"])
    db.create_session(session)
    ctx = OrchestratorContext(db=db, system_prompt="be brief")

    class Boom:
        name = "y"; family = "fake"
        supports_native_pdf = False; supports_native_images = False
        async def stream(self, *a, **kw): raise RuntimeError("boom")

    providers = {
        "m1": _ScriptedProvider("x", [_good_block("ok", True, 8)]),
        "m2": Boom(),
    }
    out = await run_debate_round(
        ctx=ctx, session=session, round_index=1,
        member_map={"m1": "x", "m2": "y"},
        label_map={"m1": "A", "m2": "B"},
        last_contribs={
            "m1": {"position": "p", "agree_with_consensus": False, "dissent_reason": "", "confidence": 5},
            "m2": {"position": "q", "agree_with_consensus": False, "dissent_reason": "", "confidence": 5},
        },
        providers=providers,
        on_token=lambda *a: None,
    )
    assert out["m1"].position == "ok"
    assert "provider_error" in out["m2"].dissent_reason
    rows = db.list_round_contributions(session.id, round_index=1)
    assert len(rows) == 2
