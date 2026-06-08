# Phase D — converted to JSON v1 endpoints (legacy /settings/memory HTML retired).
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database, Session
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.storage.memory import load_memory, save_memory
from knights.web.app import build_app


@pytest.fixture
def client(tmp_path: Path):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    return TestClient(app), tmp_path, db


def test_v1_memory_get_returns_text(client) -> None:
    c, tmp, _ = client
    save_memory(tmp / "memory.md", "- User uses Vim\n- Loves Postgres")
    data = c.get("/api/v1/memory").json()
    assert "User uses Vim" in data["text"]
    assert "Loves Postgres" in data["text"]


def test_v1_memory_get_empty_when_no_file(client) -> None:
    c, _, _ = client
    data = c.get("/api/v1/memory").json()
    assert data["text"] == ""


def test_save_memory_persists(client) -> None:
    c, tmp, _ = client
    r = c.post("/api/v1/memory", json={"memory_text": "- Saved fact\n- Another"})
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    text = load_memory(tmp / "memory.md")
    assert "Saved fact" in text
    assert "Another" in text


def test_v1_settings_lists_pending_candidates(client) -> None:
    c, _, db = client
    s = Session.new(query="Q", enabled_members=["x"]); db.create_session(s)
    cid = db.save_memory_candidate(session_id=s.id, content="Pending fact")
    pending = c.get("/api/v1/settings").json()["pending_candidates"]
    assert any(p["id"] == cid and p["content"] == "Pending fact" for p in pending)
