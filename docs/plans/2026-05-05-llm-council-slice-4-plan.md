# Knights of the Round Table — Slice 4 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** A web Settings page with four tabs (Models, API keys, Council, Pricing) so the user can configure the app without editing TOML files by hand. Includes a "test connection" button per provider that pings the LLM with a tiny prompt and reports success/failure.

**Architecture:** Settings/secrets/pricing become mutable runtime state on `app.state.knights`. Save handlers re-write the underlying disk files (`settings.toml`, `secrets.env`, `pricing.toml`) so the file remains the source of truth and survives restarts. Routes read state at request time so saved changes apply immediately without server restart.

**Tech Stack:** No new external deps. Reuses existing TOML loaders + Jinja templates + HTMX.

**Reference:** `docs/plans/2026-05-04-llm-council-design.md`, prior slice plans.

**Snapshot points:** clean working state, all tests pass.

---

## Slice 4 scope

**In:**
- 4 Settings tabs: **Models** (list/add/edit/enable/disable/delete), **API keys** (paste + masked, save, test-connection per family), **Council** (max_rounds, stagnation_threshold, chair_model, default_normalize_mode), **Pricing** (per-model input/output $/Mtok).
- TOML/env writers for the three config files.
- AppState refactored so routes read from `request.app.state.knights` (not closure captures), enabling live edits.
- Settings nav link from home page.

**Out (deferred):**
- **Memory tab** → Slice 5 (couples to cross-session memory feature itself).
- **System prompt template editor** → Slice 6 (couples to prompt-override scaffolding).
- **Devil's advocate / role assignments / temperature overrides** → Slice 6.
- **Backup/restore zip of `data/`** → Slice 6.

---

## Task 1: Config writers (TOML + env)

**Files:**
- Modify: `knights/storage/settings.py` (add `save_settings`, `save_secrets`)
- Modify: `knights/storage/pricing.py` (add `save_pricing`)
- Create: `tests/test_config_writers.py`

**Spec:**

```python
# settings.py — add:
def save_settings(path: Path, settings: Settings) -> None:
    """Atomically write Settings to a TOML file. Quotes model names so dotted
    names like 'gemini-2.5-pro' aren't interpreted as nested keys."""

def save_secrets(path: Path, secrets: dict[str, str]) -> None:
    """Write KEY=value lines; mode 0600 to protect API keys."""
```

```python
# pricing.py — add:
def save_pricing(path: Path, pricing: dict[str, ModelPrice]) -> None:
    """Write quoted-key TOML for model names containing dots."""
```

Atomic write: write to `path.tmp` then `os.replace(tmp, path)` so concurrent reads don't see a half-written file.

### Step-by-step (TDD)

1. `tests/test_config_writers.py`: round-trip tests — write Settings with multiple models (incl. dotted names), reload, assert equality. Same for secrets and pricing.
2. Run → FAIL.
3. Implement.
4. Run → green.
5. Snapshot.

---

## Task 2: Mutable AppState — runtime updates without restart

**Files:**
- Modify: `knights/web/deps.py` (`AppState` now holds mutable references)
- Modify: `knights/web/app.py` — routes read from `app.state.knights` (or `request.app.state.knights`) instead of closure variables
- Modify: `knights/web/runner.py` — `build_provider(... settings)` continues to take `settings` as a parameter; `run_session` reads `app.state.knights.settings/secrets/pricing` at run time
- No new tests for state shape — existing tests continue to pass

**What changes:** Currently `build_app(db=, settings=, secrets=, pricing=)` captures these in closures. After save, the closure still has stale values. Refactor so:

- `AppState` keeps live references that the save handlers swap.
- Each request handler does `state = request.app.state.knights` and reads from there.
- The runner's `run_session` is called with the current state's snapshot; it should accept settings/secrets/pricing as kwargs (already does) but the **caller** in `app.py` reads from `app.state.knights` at request time.

This is a small refactor; existing tests should still pass without modification because they pass settings/secrets/pricing into `build_app` once and don't mutate.

### Step-by-step

1. Add a `replace_settings()`, `replace_secrets()`, `replace_pricing()` method on `AppState` that swaps in new values (and writes to disk via the writers from Task 1).
2. Update `app.py` to define routes that read from `request.app.state.knights` for any data that can change at runtime.
3. Verify the existing 93-test suite still passes.

---

## Task 3: Settings page skeleton + tab navigation

**Files:**
- Create: `knights/web/templates/settings.html` (base layout with tab nav)
- Create: `knights/web/templates/settings_models.html` (Models tab body, included by settings.html when tab=models)
- Create: `knights/web/templates/settings_keys.html` (placeholder for now)
- Create: `knights/web/templates/settings_council.html` (placeholder)
- Create: `knights/web/templates/settings_pricing.html` (placeholder)
- Modify: `knights/web/app.py` — add `GET /settings` and `GET /settings/{tab}` routes
- Create: `tests/test_web_settings_skeleton.py`

**Spec:**

```python
@app.get("/settings", response_class=HTMLResponse)
@app.get("/settings/{tab}", response_class=HTMLResponse)
def settings_page(request: Request, tab: str = "models") -> HTMLResponse:
    state = request.app.state.knights
    valid_tabs = {"models", "keys", "council", "pricing"}
    if tab not in valid_tabs:
        raise HTTPException(404)
    return templates.TemplateResponse(
        request=request, name="settings.html",
        context={"active_tab": tab, "settings": state.settings, ...},
    )
```

Tabs nav in `settings.html`:
```html
<nav class="settings-tabs">
  <a href="/settings/models" class="{% if active_tab == 'models' %}active{% endif %}">Models</a>
  <a href="/settings/keys" class="{% if active_tab == 'keys' %}active{% endif %}">API keys</a>
  <a href="/settings/council" class="{% if active_tab == 'council' %}active{% endif %}">Council</a>
  <a href="/settings/pricing" class="{% if active_tab == 'pricing' %}active{% endif %}">Pricing</a>
</nav>
```

Tests assert the 4 tab links exist and the active class is set per URL.

---

## Task 4: Models tab — list + enable/disable

**Files:**
- Modify: `knights/web/templates/settings_models.html`
- Modify: `knights/web/app.py` — `POST /settings/models/{name}/toggle`
- Create: `tests/test_web_settings_models.py`

**Spec:**

Render each configured model as a row: `name`, `provider`, `default_in_council`, `enabled` checkbox, edit / delete buttons.

```python
@app.post("/settings/models/{name}/toggle")
def toggle_model(name: str, request: Request) -> RedirectResponse:
    state = request.app.state.knights
    cfg = state.settings.models.get(name)
    if cfg is None:
        raise HTTPException(404)
    new_models = dict(state.settings.models)
    new_models[name] = ModelConfig(**{**asdict(cfg), "enabled": not cfg.enabled})
    new_settings = Settings(models=new_models, council=state.settings.council)
    state.replace_settings(new_settings, persist=True)  # writes settings.toml
    return RedirectResponse(url="/settings/models", status_code=303)
```

Tests:
- GET /settings/models renders each model name
- POST toggle flips enabled flag and persists to disk

---

## Task 5: Models tab — add new model

**Files:**
- Modify: `knights/web/templates/settings_models.html` (add form)
- Modify: `knights/web/app.py` — `POST /settings/models` (create)

**Form fields:** `name`, `provider` (dropdown: anthropic / openai / google / xai), `default_in_council` checkbox.

Validate: name not already in settings; provider in known set. Reject with HTTPException(400) on bad input.

Tests cover happy path + duplicate name + invalid provider.

---

## Task 6: Models tab — delete model

**Files:**
- Modify: `knights/web/app.py` — `POST /settings/models/{name}/delete`
- Modify: `knights/web/templates/settings_models.html` (delete button as a form-button)

Removes the model from `settings.models` and persists.

If the deleted model is the chair_model, fall back to the first remaining enabled model (or empty string if none). Test this fallback explicitly.

---

## Task 7: API keys tab — paste/save + masked display

**Files:**
- Modify: `knights/web/templates/settings_keys.html`
- Modify: `knights/web/app.py` — `POST /settings/keys`
- Create: `tests/test_web_settings_keys.py`

**UI:**

```
ANTHROPIC_API_KEY    [____________]   currently: sk-ant-***1234
OPENAI_API_KEY       [____________]   currently: sk-***5678
GEMINI_API_KEY       [____________]   currently: (not set)
XAI_API_KEY          [____________]   currently: (not set)
[Save]
```

Each input is empty (a "set new value" field). The "currently:" label shows a masked version of the existing key (last 4 chars revealed).

`POST /settings/keys` reads only non-empty fields and merges them into the current secrets dict. Writes `secrets.env` with `chmod 0600`.

The page renders with masked values. Helper: `mask_key(key) -> str` returns `"sk-ant-***1234"` (first 7 chars + `***` + last 4) or `"(not set)"` for empty.

Tests cover: render shows masked existing keys; POST with one field updates only that key; POST with empty fields preserves existing.

---

## Task 8: API keys tab — test-connection per family

**Files:**
- Modify: `knights/web/templates/settings_keys.html` (add Test button per row)
- Modify: `knights/web/app.py` — `POST /settings/keys/test/{family}`
- Create: `tests/test_web_settings_keys_test.py`

**Spec:**

```python
@app.post("/settings/keys/test/{family}")
async def test_connection(family: str, request: Request) -> dict:
    state = request.app.state.knights
    # Find any enabled model of this family.
    model_cfg = next((m for m in state.settings.models.values()
                      if m.provider == family and m.enabled), None)
    if model_cfg is None:
        return {"ok": False, "error": f"No enabled {family} model configured"}
    try:
        provider = build_provider(family, model_cfg.name, state.secrets, state.pricing)
        result = await provider.stream(
            system="reply with exactly: ok",
            user_text="ping",
            prepared=PreparedInput(),
            on_token=lambda _: None,
        )
        return {"ok": True, "tokens": result.tokens_in + result.tokens_out, "model": model_cfg.name}
    except Exception as e:
        return {"ok": False, "error": str(e)}
```

JS on the test button: `fetch('/settings/keys/test/anthropic', {method: 'POST'}).then(r => r.json()).then(d => button.textContent = d.ok ? '✓ ok' : '✗ ' + d.error)`.

Tests use a monkeypatched `build_provider` returning a `FakeProvider` so no real API call is made. Cover happy path + family-with-no-models case.

---

## Task 9: Council tab

**Files:**
- Modify: `knights/web/templates/settings_council.html`
- Modify: `knights/web/app.py` — `POST /settings/council`
- Create: `tests/test_web_settings_council.py`

**Form fields:** `max_rounds` (number input), `stagnation_threshold` (range 0.5–1.0 step 0.01), `chair_model` (dropdown of configured model names), `default_normalize_mode` (radio: normalize / native).

Validate: max_rounds ≥ 0, threshold 0.5–1.0, chair_model exists in settings.models. Reject bad input with 400.

Tests: render existing values; POST updates and persists; invalid values rejected.

---

## Task 10: Pricing tab

**Files:**
- Modify: `knights/web/templates/settings_pricing.html`
- Modify: `knights/web/app.py` — `POST /settings/pricing` (multi-row save)
- Create: `tests/test_web_settings_pricing.py`

**UI:**

A table with one row per configured model: `model name | input $/Mtok | output $/Mtok`. Plus an "Add row" form for models that exist in `settings.models` but aren't in `pricing` yet.

Form encoding: each row has fields named `name[]`, `input_per_mtok[]`, `output_per_mtok[]` (FastAPI handles list[str] form fields).

`POST /settings/pricing`:
```python
@app.post("/settings/pricing")
def save_pricing_form(
    request: Request,
    name: list[str] = Form(...),
    input_per_mtok: list[float] = Form(...),
    output_per_mtok: list[float] = Form(...),
) -> RedirectResponse:
    if not (len(name) == len(input_per_mtok) == len(output_per_mtok)):
        raise HTTPException(400, "Mismatched row counts")
    state = request.app.state.knights
    new_pricing = {
        n: ModelPrice(input_per_mtok=i, output_per_mtok=o)
        for n, i, o in zip(name, input_per_mtok, output_per_mtok)
    }
    state.replace_pricing(new_pricing, persist=True)
    return RedirectResponse(url="/settings/pricing", status_code=303)
```

Tests cover happy path + mismatched lengths.

---

## Task 11: Settings link from home page + CSS polish

**Files:**
- Modify: `knights/web/templates/home.html` (add Settings link in header or sidebar)
- Modify: `knights/web/templates/base.html` (or session.html — wherever the global header lives) — add Settings link
- Modify: `knights/web/static/app.css` — settings page styles (tab nav, masked-key formatting, test-button feedback)

No new tests; existing home page test still passes. Minor visual polish.

---

## Task 12: Boot check + full suite

- Fresh DB + edits via UI roundtrip: change `max_rounds`, restart server, verify the change persisted.
- Full test suite green (target: ~115 tests after Slice 4 — 93 prior + ~22 new).

---

## Slice 4 acceptance criteria

- [ ] `pytest -v` passes all tests (~115 target).
- [ ] `/settings` renders 4 tabs; each tab loads its own form.
- [ ] Toggling a model's `enabled` flag in the UI is reflected in `settings.toml` and on the next New Council form.
- [ ] Adding a new model in the UI works and the new model can be used in a council immediately (no restart).
- [ ] API keys are masked everywhere they're displayed (UI, never in the rendered HTML in plaintext).
- [ ] Test-connection button reports ok/error.
- [ ] Council tab updates affect the next session run (max_rounds, stagnation_threshold, chair_model).
- [ ] Pricing tab updates affect cost calculations on the next session run.
- [ ] All file writes are atomic (no corrupted TOML on crash mid-write).

---

## Cross-cutting reminders

- @superpowers:test-driven-development applies throughout.
- After each task: `.venv/bin/python -m pytest -v` to confirm no regressions.
- API keys must NEVER appear in plaintext in any rendered HTML or JSON response. The test should explicitly grep for the test key and assert it's not in the response.
- Atomic writes via `os.replace`: never `f.write()` directly into the live file.
- Form-encoded POSTs use `Form(...)`. JSON POSTs only for the test-connection AJAX endpoint.
