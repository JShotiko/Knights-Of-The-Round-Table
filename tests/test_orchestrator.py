import pytest
from pathlib import Path
from knights.council.orchestrator import run_first_opinion, OrchestratorContext
from knights.providers.base import PreparedInput
from knights.storage.db import Database, Session
from tests.fakes.provider import FakeProvider


@pytest.mark.asyncio
async def test_run_first_opinion_streams_and_persists(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.init_schema()
    session = Session.new(query="hi there", enabled_members=["fake-1"])
    db.create_session(session)

    provider = FakeProvider(name="fake-1", scripted=["hello", " world"])
    received: list[str] = []

    ctx = OrchestratorContext(
        db=db,
        system_prompt="be brief",
    )
    await run_first_opinion(
        ctx=ctx,
        session=session,
        member_id="m1",
        provider=provider,
        prepared=PreparedInput(),
        on_token=lambda mid, text: received.append(f"{mid}:{text}"),
    )

    assert received == ["m1:hello", "m1: world"]
    ops = db.list_first_opinions(session.id)
    assert len(ops) == 1
    assert ops[0].content == "hello world"
    assert ops[0].real_model == "fake-1"
    assert ops[0].member_id == "m1"
