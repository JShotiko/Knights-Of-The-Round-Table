import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={"claude-opus-4-7": ModelConfig(name="claude-opus-4-7", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="claude-opus-4-7"),
    )
    app = build_app(db=db, settings=settings, secrets={"ANTHROPIC_API_KEY": "sk-test"}, pricing={})
    return TestClient(app)


def test_root_redirects_to_spa(client: TestClient) -> None:
    """Phase D: the legacy / route now redirects to the SPA at /app/."""
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/app/"


def test_root_redirect_preserves_search_query(client: TestClient) -> None:
    r = client.get("/?q=postgres", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/app/?q=postgres"


def test_models_available_via_v1_api(client: TestClient) -> None:
    """The SPA loads its model list from /api/v1/models — replaces the
    pre-Phase-D HTML assertion that the form rendered model names."""
    r = client.get("/api/v1/models")
    assert r.status_code == 200
    data = r.json()
    assert any(m["name"] == "claude-opus-4-7" for m in data["models"])


def test_recent_sessions_via_v1_api(client: TestClient) -> None:
    """The sidebar populates from /api/v1/sessions."""
    r = client.get("/api/v1/sessions")
    assert r.status_code == 200
    data = r.json()
    assert "sessions" in data
    assert isinstance(data["sessions"], list)
