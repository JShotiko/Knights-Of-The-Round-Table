import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web import runner


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)

    from tests.fakes.provider import FakeProvider
    monkeypatch.setattr(runner, "build_provider",
        lambda model_name, secrets, pricing, settings_: FakeProvider(name=model_name, scripted=["ok"]))

    with TestClient(app) as c:
        yield c, db, tmp_path


def test_upload_persists_files_and_creates_session(client) -> None:
    c, db, tmp = client
    pdf_bytes = b"%PDF-1.4 fake content"
    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"], "normalize_mode": "normalize"},
        files={"files": ("doc.pdf", pdf_bytes, "application/pdf")},
        follow_redirects=False,
    )
    assert r.status_code == 200
    sid = r.json()["session_id"]
    rows = db.list_session_files(sid)
    assert len(rows) == 1
    assert rows[0].original_name == "doc.pdf"
    assert rows[0].mime == "application/pdf"
    assert rows[0].size_bytes == len(pdf_bytes)
    on_disk = Path(rows[0].path).read_bytes()
    assert on_disk == pdf_bytes
    s = db.get_session(sid)
    assert s.normalize_mode == "normalize"


def test_upload_native_mode(client) -> None:
    c, db, _ = client
    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"], "normalize_mode": "native"},
        files={"files": ("img.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
        follow_redirects=False,
    )
    assert r.status_code == 200
    sid = r.json()["session_id"]
    s = db.get_session(sid)
    assert s.normalize_mode == "native"


def test_upload_with_no_files_still_works(client) -> None:
    """Backwards-compat: existing tests post without files. Must not 500."""
    c, db, _ = client
    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
        follow_redirects=False,
    )
    assert r.status_code == 200
    sid = r.json()["session_id"]
    assert db.list_session_files(sid) == []
    s = db.get_session(sid)
    assert s.normalize_mode == "normalize"  # default


def test_upload_filename_sanitized(client) -> None:
    c, db, _ = client
    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
        files={"files": ("../../etc/passwd.txt", b"hello", "text/plain")},
        follow_redirects=False,
    )
    sid = r.json()["session_id"]
    rows = db.list_session_files(sid)
    assert rows[0].filename == "passwd.txt"
    assert rows[0].original_name == "../../etc/passwd.txt"
    # File written to the sanitized name on disk
    assert Path(rows[0].path).name == "passwd.txt"


def test_upload_dedupe_collisions(client) -> None:
    c, db, _ = client
    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
        files=[
            ("files", ("doc.pdf", b"first", "application/pdf")),
            ("files", ("doc.pdf", b"second", "application/pdf")),
            ("files", ("doc.pdf", b"third", "application/pdf")),
        ],
        follow_redirects=False,
    )
    sid = r.json()["session_id"]
    rows = db.list_session_files(sid)
    names = sorted(r.filename for r in rows)
    assert names == ["doc-2.pdf", "doc-3.pdf", "doc.pdf"]


def test_upload_rejects_oversized_file(client) -> None:
    c, _, _ = client
    big = b"x" * (100 * 1024 * 1024 + 1)
    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
        files={"files": ("big.bin", big, "application/octet-stream")},
        follow_redirects=False,
    )
    assert r.status_code == 400


def test_upload_rejects_total_exceeding_400mb(client) -> None:
    c, _, _ = client
    # 5 files of ~90 MB each = 450 MB total (each under the per-file cap)
    big = b"x" * (90 * 1024 * 1024)
    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
        files=[("files", (f"f{i}.bin", big, "application/octet-stream")) for i in range(5)],
        follow_redirects=False,
    )
    assert r.status_code == 400


def test_session_detail_lists_attached_files(client) -> None:
    c, db, _ = client
    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
        files={"files": ("notes.txt", b"hello", "text/plain")},
        follow_redirects=False,
    )
    sid = r.json()["session_id"]
    body = c.get(f"/api/v1/sessions/{sid}").json()
    files = body["session_files"]
    assert any(f["original_name"] == "notes.txt" for f in files)


def test_root_redirects_to_spa_after_phase_d(tmp_path: Path) -> None:
    """Phase D: the legacy form rendering is gone (root redirects to /app/).
    The SPA renders the form fields client-side from /api/v1/models. The
    multipart upload contract is exercised by the other tests in this file."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    r = TestClient(app).get("/", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/app/"


def test_upload_dedupe_ignores_case(client) -> None:
    """macOS file names ignore case, so Doc.pdf and doc.pdf must not share a file."""
    c, db, tmp = client
    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
        files=[
            ("files", ("Doc.pdf", b"first", "application/pdf")),
            ("files", ("doc.pdf", b"second", "application/pdf")),
        ],
        follow_redirects=False,
    )
    sid = r.json()["session_id"]
    rows = sorted(db.list_session_files(sid), key=lambda f: f.filename)
    assert [f.filename for f in rows] == ["Doc.pdf", "doc-2.pdf"]
    assert [Path(f.path).read_bytes() for f in rows] == [b"first", b"second"]
    assert all(Path(f.path).parent == tmp / "uploads" / sid for f in rows)


def test_rejected_upload_leaves_no_staging_files(client) -> None:
    c, _, tmp = client
    big = b"x" * (100 * 1024 * 1024 + 1)
    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
        files=[("files", ("ok.txt", b"fine", "text/plain")),
               ("files", ("big.bin", big, "application/octet-stream"))],
        follow_redirects=False,
    )
    assert r.status_code == 400
    assert list((tmp / "uploads").iterdir()) == []
