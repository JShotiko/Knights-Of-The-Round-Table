import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database, FirstOpinion, Session
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app


@pytest.fixture
def client_with_session(tmp_path: Path) -> tuple[TestClient, str]:
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    s = Session.new(query="Q", enabled_members=["x", "y"])
    db.create_session(s)
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="x",
        content="A", tokens_in=100, tokens_out=50, cost_usd=0.01,
    ))
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m2", real_model="y",
        content="B", tokens_in=200, tokens_out=80, cost_usd=0.025,
    ))
    db.set_session_status(s.id, status="consensus", stop_reason="ok", total_cost_usd=0.035)
    app = build_app(db=db, settings=settings, secrets={}, pricing={})
    return TestClient(app), s.id


def test_per_member_includes_round_contributions(tmp_path: Path) -> None:
    """Regression: per_member used to count first_opinions only, so a session
    with multiple debate rounds shrunk back to round-0 numbers as soon as
    /api/v1/sessions/{id} ran (e.g. on session_finished refetch)."""
    from knights.storage.db import RoundContribution
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="x",
        content="op", tokens_in=10, tokens_out=5, cost_usd=0.01,
    ))
    db.save_round_contribution(RoundContribution(
        session_id=s.id, round_index=1, member_id="m1", real_model="x",
        label_this_round="A", position="p", agree_with_consensus=False,
        dissent_reason="", confidence=5, citations=[], full_content="x",
        tokens_in=20, tokens_out=10, cost_usd=0.04,
    ))
    db.save_round_contribution(RoundContribution(
        session_id=s.id, round_index=2, member_id="m1", real_model="x",
        label_this_round="A", position="p", agree_with_consensus=True,
        dissent_reason="", confidence=8, citations=[], full_content="x",
        tokens_in=15, tokens_out=8, cost_usd=0.03,
    ))
    db.set_session_status(s.id, status="consensus", stop_reason="ok", total_cost_usd=0.08)
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    body = TestClient(app).get(f"/api/v1/sessions/{s.id}").json()
    by_id = {p["member_id"]: p for p in body["per_member"]}
    # 10 + 20 + 15 = 45 tokens_in
    assert by_id["m1"]["tokens_in"] == 45
    assert by_id["m1"]["tokens_out"] == 23
    assert by_id["m1"]["cost_usd"] == pytest.approx(0.08)
    assert body["total_tokens_in"] == 45
    assert body["total_tokens_out"] == 23


def test_session_detail_returns_cost_breakdown(client_with_session) -> None:
    client, sid = client_with_session
    body = client.get(f"/api/v1/sessions/{sid}").json()
    # Total cost
    assert body["session"]["total_cost_usd"] == pytest.approx(0.035)
    # Per-member rows keyed by member_id
    by_id = {p["member_id"]: p for p in body["per_member"]}
    assert by_id["m1"]["tokens_in"] == 100
    assert by_id["m1"]["tokens_out"] == 50
    assert by_id["m1"]["cost_usd"] == pytest.approx(0.01)
    assert by_id["m2"]["tokens_in"] == 200
    assert by_id["m2"]["tokens_out"] == 80
    assert by_id["m2"]["cost_usd"] == pytest.approx(0.025)
    # Aggregated totals
    assert body["total_tokens_in"] == 300
    assert body["total_tokens_out"] == 130
