"""Tests for `_compute_round_majority` — the server-computed objective
majority signal that surfaces vote ↔ majority mismatches in the SPA."""

from pathlib import Path
from types import SimpleNamespace
from fastapi.testclient import TestClient
from knights.storage.db import Database, Session, RoundContribution
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import _compute_round_majority, _first_answer_noun, build_app


def _c(mid, position):
    """Tiny RoundContribution stand-in (only fields majority cares about)."""
    return SimpleNamespace(member_id=mid, position=position)


def test_clear_three_way_majority() -> None:
    out = _compute_round_majority([
        _c("m1", "Rust is the best option"),
        _c("m2", "Rust remains the right choice"),
        _c("m3", "Go strikes a balance"),
    ])
    assert out["noun"] == "rust"
    assert out["count"] == 2
    assert out["total"] == 3
    assert out["clear"] is True  # 2 > 3/2
    assert out["member_in_majority"] == {"m1": True, "m2": True, "m3": False}
    assert "Rust" in out["display"]


def test_no_majority_when_tied() -> None:
    out = _compute_round_majority([
        _c("m1", "Framework Laptop 13"),
        _c("m2", "M4 MacBook Air"),
    ])
    # Plurality is 1/2 — strict majority requires > half, so not clear.
    assert out["count"] == 1
    assert out["clear"] is False
    # No clear majority: membership is unknown for everyone, so the SPA
    # shows no "in majority" badge on a 1-of-2 plurality.
    assert out["member_in_majority"] == {"m1": None, "m2": None}
    assert out["distinct"] == 2


def test_all_same_position() -> None:
    out = _compute_round_majority([
        _c("m1", "Postgres for ACID"),
        _c("m2", "Postgres for ecosystem"),
        _c("m3", "Postgres again"),
    ])
    assert out["noun"] == "postgres"
    assert out["count"] == 3
    assert out["clear"] is True
    assert all(out["member_in_majority"].values())


def test_handles_position_prefix_and_stopwords() -> None:
    """First-content noun extraction skips 'Position:' prefix and common
    sentence-starter words like 'I' / 'After'."""
    out = _compute_round_majority([
        _c("m1", "Position: Rust"),
        _c("m2", "I would argue Rust"),
        _c("m3", "After careful thought, Rust"),
    ])
    assert out["noun"] == "rust"
    assert out["count"] == 3


def test_empty_positions_excluded() -> None:
    """Stub contributions (member errored, no position) don't get counted,
    and their majority membership is unknown (None)."""
    out = _compute_round_majority([
        _c("m1", "Rust"),
        _c("m2", "Rust"),
        _c("m3", ""),
    ])
    assert out["count"] == 2
    assert out["total"] == 3
    assert out["clear"] is True  # 2 > 3/2
    assert out["member_in_majority"]["m3"] is None
    assert out["distinct"] == 1


def test_three_way_split_has_no_majority_members() -> None:
    """1-of-3 plurality must not mark anyone as "in majority"."""
    out = _compute_round_majority([
        _c("m1", "Rust"), _c("m2", "Go"), _c("m3", "Python"),
    ])
    assert out["clear"] is False
    assert set(out["member_in_majority"].values()) == {None}
    assert out["distinct"] == 3


def test_all_empty_positions() -> None:
    out = _compute_round_majority([
        _c("m1", ""),
        _c("m2", ""),
    ])
    assert out["noun"] is None
    assert out["count"] == 0
    assert out["clear"] is False


def test_first_answer_noun_skips_quoted_articles_and_pronouns() -> None:
    assert _first_answer_noun("I think Postgres") == "postgres"
    assert _first_answer_noun("The Framework is best") == "framework"
    assert _first_answer_noun("Position: Rust") == "rust"
    assert _first_answer_noun("After deliberation, Go wins") == "go"
    assert _first_answer_noun("") is None
    assert _first_answer_noun(None) is None


def test_session_detail_returns_majority_fields(tmp_path: Path) -> None:
    """/api/v1/sessions/{id} exposes per-round majority + per-contribution
    in_majority flag so the SPA can surface vote↔majority mismatches."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    # 3 members, all on same position in round 1: clear majority.
    s = Session.new(query="Q", enabled_members=["x", "x", "x"])
    db.create_session(s)
    for label, mid, pos in [("A", "m1", "Rust"), ("B", "m2", "Rust"), ("C", "m3", "Go")]:
        db.save_round_contribution(RoundContribution(
            session_id=s.id, round_index=1, member_id=mid, real_model="x",
            label_this_round=label, position=pos, agree_with_consensus=(mid != "m2"),
            dissent_reason="", confidence=8, citations=[], full_content="",
            tokens_in=1, tokens_out=1, cost_usd=0.0,
        ))
    db.set_session_status(s.id, status="consensus", stop_reason="ok", total_cost_usd=0.0)
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    body = TestClient(app).get(f"/api/v1/sessions/{s.id}").json()

    r1 = body["rounds"][0]
    assert "Rust" in r1["majority_position"]
    assert r1["majority_count"] == 2
    assert r1["majority_total"] == 3
    assert r1["majority_clear"] is True

    by_mid = {c["member_id"]: c for c in r1["contributions"]}
    assert by_mid["m1"]["in_majority"] is True
    assert by_mid["m2"]["in_majority"] is True   # m2 voted disagree but IS in majority
    assert by_mid["m3"]["in_majority"] is False  # m3 picked Go, not Rust
