from pathlib import Path
import pytest
from knights.storage.db import Database, Session, FirstOpinion


def test_init_creates_schema(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.init_schema()
    tables = db.list_tables()
    assert "sessions" in tables
    assert "first_opinions" in tables


def test_init_migrates_legacy_db_missing_added_columns(tmp_path: Path) -> None:
    """Regression: CREATE TABLE IF NOT EXISTS doesn't add columns to an
    existing table. Each post-initial column needs an explicit ALTER TABLE.
    Simulate a legacy DB by hand-crafting `sessions` without the new columns,
    then call init_schema() and verify the migration filled them in."""
    import sqlite3
    p = tmp_path / "legacy.db"
    conn = sqlite3.connect(p)
    conn.execute("""
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            title TEXT,
            query TEXT NOT NULL,
            normalize_mode TEXT NOT NULL DEFAULT 'normalize',
            enabled_members TEXT NOT NULL,
            devils_advocate INTEGER NOT NULL DEFAULT 0,
            chair_model TEXT,
            status TEXT NOT NULL DEFAULT 'running',
            stop_reason TEXT,
            total_rounds INTEGER NOT NULL DEFAULT 0,
            total_cost_usd REAL NOT NULL DEFAULT 0,
            cancelled INTEGER NOT NULL DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE round_contributions (
            session_id TEXT NOT NULL,
            round_index INTEGER NOT NULL,
            member_id TEXT NOT NULL,
            label_this_round TEXT NOT NULL,
            position TEXT NOT NULL,
            agree_with_consensus INTEGER NOT NULL,
            dissent_reason TEXT,
            confidence INTEGER NOT NULL,
            citations TEXT NOT NULL,
            full_content TEXT NOT NULL,
            tokens_in INTEGER NOT NULL,
            tokens_out INTEGER NOT NULL,
            cost_usd REAL NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (session_id, round_index, member_id)
        )
    """)
    conn.commit()
    conn.close()

    db = Database(p)
    db.init_schema()  # should ALTER TABLE ADD COLUMN for each missing column

    with db._conn() as c:
        sess_cols = {r["name"] for r in c.execute("PRAGMA table_info(sessions)").fetchall()}
        rc_cols = {r["name"] for r in c.execute("PRAGMA table_info(round_contributions)").fetchall()}
    assert "synthesis_error" in sess_cols
    assert "roles" in sess_cols
    assert "temperatures" in sess_cols
    assert "real_model" in rc_cols

    # And subsequent UPDATE/INSERT against the new columns works.
    s = Session.new(query="Q", enabled_members=["x"]); db.create_session(s)
    db.set_synthesis_error(s.id, "boom")
    assert db.get_session(s.id).synthesis_error == "boom"


def test_create_and_get_session(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.init_schema()
    s = Session.new(query="What is 2+2?", enabled_members=["claude-opus-4-7"])
    db.create_session(s)
    fetched = db.get_session(s.id)
    assert fetched is not None
    assert fetched.id == s.id
    assert fetched.query == "What is 2+2?"
    assert fetched.enabled_members == ["claude-opus-4-7"]
    assert fetched.status == "running"


def test_save_and_get_first_opinion(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.init_schema()
    s = Session.new(query="Q", enabled_members=["claude-opus-4-7"])
    db.create_session(s)
    op = FirstOpinion(
        session_id=s.id,
        member_id="m1",
        real_model="claude-opus-4-7",
        content="42",
        tokens_in=10,
        tokens_out=2,
        cost_usd=0.01,
    )
    db.save_first_opinion(op)
    ops = db.list_first_opinions(s.id)
    assert len(ops) == 1
    assert ops[0].content == "42"


def test_set_session_status(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.init_schema()
    s = Session.new(query="Q", enabled_members=["m"])
    db.create_session(s)
    db.set_session_status(s.id, status="consensus", stop_reason="single_member_finished", total_cost_usd=0.01)
    fetched = db.get_session(s.id)
    assert fetched.status == "consensus"
    assert fetched.total_cost_usd == 0.01


def test_round_contributions_crud(tmp_path: Path) -> None:
    from knights.storage.db import RoundContribution
    db = Database(tmp_path / "t.db")
    db.init_schema()
    s = Session.new(query="Q", enabled_members=["x", "y"])
    db.create_session(s)

    c1 = RoundContribution(
        session_id=s.id, round_index=1, member_id="m1", label_this_round="A",
        position="p1", agree_with_consensus=False, dissent_reason="r1",
        confidence=7, citations=["c1"], full_content="full m1",
        tokens_in=10, tokens_out=20, cost_usd=0.01,
    )
    c2 = RoundContribution(
        session_id=s.id, round_index=1, member_id="m2", label_this_round="B",
        position="p2", agree_with_consensus=True, dissent_reason="",
        confidence=9, citations=[], full_content="full m2",
        tokens_in=5, tokens_out=8, cost_usd=0.005,
    )
    db.save_round_contribution(c1)
    db.save_round_contribution(c2)

    rs = db.list_round_contributions(s.id, round_index=1)
    assert len(rs) == 2
    by_id = {r.member_id: r for r in rs}
    assert by_id["m1"].position == "p1"
    assert by_id["m1"].agree_with_consensus is False
    assert by_id["m1"].citations == ["c1"]
    assert by_id["m2"].agree_with_consensus is True

    all_rs = db.list_round_contributions(s.id)
    assert len(all_rs) == 2


def test_label_map_crud(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)

    db.save_label_map(s.id, 1, {"m1": "A", "m2": "B"})
    m = db.get_label_map(s.id, 1)
    assert m == {"m1": "A", "m2": "B"}
    assert db.get_label_map(s.id, 99) is None


def test_synthesis_crud(tmp_path: Path) -> None:
    from knights.storage.db import Synthesis
    db = Database(tmp_path / "t.db")
    db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)

    syn = Synthesis(
        session_id=s.id,
        content="best answer",
        dissent_summary="some disagree",
        chair_model="claude-opus-4-7",
        tokens_in=100, tokens_out=200, cost_usd=0.05,
    )
    db.save_synthesis(syn)
    fetched = db.get_synthesis(s.id)
    assert fetched is not None
    assert fetched.content == "best answer"
    assert fetched.dissent_summary == "some disagree"


def test_session_cancelled_flag(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)

    assert db.get_session_cancelled(s.id) is False
    db.set_session_cancelled(s.id)
    assert db.get_session_cancelled(s.id) is True


def test_init_schema_creates_new_tables(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    db.init_schema()
    tables = db.list_tables()
    assert "round_contributions" in tables
    assert "label_maps" in tables
    assert "synthesis" in tables


def test_increment_session_rounds(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    db.increment_session_rounds(s.id, 3)
    assert db.get_session(s.id).total_rounds == 3


def test_session_files_crud(tmp_path: Path) -> None:
    from knights.storage.db import SessionFile
    db = Database(tmp_path / "t.db")
    db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)

    f1 = SessionFile(
        session_id=s.id, filename="doc.pdf", original_name="My Document.pdf",
        mime="application/pdf", size_bytes=12345,
        path=str(tmp_path / "uploads" / s.id / "doc.pdf"),
    )
    f2 = SessionFile(
        session_id=s.id, filename="image.png", original_name="screenshot.png",
        mime="image/png", size_bytes=8000,
        path=str(tmp_path / "uploads" / s.id / "image.png"),
    )
    db.save_session_file(f1)
    db.save_session_file(f2)

    rows = db.list_session_files(s.id)
    assert len(rows) == 2
    by_name = {r.filename: r for r in rows}
    assert by_name["doc.pdf"].mime == "application/pdf"
    assert by_name["doc.pdf"].original_name == "My Document.pdf"
    assert by_name["image.png"].size_bytes == 8000


def test_session_files_init_schema_creates_table(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    db.init_schema()
    assert "session_files" in db.list_tables()


def test_session_files_idempotent_save(tmp_path: Path) -> None:
    """INSERT OR REPLACE means re-saving updates."""
    from knights.storage.db import SessionFile
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    f = SessionFile(
        session_id=s.id, filename="a.pdf", original_name="orig",
        mime="application/pdf", size_bytes=100, path="/tmp/a.pdf",
    )
    db.save_session_file(f)
    f2 = SessionFile(
        session_id=s.id, filename="a.pdf", original_name="orig",
        mime="application/pdf", size_bytes=200, path="/tmp/a.pdf",
    )
    db.save_session_file(f2)  # same PK
    rows = db.list_session_files(s.id)
    assert len(rows) == 1
    assert rows[0].size_bytes == 200


def test_session_files_cascade_delete(tmp_path: Path) -> None:
    """Deleting the parent session removes its files."""
    from knights.storage.db import SessionFile
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    db.save_session_file(SessionFile(
        session_id=s.id, filename="a.pdf", original_name="orig",
        mime="application/pdf", size_bytes=100, path="/tmp/a.pdf",
    ))
    # Verify the row exists.
    assert len(db.list_session_files(s.id)) == 1
    # Delete the session.
    with db._conn() as conn:
        conn.execute("DELETE FROM sessions WHERE id=?", (s.id,))
    assert db.list_session_files(s.id) == []


def test_memory_candidate_save_and_list(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)

    id1 = db.save_memory_candidate(session_id=s.id, content="- User likes Vim")
    id2 = db.save_memory_candidate(session_id=s.id, content="- Works in security")
    assert id1 != id2
    assert id1 > 0

    cs = db.list_memory_candidates(session_id=s.id)
    assert len(cs) == 2
    assert {c.content for c in cs} == {"- User likes Vim", "- Works in security"}
    assert all(c.status == "pending" for c in cs)


def test_memory_candidate_list_filter_by_status(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s1 = Session.new(query="Q1", enabled_members=["x"]); db.create_session(s1)
    s2 = Session.new(query="Q2", enabled_members=["x"]); db.create_session(s2)
    a = db.save_memory_candidate(session_id=s1.id, content="A")
    b = db.save_memory_candidate(session_id=s1.id, content="B")
    c = db.save_memory_candidate(session_id=s2.id, content="C")
    db.update_memory_candidate_status(a, "saved")
    db.update_memory_candidate_status(b, "discarded")

    pending = db.list_memory_candidates(status="pending")
    assert {c.content for c in pending} == {"C"}

    saved = db.list_memory_candidates(status="saved")
    assert {c.content for c in saved} == {"A"}

    discarded = db.list_memory_candidates(status="discarded")
    assert {c.content for c in discarded} == {"B"}


def test_memory_candidate_list_filter_by_session(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s1 = Session.new(query="Q1", enabled_members=["x"]); db.create_session(s1)
    s2 = Session.new(query="Q2", enabled_members=["x"]); db.create_session(s2)
    db.save_memory_candidate(session_id=s1.id, content="A")
    db.save_memory_candidate(session_id=s2.id, content="B")

    s1_cs = db.list_memory_candidates(session_id=s1.id)
    assert {c.content for c in s1_cs} == {"A"}


def test_memory_candidate_update_status_returns_false_for_unknown(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    assert db.update_memory_candidate_status(99999, "saved") is False


def test_memory_candidate_update_invalid_status_raises(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"]); db.create_session(s)
    cid = db.save_memory_candidate(session_id=s.id, content="x")
    with pytest.raises(ValueError):
        db.update_memory_candidate_status(cid, "bogus")


def test_memory_candidates_table_exists(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    assert "memory_candidates" in db.list_tables()


def test_memory_candidate_cascade_on_session_delete(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"]); db.create_session(s)
    db.save_memory_candidate(session_id=s.id, content="X")
    assert len(db.list_memory_candidates(session_id=s.id)) == 1
    with db._conn() as conn:
        conn.execute("DELETE FROM sessions WHERE id=?", (s.id,))
    assert db.list_memory_candidates(session_id=s.id) == []
