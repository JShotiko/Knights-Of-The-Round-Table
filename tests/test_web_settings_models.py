# Phase D — converted to JSON v1 endpoints. The legacy /settings/models HTML
# routes have been retired; the SPA uses /api/v1/settings + the per-action
# /api/v1/settings/models/* endpoints. Tests that asserted HTML rendering of
# the legacy template have been dropped (the SPA renders client-side from JSON).
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults, load_settings
from knights.web.app import build_app


@pytest.fixture
def client_with_state(tmp_path: Path):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "claude": ModelConfig(name="claude", provider="anthropic", enabled=True, default_in_council=True),
            "gpt": ModelConfig(name="gpt", provider="openai", enabled=False, default_in_council=False),
        },
        council=CouncilDefaults(chair_model="claude"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    return TestClient(app), tmp_path, app


def test_v1_settings_lists_all_models(client_with_state) -> None:
    client, _, _ = client_with_state
    data = client.get("/api/v1/settings").json()
    names = {m["name"] for m in data["models"]}
    assert names == {"claude", "gpt"}
    by_name = {m["name"]: m for m in data["models"]}
    assert by_name["claude"]["enabled"] is True
    assert by_name["gpt"]["enabled"] is False


def test_toggle_flips_enabled_and_persists(client_with_state) -> None:
    client, tmp, _ = client_with_state
    r = client.post("/api/v1/settings/models/gpt/toggle")
    assert r.status_code == 200
    assert r.json() == {"ok": True, "enabled": True}
    reloaded = load_settings(tmp / "settings.toml")
    assert reloaded.models["gpt"].enabled is True
    assert reloaded.models["claude"].enabled is True


def test_toggle_unknown_model_returns_404(client_with_state) -> None:
    client, _, _ = client_with_state
    r = client.post("/api/v1/settings/models/nonexistent/toggle")
    assert r.status_code == 404


def test_toggle_persists_to_disk(client_with_state) -> None:
    client, tmp, _ = client_with_state
    client.post("/api/v1/settings/models/claude/toggle")
    reloaded = load_settings(tmp / "settings.toml")
    assert reloaded.models["claude"].enabled is False


def test_add_model_creates_and_persists(client_with_state) -> None:
    client, tmp, _ = client_with_state
    r = client.post(
        "/api/v1/settings/models",
        json={"name": "new-model", "provider": "openai", "default_in_council": True},
    )
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    reloaded = load_settings(tmp / "settings.toml")
    assert "new-model" in reloaded.models
    assert reloaded.models["new-model"].provider == "openai"
    assert reloaded.models["new-model"].enabled is True
    assert reloaded.models["new-model"].default_in_council is True


def test_add_model_without_default_flag_unchecks(client_with_state) -> None:
    client, tmp, _ = client_with_state
    client.post(
        "/api/v1/settings/models",
        json={"name": "no-default", "provider": "anthropic"},
    )
    reloaded = load_settings(tmp / "settings.toml")
    assert reloaded.models["no-default"].default_in_council is False


def test_add_model_duplicate_returns_400(client_with_state) -> None:
    client, _, _ = client_with_state
    r = client.post(
        "/api/v1/settings/models",
        json={"name": "claude", "provider": "anthropic"},
    )
    assert r.status_code == 400


def test_add_model_invalid_provider_returns_400(client_with_state) -> None:
    client, _, _ = client_with_state
    r = client.post(
        "/api/v1/settings/models",
        json={"name": "weird", "provider": "made-up"},
    )
    assert r.status_code == 400


def test_add_keyless_ollama_model(client_with_state) -> None:
    """Ollama is a valid provider but doesn't need a key (local daemon).
    Adding an ollama model must succeed, listing it in /api/v1/settings."""
    client, _, _ = client_with_state
    r = client.post(
        "/api/v1/settings/models",
        json={"name": "llama3.3", "provider": "ollama"},
    )
    assert r.status_code == 200
    models = client.get("/api/v1/settings").json()["models"]
    assert any(m["name"] == "llama3.3" and m["provider"] == "ollama" for m in models)


def test_add_ollama_tagged_model_with_colon(client_with_state) -> None:
    """Ollama uses `name:tag` form (qwen3:8b). The validation regex must
    allow `:` so users can register tagged models."""
    client, _, _ = client_with_state
    r = client.post(
        "/api/v1/settings/models",
        json={"name": "qwen3:8b", "provider": "ollama"},
    )
    assert r.status_code == 200, r.text


def test_add_openrouter_vendor_slash_model(client_with_state) -> None:
    """OpenRouter uses `vendor/model[:free]` form. The validation regex must
    allow `/` for vendor prefixes."""
    client, _, _ = client_with_state
    r = client.post(
        "/api/v1/settings/models",
        json={"name": "deepseek/deepseek-chat-v3.1:free", "provider": "openrouter"},
    )
    assert r.status_code == 200, r.text


def test_add_model_rejects_unsafe_chars(client_with_state) -> None:
    """Whitespace and shell metacharacters still rejected."""
    client, _, _ = client_with_state
    for bad in ("model with space", "model;rm-rf", "model$VAR"):
        r = client.post(
            "/api/v1/settings/models",
            json={"name": bad, "provider": "ollama"},
        )
        assert r.status_code == 400, f"expected 400 for {bad!r}, got {r.status_code}"


def test_add_model_empty_name_returns_400(client_with_state) -> None:
    client, _, _ = client_with_state
    r = client.post(
        "/api/v1/settings/models",
        json={"name": "  ", "provider": "anthropic"},
    )
    assert r.status_code == 400


def test_delete_model_removes_and_persists(client_with_state) -> None:
    client, tmp, _ = client_with_state
    r = client.post("/api/v1/settings/models/gpt/delete")
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    reloaded = load_settings(tmp / "settings.toml")
    assert "gpt" not in reloaded.models
    assert "claude" in reloaded.models


def test_delete_model_unknown_returns_404(client_with_state) -> None:
    client, _, _ = client_with_state
    r = client.post("/api/v1/settings/models/nonexistent/delete")
    assert r.status_code == 404


def test_delete_chair_model_fallback_to_remaining_enabled(client_with_state) -> None:
    client, tmp, _ = client_with_state
    client.post(
        "/api/v1/settings/models",
        json={"name": "another", "provider": "openai"},
    )
    client.post("/api/v1/settings/models/claude/delete")
    reloaded = load_settings(tmp / "settings.toml")
    assert "claude" not in reloaded.models
    assert reloaded.council.chair_model == "another"


def test_delete_only_model_chair_becomes_empty(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"only": ModelConfig(name="only", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="only"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    client = TestClient(app)
    client.post("/api/v1/settings/models/only/delete")
    reloaded = load_settings(tmp_path / "settings.toml")
    assert reloaded.models == {}
    assert reloaded.council.chair_model == ""


def test_delete_non_chair_keeps_chair(client_with_state) -> None:
    client, tmp, _ = client_with_state
    client.post("/api/v1/settings/models/gpt/delete")
    reloaded = load_settings(tmp / "settings.toml")
    assert reloaded.council.chair_model == "claude"


def test_add_model_rejects_special_chars(client_with_state) -> None:
    """C2 regression — model names with quote/backslash/space/shell metachars
    are rejected. `:` and `/` are now legal (Ollama tags + OpenRouter
    `vendor/model` form) — see test_add_ollama_tagged_model_with_colon and
    test_add_openrouter_vendor_slash_model for the positive cases."""
    client, _, _ = client_with_state
    for bad in ('evil"name', "back\\slash", "spa ces", "weird;name", "$shell"):
        r = client.post(
            "/api/v1/settings/models",
            json={"name": bad, "provider": "anthropic"},
        )
        assert r.status_code == 400, f"name={bad!r} should be rejected"


def test_add_model_accepts_typical_names(client_with_state) -> None:
    client, _, _ = client_with_state
    for good in ("claude-sonnet-4-6", "gemini-2.5-pro", "gpt_5", "model.v2"):
        r = client.post(
            "/api/v1/settings/models",
            json={"name": good, "provider": "anthropic"},
        )
        assert r.status_code == 200, f"name={good!r} should be accepted"


@pytest.mark.parametrize("encoded", ["deepseek%2Fdeepseek-chat%3Afree", "deepseek/deepseek-chat:free"])
def test_slash_model_names_can_be_toggled_and_deleted(client_with_state, encoded) -> None:
    """OpenRouter ids contain '/'. The SPA sends encodeURIComponent(name);
    the server decodes %2F before routing, so `{name}` routes 404'd."""
    client, _, _ = client_with_state
    name = "deepseek/deepseek-chat:free"
    assert client.post("/api/v1/settings/models",
                       json={"name": name, "provider": "openrouter"}).status_code == 200
    assert client.post(f"/api/v1/settings/models/{encoded}/toggle").status_code == 200
    assert client.post(f"/api/v1/settings/models/{encoded}/toggle-vision").status_code == 200
    assert client.post(f"/api/v1/settings/models/{encoded}/delete").status_code == 200
    names = {m["name"] for m in client.get("/api/v1/settings").json()["models"]}
    assert name not in names
