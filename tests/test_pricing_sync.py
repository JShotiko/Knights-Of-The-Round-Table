"""Automatic pricing from LiteLLM's price list: lookup, merge, fetch, refresh.
All offline: the price list is a dict here, the network a MockTransport."""
import pytest

from knights.pricing_sync import (
    lookup_price, merge_prices, unknown_models, unlisted_models,
)
from knights.storage.pricing import ModelPrice
from knights.storage.settings import ModelConfig

LIST = {
    "gemini/gemini-2.5-flash": {"input_cost_per_token": 3e-7, "output_cost_per_token": 2.5e-6},
    "claude-x": {"input_cost_per_token": 5e-6, "output_cost_per_token": 2.5e-5},
    "xai/grok-z": {"input_cost_per_token": 2e-6, "output_cost_per_token": 1e-5},
    "groq/llama-q": {"input_cost_per_token": 5e-8, "output_cost_per_token": 8e-8},
    "openrouter/a/b": {"input_cost_per_token": 1e-6, "output_cost_per_token": 2e-6},
    "nan-model": {"input_cost_per_token": float("nan"), "output_cost_per_token": 1e-6},
    "str-model": {"input_cost_per_token": "cheap", "output_cost_per_token": 1e-6},
    "neg-model": {"input_cost_per_token": -1e-6, "output_cost_per_token": 1e-6},
    "huge-model": {"input_cost_per_token": 2e-3, "output_cost_per_token": 1e-6},  # 2,000 $/MTok
}
NOW = "2026-12-09T00:00:00+00:00"
OLD = "2026-01-01T00:00:00+00:00"


@pytest.mark.parametrize("name,provider,expected", [
    ("gemini-2.5-flash", "google", (0.3, 2.5)),
    ("claude-x", "anthropic", (5.0, 25.0)),
    ("grok-z", "xai", (2.0, 10.0)),
    ("llama-q", "groq", (0.05, 0.08)),
    ("a/b", "openrouter", (1.0, 2.0)),
])
def test_lookup_uses_provider_key_order(name, provider, expected) -> None:
    assert lookup_price(LIST, name, provider) == pytest.approx(expected)


@pytest.mark.parametrize("name,provider", [
    ("gemini-2.5-flash-001", "google"),   # near-miss names never match
    ("grok-z", "groq"),                   # right name, wrong provider prefix
    ("qwen3:8b", "ollama"),               # local models are never looked up
    ("nan-model", "anthropic"),           # junk entries in a good file
    ("str-model", "anthropic"),
    ("neg-model", "anthropic"),
    ("huge-model", "anthropic"),
])
def test_lookup_returns_none(name, provider) -> None:
    assert lookup_price(LIST, name, provider) is None


def _models() -> dict[str, ModelConfig]:
    return {n: ModelConfig(name=n, provider=p) for n, p in [
        ("gemini-2.5-flash", "google"), ("claude-x", "anthropic"),
        ("qwen3:8b", "ollama"), ("gone", "anthropic"), ("never", "anthropic"),
    ]}


def _current() -> dict[str, ModelPrice]:
    return {
        "claude-x": ModelPrice(1.0, 1.0, "manual", OLD),
        "gone": ModelPrice(9.0, 9.0, "litellm", OLD),
        "orphan": ModelPrice(7.0, 7.0, "litellm", None),   # not configured
    }


def test_merge_rules() -> None:
    current = _current()
    new, changed = merge_prices(current, _models(), LIST, NOW)
    assert new["gemini-2.5-flash"] == ModelPrice(pytest.approx(0.3), pytest.approx(2.5), "litellm", NOW)
    assert new["claude-x"] == current["claude-x"]        # manual untouched
    assert new["qwen3:8b"] == ModelPrice(0.0, 0.0, "local", NOW)
    assert new["gone"] == current["gone"]                # kept, date not advanced
    assert new["orphan"] == current["orphan"]            # unconfigured rows left alone
    assert "never" not in new
    assert changed == ["gemini-2.5-flash", "qwen3:8b"]


def test_second_run_moves_confirmation_date_without_reporting_a_change() -> None:
    """A re-confirmed price is not a price change, but its date must advance,
    or the next fetch would show the model as missing from the list."""
    later = "2026-12-10T00:00:00+00:00"
    first, _ = merge_prices(_current(), _models(), LIST, NOW)
    second, changed = merge_prices(first, _models(), LIST, later)
    assert changed == []
    assert second["gemini-2.5-flash"].updated_at == later
    assert unlisted_models(second, _models(), later) == ["gone"]


def test_unknown_and_unlisted() -> None:
    new, _ = merge_prices(_current(), _models(), LIST, NOW)
    assert unknown_models(new, _models()) == ["never"]
    assert unlisted_models(new, _models(), NOW) == ["gone"]
    assert unlisted_models(new, _models(), None) == []
