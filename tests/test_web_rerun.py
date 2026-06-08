import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database, Session, SessionFile
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web import runner


@pytest.fixture
def client_with_session(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)

    from tests.fakes.provider import FakeProvider
    monkeypatch.setattr(runner, "build_provider",
        lambda model_name, secrets, pricing, settings_: FakeProvider(name=model_name, scripted=["ok"]))

    # Seed an "original" finished session
    original = Session.new(query="Original Q", enabled_members=["x"])
    original.normalize_mode = "native"
    original.devils_advocate = True
    db.create_session(original)
    db.set_session_status(original.id, status="consensus", stop_reason="ok", total_cost_usd=0.01)
    # Write the file to disk so the rerun's copy can read its bytes (the
    # endpoint skips files that have been already deleted on disk).
    upload_dir = tmp_path / "uploads" / original.id
    upload_dir.mkdir(parents=True, exist_ok=True)
    (upload_dir / "doc.pdf").write_bytes(b"%PDF-fake")
    db.save_session_file(SessionFile(
        session_id=original.id, filename="doc.pdf", original_name="doc.pdf",
        mime="application/pdf", size_bytes=9, path=str(upload_dir / "doc.pdf"),
    ))

    with TestClient(app) as c:
        yield c, db, original.id


def test_rerun_creates_new_session_with_same_query(client_with_session) -> None:
    c, db, original_id = client_with_session
    r = c.post(f"/api/v1/sessions/{original_id}/rerun", follow_redirects=False)
    assert r.status_code == 200
    new_id = r.json()["session_id"]
    assert new_id != original_id
    new_s = db.get_session(new_id)
    assert new_s is not None
    assert new_s.query == "Original Q"
    assert new_s.enabled_members == ["x"]


def test_rerun_clones_session_settings(client_with_session) -> None:
    c, db, original_id = client_with_session
    r = c.post(f"/api/v1/sessions/{original_id}/rerun", follow_redirects=False)
    new_id = r.json()["session_id"]
    new_s = db.get_session(new_id)
    assert new_s.normalize_mode == "native"
    assert new_s.devils_advocate is True


def test_rerun_copies_session_files(client_with_session) -> None:
    c, db, original_id = client_with_session
    r = c.post(f"/api/v1/sessions/{original_id}/rerun", follow_redirects=False)
    new_id = r.json()["session_id"]
    new_files = db.list_session_files(new_id)
    assert len(new_files) == 1
    assert new_files[0].original_name == "doc.pdf"
    # The rerun must own its own on-disk copy — deleting the original must
    # not affect the rerun's files.
    original_files = db.list_session_files(original_id)
    new_path = Path(new_files[0].path)
    original_path = Path(original_files[0].path)
    assert new_path != original_path
    assert new_path.exists()
    # Bytes match.
    assert new_path.read_bytes() == original_path.read_bytes()
    # Deleting the original session must not break the rerun.
    c.delete(f"/api/v1/sessions/{original_id}")
    assert new_path.exists()


def test_rerun_unknown_session_returns_404(client_with_session) -> None:
    c, _, _ = client_with_session
    r = c.post("/api/v1/sessions/nonexistent/rerun", follow_redirects=False)
    assert r.status_code == 404


# `test_rerun_button_in_session_detail` removed: it asserted a Re-run button in
# the legacy Jinja session detail HTML. The SPA's Re-run button is in
# SessionDetailView.vue and exercises the v1 JSON API tested above.
