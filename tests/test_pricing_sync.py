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


def test_zero_placeholder_rows_count_as_unknown() -> None:
    models = {n: ModelConfig(name=n, provider="anthropic") for n in ("placeholder", "chosen-free", "legacy")}
    pricing = {
        "placeholder": ModelPrice(0.0, 0.0, "litellm", None),   # old UI wrote 0/0 for unpriced rows
        "chosen-free": ModelPrice(0.0, 0.0, "manual", None),    # the user typed $0 on purpose
        "legacy": ModelPrice(3.0, 15.0, "litellm", None),       # a real old price
    }
    assert unknown_models(pricing, models) == ["placeholder"]
    assert unlisted_models(pricing, models, NOW) == ["legacy"]


def test_unknown_and_unlisted() -> None:
    new, _ = merge_prices(_current(), _models(), LIST, NOW)
    assert unknown_models(new, _models()) == ["never"]
    assert unlisted_models(new, _models(), NOW) == ["gone"]
    assert unlisted_models(new, _models(), None) == []


# ---------------------------------------------------------------- Task 4
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import httpx

from knights import pricing_sync
from knights.pricing_sync import (
    PriceFetchError, PriceUpdater, PricingStatus, fetch_price_list, load_status, save_status,
)
from knights.storage.db import Database
from knights.storage.settings import PricingConfig, Settings
from knights.web.deps import AppState

URL = "https://x.test/p.json"


def _live(tmp_path, pricing=None, auto_update=True) -> AppState:
    settings = Settings(
        models={"gemini-2.5-flash": ModelConfig(name="gemini-2.5-flash", provider="google")},
        pricing=PricingConfig(auto_update=auto_update, source_url=URL),
    )
    return AppState(db=Database(tmp_path / "t.db"), settings=settings, secrets={},
                    pricing=dict(pricing or {}), data_dir=tmp_path)


async def test_fetch_rejects_http_url() -> None:
    with pytest.raises(PriceFetchError):
        await fetch_price_list("http://x.test/p.json")


async def test_fetch_rejects_oversized_body(monkeypatch) -> None:
    monkeypatch.setattr(pricing_sync, "MAX_LIST_BYTES", 10)
    t = httpx.MockTransport(lambda r: httpx.Response(200, content=b'{"a": "0123456789"}'))
    with pytest.raises(PriceFetchError):
        await fetch_price_list(URL, transport=t)


@pytest.mark.parametrize("resp", [
    httpx.Response(500), httpx.Response(200, content=b"not json"), httpx.Response(200, content=b"[1,2]"),
])
async def test_fetch_errors_become_price_fetch_error(resp) -> None:
    t = httpx.MockTransport(lambda r: resp)
    with pytest.raises(PriceFetchError):
        await fetch_price_list(URL, transport=t)


async def test_fetch_returns_the_list() -> None:
    t = httpx.MockTransport(lambda r: httpx.Response(200, json=LIST | {"nan-model": {}}))
    data = await fetch_price_list(URL, transport=t)
    assert data["claude-x"]["input_cost_per_token"] == 5e-6


def test_corrupt_status_file_loads_as_default(tmp_path) -> None:
    (tmp_path / "pricing_status.json").write_text("{not json")
    assert load_status(tmp_path / "pricing_status.json") == PricingStatus()


async def test_refresh_success_updates_pricing_and_status(tmp_path) -> None:
    live = _live(tmp_path)
    changed = await PriceUpdater(fetch=AsyncMock(return_value=LIST)).refresh(live)
    assert changed == ["gemini-2.5-flash"]
    assert live.pricing["gemini-2.5-flash"].input_per_mtok == pytest.approx(0.3)
    status = load_status(tmp_path / "pricing_status.json")
    assert status.last_error is None
    assert status.last_success_at == live.pricing["gemini-2.5-flash"].updated_at


async def test_refresh_failure_keeps_prices_and_records_error(tmp_path) -> None:
    live = _live(tmp_path, {"gemini-2.5-flash": ModelPrice(0.3, 2.5)})
    await PriceUpdater(fetch=AsyncMock(side_effect=PriceFetchError("offline"))).refresh(live)
    assert live.pricing["gemini-2.5-flash"] == ModelPrice(0.3, 2.5)
    assert "offline" in load_status(tmp_path / "pricing_status.json").last_error


async def test_manual_edit_during_fetch_survives(tmp_path) -> None:
    live = _live(tmp_path)

    async def fetch(url):
        live.pricing = {**live.pricing, "gemini-2.5-flash": ModelPrice(9.0, 9.0, "manual", None)}
        return LIST

    await PriceUpdater(fetch=fetch).refresh(live)
    assert live.pricing["gemini-2.5-flash"] == ModelPrice(9.0, 9.0, "manual", None)


async def test_concurrent_refreshes_are_serialized(tmp_path) -> None:
    live = _live(tmp_path)
    active = peak = 0

    async def fetch(url):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return LIST

    updater = PriceUpdater(fetch=fetch)
    await asyncio.gather(updater.refresh(live), updater.refresh(live))
    assert peak == 1
    assert live.pricing["gemini-2.5-flash"].input_per_mtok == pytest.approx(0.3)


def test_is_due(tmp_path) -> None:
    u = PriceUpdater(fetch=AsyncMock())
    now = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
    status_path = tmp_path / "pricing_status.json"
    priced = {"gemini-2.5-flash": ModelPrice(0.3, 2.5, "litellm", now.isoformat())}

    assert u.is_due(_live(tmp_path, priced), now)                    # never fetched
    save_status(status_path, PricingStatus(last_success_at=(now - timedelta(hours=1)).isoformat()))
    assert not u.is_due(_live(tmp_path, priced), now)                # recent, nothing unknown
    assert u.is_due(_live(tmp_path, {}), now)                        # a model has no price
    assert not u.is_due(_live(tmp_path, priced, auto_update=False), now)  # switched off
    save_status(status_path, PricingStatus(last_success_at=(now - timedelta(hours=25)).isoformat()))
    assert u.is_due(_live(tmp_path, priced), now)                    # older than 24 h


async def test_run_forever_refreshes_at_startup_when_due(tmp_path, monkeypatch) -> None:
    async def stop(_seconds):
        raise asyncio.CancelledError
    monkeypatch.setattr(pricing_sync.asyncio, "sleep", stop)
    live = _live(tmp_path)
    fetch = AsyncMock(return_value=LIST)
    with pytest.raises(asyncio.CancelledError):
        await PriceUpdater(fetch=fetch).run_forever(live)
    fetch.assert_awaited_once_with(URL)
