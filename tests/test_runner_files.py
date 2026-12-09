import pytest
from pathlib import Path
import fitz
from fastapi.testclient import TestClient
from knights.providers.base import ProviderResult
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web import runner


def _make_pdf(path: Path, text: str) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text, fontsize=14)
    doc.save(str(path))
    doc.close()


class _CapturingProvider:
    """Records the PreparedInput it received on its most recent stream call."""
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False

    def __init__(self, name: str):
        self.name = name
        self.received_prepared = None

    async def stream(self, system, user_text, prepared, on_token):
        # Capture only the first call (round 0); later calls (e.g., memory
        # candidate suggestion) reuse the same provider and would overwrite
        # the prepared input we want to assert on.
        if self.received_prepared is None:
            self.received_prepared = prepared
        on_token("ok")
        return ProviderResult(text="ok", tokens_in=1, tokens_out=1, cost_usd=0.0)


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)

    captured: list[_CapturingProvider] = []

    def factory(model_name, secrets, pricing, settings_):
        p = _CapturingProvider(model_name)
        captured.append(p)
        return p

    monkeypatch.setattr(runner, "build_provider", factory)
    with TestClient(app) as c:
        yield c, db, tmp_path, captured


def _drain_stream(c: TestClient, sid: str) -> None:
    """Read SSE stream until session_finished is observed."""
    with c.stream("GET", f"/api/council/{sid}/stream") as s:
        current = None
        for line in s.iter_lines():
            if not line:
                continue
            if line.startswith("event:"):
                current = line.split(":", 1)[1].strip()
            elif line.startswith("data:") and current in ("session_finished", "session_failed"):
                break


def test_normalize_mode_sends_text_chunks_and_images(client) -> None:
    c, db, tmp, captured = client
    pdf_bytes = tmp / "doc.pdf"
    _make_pdf(pdf_bytes, "Council content")
    payload = pdf_bytes.read_bytes()

    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"], "normalize_mode": "normalize"},
        files={"files": ("doc.pdf", payload, "application/pdf")},
        follow_redirects=False,
    )
    assert r.status_code == 200
    sid = r.json()["session_id"]
    _drain_stream(c, sid)

    assert captured, "Provider should have been built"
    prepared = captured[0].received_prepared
    assert prepared is not None
    assert prepared.mode == "normalize"
    # text_chunks should contain the PDF text
    assert any("Council content" in t for t in prepared.text_chunks)
    # images should contain at least one PNG-rendered page
    assert len(prepared.images) >= 1
    assert prepared.images[0][0].startswith(b"\x89PNG")
    assert prepared.images[0][1] == "image/png"
    # files list is empty in normalize mode (PDFs are pre-rendered)
    assert prepared.files == []


def test_native_mode_sends_files_list(client) -> None:
    c, db, tmp, captured = client
    pdf_bytes = tmp / "doc.pdf"
    _make_pdf(pdf_bytes, "Native content")
    payload = pdf_bytes.read_bytes()

    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"], "normalize_mode": "native"},
        files={"files": ("doc.pdf", payload, "application/pdf")},
        follow_redirects=False,
    )
    sid = r.json()["session_id"]
    _drain_stream(c, sid)

    prepared = captured[0].received_prepared
    assert prepared is not None
    assert prepared.mode == "native"
    # PDFs are NOT pre-extracted in native mode
    assert prepared.text_chunks == []
    assert prepared.images == []
    # File list contains the PDF
    assert len(prepared.files) == 1
    assert prepared.files[0].mime == "application/pdf"
    assert prepared.files[0].data.startswith(b"%PDF")


def test_no_files_passes_empty_prepared(client) -> None:
    """Existing no-files flow still works -- prepared has empty fields."""
    c, db, _, captured = client
    r = c.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
        follow_redirects=False,
    )
    sid = r.json()["session_id"]
    _drain_stream(c, sid)

    prepared = captured[0].received_prepared
    assert prepared is not None
    assert prepared.text_chunks == []
    assert prepared.images == []
    assert prepared.files == []


def test_runner_loads_memory_from_data_dir(tmp_path: Path, monkeypatch) -> None:
    """A non-empty data/memory.md affects the OrchestratorContext system prompt."""
    from knights.storage.memory import save_memory
    from knights.providers.base import ProviderResult
    from fastapi.testclient import TestClient
    from knights.storage.db import Database
    from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
    from knights.web.app import build_app
    from knights.web import runner

    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=0),
    )
    save_memory(tmp_path / "memory.md", "- User is a security researcher")
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)

    captured_system: list[str] = []

    class _CapProv:
        name = "x"; family = "fake"
        supports_native_pdf = False; supports_native_images = False
        async def stream(self, system, user_text, prepared, on_token):
            captured_system.append(system)
            on_token("ok")
            return ProviderResult(text="ok", tokens_in=1, tokens_out=1, cost_usd=0.0)

    monkeypatch.setattr(runner, "build_provider",
        lambda model_name, secrets, pricing, settings_: _CapProv())

    with TestClient(app) as c:
        r = c.post("/api/v1/council/run", data={"query": "Q", "member": ["x"]}, follow_redirects=False)
        sid = r.json()["session_id"]
        with c.stream("GET", f"/api/council/{sid}/stream") as s:
            for line in s.iter_lines():
                if line.startswith("event:") and "session_finished" in line:
                    break

    assert any("User is a security researcher" in sys for sys in captured_system)


def test_runner_emits_memory_candidates_event(tmp_path: Path, monkeypatch) -> None:
    """After a session completes, the runner emits a memory_candidates SSE event
    and persists candidates as 'pending'."""
    import json
    from knights.providers.base import ProviderResult
    from fastapi.testclient import TestClient
    from knights.storage.db import Database
    from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
    from knights.web.app import build_app
    from knights.web import runner

    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)

    class _Prov:
        name = "x"; family = "fake"
        supports_native_pdf = False; supports_native_images = False
        def __init__(self):
            self.calls = 0
        async def stream(self, system, user_text, prepared, on_token):
            self.calls += 1
            # First call: round 0 first opinion. Second call: memory propose.
            if self.calls == 1:
                text = "Use Vim because the user is a vim user."
                for ch in text: on_token(ch)
                return ProviderResult(text=text, tokens_in=1, tokens_out=1, cost_usd=0.0)
            else:
                text = "- User prefers Vim\n- Works in security"
                return ProviderResult(text=text, tokens_in=1, tokens_out=1, cost_usd=0.0)

    monkeypatch.setattr(runner, "build_provider",
        lambda model_name, secrets, pricing, settings_: _Prov())

    with TestClient(app) as c:
        r = c.post("/api/v1/council/run", data={"query": "What editor?", "member": ["x"]}, follow_redirects=False)
        sid = r.json()["session_id"]
        events = []
        current = None
        with c.stream("GET", f"/api/council/{sid}/stream") as s:
            for line in s.iter_lines():
                if not line:
                    continue
                if line.startswith("event:"):
                    current = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    events.append({"event": current, "data": json.loads(line.split(":", 1)[1].strip())})
                    if current == "session_finished":
                        break

    # memory_candidates event arrived BEFORE session_finished
    mc_idx = next(i for i, e in enumerate(events) if e["event"] == "memory_candidates")
    sf_idx = next(i for i, e in enumerate(events) if e["event"] == "session_finished")
    assert mc_idx < sf_idx
    candidates = events[mc_idx]["data"]["candidates"]
    assert {c["content"] for c in candidates} == {"User prefers Vim", "Works in security"}
    # Persisted as 'pending'
    pending = db.list_memory_candidates(session_id=sid, status="pending")
    assert len(pending) == 2


def test_pdf_prep_runs_off_the_event_loop(client, monkeypatch) -> None:
    """Rendering a big PDF takes seconds; on the event loop it would freeze
    every other request and live stream until it finished."""
    import asyncio
    from knights.files import builder
    from knights.providers.base import PreparedInput

    c, db, tmp, captured = client
    where: list[str] = []

    def fake_prepare(**kw):
        try:
            asyncio.get_running_loop()
            where.append("event loop")
        except RuntimeError:
            where.append("worker thread")
        return PreparedInput(mode=kw["mode"])

    monkeypatch.setattr(builder, "prepare_inputs", fake_prepare)
    r = c.post("/api/v1/council/run", data={"query": "Q", "member": ["x"]},
               follow_redirects=False)
    _drain_stream(c, r.json()["session_id"])

    assert where == ["worker thread"]
