"""Keep model prices current from LiteLLM's public price list.

The list maps model keys to per-token prices. This module finds each configured
model in it, merges the prices into the user's table without touching prices
they typed themselves, and reports models it couldn't price.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Mapping
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from knights.storage.pricing import ModelPrice
from knights.storage.settings import ModelConfig

if TYPE_CHECKING:
    from knights.web.deps import AppState

log = logging.getLogger(__name__)

# Anything above this is a corrupt or hostile entry, not a real price.
MAX_PRICE_PER_MTOK = 1000.0
MAX_LIST_BYTES = 20 * 1024 * 1024     # the list is about 5.5 MB today
FETCH_TIMEOUT_S = 30.0
REFRESH_INTERVAL_S = 24 * 3600
RETRY_INTERVAL_S = 3600               # also the background loop's tick
STATUS_FILE = "pricing_status.json"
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


def is_placeholder(price: ModelPrice) -> bool:
    """A $0/$0 row the old Pricing tab saved for every unpriced model: never
    confirmed by the list and never chosen by the user, so not a real price."""
    return (
        price.source == "litellm" and price.updated_at is None
        and price.input_per_mtok == 0 and price.output_per_mtok == 0
    )


def unknown_models(pricing: Mapping[str, ModelPrice], models: Mapping[str, ModelConfig]) -> list[str]:
    """Configured paid models with no real price: their cost counts as $0."""
    return sorted(
        name for name, cfg in models.items()
        if cfg.provider not in LOCAL_PROVIDERS
        and (name not in pricing or is_placeholder(pricing[name]))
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
        if (
            price is None or price.source != "litellm"
            or cfg.provider in LOCAL_PROVIDERS or is_placeholder(price)
        ):
            continue
        confirmed = _parse_time(price.updated_at)
        if confirmed is None or confirmed < latest:
            out.append(name)
    return sorted(out)


# ---------------------------------------------------------------- fetching


class PriceFetchError(Exception):
    """The price list could not be downloaded or read."""


async def fetch_price_list(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]:
    """Download and parse the price list. Every failure is a PriceFetchError."""
    if urlsplit(url).scheme != "https":
        raise PriceFetchError(f"price list URL must use https: {url}")
    buf = bytearray()
    try:
        async with httpx.AsyncClient(timeout=FETCH_TIMEOUT_S, transport=transport, follow_redirects=True) as client:
            async with client.stream("GET", url) as resp:
                resp.raise_for_status()
                if resp.url.scheme != "https":
                    raise PriceFetchError("price list redirected away from https")
                async for chunk in resp.aiter_bytes():
                    buf += chunk
                    if len(buf) > MAX_LIST_BYTES:
                        raise PriceFetchError(f"price list is larger than {MAX_LIST_BYTES} bytes")
    except httpx.HTTPError as e:
        raise PriceFetchError(f"price list download failed: {e}") from e
    try:
        data = json.loads(buf)
    except ValueError as e:
        raise PriceFetchError("price list is not valid JSON") from e
    if not isinstance(data, dict):
        raise PriceFetchError("price list is not a JSON object")
    return data


# ---------------------------------------------------------------- status


@dataclass
class PricingStatus:
    last_success_at: str | None = None
    last_attempt_at: str | None = None
    last_error: str | None = None


def load_status(path: Path) -> PricingStatus:
    """A missing or unreadable file means 'never fetched'."""
    try:
        data = json.loads(path.read_text())
        return PricingStatus(**{f.name: data.get(f.name) for f in fields(PricingStatus)})
    except (OSError, ValueError, TypeError, AttributeError):
        return PricingStatus()


def save_status(path: Path, status: PricingStatus) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(asdict(status)))
    os.replace(tmp, path)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- updater

PriceFetcher = Callable[[str], Awaitable[dict[str, Any]]]


class PriceUpdater:
    """Refreshes the app's prices. One refresh at a time; never raises."""

    def __init__(self, fetch: PriceFetcher = fetch_price_list) -> None:
        self._fetch = fetch
        self._lock = asyncio.Lock()

    async def refresh(self, live: AppState) -> list[str]:
        """Fetch the list and merge it. Returns the names whose price changed."""
        async with self._lock:
            path = live.data_dir / STATUS_FILE
            status = load_status(path)
            now = utc_now()
            status.last_attempt_at = now
            url = live.settings.pricing.source_url
            log.info("price refresh: fetching %s", url)
            try:
                price_list = await self._fetch(url)
            except PriceFetchError as e:
                status.last_error = str(e)
                save_status(path, status)
                log.warning("price refresh failed: %s", e)
                return []
            except Exception as e:  # noqa: BLE001 - the background loop must survive anything
                status.last_error = f"unexpected error: {e}"
                save_status(path, status)
                log.exception("price refresh failed unexpectedly")
                return []
            # Merge into the table as it is *now*: a manual edit saved while the
            # download ran must survive.
            new, changed = merge_prices(live.pricing, live.settings.models, price_list, now)
            if new != live.pricing:  # dates count too: they drive "last seen"
                live.replace_pricing(new, persist=True)
            status.last_success_at = now
            status.last_error = None
            save_status(path, status)
            log.info("price refresh: %d price(s) changed", len(changed))
            return changed

    def is_due(self, live: AppState, now: datetime, *, include_unknown: bool = True) -> bool:
        """Due when automatic updates are on and the last success is missing or
        older than a day; with include_unknown, also when a model has no price."""
        if not live.settings.pricing.auto_update:
            return False
        last = _parse_time(load_status(live.data_dir / STATUS_FILE).last_success_at)
        if last is None or now - last >= timedelta(seconds=REFRESH_INTERVAL_S):
            return True
        return include_unknown and bool(unknown_models(live.pricing, live.settings.models))

    async def run_forever(self, live: AppState) -> None:
        """Refresh at startup when due, then whenever the last success is a day
        old. A failure leaves it due, so the hourly tick retries it."""
        first = True
        while True:
            if self.is_due(live, datetime.now(timezone.utc), include_unknown=first):
                await self.refresh(live)
            first = False
            await asyncio.sleep(RETRY_INTERVAL_S)
