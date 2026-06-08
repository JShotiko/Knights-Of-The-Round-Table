import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database, Session, FirstOpinion, RoundContribution, Synthesis
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app


@pytest.fixture
def populated_session(tmp_path: Path):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "alpha": ModelConfig(name="alpha", provider="anthropic", enabled=True),
            "beta":  ModelConfig(name="beta",  provider="openai",    enabled=True),
        },
        council=CouncilDefaults(chair_model="alpha", max_rounds=3),
    )
    s = Session.new(query="Best DB?", enabled_members=["alpha", "beta"])
    db.create_session(s)
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="alpha",
        content="Postgres", tokens_in=10, tokens_out=5, cost_usd=0.001,
    ))
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m2", real_model="beta",
        content="Mongo", tokens_in=12, tokens_out=4, cost_usd=0.0008,
    ))
    db.save_label_map(s.id, 1, {"m1": "B", "m2": "A"})
    db.save_round_contribution(RoundContribution(
        session_id=s.id, round_index=1, member_id="m1", label_this_round="B",
        position="Postgres for ACID", agree_with_consensus=False,
        dissent_reason="schemaless not great here", confidence=8,
        citations=["Member A's claim about flexibility is overrated"],
        full_content="Detailed Postgres reasoning",
        tokens_in=20, tokens_out=15, cost_usd=0.002,
    ))
    db.save_round_contribution(RoundContribution(
        session_id=s.id, round_index=1, member_id="m2", label_this_round="A",
        position="Mongo for flexibility", agree_with_consensus=False,
        dissent_reason="strict schema slows us down", confidence=7,
        citations=[],
        full_content="Detailed Mongo reasoning",
        tokens_in=22, tokens_out=14, cost_usd=0.0019,
    ))
    db.save_synthesis(Synthesis(
        session_id=s.id, content="Postgres is the better default for transactional data; "
        "Mongo for document-heavy.", dissent_summary="beta still favors Mongo",
        chair_model="alpha", tokens_in=80, tokens_out=120, cost_usd=0.01,
    ))
    db.set_session_status(s.id, status="capped", stop_reason="capped", total_cost_usd=0.0157)

    app = build_app(db=db, settings=settings, secrets={}, pricing={})
    return TestClient(app), s.id


def test_round_section_returns_anonymized_labels(populated_session) -> None:
    client, sid = populated_session
    body = client.get(f"/api/v1/sessions/{sid}").json()
    # First opinions present
    contents = [o["content"] for o in body["first_opinions"]]
    assert "Postgres" in contents
    assert "Mongo" in contents
    # Round 1 with label map
    assert len(body["rounds"]) == 1
    r1 = body["rounds"][0]
    assert r1["index"] == 1
    assert set(r1["label_map"].values()) == {"A", "B"}
    labels = {c["label"] for c in r1["contributions"]}
    assert labels == {"A", "B"}


def test_round_panel_returns_structured_fields(populated_session) -> None:
    client, sid = populated_session
    body = client.get(f"/api/v1/sessions/{sid}").json()
    contribs = body["rounds"][0]["contributions"]
    by_label = {c["label"]: c for c in contribs}
    # Vote and confidence
    assert by_label["B"]["vote"] == "disagree"
    assert by_label["B"]["confidence"] == 8
    # Dissent reason
    assert by_label["B"]["dissent_reason"] == "schemaless not great here"
    # Citations
    assert any("flexibility" in c for c in by_label["B"]["citations"])
    # Free reasoning
    assert by_label["B"]["free_text"] == "Detailed Postgres reasoning"


def test_synthesis_section_returned(populated_session) -> None:
    client, sid = populated_session
    body = client.get(f"/api/v1/sessions/{sid}").json()
    syn = body["synthesis"]
    assert syn is not None
    assert "Postgres is the better default" in syn["content"]
    assert syn["dissent_summary"] == "beta still favors Mongo"


def test_real_model_names_returned_for_toggle(populated_session) -> None:
    """The SPA's 'show real names' toggle reads real_model from each
    contribution and from member_id_to_model — both must be in the JSON."""
    client, sid = populated_session
    body = client.get(f"/api/v1/sessions/{sid}").json()
    real_models = {c["real_model"] for c in body["rounds"][0]["contributions"]}
    assert real_models == {"alpha", "beta"}
    assert set(body["member_id_to_model"].values()) == {"alpha", "beta"}


def test_no_synthesis_when_consensus(tmp_path: Path) -> None:
    """Sessions that reached consensus return null synthesis."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=3),
    )
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    db.set_session_status(s.id, status="consensus", stop_reason="consensus", total_cost_usd=0.001)
    app = build_app(db=db, settings=settings, secrets={}, pricing={})
    client = TestClient(app)
    body = client.get(f"/api/v1/sessions/{s.id}").json()
    assert body["session"]["status"] == "consensus"
    assert body["synthesis"] is None
