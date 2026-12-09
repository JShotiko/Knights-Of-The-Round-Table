from __future__ import annotations
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ModelConfig:
    name: str
    provider: str
    enabled: bool = True
    default_in_council: bool = False
    # Whether THIS specific model can process images. For api-side providers
    # (Claude/OpenAI/Gemini/Grok) this defaults to True since the family is
    # multimodal; for Ollama/Groq/OpenRouter it defaults to False because the
    # same provider serves both text-only and vision models. The user can
    # flip it per row from Settings → Models.
    supports_vision: bool = False


# Default vision support per provider family. Mirrors the
# `supports_native_images` class attribute on each Provider subclass — kept
# in sync but stored here separately to avoid pulling provider modules in
# during settings load (those modules import provider SDKs at import time).
_VISION_DEFAULT_BY_PROVIDER: dict[str, bool] = {
    "anthropic": True,
    "openai": True,
    "google": True,
    "xai": True,
    "groq": False,
    "openrouter": False,
    "ollama": False,
}


def provider_vision_default(provider: str) -> bool:
    """The recommended `supports_vision` value when adding a new model under
    `provider`. Unknown providers default to False (safer)."""
    return _VISION_DEFAULT_BY_PROVIDER.get(provider, False)


@dataclass(frozen=True)
class CouncilDefaults:
    max_rounds: int = 10
    stagnation_threshold: float = 0.92
    chair_model: str = ""
    # Vision pre-pass model used to describe uploaded images for text-only
    # council members. Empty = auto-select: prefer a vision-capable member of
    # the current council, fall back to any model with supports_vision=True.
    # Suggested: `llama3.2-vision:11b` (local, free) once pulled via Ollama.
    vision_model: str = ""
    default_normalize_mode: str = "normalize"
    system_prompt_template: str = ""   # empty = use built-in _BASE
    # Spend caps. 0 = no cap. Checked at run start; a session that's already
    # mid-flight can still exceed the cap (we don't kill in-flight requests).
    daily_budget_usd: float = 0.0
    monthly_budget_usd: float = 0.0


# LiteLLM's public, community-maintained price list (about 7,500 models).
DEFAULT_PRICE_LIST_URL = (
    "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
)


@dataclass(frozen=True)
class PricingConfig:
    auto_update: bool = True
    source_url: str = DEFAULT_PRICE_LIST_URL


@dataclass(frozen=True)
class Settings:
    models: dict[str, ModelConfig] = field(default_factory=dict)
    council: CouncilDefaults = field(default_factory=CouncilDefaults)
    pricing: PricingConfig = field(default_factory=PricingConfig)


def load_settings(path: Path) -> Settings:
    if not path.exists():
        return Settings()
    data = tomllib.loads(path.read_text())
    models: dict[str, ModelConfig] = {}
    for name, cfg in (data.get("models") or {}).items():
        provider = cfg["provider"]
        # Default the vision flag from the provider family so existing
        # settings.toml files (which don't have the field yet) still pick up
        # the right behavior — Claude/Gemini stay vision-capable, Ollama
        # stays text-only — without a one-shot migration.
        models[name] = ModelConfig(
            name=name,
            provider=provider,
            enabled=cfg.get("enabled", True),
            default_in_council=cfg.get("default_in_council", False),
            supports_vision=cfg.get(
                "supports_vision", provider_vision_default(provider),
            ),
        )
    council_data = data.get("council") or {}
    council = CouncilDefaults(
        max_rounds=council_data.get("max_rounds", 10),
        stagnation_threshold=council_data.get("stagnation_threshold", 0.92),
        chair_model=council_data.get("chair_model", ""),
        vision_model=council_data.get("vision_model", ""),
        default_normalize_mode=council_data.get("default_normalize_mode", "normalize"),
        system_prompt_template=council_data.get("system_prompt_template", ""),
        daily_budget_usd=float(council_data.get("daily_budget_usd", 0.0)),
        monthly_budget_usd=float(council_data.get("monthly_budget_usd", 0.0)),
    )
    pricing_data = data.get("pricing") or {}
    pricing = PricingConfig(
        auto_update=bool(pricing_data.get("auto_update", True)),
        source_url=str(pricing_data.get("source_url", DEFAULT_PRICE_LIST_URL)),
    )
    return Settings(models=models, council=council, pricing=pricing)


def load_secrets(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, _, v = line.partition("=")
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in ('"', "'"):
            v = v[1:-1]
        out[k.strip()] = v
    return out


def _toml_escape(s: str) -> str:
    """Escape a string for use inside a TOML basic string (double quotes).
    Per TOML spec: backslash and double-quote must be escaped; control chars
    other than tab are not allowed. We replace newlines with \\n for safety.

    Why hand-rolled instead of `tomli_w`: round-trip tests already cover the
    edge cases we hit (dotted model names as quoted keys, multi-line
    system_prompt_template via triple-quoted literal strings). Adding a
    dependency for cosmetic parity isn't worth it.
    """
    return (
        s.replace("\\", "\\\\")
         .replace('"', '\\"')
         .replace("\n", "\\n")
         .replace("\r", "\\r")
    )


def save_settings(path: Path, settings: Settings) -> None:
    """Atomic write of Settings to TOML. Quotes model section keys so model
    names containing dots (e.g. 'gemini-2.5-pro') aren't interpreted as
    nested table paths. Escapes backslashes and quotes defensively."""
    lines: list[str] = []
    for name, cfg in settings.models.items():
        lines.append(f'[models."{_toml_escape(name)}"]')
        lines.append(f'provider = "{_toml_escape(cfg.provider)}"')
        lines.append(f"enabled = {str(cfg.enabled).lower()}")
        lines.append(f"default_in_council = {str(cfg.default_in_council).lower()}")
        lines.append(f"supports_vision = {str(cfg.supports_vision).lower()}")
        lines.append("")
    lines.append("[council]")
    lines.append(f"max_rounds = {settings.council.max_rounds}")
    lines.append(f"stagnation_threshold = {settings.council.stagnation_threshold}")
    lines.append(f'chair_model = "{_toml_escape(settings.council.chair_model)}"')
    lines.append(f'vision_model = "{_toml_escape(settings.council.vision_model)}"')
    lines.append(f'default_normalize_mode = "{_toml_escape(settings.council.default_normalize_mode)}"')
    lines.append(f"daily_budget_usd = {settings.council.daily_budget_usd}")
    lines.append(f"monthly_budget_usd = {settings.council.monthly_budget_usd}")
    if settings.council.system_prompt_template:
        # TOML literal-string triple-quote: NO escapes interpreted; only thing
        # that can't appear is the triple-quote sequence itself.
        # Sanitize by replacing ''' with '' to avoid TOML parser issues.
        safe = settings.council.system_prompt_template.replace("'''", "''")
        lines.append(f"system_prompt_template = '''{safe}'''")
    lines.append("")
    lines.append("[pricing]")
    lines.append(f"auto_update = {str(settings.pricing.auto_update).lower()}")
    lines.append(f'source_url = "{_toml_escape(settings.pricing.source_url)}"')
    body = "\n".join(lines) + "\n"
    _atomic_write_text(path, body)


def save_secrets(path: Path, secrets: dict[str, str]) -> None:
    """Atomic write of KEY=value lines. Sets chmod 0600 best-effort."""
    body = "".join(f"{k}={v}\n" for k, v in secrets.items())
    _atomic_write_text(path, body)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass  # non-POSIX or insufficient perms


def _atomic_write_text(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(body)
    os.replace(tmp, path)
