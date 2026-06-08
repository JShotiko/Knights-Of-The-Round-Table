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

    # Replace provider factory with a fake that doesn't hit the network.
    from knights.web import runner
    def fake_factory(model_name: str, secrets, pricing, settings_):
        return FakeProvider(name=model_name, scripted=["fake ", "answer"])
    monkeypatch.setattr(runner, "build_provider", fake_factory)
    return TestClient(app)


def test_post_run_creates_session_and_redirects(client: TestClient) -> None:
    r = client.post(
        "/api/v1/council/run",
        data={"query": "What is 2+2?", "member": ["claude-opus-4-7"]},
        follow_redirects=False,
    )
    assert r.status_code == 200
    assert r.json()["session_id"]


def test_session_detail_renders(client: TestClient) -> None:
    r = client.post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["claude-opus-4-7"]},
        follow_redirects=False,
    )
    sid = r.json()["session_id"]
    detail = client.get(f"/api/v1/sessions/{sid}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["session"]["id"] == sid
    assert "claude-opus-4-7" in body["session"]["enabled_members"]
