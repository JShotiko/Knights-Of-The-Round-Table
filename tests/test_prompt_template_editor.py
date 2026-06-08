import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.council.prompts import build_system_prompt
from knights.storage.db import Database
from knights.storage.settings import (
    Settings, ModelConfig, CouncilDefaults, load_settings, save_settings,
)
from knights.web.app import build_app


def test_build_system_prompt_default_template_uses_base() -> None:
    out = build_system_prompt(memory="", template=None)
    assert "council" in out.lower()  # _BASE mentions council


def test_build_system_prompt_empty_string_template_uses_base() -> None:
    out = build_system_prompt(memory="", template="")
    assert "council" in out.lower()


def test_build_system_prompt_custom_template_replaces_base() -> None:
    out = build_system_prompt(memory="", template="Custom template here")
    assert out == "Custom template here"
    # Built-in _BASE phrases NOT present
    assert "anonymous" not in out.lower()


def test_build_system_prompt_template_with_memory_placeholder() -> None:
    out = build_system_prompt(
        memory="- User loves Vim",
        template="You are a council member.\n\nUser context:\n{memory}",
    )
    assert "{memory}" not in out
    assert "User loves Vim" in out
    assert "User context:" in out
    # No additional "Persistent context" prefix when {memory} is in template
    assert "Persistent context about the user:" not in out


def test_build_system_prompt_template_without_memory_placeholder_falls_back_to_prefix() -> None:
    out = build_system_prompt(
        memory="- User loves Vim",
        template="Custom prompt with no placeholder.",
    )
    assert "Persistent context about the user:" in out
    assert "User loves Vim" in out
    assert "Custom prompt with no placeholder." in out


def test_settings_round_trip_template_with_special_chars(tmp_path: Path) -> None:
    s = Settings(
        models={},
        council=CouncilDefaults(
            system_prompt_template="Custom template\nWith newlines and \"quotes\" and {memory}",
        ),
    )
    p = tmp_path / "settings.toml"
    save_settings(p, s)
    loaded = load_settings(p)
    assert loaded.council.system_prompt_template == s.council.system_prompt_template


def test_settings_empty_template_omitted_from_toml(tmp_path: Path) -> None:
    s = Settings(models={}, council=CouncilDefaults(system_prompt_template=""))
    p = tmp_path / "settings.toml"
    save_settings(p, s)
    text = p.read_text()
    assert "system_prompt_template" not in text


def test_council_save_persists_template(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    c = TestClient(app)
    r = c.post(
        "/api/v1/settings/council",
        json={
            "max_rounds": 5,
            "stagnation_threshold": 0.9,
            "chair_model": "x",
            "default_normalize_mode": "normalize",
            "system_prompt_template": "My custom prompt {memory}",
        },
    )
    assert r.status_code == 200
    reloaded = load_settings(tmp_path / "settings.toml")
    assert reloaded.council.system_prompt_template == "My custom prompt {memory}"


def test_council_save_clears_template_when_blank(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    save_settings(tmp_path / "settings.toml", Settings(
        models={},
        council=CouncilDefaults(chair_model="x", system_prompt_template="prior"),
    ))
    settings = load_settings(tmp_path / "settings.toml")
    assert settings.council.system_prompt_template == "prior"
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x", system_prompt_template="prior"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    c = TestClient(app)
    c.post(
        "/api/v1/settings/council",
        json={
            "max_rounds": 5,
            "stagnation_threshold": 0.9,
            "chair_model": "x",
            "default_normalize_mode": "normalize",
            "system_prompt_template": "",
        },
    )
    reloaded = load_settings(tmp_path / "settings.toml")
    assert reloaded.council.system_prompt_template == ""


def test_council_settings_returns_template_via_api(tmp_path: Path) -> None:
    """SPA reads the template via /api/v1/settings."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x", system_prompt_template="Existing template"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    c = TestClient(app)
    data = c.get("/api/v1/settings").json()
    assert data["council"]["system_prompt_template"] == "Existing template"
