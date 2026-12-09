import json
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from tests.fakes.provider import FakeProvider


@pytest.fixture
def client(tmp_path: Path, monkeypatch) -> TestClient:
    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={"claude-opus-4-7": ModelConfig(name="claude-opus-4-7", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="claude-opus-4-7", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={"ANTHROPIC_API_KEY": "sk-test"}, pricing={})
    from knights.web import runner
    monkeypatch.setattr(runner, "build_provider",
        lambda model_name, secrets, pricing, settings_: FakeProvider(name=model_name, scripted=["streamed!"]))
    # `with` keeps one event loop alive across requests, as uvicorn does, so
    # the background run survives the POST that started it.
    with TestClient(app) as c:
        yield c


def test_sse_endpoint_emits_events(client: TestClient) -> None:
    r = client.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["claude-opus-4-7"]},
        follow_redirects=False,
    )
    sid = r.json()["session_id"]
    with client.stream("GET", f"/api/council/{sid}/stream") as s:
        events: list[dict] = []
        current_event = None
        for line in s.iter_lines():
            if not line:
                continue
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                payload = json.loads(line.split(":", 1)[1].strip())
                events.append({"event": current_event, "data": payload})
                if current_event == "session_finished":
                    break
    assert any(e["event"] == "token" and "streamed!" in e["data"]["text"] for e in events)
    assert events[-1]["event"] == "session_finished"


def test_sse_emits_session_failed_when_provider_fails(monkeypatch, tmp_path) -> None:
    import json
    from fastapi.testclient import TestClient
    from knights.storage.db import Database
    from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
    from knights.web.app import build_app
    from knights.web import runner

    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="x"),
    )

    class BoomProvider:
        name = "x"
        family = "fake"
        supports_native_pdf = False
        supports_native_images = False
        async def stream(self, system, user_text, prepared, on_token):
            raise RuntimeError("boom")

    monkeypatch.setattr(runner, "build_provider",
        lambda model_name, secrets, pricing, settings_: BoomProvider())
    app = build_app(db=db, settings=settings, secrets={}, pricing={})
    with TestClient(app) as client:
        r = client.post("/api/v1/council/run",
            data={"query": "Q", "member": ["x"]}, follow_redirects=False)
        sid = r.json()["session_id"]
        with client.stream("GET", f"/api/council/{sid}/stream") as s:
            events = []
            current = None
            for line in s.iter_lines():
                if not line:
                    continue
                if line.startswith("event:"):
                    current = line.split(":", 1)[1].strip()
                elif line.startswith("data:"):
                    events.append({"event": current, "data": json.loads(line.split(":", 1)[1].strip())})
                    if current == "session_failed":
                        break
        assert any(e["event"] == "session_failed" and "boom" in e["data"]["message"] for e in events)
