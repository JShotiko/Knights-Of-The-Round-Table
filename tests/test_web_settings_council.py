# Phase D — converted to JSON v1 endpoint.
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import (
    Settings, ModelConfig, CouncilDefaults, PricingConfig, load_settings,
)
from knights.web.app import build_app


@pytest.fixture
def client_with_state(tmp_path: Path):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "claude": ModelConfig(name="claude", provider="anthropic", enabled=True),
            "gpt":    ModelConfig(name="gpt",    provider="openai",    enabled=True),
        },
        council=CouncilDefaults(
            max_rounds=5, stagnation_threshold=0.9,
            chair_model="claude", default_normalize_mode="normalize",
        ),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    return TestClient(app), tmp_path


def test_v1_settings_returns_council_defaults(client_with_state) -> None:
    client, _ = client_with_state
    data = client.get("/api/v1/settings").json()
    c = data["council"]
    assert c["max_rounds"] == 5
    assert c["stagnation_threshold"] == 0.9
    assert c["chair_model"] == "claude"
    assert c["default_normalize_mode"] == "normalize"


def test_save_council_persists(client_with_state) -> None:
    client, tmp = client_with_state
    r = client.post(
        "/api/v1/settings/council",
        json={
            "max_rounds": 8,
            "stagnation_threshold": 0.95,
            "chair_model": "gpt",
            "default_normalize_mode": "native",
        },
    )
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    reloaded = load_settings(tmp / "settings.toml")
    assert reloaded.council.max_rounds == 8
    assert reloaded.council.stagnation_threshold == 0.95
    assert reloaded.council.chair_model == "gpt"
    assert reloaded.council.default_normalize_mode == "native"


def test_save_council_rejects_negative_max_rounds(client_with_state) -> None:
    client, _ = client_with_state
    r = client.post(
        "/api/v1/settings/council",
        json={
            "max_rounds": -1,
            "stagnation_threshold": 0.92,
            "chair_model": "claude",
            "default_normalize_mode": "normalize",
        },
    )
    assert r.status_code == 400


def test_save_council_rejects_threshold_out_of_range(client_with_state) -> None:
    client, _ = client_with_state
    for bad in (0.4, 1.5):
        r = client.post(
            "/api/v1/settings/council",
            json={
                "max_rounds": 3,
                "stagnation_threshold": bad,
                "chair_model": "claude",
                "default_normalize_mode": "normalize",
            },
        )
        assert r.status_code == 400, f"threshold={bad} should be rejected"


def test_save_council_rejects_unknown_chair_model(client_with_state) -> None:
    client, _ = client_with_state
    r = client.post(
        "/api/v1/settings/council",
        json={
            "max_rounds": 3,
            "stagnation_threshold": 0.92,
            "chair_model": "ghost",
            "default_normalize_mode": "normalize",
        },
    )
    assert r.status_code == 400


def test_save_council_rejects_invalid_normalize_mode(client_with_state) -> None:
    client, _ = client_with_state
    r = client.post(
        "/api/v1/settings/council",
        json={
            "max_rounds": 3,
            "stagnation_threshold": 0.92,
            "chair_model": "claude",
            "default_normalize_mode": "junk",
        },
    )
    assert r.status_code == 400


def test_save_council_empty_chair_model_allowed(client_with_state) -> None:
    """Empty chair_model is valid (means: no chair selected)."""
    client, tmp = client_with_state
    r = client.post(
        "/api/v1/settings/council",
        json={
            "max_rounds": 3,
            "stagnation_threshold": 0.92,
            "chair_model": "",
            "default_normalize_mode": "normalize",
        },
    )
    assert r.status_code == 200
    reloaded = load_settings(tmp / "settings.toml")
    assert reloaded.council.chair_model == ""


def test_v1_settings_returns_vision_model(client_with_state) -> None:
    """The council block must include vision_model so the Settings → Council
    UI can populate its dropdown."""
    client, _ = client_with_state
    data = client.get("/api/v1/settings").json()
    assert "vision_model" in data["council"]
    assert data["council"]["vision_model"] == ""  # not set in fixture


def test_save_council_accepts_vision_model_when_capable(tmp_path: Path) -> None:
    """A vision-capable model can be set as the council's vision_model."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "llava": ModelConfig(
                name="llava", provider="ollama", enabled=True,
                supports_vision=True,
            ),
        },
        council=CouncilDefaults(chair_model="llava"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    client = TestClient(app)
    r = client.post(
        "/api/v1/settings/council",
        json={
            "max_rounds": 5, "stagnation_threshold": 0.9,
            "chair_model": "llava", "vision_model": "llava",
            "default_normalize_mode": "normalize",
        },
    )
    assert r.status_code == 200
    reloaded = load_settings(tmp_path / "settings.toml")
    assert reloaded.council.vision_model == "llava"


def test_save_council_rejects_unknown_vision_model(client_with_state) -> None:
    client, _ = client_with_state
    r = client.post(
        "/api/v1/settings/council",
        json={
            "max_rounds": 5, "stagnation_threshold": 0.9,
            "chair_model": "claude", "vision_model": "does-not-exist",
            "default_normalize_mode": "normalize",
        },
    )
    assert r.status_code == 400
    assert "Unknown vision model" in r.json()["detail"]


def test_save_council_rejects_non_vision_model_for_vision_role(client_with_state) -> None:
    """User can't point vision_model at a text-only model — that defeats the
    point and would silently fail at runtime."""
    client, _ = client_with_state
    # `claude` exists in the fixture but defaults to supports_vision=True
    # because it's the anthropic family. Add a text-only ollama row first to
    # use as the negative case.
    client.post("/api/v1/settings/models", json={
        "name": "llama-text", "provider": "ollama", "supports_vision": False,
    })
    r = client.post(
        "/api/v1/settings/council",
        json={
            "max_rounds": 5, "stagnation_threshold": 0.9,
            "chair_model": "claude", "vision_model": "llama-text",
            "default_normalize_mode": "normalize",
        },
    )
    assert r.status_code == 400
    assert "supports_vision=true" in r.json()["detail"]


def test_saving_council_keeps_pricing_section(tmp_path: Path) -> None:
    """Saving any other settings must not drop the [pricing] section."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"claude": ModelConfig(name="claude", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="claude"),
        pricing=PricingConfig(auto_update=False),
    )
    client = TestClient(build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path))
    r = client.post("/api/v1/settings/council", json={
        "max_rounds": 8, "stagnation_threshold": 0.95,
        "chair_model": "claude", "default_normalize_mode": "native",
    })
    assert r.status_code == 200
    assert load_settings(tmp_path / "settings.toml").pricing.auto_update is False
