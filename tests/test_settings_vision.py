"""Per-model `supports_vision` flag (Phase 2 of file/vision support).

- Loading: missing field falls back to the provider family default so existing
  settings.toml files keep their behavior.
- Saving: writes the flag explicitly so future reloads don't depend on the
  family default.
- API: toggle endpoint flips the flag; add endpoint accepts an explicit value
  and defaults from the provider otherwise.
- Runner: `build_provider` propagates the per-model flag into the live
  provider instance, overriding the class-level default.
"""
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from knights.storage.settings import (
    CouncilDefaults,
    ModelConfig,
    Settings,
    load_settings,
    provider_vision_default,
    save_settings,
)
from knights.storage.db import Database
from knights.web.app import build_app
from knights.web import runner
from tests.fakes.provider import FakeProvider


def test_provider_vision_default_lookup() -> None:
    # Multimodal API providers default to True.
    assert provider_vision_default("anthropic") is True
    assert provider_vision_default("openai") is True
    assert provider_vision_default("google") is True
    assert provider_vision_default("xai") is True
    # Mixed-bag providers default to False — same family serves text and
    # vision models alike.
    assert provider_vision_default("ollama") is False
    assert provider_vision_default("groq") is False
    assert provider_vision_default("openrouter") is False
    # Unknown providers default to False (safer fallback).
    assert provider_vision_default("does-not-exist") is False


def test_load_settings_defaults_vision_from_provider_when_field_missing(tmp_path: Path) -> None:
    """A pre-Phase-2 settings.toml has no `supports_vision` line. Loading it
    should still produce sensible per-model values driven by the provider."""
    p = tmp_path / "settings.toml"
    p.write_text(textwrap.dedent("""
        [models."claude-sonnet-4-6"]
        provider = "anthropic"
        enabled = true

        [models."llama3.1:8b"]
        provider = "ollama"
        enabled = true

        [council]
        chair_model = "claude-sonnet-4-6"
    """))
    s = load_settings(p)
    assert s.models["claude-sonnet-4-6"].supports_vision is True
    assert s.models["llama3.1:8b"].supports_vision is False


def test_load_settings_honors_explicit_supports_vision(tmp_path: Path) -> None:
    """An explicit `supports_vision = true` for an ollama model wins over
    the family default."""
    p = tmp_path / "settings.toml"
    p.write_text(textwrap.dedent("""
        [models."llama3.2-vision:11b"]
        provider = "ollama"
        enabled = true
        supports_vision = true

        [council]
        chair_model = "llama3.2-vision:11b"
    """))
    s = load_settings(p)
    assert s.models["llama3.2-vision:11b"].supports_vision is True


def test_save_settings_writes_supports_vision(tmp_path: Path) -> None:
    p = tmp_path / "out.toml"
    s = Settings(
        models={
            "llava:7b": ModelConfig(
                name="llava:7b", provider="ollama", enabled=True,
                default_in_council=False, supports_vision=True,
            ),
        },
        council=CouncilDefaults(chair_model="llava:7b"),
    )
    save_settings(p, s)
    text = p.read_text()
    assert "supports_vision = true" in text
    # Round-trip: re-loading produces the same value.
    s2 = load_settings(p)
    assert s2.models["llava:7b"].supports_vision is True


# ---- API endpoint tests ----

@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "a": ModelConfig(name="a", provider="anthropic", enabled=True, supports_vision=True),
            "ll": ModelConfig(name="ll", provider="ollama", enabled=True, supports_vision=False),
        },
        council=CouncilDefaults(chair_model="a"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    return TestClient(app)


def test_toggle_vision_flips_flag(client) -> None:
    r = client.post("/api/v1/settings/models/ll/toggle-vision")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["supports_vision"] is True
    # And the GET response reflects it.
    r2 = client.get("/api/v1/settings")
    by_name = {m["name"]: m for m in r2.json()["models"]}
    assert by_name["ll"]["supports_vision"] is True


def test_toggle_vision_404_on_unknown_model(client) -> None:
    r = client.post("/api/v1/settings/models/nope/toggle-vision")
    assert r.status_code == 404


def test_add_model_defaults_vision_from_provider(client) -> None:
    """Adding a model without an explicit vision flag picks up the provider
    family's recommended default. Lets users add `claude-haiku-4-5-20251001`
    and have it vision-ready without touching the new toggle."""
    r = client.post(
        "/api/v1/settings/models",
        json={"name": "claude-haiku-4-5-20251001", "provider": "anthropic"},
    )
    assert r.status_code == 200
    r2 = client.get("/api/v1/settings")
    by_name = {m["name"]: m for m in r2.json()["models"]}
    assert by_name["claude-haiku-4-5-20251001"]["supports_vision"] is True


def test_add_model_honors_explicit_vision_value(client) -> None:
    """When the user opts an ollama model in via the form, the API stores
    the explicit True instead of falling to the family default."""
    r = client.post(
        "/api/v1/settings/models",
        json={"name": "llama3.2-vision:11b", "provider": "ollama", "supports_vision": True},
    )
    assert r.status_code == 200
    r2 = client.get("/api/v1/settings")
    by_name = {m["name"]: m for m in r2.json()["models"]}
    assert by_name["llama3.2-vision:11b"]["supports_vision"] is True


# ---- Runner provider-build test ----

def test_runner_build_provider_applies_model_vision_flag(monkeypatch) -> None:
    """The runner wires per-model `supports_vision` onto the provider
    instance, overriding the provider class's default. This is what enables a
    vision-capable Ollama model to actually receive images."""
    monkeypatch.setattr(
        runner, "build_provider", runner.build_provider,
    )
    # Patch the registry to return a FakeProvider that starts with
    # supports_native_images=False (like the OllamaProvider class default).
    class FakeOllama(FakeProvider):
        supports_native_images = False
    from knights.providers import register_provider_factory
    register_provider_factory(
        "ollama-fake",
        lambda name, secrets, pricing: FakeOllama(name=name, scripted=["x"]),
    )
    s = Settings(
        models={
            "v": ModelConfig(
                name="v", provider="ollama-fake", enabled=True,
                supports_vision=True,
            ),
        },
        council=CouncilDefaults(chair_model="v"),
    )
    prov = runner.build_provider("v", secrets={}, pricing={}, settings=s)
    assert prov.supports_native_images is True
