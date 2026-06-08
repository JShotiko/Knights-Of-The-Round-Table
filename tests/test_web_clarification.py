"""Tests for the mid-debate clarification feature.

User adds a clarification between rounds; the runner picks it up at the
start of the next round and injects it into the prompt with carry-forward
semantics (every subsequent round sees it too)."""

import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database, Session, SessionClarification
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.council.prompts import build_debate_user_message


@pytest.fixture
def running_session(tmp_path: Path):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    s = Session.new(query="Pick best laptop", enabled_members=["x"])
    db.create_session(s)
    # Default status is "running"; leave it so the clarification endpoint
    # accepts it.
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    return TestClient(app), db, s


def test_add_clarification_persists_and_returns_round_index(running_session) -> None:
    client, db, s = running_session
    r = client.post(
        f"/api/v1/sessions/{s.id}/clarification",
        json={"text": "I want it mostly for gaming"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    # session.total_rounds is 0, so the next round is 1.
    assert body["round_index"] == 1
    rows = db.list_session_clarifications(s.id)
    assert len(rows) == 1
    assert rows[0].text == "I want it mostly for gaming"
    assert rows[0].round_index == 1


def test_clarification_round_index_advances_with_completed_rounds(running_session) -> None:
    """After 2 rounds finish, a new clarification targets round 3."""
    client, db, s = running_session
    db.increment_session_rounds(s.id, 1)
    db.increment_session_rounds(s.id, 2)
    r = client.post(
        f"/api/v1/sessions/{s.id}/clarification",
        json={"text": "added between rounds 2 and 3"},
    )
    assert r.json()["round_index"] == 3


def test_clarification_targets_next_round_when_round_is_in_flight(running_session) -> None:
    """Bug fix: previously when round 1 was actively streaming, a submitted
    clarification said it'd apply to round 1 — but round 1 is locked. The
    bus.current_round flag now lets the API correctly target round 2."""
    from knights.web import runner
    client, db, s = running_session
    # session.total_rounds is still 0 (round 1 hasn't finished yet) but the
    # runner has registered a bus with current_round = 1.
    bus = runner.register_bus(s.id)
    bus.current_round = 1
    try:
        r = client.post(
            f"/api/v1/sessions/{s.id}/clarification",
            json={"text": "submitted while round 1 was streaming"},
        )
        assert r.status_code == 200
        # CORRECT: should target round 2, not round 1.
        assert r.json()["round_index"] == 2
    finally:
        # Cleanup: drop the test bus so other tests don't see it.
        runner._BUSES.pop(s.id, None)


def test_clarification_rejected_when_session_not_running(running_session) -> None:
    client, db, s = running_session
    db.set_session_status(s.id, status="consensus", stop_reason="ok", total_cost_usd=0.0)
    r = client.post(
        f"/api/v1/sessions/{s.id}/clarification",
        json={"text": "too late"},
    )
    assert r.status_code == 409
    assert "not running" in r.json()["detail"].lower()


def test_clarification_rejects_empty_text(running_session) -> None:
    client, _, s = running_session
    r = client.post(
        f"/api/v1/sessions/{s.id}/clarification", json={"text": "   "},
    )
    assert r.status_code == 400


def test_clarification_rejects_too_long(running_session) -> None:
    client, _, s = running_session
    r = client.post(
        f"/api/v1/sessions/{s.id}/clarification",
        json={"text": "x" * 5000},
    )
    assert r.status_code == 400


def test_clarification_unknown_session_returns_404(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    r = TestClient(app).post(
        "/api/v1/sessions/nonexistent/clarification", json={"text": "hi"},
    )
    assert r.status_code == 404


def test_carry_forward_includes_earlier_clarifications(running_session) -> None:
    """A clarification submitted before round 2 should ALSO appear in
    round 3, 4, 5 — carry-forward semantics."""
    client, db, s = running_session
    db.increment_session_rounds(s.id, 1)
    client.post(f"/api/v1/sessions/{s.id}/clarification",
                json={"text": "first clarification"})
    db.increment_session_rounds(s.id, 2)
    client.post(f"/api/v1/sessions/{s.id}/clarification",
                json={"text": "second clarification"})

    # At round 3, both should apply.
    visible_at_round_3 = db.list_session_clarifications(s.id, up_to_round=3)
    assert len(visible_at_round_3) == 2
    assert visible_at_round_3[0].text == "first clarification"
    assert visible_at_round_3[1].text == "second clarification"

    # At round 2, only the first applies (the second is for round 3).
    visible_at_round_2 = db.list_session_clarifications(s.id, up_to_round=2)
    assert len(visible_at_round_2) == 1
    assert visible_at_round_2[0].text == "first clarification"


def test_clarification_listed_in_session_detail(running_session) -> None:
    client, db, s = running_session
    db.save_session_clarification(
        session_id=s.id, round_index=1, text="prefer Linux",
    )
    body = client.get(f"/api/v1/sessions/{s.id}").json()
    assert len(body["clarifications"]) == 1
    assert body["clarifications"][0]["text"] == "prefer Linux"
    assert body["clarifications"][0]["round_index"] == 1


# ---- prompt-injection tests ----

def test_build_debate_user_message_injects_clarifications() -> None:
    msg = build_debate_user_message(
        round_index=2,
        peer_context="Member A: x\nMember B: y",
        original_query="best laptop?",
        clarifications=[
            {"round_index": 1, "text": "prefer Linux"},
            {"round_index": 2, "text": "mostly for gaming"},
        ],
    )
    assert "User clarifications added during this debate:" in msg
    assert "[before round 1] prefer Linux" in msg
    assert "[before round 2] mostly for gaming" in msg
    assert "Treat these as binding" in msg
    # Original question + standings still there.
    assert "best laptop?" in msg
    assert "Round 2 standings:" in msg


def test_build_debate_user_message_no_clarifications_no_block() -> None:
    msg = build_debate_user_message(
        round_index=1,
        peer_context="...",
        original_query="Q",
        clarifications=[],
    )
    assert "User clarifications" not in msg


def test_build_debate_user_message_omitted_clarifications_no_block() -> None:
    """Backwards-compat: callers that don't pass clarifications shouldn't see the block."""
    msg = build_debate_user_message(
        round_index=1, peer_context="...", original_query="Q",
    )
    assert "User clarifications" not in msg
