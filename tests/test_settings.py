import textwrap
from pathlib import Path
from knights.storage.settings import (
    PricingConfig, Settings, load_settings, load_secrets, save_settings,
)


def test_load_settings_returns_models_and_council_defaults(tmp_path: Path) -> None:
    toml_path = tmp_path / "settings.toml"
    toml_path.write_text(textwrap.dedent("""
        [models.claude-opus-4-7]
        provider = "anthropic"
        enabled = true
        default_in_council = true

        [council]
        max_rounds = 10
        stagnation_threshold = 0.92
        chair_model = "claude-opus-4-7"
        default_normalize_mode = "normalize"
    """))
    settings = load_settings(toml_path)
    assert "claude-opus-4-7" in settings.models
    assert settings.models["claude-opus-4-7"].provider == "anthropic"
    assert settings.models["claude-opus-4-7"].enabled is True
    assert settings.council.max_rounds == 10
    assert settings.council.chair_model == "claude-opus-4-7"


def test_load_secrets_parses_env_file(tmp_path: Path) -> None:
    env_path = tmp_path / "secrets.env"
    env_path.write_text("ANTHROPIC_API_KEY=sk-ant-test123\n# comment\n\nOPENAI_API_KEY=sk-openai\n")
    secrets = load_secrets(env_path)
    assert secrets["ANTHROPIC_API_KEY"] == "sk-ant-test123"
    assert secrets["OPENAI_API_KEY"] == "sk-openai"


def test_load_secrets_missing_file_returns_empty(tmp_path: Path) -> None:
    secrets = load_secrets(tmp_path / "nope.env")
    assert secrets == {}


def test_load_secrets_strips_surrounding_quotes(tmp_path: Path) -> None:
    env_path = tmp_path / "secrets.env"
    env_path.write_text('A="double"\nB=\'single\'\nC=plain\nD="mismatch\'\n')
    secrets = load_secrets(env_path)
    assert secrets["A"] == "double"
    assert secrets["B"] == "single"
    assert secrets["C"] == "plain"
    assert secrets["D"] == '"mismatch\''


def test_load_settings_handles_dotted_model_names_with_quoted_keys(tmp_path: Path) -> None:
    """Model names with dots (e.g. 'gemini-2.5-pro') must be quoted in TOML
    section headers, otherwise the dot is treated as a key path separator."""
    toml_path = tmp_path / "settings.toml"
    toml_path.write_text(textwrap.dedent("""
        [models."gemini-2.5-pro"]
        provider = "google"
        enabled = true

        [models."gpt-4.5-turbo"]
        provider = "openai"
        enabled = true
    """))
    settings = load_settings(toml_path)
    assert "gemini-2.5-pro" in settings.models
    assert "gpt-4.5-turbo" in settings.models
    assert settings.models["gemini-2.5-pro"].provider == "google"


def test_pricing_section_round_trips(tmp_path: Path) -> None:
    s = Settings(pricing=PricingConfig(auto_update=False, source_url="https://example.test/p.json"))
    save_settings(tmp_path / "s.toml", s)
    assert load_settings(tmp_path / "s.toml").pricing == s.pricing


def test_missing_pricing_section_uses_defaults(tmp_path: Path) -> None:
    (tmp_path / "s.toml").write_text("[council]\nmax_rounds = 3\n")
    assert load_settings(tmp_path / "s.toml").pricing == PricingConfig()
