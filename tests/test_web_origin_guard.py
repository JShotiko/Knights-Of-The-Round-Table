"""Requests from other websites must not be able to drive the local API
(cross-site POSTs spend API credit; DNS rebinding reads sessions)."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from knights.storage.db import Database
from knights.storage.settings import CouncilDefaults, ModelConfig, Settings
from knights.web.app import LOOPBACK_HOSTS, build_app


@pytest.fixture
def client(tmp_path: Path):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"gpt": ModelConfig(name="gpt", provider="openai", enabled=True)},
        council=CouncilDefaults(chair_model="gpt"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={},
                    data_dir=tmp_path, allowed_hosts=LOOPBACK_HOSTS)
    return TestClient(app, base_url="http://127.0.0.1:7777")


def test_cross_site_post_is_rejected(client) -> None:
    r = client.post("/api/v1/settings/models/gpt/toggle",
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


@pytest.mark.parametrize("origin", [
    "http://127.0.0.1:7777", "http://localhost:5173", "http://[::1]:7777",
])
def test_same_machine_origins_are_allowed(client, origin) -> None:
    r = client.post("/api/v1/settings/models/gpt/toggle", headers={"Origin": origin})
    assert r.status_code == 200


def test_post_without_origin_is_allowed(client) -> None:
    # curl / the eval harness send no Origin header.
    assert client.post("/api/v1/settings/models/gpt/toggle").status_code == 200


def test_cross_site_get_is_allowed_but_foreign_host_is_not(client) -> None:
    # Plain GETs are fine (the browser won't let evil.example read the reply)...
    assert client.get("/api/v1/models", headers={"Origin": "https://evil.example"}).status_code == 200
    # ...unless the page rebound its own domain to 127.0.0.1 (DNS rebinding).
    assert client.get("/api/v1/models", headers={"Host": "evil.example"}).status_code == 400


def test_opaque_null_origin_is_rejected(client) -> None:
    # Sandboxed iframes / file:// pages send Origin: null.
    r = client.post("/api/v1/settings/models/gpt/toggle", headers={"Origin": "null"})
    assert r.status_code == 403
