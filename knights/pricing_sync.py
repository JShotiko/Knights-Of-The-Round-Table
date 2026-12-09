"""Keep model prices current from LiteLLM's public price list.

The list maps model keys to per-token prices. This module finds each configured
model in it, merges the prices into the user's table without touching prices
they typed themselves, and reports models it couldn't price.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Mapping

from pydantic import BaseModel, ConfigDict, ValidationError

from knights.storage.pricing import ModelPrice
from knights.storage.settings import ModelConfig

log = logging.getLogger(__name__)

# Anything above this is a corrupt or hostile entry, not a real price.
MAX_PRICE_PER_MTOK = 1000.0
LOCAL_PROVIDERS = frozenset({"ollama"})

# Where each provider's models live in the list, tried in order.
KEY_TEMPLATES: dict[str, tuple[str, ...]] = {
    "anthropic": ("{name}", "anthropic/{name}"),
    "openai": ("{name}", "openai/{name}"),
    "google": ("gemini/{name}", "{name}"),
    "xai": ("xai/{name}",),
    "groq": ("groq/{name}",),
    "openrouter": ("openrouter/{name}",),
}


class _ListedPrice(BaseModel):
    """The two fields we use from a list entry. Strict: no strings, no bools,
    no NaN or infinity."""
    model_config = ConfigDict(extra="ignore", strict=True, allow_inf_nan=False)
    input_cost_per_token: float
    output_cost_per_token: float


def lookup_price(price_list: Mapping[str, Any], name: str, provider: str) -> tuple[float, float] | None:
    """Per-MTok (input, output) for a model, or None. Exact keys only: a
    near-miss name must stay unpriced rather than borrow another model's price."""
    for template in KEY_TEMPLATES.get(provider, ()):
        entry = price_list.get(template.format(name=name))
        if not isinstance(entry, Mapping):
            continue
        try:
            listed = _ListedPrice.model_validate(entry)
        except ValidationError:
            continue
        pin = round(listed.input_cost_per_token * 1_000_000, 6)
        pout = round(listed.output_cost_per_token * 1_000_000, 6)
        if 0 <= pin <= MAX_PRICE_PER_MTOK and 0 <= pout <= MAX_PRICE_PER_MTOK:
            return pin, pout
    return None


def merge_prices(
    current: Mapping[str, ModelPrice],
    models: Mapping[str, ModelConfig],
    price_list: Mapping[str, Any],
    now: str,
) -> tuple[dict[str, ModelPrice], list[str]]:
    """Apply the list to the price table. Returns the new table and the sorted
    names whose price or source changed.

    Manual prices are never touched; local models are free; a model missing
    from the list keeps its last price (and date). Re-confirmed prices get
    `now` as their date but are not reported as changed."""
    new = dict(current)
    changed: list[str] = []
    for name, cfg in models.items():
        old = current.get(name)
        if old is not None and old.source == "manual":
            continue
        if cfg.provider in LOCAL_PROVIDERS:
            if not (old and old.source == "local" and old.input_per_mtok == 0 and old.output_per_mtok == 0):
                new[name] = ModelPrice(0.0, 0.0, "local", now)
                changed.append(name)
            continue
        price = lookup_price(price_list, name, cfg.provider)
        if price is None:
            continue
        if (
            old is None
            or old.source != "litellm"
            or old.updated_at is None
            or (old.input_per_mtok, old.output_per_mtok) != price
        ):
            changed.append(name)
        new[name] = ModelPrice(price[0], price[1], "litellm", now)
    return new, sorted(changed)


def unknown_models(pricing: Mapping[str, ModelPrice], models: Mapping[str, ModelConfig]) -> list[str]:
    """Configured paid models with no price at all: their cost counts as $0."""
    return sorted(
        name for name, cfg in models.items()
        if cfg.provider not in LOCAL_PROVIDERS and name not in pricing
    )


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def unlisted_models(
    pricing: Mapping[str, ModelPrice],
    models: Mapping[str, ModelConfig],
    last_success_at: str | None,
) -> list[str]:
    """Automatic prices the latest successful fetch did not confirm: still in
    use, but possibly stale."""
    latest = _parse_time(last_success_at)
    if latest is None:
        return []
    out = []
    for name, cfg in models.items():
        price = pricing.get(name)
        if price is None or price.source != "litellm" or cfg.provider in LOCAL_PROVIDERS:
            continue
        confirmed = _parse_time(price.updated_at)
        if confirmed is None or confirmed < latest:
            out.append(name)
    return sorted(out)
