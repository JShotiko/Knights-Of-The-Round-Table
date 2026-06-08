from pathlib import Path
from knights.storage.settings import (
    Settings, ModelConfig, CouncilDefaults,
    load_settings, save_settings,
    load_secrets, save_secrets,
)
from knights.storage.pricing import (
    ModelPrice, load_pricing, save_pricing,
)


def test_save_settings_round_trip(tmp_path: Path) -> None:
    s = Settings(
        models={
            "claude-opus-4-7": ModelConfig(name="claude-opus-4-7", provider="anthropic", enabled=True, default_in_council=True),
            "gemini-2.5-pro": ModelConfig(name="gemini-2.5-pro", provider="google", enabled=False, default_in_council=False),
        },
        council=CouncilDefaults(max_rounds=5, stagnation_threshold=0.95,
                                chair_model="claude-opus-4-7", default_normalize_mode="native"),
    )
    p = tmp_path / "settings.toml"
    save_settings(p, s)
    loaded = load_settings(p)
    assert loaded.models == s.models
    assert loaded.council == s.council


def test_save_settings_handles_dotted_model_names(tmp_path: Path) -> None:
    """Reading back a model named 'gemini-2.5-pro' must yield exactly that key,
    not a nested 'gemini-2'/'5-pro' path."""
    s = Settings(
        models={"gemini-2.5-pro": ModelConfig(name="gemini-2.5-pro", provider="google", enabled=True)},
        council=CouncilDefaults(),
    )
    p = tmp_path / "settings.toml"
    save_settings(p, s)
    loaded = load_settings(p)
    assert "gemini-2.5-pro" in loaded.models
    assert loaded.models["gemini-2.5-pro"].provider == "google"


def test_save_secrets_round_trip(tmp_path: Path) -> None:
    secrets = {"ANTHROPIC_API_KEY": "sk-ant-abc", "OPENAI_API_KEY": "sk-openai-xyz"}
    p = tmp_path / "secrets.env"
    save_secrets(p, secrets)
    loaded = load_secrets(p)
    assert loaded == secrets


def test_save_secrets_sets_0600(tmp_path: Path) -> None:
    import os
    p = tmp_path / "secrets.env"
    save_secrets(p, {"K": "v"})
    mode = os.stat(p).st_mode & 0o777
    assert mode == 0o600


def test_save_pricing_round_trip(tmp_path: Path) -> None:
    pricing = {
        "claude-opus-4-7": ModelPrice(input_per_mtok=15.0, output_per_mtok=75.0),
        "gemini-2.5-pro": ModelPrice(input_per_mtok=1.25, output_per_mtok=5.0),
    }
    p = tmp_path / "pricing.toml"
    save_pricing(p, pricing)
    loaded = load_pricing(p)
    assert loaded == pricing


def test_atomic_write_no_partial_on_replace(tmp_path: Path) -> None:
    """Second save replaces atomically — no .tmp file left behind."""
    p = tmp_path / "settings.toml"
    s = Settings(models={}, council=CouncilDefaults())
    save_settings(p, s)
    save_settings(p, s)
    siblings = list(tmp_path.iterdir())
    assert all(not str(f).endswith(".tmp") for f in siblings)


def test_save_settings_escapes_quotes_and_backslashes_in_names(tmp_path: Path) -> None:
    """C2 defense-in-depth: even if a malicious name slips past route validation,
    the writer escapes TOML special chars so settings.toml stays parseable."""
    s = Settings(
        models={
            'odd"name': ModelConfig(name='odd"name', provider="anthropic", enabled=True),
            "back\\slash": ModelConfig(name="back\\slash", provider="openai", enabled=True),
        },
        council=CouncilDefaults(chair_model='odd"name'),
    )
    p = tmp_path / "settings.toml"
    save_settings(p, s)
    loaded = load_settings(p)
    assert 'odd"name' in loaded.models
    assert "back\\slash" in loaded.models
    assert loaded.council.chair_model == 'odd"name'


def test_save_pricing_escapes_quotes_in_names(tmp_path: Path) -> None:
    pricing = {
        'odd"name': ModelPrice(input_per_mtok=1.0, output_per_mtok=2.0),
    }
    p = tmp_path / "pricing.toml"
    save_pricing(p, pricing)
    loaded = load_pricing(p)
    assert 'odd"name' in loaded
