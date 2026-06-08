from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import (
    Database, Session, FirstOpinion, Synthesis, _has_fts5,
)
_FTS5_AVAILABLE = _has_fts5()
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app


def _seed(db: Database) -> tuple[str, str]:
    s1 = Session.new(query="What is the best Postgres index?", enabled_members=["x"])
    db.create_session(s1)
    db.save_first_opinion(FirstOpinion(
        session_id=s1.id, member_id="m1", real_model="claude",
        content="Use B-tree for ordered queries; GIN for JSONB.",
        tokens_in=10, tokens_out=20, cost_usd=0.01,
    ))

    s2 = Session.new(query="Best React state management?", enabled_members=["x"])
    db.create_session(s2)
    db.save_first_opinion(FirstOpinion(
        session_id=s2.id, member_id="m1", real_model="claude",
        content="Zustand for simplicity; Redux Toolkit for large apps.",
        tokens_in=10, tokens_out=20, cost_usd=0.01,
    ))
    db.save_synthesis(Synthesis(
        session_id=s2.id, content="Zustand is the best for most projects.",
        dissent_summary="", chair_model="claude", tokens_in=5, tokens_out=10, cost_usd=0.02,
    ))

    db.index_session_search(s1.id)
    db.index_session_search(s2.id)
    return s1.id, s2.id


def test_search_finds_match_in_query(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s1, s2 = _seed(db)
    results = db.search_sessions("Postgres")
    assert len(results) == 1
    assert results[0].id == s1


def test_search_finds_match_in_first_opinion_content(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s1, s2 = _seed(db)
    results = db.search_sessions("Zustand")
    assert any(r.id == s2 for r in results)


def test_search_finds_match_in_synthesis_content(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s1, s2 = _seed(db)
    results = db.search_sessions("most projects")
    assert any(r.id == s2 for r in results)


def test_search_empty_query_returns_recent(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    _seed(db)
    results = db.search_sessions("")
    assert len(results) == 2  # both seeded sessions


def test_search_no_match_returns_empty(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    _seed(db)
    results = db.search_sessions("xyzzy_nonexistent_term")
    assert results == []


def test_search_special_chars_in_query_dont_crash(tmp_path: Path) -> None:
    """Quotes and parens in user input shouldn't break FTS5 syntax."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    _seed(db)
    # FTS5 treats some characters specially; we wrap user input as a phrase.
    for q in ['"weird"', '(parens)', "AND OR NOT"]:
        results = db.search_sessions(q)
        assert isinstance(results, list)


def test_index_session_search_is_idempotent(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s1, s2 = _seed(db)
    # Re-index the same session; row count for that session should still be 1
    db.index_session_search(s1)
    results = db.search_sessions("Postgres")
    assert len(results) == 1


def test_search_via_v1_api_returns_match(tmp_path: Path) -> None:
    """Phase D: the SPA queries /api/v1/sessions?q=... for search.
    The legacy `/` HTML rendering is gone (the route now redirects to /app/)."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    _seed(db)
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    c = TestClient(app)
    data = c.get("/api/v1/sessions?q=Postgres").json()
    assert data["query"] == "Postgres"
    titles = {s["title"] for s in data["sessions"]}
    assert any("Postgres" in t for t in titles)


def test_search_via_v1_api_empty_returns_recent(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    _seed(db)
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    c = TestClient(app)
    data = c.get("/api/v1/sessions").json()
    titles = " ".join(s["title"] for s in data["sessions"])
    assert "Postgres" in titles
    assert "React" in titles
