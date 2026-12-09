# Automatic Model Pricing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every configured model gets its price automatically from LiteLLM's public price list, kept current, with
manual prices preserved and unknown prices made visible.

**Architecture:**
- **Storage:** each `pricing.toml` entry gains a `source` (`litellm` / `manual` / `local`) and an `updated_at`.
- **Sync logic:** a new module `knights/pricing_sync.py` holds pure lookup and merge functions, an HTTPS fetcher
  and a `PriceUpdater`. The updater serializes refreshes behind a lock and records status in
  `data/pricing_status.json`.
- **Scheduling:** `build_app` owns one updater. It runs it from a lifespan task only when `price_sync=True`
  (`main.py`), so tests never touch the network.

**Tech Stack:** Python 3.12+, FastAPI, httpx (existing dependency), Pydantic v2 (existing), Vue 3 + Vite + vitest.

**Spec:** `docs/superpowers/specs/2026-12-09-auto-pricing-design.md`

## Global Constraints

- **Dependencies:** none new. `httpx` and `pydantic` are already in `pyproject.toml`.
- **Price list URL default:** `https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json`,
  set in typed settings (`[pricing] source_url`), never inline in the sync code.
- **Fetch limits:** HTTPS only, 30 s timeout, refuse responses over 20 MB. Prices must be finite and
  0–1,000 $/MTok.
- **Price formula:** per-MTok = `input_cost_per_token` / `output_cost_per_token` × 1,000,000. No other cost
  fields are used.
- **Ollama models:** $0 / $0 with source `local`, never looked up.
- **Never overwrite** a `manual` row. **Never delete** a row during a fetch.
- **Legacy entries:** `pricing.toml` entries without `source` load as `litellm`.
- **Timestamps:** ISO-8601 UTC with offset (`datetime.now(timezone.utc).isoformat()`).
- **Logging:** standard `logging`, one line per fetch (start, success with changed count, failure with reason).
  No secrets.
- **Commits:** the owner commits only after reviewing. Each task ends with a checkpoint (a saved git tree plus
  its message), and the checkpoints become one commit per task once the owner says so.

## Review Focus

1. **Near-miss model names:** a model whose name LiteLLM spells differently (a dated id, a missing vendor
   prefix) must end up "unknown" or "not in price list", never matched to a similar name's price. The test
   goes in Task 3.
2. **A manual edit during a fetch:** a manual edit saved while a fetch is in flight must survive the fetch's
   merge. The test goes in Task 4.
3. **Two refreshes at once:** a startup refresh and an "Update now" click at the same moment must not
   corrupt pricing; both finish and the result is correct. The test goes in Task 4.
4. **Bad entries in a good file:** a well-formed list with junk entries (NaN, strings, negatives, absurd
   values) skips those entries and prices the rest. The test goes in Task 3.
5. **Saving other settings:** saving council or model settings after this change must keep the `[pricing]`
   section. The test goes in Task 2.

---

### Task 1: Price records carry source and date

**Files:**
- Modify: `knights/storage/pricing.py`
- Test: `tests/test_pricing.py`

**Interfaces:**
- Produces:
  - `PriceSource = Literal["litellm", "manual", "local"]`
  - `ModelPrice(input_per_mtok: float, output_per_mtok: float, source: PriceSource = "litellm", updated_at: str | None = None)`,
    still frozen, still positional-compatible with existing calls.
  - `load_pricing` and `save_pricing` keep their signatures.

- [ ] **Step 1: Write the failing tests**

```python
def test_legacy_pricing_entry_loads_as_auto(tmp_path):
    p = tmp_path / "pricing.toml"
    p.write_text('["m"]\ninput_per_mtok = 1.0\noutput_per_mtok = 2.0\n')
    price = load_pricing(p)["m"]
    assert (price.source, price.updated_at) == ("litellm", None)

def test_pricing_round_trips_source_and_date(tmp_path):
    p = tmp_path / "pricing.toml"
    save_pricing(p, {
        "a": ModelPrice(1.0, 2.0, "manual", "2026-12-09T10:00:00+00:00"),
        "b": ModelPrice(0.0, 0.0, "local", None),
    })
    loaded = load_pricing(p)
    assert loaded["a"] == ModelPrice(1.0, 2.0, "manual", "2026-12-09T10:00:00+00:00")
    assert loaded["b"] == ModelPrice(0.0, 0.0, "local", None)

def test_unknown_source_value_loads_as_auto(tmp_path):
    p = tmp_path / "pricing.toml"
    p.write_text('["m"]\ninput_per_mtok = 1.0\noutput_per_mtok = 2.0\nsource = "bogus"\n')
    assert load_pricing(p)["m"].source == "litellm"
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_pricing.py -q`. Expected: the 3 new tests FAIL
  (`ModelPrice` takes no `source`).
- [ ] **Step 3: Implement.**
  - Add the two fields to `ModelPrice`.
  - `load_pricing` reads `source` (any value outside the three becomes `"litellm"`) and `updated_at`.
  - `save_pricing` writes `source = "<value>"` always and `updated_at = "<value>"` only when it is set.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q`. Expected: all pass. Existing `ModelPrice(a, b)` calls
  still work.
- [ ] **Step 5: Checkpoint** "feat: record where each model price came from and when".

---

### Task 2: `[pricing]` settings section that survives every save

**Files:**
- Modify: `knights/storage/settings.py`
- Modify: `knights/web/app.py` (the five `Settings(models=..., council=...)` rebuilds at about lines 609, 624, 656,
  670 and 780)
- Test: `tests/test_settings.py`, `tests/test_web_settings_council.py`

**Interfaces:**
- Produces:
  - `DEFAULT_PRICE_LIST_URL: str` (the URL in Global Constraints).
  - `PricingConfig(auto_update: bool = True, source_url: str = DEFAULT_PRICE_LIST_URL)`, frozen.
  - `Settings.pricing: PricingConfig = field(default_factory=PricingConfig)`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_settings.py
def test_pricing_section_round_trips(tmp_path):
    s = Settings(pricing=PricingConfig(auto_update=False, source_url="https://example.test/p.json"))
    save_settings(tmp_path / "s.toml", s)
    assert load_settings(tmp_path / "s.toml").pricing == s.pricing

def test_missing_pricing_section_uses_defaults(tmp_path):
    (tmp_path / "s.toml").write_text("[council]\nmax_rounds = 3\n")
    assert load_settings(tmp_path / "s.toml").pricing == PricingConfig()

# tests/test_web_settings_council.py (Review Focus 5)
def test_saving_council_keeps_pricing_section(tmp_path):
    # build_app with Settings(pricing=PricingConfig(auto_update=False)); POST /api/v1/settings/council
    # with a valid body; then:
    assert load_settings(tmp_path / "settings.toml").pricing.auto_update is False
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_settings.py tests/test_web_settings_council.py -q`.
  Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - `PricingConfig` and the `Settings` field.
  - `load_settings` reads `[pricing]`.
  - `save_settings` writes `[pricing]` with `auto_update` and `source_url` (escaped like the other strings).
  - In `app.py`, replace each `Settings(models=X, council=Y)` rebuild with `dataclasses.replace(live.settings, ...)`
    passing only the changed field.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q`. Expected: all pass.
- [ ] **Step 5: Checkpoint** "feat: add a [pricing] settings section kept by every save".

---

### Task 3: Pure lookup and merge

**Files:**
- Create: `knights/pricing_sync.py` (pure part)
- Test: `tests/test_pricing_sync.py`

**Interfaces:**
- Consumes: `ModelPrice`, `PriceSource` (Task 1); `ModelConfig` (existing).
- Produces:
  - Constants: `MAX_PRICE_PER_MTOK = 1000.0` and `LOCAL_PROVIDERS = frozenset({"ollama"})`.
  - `KEY_TEMPLATES: dict[str, tuple[str, ...]]`, exactly the lookup order in spec section 3:
    `anthropic: ("{name}", "anthropic/{name}")`, `openai: ("{name}", "openai/{name}")`,
    `google: ("gemini/{name}", "{name}")`, `xai: ("xai/{name}",)`, `groq: ("groq/{name}",)`,
    `openrouter: ("openrouter/{name}",)`.
  - `lookup_price(price_list: Mapping[str, Any], name: str, provider: str) -> tuple[float, float] | None`: per-MTok
    (input, output); the first key whose entry validates wins; no fuzzy matching.
  - `merge_prices(current: Mapping[str, ModelPrice], models: Mapping[str, ModelConfig], price_list: Mapping[str, Any], now: str) -> tuple[dict[str, ModelPrice], list[str]]`:
    the new table plus the sorted names that changed.
  - `unknown_models(pricing: Mapping[str, ModelPrice], models: Mapping[str, ModelConfig]) -> list[str]`: configured,
    non-local, no entry. Sorted.
  - `unlisted_models(pricing, models, last_success_at: str | None) -> list[str]`: configured `litellm` rows
    whose `updated_at` is None or older than `last_success_at`. Sorted. Empty when `last_success_at` is None.

- [ ] **Step 1: Write the failing tests**

```python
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

@pytest.mark.parametrize("name,provider,expected", [
    ("gemini-2.5-flash", "google", (0.3, 2.5)),
    ("claude-x", "anthropic", (5.0, 25.0)),
    ("grok-z", "xai", (2.0, 10.0)),
    ("llama-q", "groq", (0.05, 0.08)),
    ("a/b", "openrouter", (1.0, 2.0)),
])
def test_lookup_uses_provider_key_order(name, provider, expected):
    assert lookup_price(LIST, name, provider) == pytest.approx(expected)

@pytest.mark.parametrize("name,provider", [
    ("gemini-2.5-flash-001", "google"),   # Review Focus 1: near-miss names never match
    ("grok-z", "groq"), ("qwen3:8b", "ollama"),
    ("nan-model", "anthropic"), ("str-model", "anthropic"),   # Review Focus 4
    ("neg-model", "anthropic"), ("huge-model", "anthropic"),
])
def test_lookup_returns_none(name, provider):
    assert lookup_price(LIST, name, provider) is None

def test_merge_rules():
    models = {n: ModelConfig(name=n, provider=p) for n, p in [
        ("gemini-2.5-flash", "google"), ("claude-x", "anthropic"),
        ("qwen3:8b", "ollama"), ("gone", "anthropic"), ("never", "anthropic")]}
    current = {
        "claude-x": ModelPrice(1.0, 1.0, "manual", "2026-01-01T00:00:00+00:00"),
        "gone": ModelPrice(9.0, 9.0, "litellm", "2026-01-01T00:00:00+00:00"),
        "orphan": ModelPrice(7.0, 7.0, "litellm", None),   # not configured
    }
    new, changed = merge_prices(current, models, LIST, "2026-12-09T00:00:00+00:00")
    assert new["gemini-2.5-flash"] == ModelPrice(0.3, 2.5, "litellm", "2026-12-09T00:00:00+00:00")
    assert new["claude-x"] == current["claude-x"]        # manual untouched
    assert new["qwen3:8b"] == ModelPrice(0.0, 0.0, "local", "2026-12-09T00:00:00+00:00")
    assert new["gone"] == current["gone"]                # kept, date not advanced
    assert new["orphan"] == current["orphan"]            # unconfigured rows left alone
    assert "never" not in new
    assert changed == ["gemini-2.5-flash", "qwen3:8b"]

def test_unknown_and_unlisted():
    # Using the merge result above with last_success_at = "2026-12-09T00:00:00+00:00":
    assert unknown_models(new, models) == ["never"]
    assert unlisted_models(new, models, "2026-12-09T00:00:00+00:00") == ["gone"]
    assert unlisted_models(new, models, None) == []
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_pricing_sync.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** the constants and functions above in `knights/pricing_sync.py`.
  - Validate each candidate entry with a Pydantic model whose fields are `input_cost_per_token` and
    `output_cost_per_token`, with `ConfigDict(extra="ignore", allow_inf_nan=False)`.
  - Then apply the 0–`MAX_PRICE_PER_MTOK` bound to the per-MTok values.
  - A `local` row is "changed" only when it wasn't already `local` at $0/$0.
  - An updated `litellm` row is "changed" when its prices differ or it had no date.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_pricing_sync.py -q`. Expected: PASS.
- [ ] **Step 5: Checkpoint** "feat: match configured models to LiteLLM prices and merge safely".

---

### Task 4: Fetcher, status file and updater

**Files:**
- Modify: `knights/pricing_sync.py`
- Test: `tests/test_pricing_sync.py`

**Interfaces:**
- Consumes: Task 3 functions; `AppState` (`knights/web/deps.py`), `replace_pricing(new, persist=True)`;
  `live.settings.pricing.source_url` (Task 2).
- Produces:
  - Constants: `MAX_LIST_BYTES = 20 * 1024 * 1024`, `FETCH_TIMEOUT_S = 30.0`, `REFRESH_INTERVAL_S = 24 * 3600`,
    `RETRY_INTERVAL_S = 3600`.
  - `class PriceFetchError(Exception)`.
  - `async def fetch_price_list(url: str, *, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]`:
    raises `PriceFetchError` for a non-HTTPS URL, an HTTP error, a timeout, more than `MAX_LIST_BYTES` (checked
    while streaming), invalid JSON or a non-object.
  - `@dataclass class PricingStatus(last_success_at: str | None = None, last_attempt_at: str | None = None, last_error: str | None = None)`.
  - `load_status(path: Path) -> PricingStatus` and `save_status(path: Path, status: PricingStatus) -> None`. The file
    is `data_dir / "pricing_status.json"`, written atomically; a missing or corrupt file loads as the default.
  - `PriceFetcher = Callable[[str], Awaitable[dict[str, Any]]]`.
  - `class PriceUpdater`:
    - `__init__(self, fetch: PriceFetcher = fetch_price_list)`.
    - `async refresh(self, live: AppState) -> list[str]`: never raises; returns the changed names.
    - `is_due(self, live: AppState, now: datetime) -> bool`.
    - `async run_forever(self, live: AppState) -> None`.

- [ ] **Step 1: Write the failing tests** (offline, using `httpx.MockTransport`):

```python
async def test_fetch_rejects_http_url():
    with pytest.raises(PriceFetchError): await fetch_price_list("http://x.test/p.json")

async def test_fetch_rejects_oversized_body(monkeypatch):
    monkeypatch.setattr(pricing_sync, "MAX_LIST_BYTES", 10)
    t = httpx.MockTransport(lambda r: httpx.Response(200, content=b'{"a": "0123456789"}'))
    with pytest.raises(PriceFetchError): await fetch_price_list("https://x.test/p.json", transport=t)

@pytest.mark.parametrize("resp", [httpx.Response(500), httpx.Response(200, content=b"not json"),
                                  httpx.Response(200, content=b"[1,2]")])
async def test_fetch_errors_become_price_fetch_error(resp):
    t = httpx.MockTransport(lambda r: resp)
    with pytest.raises(PriceFetchError): await fetch_price_list("https://x.test/p.json", transport=t)

async def test_refresh_success_updates_pricing_and_status(tmp_path):
    # live = AppState(..., settings with gemini-2.5-flash/google, pricing={}, data_dir=tmp_path)
    changed = await PriceUpdater(fetch=AsyncMock(return_value=LIST)).refresh(live)
    assert changed == ["gemini-2.5-flash"] and live.pricing["gemini-2.5-flash"].input_per_mtok == pytest.approx(0.3)
    status = load_status(tmp_path / "pricing_status.json")
    assert status.last_error is None and status.last_success_at == live.pricing["gemini-2.5-flash"].updated_at

async def test_refresh_failure_keeps_prices_and_records_error(tmp_path):
    # live.pricing = {"gemini-2.5-flash": ModelPrice(0.3, 2.5)}
    await PriceUpdater(fetch=AsyncMock(side_effect=PriceFetchError("offline"))).refresh(live)
    assert live.pricing["gemini-2.5-flash"] == ModelPrice(0.3, 2.5)
    assert "offline" in load_status(tmp_path / "pricing_status.json").last_error

async def test_manual_edit_during_fetch_survives(tmp_path):   # Review Focus 2
    async def slow_fetch(url):
        live.pricing = {**live.pricing, "gemini-2.5-flash": ModelPrice(9.0, 9.0, "manual", None)}
        return LIST
    await PriceUpdater(fetch=slow_fetch).refresh(live)
    assert live.pricing["gemini-2.5-flash"].source == "manual"

async def test_concurrent_refreshes_are_serialized(tmp_path):   # Review Focus 3
    # fetch counts concurrent calls with an asyncio.sleep(0.01) inside
    await asyncio.gather(updater.refresh(live), updater.refresh(live))
    assert max_concurrent == 1 and live.pricing["gemini-2.5-flash"].input_per_mtok == pytest.approx(0.3)

def test_is_due():
    # due when: last_success_at is None; or it is older than 24 h; or unknown_models() is non-empty.
    # not due: auto_update is False (regardless of the rest); or a recent success with nothing unknown.
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_pricing_sync.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement.**
  - **`fetch_price_list`:** stream with `httpx.AsyncClient(timeout=FETCH_TIMEOUT_S, transport=transport, follow_redirects=True)`.
  - **`refresh`:** under one `asyncio.Lock`:
    1. Record `last_attempt_at`.
    2. Await the fetch.
    3. On `PriceFetchError`, record `last_error`, log a warning, save the status and return `[]`.
    4. Otherwise merge using `live.pricing` read *after* the fetch (this keeps Review Focus 2's manual edit).
    5. Call `replace_pricing` only if something changed.
    6. Set `last_success_at` to the same `now` used by the merge, clear `last_error`, save and log.
  - **`run_forever`:** loop: if `is_due`, refresh; then sleep `REFRESH_INTERVAL_S` after a success or
    `RETRY_INTERVAL_S` after a failure.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_pricing_sync.py -q`. Expected: PASS.
- [ ] **Step 5: Checkpoint** "feat: fetch the price list safely and keep prices current".

---

### Task 5: API and app wiring

**Files:**
- Modify: `knights/web/app.py`, `knights/main.py`
- Test: `tests/test_web_settings_pricing.py`

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces:
  - **`build_app` parameters:** `build_app(..., price_fetcher: PriceFetcher | None = None, price_sync: bool = False)`.
    - The app stores one `PriceUpdater(price_fetcher or fetch_price_list)` on `app.state.price_updater`.
    - With `price_sync=True` and `settings.pricing.auto_update`, a lifespan task runs `run_forever`; it is
      cancelled on shutdown.
    - `main.py` passes `price_sync=True`.
  - **`GET /api/v1/settings`:**
    - Each `pricing_rows` item adds `source`, `updated_at` and `known: bool`. Rows without an entry return 0.0
      prices with `known: false`, `source: null`.
    - A new top-level `pricing_status: {auto_update, last_success_at, last_error, unknown_models, unlisted_models}`.
  - **`POST /api/v1/settings/pricing`** with body `{"pricing": [rows], "reset": [names]}` *merges* (it no longer
    replaces):
    - Posted rows become `manual`, with `updated_at` set to now.
    - `reset` names become `litellm` (prices kept), then a background refresh is scheduled.
    - Rows not mentioned are untouched.
  - **`POST /api/v1/settings/pricing/refresh`:** awaits `refresh` and returns `{"changed": [...], "pricing_status": {...}}`.
  - **`POST /api/v1/settings/pricing/auto-update`** with body `{"enabled": bool}` sets `settings.pricing.auto_update`
    (persisted) and returns `{"ok": true}`.
  - **`POST /api/v1/settings/models`** (add): when `price_sync` and `auto_update` are both on, schedules a
    background refresh.
  - **`GET /api/v1/spend`:** adds `unknown_models: [...]`.

- [ ] **Step 1: Write the failing tests** (`build_app(..., price_fetcher=AsyncMock(return_value=LIST))`):

```python
def test_refresh_endpoint_prices_models(client): # settings: gemini-2.5-flash/google, pricing={}
    body = client.post("/api/v1/settings/pricing/refresh").json()
    assert body["changed"] == ["gemini-2.5-flash"]
    row = {r["name"]: r for r in client.get("/api/v1/settings").json()["pricing_rows"]}["gemini-2.5-flash"]
    assert row["input_per_mtok"] == pytest.approx(0.3)
    assert (row["source"], row["known"]) == ("litellm", True)

def test_save_marks_posted_rows_manual_and_keeps_others(client): # pricing has a=auto, b=auto
    client.post("/api/v1/settings/pricing", json={"pricing": [{"name": "a", "input_per_mtok": 1, "output_per_mtok": 2}]})
    p = load_pricing(tmp / "pricing.toml")
    assert p["a"].source == "manual" and p["b"].source == "litellm"

def test_reset_returns_row_to_auto(client):  # a=manual
    client.post("/api/v1/settings/pricing", json={"pricing": [], "reset": ["a"]})
    assert load_pricing(tmp / "pricing.toml")["a"].source == "litellm"

def test_settings_reports_unknown_models(client):  # model 'b' configured with no entry
    st = client.get("/api/v1/settings").json()["pricing_status"]
    assert st["unknown_models"] == ["b"]
    assert client.get("/api/v1/spend").json()["unknown_models"] == ["b"]

def test_auto_update_switch_persists(client):
    client.post("/api/v1/settings/pricing/auto-update", json={"enabled": False})
    assert load_settings(tmp / "settings.toml").pricing.auto_update is False

def test_app_without_price_sync_never_fetches(tmp_path):
    fetch = AsyncMock(side_effect=AssertionError("network"))
    with TestClient(build_app(..., price_fetcher=fetch)) as c:
        c.post("/api/v1/settings/models", json={"name": "z", "provider": "anthropic"})
    fetch.assert_not_called()
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_web_settings_pricing.py -q`. Expected: the new tests FAIL.
  The existing tests in that file must still pass after Step 3.
- [ ] **Step 3: Implement the wiring above.** Use FastAPI's `lifespan` context for the background task. The
  existing save validation (non-negative floats, 400 on bad rows) stays.
- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q`. Expected: all pass.
- [ ] **Step 5: Checkpoint** "feat: expose price refresh, sources and unknown models in the API".

---

### Task 6: Pricing and Spend tabs

**Files:**
- Modify: `frontend/src/api.ts`, `frontend/src/format.ts`, `frontend/src/views/settings/SettingsPricing.vue`,
  `frontend/src/views/settings/SettingsSpend.vue`
- Create: `frontend/src/views/settings/priceLabel.ts`, `frontend/src/views/settings/priceLabel.test.js`

**Interfaces:**
- Consumes: Task 5 API.
- Produces:
  - **API types:** `PricingRow` gains `source: 'litellm' | 'manual' | 'local' | null`, `updated_at: string | null`
    and `known: boolean`. New `PricingStatus` type. `SettingsBody.pricing_status: PricingStatus`.
  - **API calls:** `api.savePricing(rows: PricingRow[], reset?: string[])`, `api.refreshPricing()` and
    `api.setPriceAutoUpdate(enabled: boolean)`.
  - **Formatting:** `formatShortDate(iso: string): string` in `format.ts` (`{ day: 'numeric', month: 'short' }`,
    for example "9 Dec").
  - **Labels:** `priceSourceLabel(row: PricingRow, lastSuccessAt: string | null): string`.

- [ ] **Step 1: Write the failing test** `priceLabel.test.js`:

```js
const ok = '2026-12-09T10:00:00+00:00', old = '2026-12-02T10:00:00+00:00'
expect(priceSourceLabel({ known: false }, ok)).toBe('unknown')
expect(priceSourceLabel({ known: true, source: 'manual' }, ok)).toBe('manual')
expect(priceSourceLabel({ known: true, source: 'local' }, ok)).toBe('local')
expect(priceSourceLabel({ known: true, source: 'litellm', updated_at: null }, ok)).toBe('not in price list')
expect(priceSourceLabel({ known: true, source: 'litellm', updated_at: ok }, ok)).toBe(`auto · ${formatShortDate(ok)}`)
expect(priceSourceLabel({ known: true, source: 'litellm', updated_at: old }, ok)).toBe(`auto · last seen ${formatShortDate(old)}`)
```

- [ ] **Step 2: Run** `cd frontend && npx vitest run src/views/settings/priceLabel.test.js`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - **Label:** `priceSourceLabel` per the test.
  - **Pricing tab:**
    - A Source column using the label.
    - A "Use automatic price" link on manual rows, which calls `savePricing([], [name])` then refreshes the store.
    - Track which rows the user edited and send only those on Save.
    - Header line: "Updated automatically from LiteLLM's public price list · last updated {formatShortDateTime} ·
      [Update now]".
    - An "Update automatically" checkbox bound to `setPriceAutoUpdate`.
    - `last_error` in muted text.
    - One warning line when `unknown_models` or `unlisted_models` is non-empty: "No price for X — their costs
      count as $0 and spend caps can't see them" and "Not found in the price list: Y".
  - **Spend tab:** the same "No price for X…" line from `/spend`'s `unknown_models`.
  - Use existing tokens and classes (`.meta`, `--warning-soft` banner like Home's `.setup-banner`).
- [ ] **Step 4: Run** `cd frontend && npx vitest run && npx vue-tsc --noEmit && npx vite build`. Expected: all pass,
  no type errors, build OK.
- [ ] **Step 5: Checkpoint** "feat: show price sources, last update and unknown prices in Settings".

---

### Task 7: End-to-end check

- [ ] **Step 1:** Run `.venv/bin/python -m pytest -q` and `cd frontend && npx vitest run`. Expected: all pass.
- [ ] **Step 2:** Restart the app (preview server "knights"). Open Settings → Pricing and click "Update now".
  Expected:
  - `gemini-2.5-flash` reads 0.3 / 2.5, "auto · <today>".
  - Ollama models read "local".
  - The last-updated line shows today.
- [ ] **Step 3:** Edit one price, Save, then reload. Expected: that row reads "manual" and keeps its value after
  another "Update now".
- [ ] **Step 4:** Report back to the owner, with the checkpoints ready to commit.
