import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import (
    Database, Session, FirstOpinion, RoundContribution, Synthesis, SessionFile,
)
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web.export import render_markdown


def _seed_full_session(db: Database) -> str:
    s = Session.new(query="Best DB?", enabled_members=["claude", "gpt"])
    s.total_cost_usd = 0.05
    db.create_session(s)
    db.set_session_status(s.id, status="capped", stop_reason="capped", total_cost_usd=0.05)
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="claude",
        content="Postgres is great.", tokens_in=10, tokens_out=20, cost_usd=0.01,
    ))
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m2", real_model="gpt",
        content="MongoDB is great.", tokens_in=10, tokens_out=20, cost_usd=0.01,
    ))
    db.save_label_map(s.id, 1, {"m1": "B", "m2": "A"})
    db.save_round_contribution(RoundContribution(
        session_id=s.id, round_index=1, member_id="m1", label_this_round="B",
        position="Postgres for ACID", agree_with_consensus=False,
        dissent_reason="schemaless not great here", confidence=8,
        citations=["Member A's flexibility claim is overrated"],
        full_content="Detailed reasoning",
        tokens_in=20, tokens_out=15, cost_usd=0.02,
    ))
    db.save_round_contribution(RoundContribution(
        session_id=s.id, round_index=1, member_id="m2", label_this_round="A",
        position="Mongo for flexibility", agree_with_consensus=False,
        dissent_reason="strict schema slows us", confidence=7,
        citations=[], full_content="Mongo reasoning",
        tokens_in=22, tokens_out=14, cost_usd=0.01,
    ))
    db.save_synthesis(Synthesis(
        session_id=s.id, content="Postgres is the better default.",
        dissent_summary="gpt favored Mongo.",
        chair_model="claude", tokens_in=80, tokens_out=120, cost_usd=0.01,
    ))
    db.save_session_file(SessionFile(
        session_id=s.id, filename="report.pdf", original_name="Q4 Report.pdf",
        mime="application/pdf", size_bytes=12345, path="/tmp/report.pdf",
    ))
    return s.id


def test_render_markdown_includes_query_and_status(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    sid = _seed_full_session(db)
    s = db.get_session(sid)
    md = render_markdown(
        session=s,
        first_opinions=db.list_first_opinions(sid),
        rounds=[db.list_round_contributions(sid, round_index=1)],
        label_maps={1: db.get_label_map(sid, 1)},
        synthesis=db.get_synthesis(sid),
        session_files=db.list_session_files(sid),
    )
    assert "# Best DB?" in md
    assert "Best DB?" in md
    assert "**Status:** capped" in md
    assert "claude" in md and "gpt" in md
    assert "Postgres is great." in md
    assert "MongoDB is great." in md
    assert "## Round 1" in md
    assert "Postgres for ACID" in md
    assert "Mongo for flexibility" in md
    assert "schemaless not great here" in md
    assert "## Synthesis" in md
    assert "Postgres is the better default." in md
    assert "### Minority view" in md
    assert "gpt favored Mongo." in md
    assert "Q4 Report.pdf" in md


def test_render_markdown_consensus_uses_consensus_heading(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    db.set_session_status(s.id, status="consensus", stop_reason="consensus", total_cost_usd=0.0)
    db.save_synthesis(Synthesis(
        session_id=s.id, content="The agreed answer.",
        dissent_summary="", chair_model="claude",
        tokens_in=0, tokens_out=0, cost_usd=0.0,
    ))
    md = render_markdown(
        session=db.get_session(s.id),
        first_opinions=[], rounds=[], label_maps={},
        synthesis=db.get_synthesis(s.id),
        session_files=[],
    )
    assert "## Consensus" in md
    assert "## Synthesis" not in md


def test_render_markdown_minimal_session(tmp_path: Path) -> None:
    """A session with no rounds, no synthesis, no files should still render."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Hello", enabled_members=["x"])
    db.create_session(s)
    md = render_markdown(
        session=db.get_session(s.id),
        first_opinions=[], rounds=[], label_maps={},
        synthesis=None, session_files=[],
    )
    assert "# Hello" in md
    assert "## Round" not in md
    assert "## Synthesis" not in md


def test_export_endpoint_returns_markdown(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    sid = _seed_full_session(db)
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    c = TestClient(app)
    r = c.get(f"/api/v1/sessions/{sid}/export")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/markdown")
    assert "Content-Disposition" in r.headers
    assert ".md" in r.headers["Content-Disposition"]
    assert "# Best DB?" in r.text


def test_export_unknown_session_returns_404(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    c = TestClient(app)
    r = c.get("/api/v1/sessions/nonexistent/export")
    assert r.status_code == 404


# Removed test_export_button_in_session_detail — that asserted the legacy Jinja
# session detail rendered an Export button. The SPA's button is in
# SessionDetailView.vue and uses /api/v1/sessions/{id}/export.
