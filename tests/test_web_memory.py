import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database, Session
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.storage.memory import load_memory
from knights.web.app import build_app


@pytest.fixture
def client_with_candidate(tmp_path: Path):
    db = Database(tmp_path / "t.db"); db.init_schema()
    s = Session.new(query="Q", enabled_members=["x"])
    db.create_session(s)
    cid = db.save_memory_candidate(session_id=s.id, content="User prefers Vim")
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    return TestClient(app), tmp_path, db, cid


def test_save_candidate_appends_to_memory(client_with_candidate) -> None:
    c, tmp, db, cid = client_with_candidate
    r = c.post(f"/api/v1/memory/candidates/{cid}/save")
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    text = load_memory(tmp / "memory.md")
    assert "- User prefers Vim" in text


def test_save_candidate_appends_to_existing_memory(client_with_candidate) -> None:
    c, tmp, db, cid = client_with_candidate
    (tmp / "memory.md").write_text("# Existing\n- Prior fact\n")
    r = c.post(f"/api/v1/memory/candidates/{cid}/save")
    assert r.status_code == 200
    text = load_memory(tmp / "memory.md")
    assert "- Prior fact" in text   # preserved
    assert "- User prefers Vim" in text


def test_save_candidate_marks_status_saved(client_with_candidate) -> None:
    c, tmp, db, cid = client_with_candidate
    c.post(f"/api/v1/memory/candidates/{cid}/save")
    saved = db.list_memory_candidates(status="saved")
    assert any(x.id == cid for x in saved)


def test_save_candidate_idempotent_already_processed(client_with_candidate) -> None:
    c, _, _, cid = client_with_candidate
    c.post(f"/api/v1/memory/candidates/{cid}/save")
    r = c.post(f"/api/v1/memory/candidates/{cid}/save")
    assert r.json() == {"ok": False, "error": "already processed"}


def test_save_candidate_unknown_id_returns_404(client_with_candidate) -> None:
    c, _, _, _ = client_with_candidate
    r = c.post("/api/v1/memory/candidates/99999/save")
    assert r.status_code == 404


def test_discard_candidate_marks_status(client_with_candidate) -> None:
    c, tmp, db, cid = client_with_candidate
    r = c.post(f"/api/v1/memory/candidates/{cid}/discard")
    assert r.status_code == 200
    discarded = db.list_memory_candidates(status="discarded")
    assert any(x.id == cid for x in discarded)
    # memory.md was NOT touched
    assert not (tmp / "memory.md").exists() or "User prefers Vim" not in load_memory(tmp / "memory.md")


def test_discard_candidate_unknown_id_returns_404(client_with_candidate) -> None:
    c, _, _, _ = client_with_candidate
    r = c.post("/api/v1/memory/candidates/99999/discard")
    assert r.status_code == 404
