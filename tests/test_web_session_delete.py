import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database, Session, FirstOpinion, SessionFile
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.storage.memory import save_memory, load_memory
from knights.web.app import build_app


@pytest.fixture
def client(tmp_path: Path):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    return TestClient(app), db, tmp_path


def test_delete_session_removes_row_and_cascade(client) -> None:
    c, db, tmp = client
    s = Session.new(query="Q", enabled_members=["x"]); db.create_session(s)
    db.set_session_status(s.id, status="consensus", stop_reason="ok", total_cost_usd=0.0)
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="x",
        content="hi", tokens_in=1, tokens_out=1, cost_usd=0.0,
    ))
    file_path = tmp / "doc.txt"
    file_path.write_text("hello")
    db.save_session_file(SessionFile(
        session_id=s.id, filename="doc.txt", original_name="doc.txt",
        mime="text/plain", size_bytes=5, path=str(file_path),
    ))
    # Auxiliary_calls row (e.g. memory_suggest) should also be cascaded.
    db.save_auxiliary_call(
        session_id=s.id, kind="memory_suggest", real_model="x",
        tokens_in=10, tokens_out=5, cost_usd=0.05,
    )

    r = c.delete(f"/api/v1/sessions/{s.id}")
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    assert db.get_session(s.id) is None
    assert db.list_first_opinions(s.id) == []
    assert db.list_session_files(s.id) == []
    assert db.list_auxiliary_calls(s.id) == []
    assert not file_path.exists()


def test_delete_unknown_session_returns_404(client) -> None:
    c, _, _ = client
    r = c.delete("/api/v1/sessions/nonexistent")
    assert r.status_code == 404


def test_delete_running_session_rejected(client) -> None:
    """A running session must not be deletable — the runner is mid-flight
    inserting child rows; FK cascade would orphan them."""
    c, db, _ = client
    s = Session.new(query="Q", enabled_members=["x"]); db.create_session(s)
    # Default status is "running" — leave it.
    r = c.delete(f"/api/v1/sessions/{s.id}")
    assert r.status_code == 409
    assert db.get_session(s.id) is not None


def test_delete_session_missing_file_does_not_crash(client) -> None:
    """If the on-disk file is already gone, delete still succeeds."""
    c, db, tmp = client
    s = Session.new(query="Q", enabled_members=["x"]); db.create_session(s)
    db.set_session_status(s.id, status="consensus", stop_reason="ok", total_cost_usd=0.0)
    db.save_session_file(SessionFile(
        session_id=s.id, filename="doc.txt", original_name="doc.txt",
        mime="text/plain", size_bytes=5, path=str(tmp / "missing.txt"),
    ))
    r = c.delete(f"/api/v1/sessions/{s.id}")
    assert r.status_code == 200
    assert db.get_session(s.id) is None


def test_wipe_memory_clears_file(client) -> None:
    c, _, tmp = client
    save_memory(tmp / "memory.md", "- prior\n- facts\n")
    r = c.delete("/api/v1/memory")
    assert r.status_code == 200
    assert load_memory(tmp / "memory.md") == ""


def test_wipe_memory_when_no_file_succeeds(client) -> None:
    c, _, tmp = client
    assert not (tmp / "memory.md").exists()
    r = c.delete("/api/v1/memory")
    assert r.status_code == 200
    # No-op file may or may not be created; either way contents are empty.
    if (tmp / "memory.md").exists():
        assert load_memory(tmp / "memory.md") == ""
