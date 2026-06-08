from pathlib import Path
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults, load_settings
from knights.storage.pricing import ModelPrice, load_pricing
from knights.web.deps import AppState


def test_replace_settings_updates_in_place_and_persists(tmp_path: Path) -> None:
    db = Database(tmp_path / "db"); db.init_schema()
    initial = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(max_rounds=3),
    )
    state = AppState(
        db=db, settings=initial, secrets={}, pricing={}, data_dir=tmp_path,
    )
    new = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=False)},
        council=CouncilDefaults(max_rounds=7),
    )
    state.replace_settings(new, persist=True)
    assert state.settings.council.max_rounds == 7
    assert state.settings.models["x"].enabled is False
    # Persisted to disk
    reloaded = load_settings(tmp_path / "settings.toml")
    assert reloaded.council.max_rounds == 7
    assert reloaded.models["x"].enabled is False


def test_replace_settings_no_persist(tmp_path: Path) -> None:
    db = Database(tmp_path / "db"); db.init_schema()
    initial = Settings(models={}, council=CouncilDefaults())
    state = AppState(db=db, settings=initial, secrets={}, pricing={}, data_dir=tmp_path)
    new = Settings(models={}, council=CouncilDefaults(max_rounds=99))
    state.replace_settings(new, persist=False)
    assert state.settings.council.max_rounds == 99
    # File NOT created
    assert not (tmp_path / "settings.toml").exists()


def test_replace_secrets_persists_with_chmod(tmp_path: Path) -> None:
    import os
    from knights.storage.settings import load_secrets
    db = Database(tmp_path / "db"); db.init_schema()
    state = AppState(db=db, settings=Settings(), secrets={}, pricing={}, data_dir=tmp_path)
    state.replace_secrets({"K": "v"}, persist=True)
    p = tmp_path / "secrets.env"
    assert load_secrets(p) == {"K": "v"}
    mode = os.stat(p).st_mode & 0o777
    assert mode == 0o600


def test_replace_pricing_persists(tmp_path: Path) -> None:
    db = Database(tmp_path / "db"); db.init_schema()
    state = AppState(db=db, settings=Settings(), secrets={}, pricing={}, data_dir=tmp_path)
    state.replace_pricing({"x": ModelPrice(input_per_mtok=1.0, output_per_mtok=2.0)}, persist=True)
    reloaded = load_pricing(tmp_path / "pricing.toml")
    assert "x" in reloaded
    assert reloaded["x"].input_per_mtok == 1.0


def test_live_settings_change_reflected_in_home_form(tmp_path: Path) -> None:
    """End-to-end: a settings change via state.replace_settings should affect
    the next request's data. After Phase D the SPA reads /api/v1/models, so
    that's where we verify the live update."""
    from fastapi.testclient import TestClient
    from knights.web.app import build_app

    db = Database(tmp_path / "db"); db.init_schema()
    initial = Settings(
        models={
            "old": ModelConfig(name="old", provider="anthropic", enabled=True, default_in_council=True),
        },
        council=CouncilDefaults(),
    )
    app = build_app(db=db, settings=initial, secrets={}, pricing={}, data_dir=tmp_path)
    client = TestClient(app)

    body = client.get("/api/v1/models").text
    assert "old" in body

    # Mutate state and verify the next request sees the change.
    new = Settings(
        models={
            "old": ModelConfig(name="old", provider="anthropic", enabled=False),
            "new": ModelConfig(name="new", provider="openai", enabled=True, default_in_council=True),
        },
        council=CouncilDefaults(),
    )
    app.state.knights.replace_settings(new, persist=False)

    body = client.get("/api/v1/models").text
    assert "new" in body
    # 'old' is now disabled, so it shouldn't show as a checkbox option
    assert 'value="old"' not in body
