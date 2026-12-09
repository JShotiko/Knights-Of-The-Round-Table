# Automatic model pricing — design

Date: 2026-12-09. Status: draft for approval.

## Intent and why

Knights estimates every call's cost from per-model prices in `data/pricing.toml` (Settings → Pricing). Those
costs feed the session totals, the Spend tab and the daily/monthly spend caps. Today every price is typed by
hand and has drifted:

- `gemini-2.5-flash`, a default council member, has no entry, so `compute_cost` returns $0 for it. Its spend
  shows $0 and the caps never see it.
- Entries that do exist differ from current list prices. For example, the file has `claude-opus-4-7` at
  $15/$75 per million tokens and LiteLLM lists $5/$25.

The owner wants prices kept current automatically, without manual entry, so costs and spend caps are real.

## Goals

- Every configured model gets a price automatically, kept current without user action.
- The source and date of each price are visible in Settings → Pricing.
- A price the user typed by hand is never overwritten.
- A configured model whose price can't be found is shown as unknown, not as a silent $0.
- No network means last-known prices keep working.

## Non-goals

- Tiered prices (for example, Gemini's higher rate above 200k input tokens), cached-token, batch, flex,
  priority, audio and image prices. One input and one output price per model, as today.
- Recomputing the costs of past sessions.
- Reading providers' own pricing pages, or OpenRouter's model API.

## Anti-goals

- Silently replacing a price the user entered.
- Blocking app startup or a running debate on the network.
- Trusting the downloaded file blindly: a corrupt or tampered file must not set absurd prices.

## Constraints

- Local-first single-user app (FastAPI + asyncio, Vue SPA). `httpx` is already a direct dependency; no new
  dependencies.
- Endpoints and switches come from typed settings (`settings.toml`), not hard-coded constants.
- The fetch runs off the request path, with a timeout and a size limit.
- `pricing.toml` written by older versions (only `input_per_mtok` / `output_per_mtok`) must still load.

## Approaches considered

| Approach | Trade-off | Outcome |
|---|---|---|
| **LiteLLM price list**: one public JSON (`model_prices_and_context_window.json` in the BerriAI/litellm repo), about 7,500 models, community-maintained from the providers' pages | Not literally official, can lag a price change by days; one reader covers every provider | **Chosen by the owner** |
| Official pricing pages (Google, Anthropic, OpenAI, xAI, Groq) | Truly official; five page parsers that break silently on redesigns; Google's page showed no readable prices in a plain fetch | Rejected |
| OpenRouter model API | Official JSON, but OpenRouter's resale prices and ids; plain `gemini-2.5-flash` missing today | Rejected |

Checked 2026-12-09:
- The LiteLLM file downloads (5.5 MB) and uses `input_cost_per_token` / `output_cost_per_token` fields.
- It has `gemini/gemini-2.5-flash` at $0.30 in / $2.50 out per million tokens.
- It has bare `gpt-5` and `claude-*` keys.
- It uses `xai/`, `groq/` and `openrouter/` prefixes, which section 3's lookup expects.

## Design

Decided by the owner: the source is the LiteLLM price list. Everything below is the designer's call, marked
so the owner can override it.

1. **Price record** (designer's call). Each `pricing.toml` entry gains `source` (`"litellm"`, `"manual"` or
   `"local"`) and `updated_at` (ISO-8601 UTC). Entries without `source` (every entry written before this
   change) load as `"litellm"`, meaning replaceable. Reason: the current entries are seed examples, several
   for models that aren't configured, and the owner asked for automatic prices.
2. **Which models** (designer's call). Only models configured in Settings → Models are priced. Ollama models
   get $0 / $0 with source `"local"` and are never fetched. Entries for unconfigured models are left alone.
3. **Matching names** (designer's call). A Knights model name is looked up by provider, first match wins:
   - `anthropic`: `name`, then `anthropic/name`
   - `openai`: `name`, then `openai/name`
   - `google`: `gemini/name`, then `name`
   - `xai`: `xai/name`
   - `groq`: `groq/name`
   - `openrouter`: `openrouter/name`

   A hit needs numeric `input_cost_per_token` and `output_cost_per_token`; per-MTok price = per-token × 1e6.
4. **When it runs** (designer's call).
   - Once at startup, as a background task, if the last success was more than 24 hours ago or any
     configured non-local model has no price.
   - Every 24 hours while the app runs.
   - When the user clicks "Update prices now".
   - When a model is added in Settings → Models.

   Startup never waits for the fetch.
5. **Merge rule** (designer's call).
   - A fetched price replaces entries whose source is `"litellm"`.
   - `"manual"` entries are never touched.
   - **No price in the latest successful fetch** (renamed or removed model, a value outside the bounds, or
     a legacy entry LiteLLM doesn't list):
     - The automatic row keeps its last price, and its `updated_at` stays at the last time the list
       confirmed it. A fetch never deletes a row.
     - The Source column reads "auto · last seen 2 Dec" when `updated_at` is older than the latest
       successful fetch, and "not in price list" when there is no `updated_at`.
     - The warning line in section 7 lists these models separately: "not found in the price list".
     - Reason: a one-off gap in the list must not blank a working price, and the date keeps the drift
       visible. No extra source state is needed; it is derived from `updated_at`.
   - Saving a changed value in Settings → Pricing marks that row `"manual"`.
   - A per-row "Use automatic price" action resets the row to `"litellm"` and triggers a fetch.
6. **Validation** (designer's call).
   - HTTPS URLs only, 30 s timeout, refuse responses over 20 MB.
   - The JSON is parsed into Pydantic models; an entry is used only if both prices are finite and within
     0–1,000 $/MTok.
   - Any failure keeps the last-known prices and records `last_error`.
7. **Unknown price** (designer's call).
   - A configured non-local model with no price shows "unknown" in Settings → Pricing.
   - Settings → Pricing and Settings → Spend show one warning line naming the models whose costs count as
     $0 and that the spend caps can't see.
   - Nothing is blocked.
8. **Settings** (designer's call). A new `[pricing]` section in `settings.toml`:
   - `auto_update = true`
   - `source_url = "<the LiteLLM raw URL>"`

   The Pricing tab shows an "Update automatically" switch bound to `auto_update`.
9. **API** (designer's call).
   - `GET /api/v1/settings` adds `source` and `updated_at` per pricing row, plus a pricing status:
     `last_success_at`, `last_error`, `auto_update`, `unknown_models`.
   - `POST /api/v1/settings/pricing/refresh` runs a fetch now and returns that status plus the rows it
     changed.
   - The existing save endpoint marks changed rows `"manual"` and accepts a reset flag per row.
   - The Pricing form sends only the rows the user edited. Otherwise a fetch that lands between page load and
     Save would mark untouched rows manual at their old prices.
10. **Pricing tab** (designer's call). Columns: Model, Input $/MTok, Output $/MTok, Source. Source reads one
    of "auto · 9 Dec", "manual", "local" or "unknown". Manual rows get a "Use automatic price" link. The
    header line reads: "Updated automatically from LiteLLM's public price list · last updated 9 Dec, 20:29 ·
    Update now". Failures show the last error in muted text.
11. **Logging** (designer's call). One structured log line per fetch: start, success with the number of rows
    changed, or failure with the reason. No prices or keys appear in logs beyond model names.
12. **Tests** (designer's call). Offline, using `httpx.MockTransport`:
    - name matching per provider
    - the merge rule (manual rows untouched)
    - validation bounds and the size limit
    - failure keeps prices
    - loading a legacy `pricing.toml`
    - round-tripping the new fields
    - the refresh endpoint
    - the unknown-models list

## Settled during review (designer's calls)

- The new `[pricing]` settings section is carried through `save_settings` and every place `app.py` rebuilds
  `Settings`, so saving other settings never drops it.
- The fetcher is injectable and the startup fetch can be disabled, so `build_app` tests never touch the
  network.

## Left to the builder

- Module layout (for example, a `knights/pricing_sync.py` beside `knights/storage/pricing.py`).
- How the 24-hour task hooks into the FastAPI app's lifecycle.
- Exact UI copy and styling, within the existing design tokens.
- Where `last_success_at` / `last_error` are stored.
- How a failed fetch retries before the next 24-hour run (for example, once an hour).
