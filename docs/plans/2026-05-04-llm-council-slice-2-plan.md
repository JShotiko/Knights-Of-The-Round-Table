# Knights of the Round Table — Slice 2 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Run all selected LLMs in parallel for "first opinions" across Claude, OpenAI (GPT), Gemini, and Grok. Multi-tab live streaming UI. Provider registry for easy future additions. Cost dashboard footer.

**Architecture:** Same layered structure as Slice 1. Add three new files in `knights/providers/`, expand the provider registry, change the orchestrator/runner to use `asyncio.gather` over all selected members, and persist a stable `member_id ↔ model` mapping.

**Tech Stack additions:** `openai` SDK, `google-genai` SDK. (Both already in `pyproject.toml` as dependencies of Slice 1's planned scope or noted for here.)

**Reference:** `docs/plans/2026-05-04-llm-council-design.md`

**Snapshot points:** Each task ends with a clean working state where all tests pass. No git in this project.

---

## Slice 2 scope

**In:**
- New providers: OpenAI, Gemini, Grok.
- Provider registry that dispatches by `family`.
- Multi-member runner with parallel `asyncio.gather`.
- Persistent `member_id ↔ model` mapping helper.
- Multi-tab live UI verified with N concurrent streams.
- Cost dashboard footer (per-member + total).
- Slice 1 carry-overs from final review:
  - **C1/I2 (combined):** `_BUSES` cleanup after session ends (already pre-registered in Slice 1's fix; now add removal).
  - **S1:** Sentinel-based drain in `RunBus` (replace 500ms poll).
  - **I5:** Rename `error` event → `session_failed` to free the native EventSource `error` for connection issues only.
  - **S7:** Exception-path test for `run_session`.

**Out (deferred):**
- Settings UI page (Slice 3).
- Debate rounds, anonymization, JSON-block parsing, synthesis (Slice 3).
- File uploads (Slice 4).
- Cross-session memory (Slice 5).
- Search, export, devil's advocate, role assignments, system-prompt editor (Slice 6).

---

## pyproject.toml prerequisite

Slice 2 uses the `openai` and `google-genai` SDKs. Add them to dependencies. This is the very first thing — without it, Tasks 7-9 won't import.

```toml
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.32",
    "anthropic>=0.40",
    "openai>=1.50",
    "google-genai>=0.7",
    "httpx>=0.28",
    "jinja2>=3.1",
    "pydantic>=2.9",
    "python-multipart>=0.0.18",
]
```

After editing, run: `.venv/bin/python -m pip install -e ".[dev]"`

---

## Task 1: RunBus sentinel-based drain (S1 carry-over)

**Files:**
- Modify: `knights/web/runner.py:22-37` (RunBus class)
- Modify: `tests/test_web_sse.py` (existing test still passes; behavior unchanged from caller's perspective)
- Create: `tests/test_run_bus.py`

**What changes:** Replace the 500ms-poll drain loop with a sentinel-based one. Producers push events; the producer signals end-of-stream by pushing a special sentinel value (`None`). The drainer terminates when it sees the sentinel. This removes wall-clock latency on `session_finished` and clarifies termination.

**Step 1: Failing test**

`tests/test_run_bus.py`:

```python
import asyncio
import pytest
from knights.web.runner import RunBus


@pytest.mark.asyncio
async def test_drain_yields_events_in_order_and_terminates_on_sentinel() -> None:
    bus = RunBus()
    await bus.push({"event": "a", "data": {}})
    await bus.push({"event": "b", "data": {}})
    bus.close()
    received: list[dict] = []
    async for evt in bus.drain():
        received.append(evt)
    assert [e["event"] for e in received] == ["a", "b"]


@pytest.mark.asyncio
async def test_drain_blocks_until_close() -> None:
    bus = RunBus()

    async def producer() -> None:
        await asyncio.sleep(0.01)
        await bus.push({"event": "x", "data": {}})
        bus.close()

    received: list[dict] = []

    async def consumer() -> None:
        async for evt in bus.drain():
            received.append(evt)

    await asyncio.gather(producer(), consumer())
    assert [e["event"] for e in received] == ["x"]
```

**Step 2: Run** `.venv/bin/python -m pytest tests/test_run_bus.py -v` → FAIL (`bus.close` doesn't exist).

**Step 3: Modify `RunBus` in `knights/web/runner.py`:**

```python
@dataclass
class RunBus:
    """Per-session pub/sub for SSE events. Producer pushes events and calls
    close() when done; consumer drains until it sees the sentinel."""
    queue: asyncio.Queue[dict | None] = field(default_factory=asyncio.Queue)

    async def push(self, event: dict) -> None:
        await self.queue.put(event)

    def close(self) -> None:
        # put_nowait is safe: queue is unbounded.
        self.queue.put_nowait(None)

    async def drain(self) -> AsyncIterator[dict]:
        while True:
            evt = await self.queue.get()
            if evt is None:
                return
            yield evt
```

Update the `finally` block in `run_session` to call `bus.close()` instead of `bus.finished = True`.

**Step 4: Run new + existing tests**

```
.venv/bin/python -m pytest tests/test_run_bus.py tests/test_web_sse.py -v
```
Expected: all green.

**Step 5: Run full suite** → expect 23 passed (21 prior + 2 new).

**Step 6: Snapshot.**

---

## Task 2: `_BUSES` cleanup after session ends (I2 carry-over)

**Files:**
- Modify: `knights/web/runner.py` (run_session finally block, plus a helper)
- Modify: `tests/test_web_sse.py` or add `tests/test_runner_bus_cleanup.py`

**What changes:** When a session finishes (or fails), remove its bus from `_BUSES` after a short grace window so late SSE consumers don't 404 immediately. Implement as: after `bus.close()`, schedule a cleanup task that sleeps `_BUS_GRACE_SECONDS` (default 30s) and pops the entry.

For the test, we'll set the grace window to 0 and verify the bus is gone after `run_session` returns.

**Step 1: Failing test**

Append to `tests/test_run_bus.py`:

```python
@pytest.mark.asyncio
async def test_bus_is_cleaned_up_after_session(monkeypatch) -> None:
    from knights.web import runner
    monkeypatch.setattr(runner, "_BUS_GRACE_SECONDS", 0)
    bus = runner.register_bus("session-A")
    assert runner.get_bus("session-A") is bus
    await runner.cleanup_bus_after("session-A")
    assert runner.get_bus("session-A") is None
```

**Step 2: Run** → FAIL (`cleanup_bus_after` and `_BUS_GRACE_SECONDS` don't exist).

**Step 3: Modify `knights/web/runner.py`:**

Add module-level constant near `_BUSES`:

```python
_BUS_GRACE_SECONDS = 30  # how long to keep a finished bus around for late SSE consumers
```

Add helper:

```python
async def cleanup_bus_after(session_id: str) -> None:
    if _BUS_GRACE_SECONDS > 0:
        await asyncio.sleep(_BUS_GRACE_SECONDS)
    _BUSES.pop(session_id, None)
```

Modify `run_session` so that after `bus.close()`, schedule cleanup:

```python
    finally:
        bus.close()
        cleanup_task = asyncio.create_task(cleanup_bus_after(session.id))
        track_task(cleanup_task)
```

**Step 4: Run** → 3 passed (test_run_bus.py).

**Step 5: Full suite** → 24 passed.

**Step 6: Snapshot.**

---

## Task 3: Rename `error` event → `session_failed` (I5 carry-over)

**Files:**
- Modify: `knights/web/runner.py` — change `"error"` to `"session_failed"` in the except branch
- Modify: `knights/web/templates/session.html` — listen for `session_failed` instead of `error`
- Modify: `tests/test_web_sse.py` — only if it references `"error"` (Slice 1 test only checks `token` and `session_finished`, so likely no change needed, but verify)

**What changes:** The native EventSource `error` event fires on connection drops and other transport issues. By naming our app-level error event `session_failed`, we don't conflict with that.

**Step 1: Failing test (regression test for the rename)**

Add to `tests/test_web_sse.py`:

```python
def test_sse_emits_session_failed_when_provider_fails(monkeypatch, tmp_path) -> None:
    from fastapi.testclient import TestClient
    from knights.storage.db import Database
    from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
    from knights.web.app import build_app
    from knights.web import runner
    from knights.providers.base import PreparedInput, ProviderResult

    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="x"),
    )

    class BoomProvider:
        name = "x"
        family = "fake"
        supports_native_pdf = False
        supports_native_images = False
        async def stream(self, system, user_text, prepared, on_token):
            raise RuntimeError("boom")

    monkeypatch.setattr(runner, "build_provider",
        lambda model_name, secrets, pricing: BoomProvider())
    app = build_app(db=db, settings=settings, secrets={}, pricing={})
    client = TestClient(app)

    r = client.post("/api/council/run",
        data={"query": "Q", "member": ["x"]}, follow_redirects=False)
    sid = r.headers["location"].split("/")[-1]
    with client.stream("GET", f"/api/council/{sid}/stream") as s:
        events = []
        current = None
        for line in s.iter_lines():
            if not line:
                continue
            if line.startswith("event:"):
                current = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                import json as _json
                events.append({"event": current, "data": _json.loads(line.split(":", 1)[1].strip())})
                if current == "session_failed":
                    break
    assert any(e["event"] == "session_failed" and "boom" in e["data"]["message"] for e in events)
```

**Step 2: Run** → FAIL (still emits `error`, not `session_failed`).

**Step 3: Modify `knights/web/runner.py`:**

```python
    except Exception as e:
        db.set_session_status(session.id, status="failed", stop_reason=str(e), total_cost_usd=total_cost)
        await bus.push({"event": "session_failed", "data": {"message": str(e)}})
```

Modify `knights/web/templates/session.html` JS:

```js
  es.addEventListener('session_failed', e => {
    status.textContent = 'failed: ' + JSON.parse(e.data).message;
    es.close();
  });
  // remove the addEventListener('error', ...) block — leave native error to
  // log a console message only:
  es.addEventListener('error', e => {
    console.warn('SSE connection error', e);
  });
```

**Step 4: Run** → 1 new test passes; existing 21 still pass; full = 25.

**Step 5: Snapshot.**

---

## Task 4: Member ID assignment helper

**Files:**
- Create: `knights/council/members.py`
- Create: `tests/test_members.py`
- Modify: `knights/web/app.py:69-82` (use the helper instead of inline dict comp)
- Modify: `knights/web/runner.py` (use the helper for `member_id` assignment in `run_session`)

**What changes:** Centralize the `enabled_members → {member_id: model}` mapping so the runner, the orchestrator, and the template all agree.

**Step 1: Failing test**

`tests/test_members.py`:

```python
from knights.council.members import assign_member_ids


def test_assign_member_ids_is_one_indexed_and_stable() -> None:
    mapping = assign_member_ids(["claude-opus-4-7", "gpt-5", "gemini-2.5-pro"])
    assert mapping == {"m1": "claude-opus-4-7", "m2": "gpt-5", "m3": "gemini-2.5-pro"}


def test_assign_member_ids_preserves_input_order() -> None:
    a = assign_member_ids(["a", "b"])
    b = assign_member_ids(["b", "a"])
    assert a["m1"] == "a"
    assert b["m1"] == "b"


def test_assign_member_ids_empty_returns_empty() -> None:
    assert assign_member_ids([]) == {}
```

**Step 2: Run** → FAIL.

**Step 3: Implement `knights/council/members.py`**

```python
from __future__ import annotations


def assign_member_ids(enabled_members: list[str]) -> dict[str, str]:
    """Map stable per-session member ids (m1, m2, ...) to model names,
    preserving the user's input order."""
    return {f"m{i + 1}": model for i, model in enumerate(enabled_members)}
```

**Step 4: Modify `knights/web/app.py` session_detail:**

```python
        from knights.council.members import assign_member_ids
        member_id_to_model = assign_member_ids(s.enabled_members)
```
(Replace the inline dict comp.)

**Step 5: Modify `knights/web/runner.py` run_session:**

```python
        from knights.council.members import assign_member_ids
        member_map = assign_member_ids(session.enabled_members)
        # Slice 2: still single-member here; Task 9 will iterate.
        member_id, member_model = next(iter(member_map.items()))
```

(Replace the existing `member_model = session.enabled_members[0]; member_id = "m1"` lines.)

**Step 6: Run** → 3 new tests pass; 21+ existing tests still pass; full = 28.

**Step 7: Snapshot.**

---

## Task 5: Provider registry

**Files:**
- Modify: `knights/providers/__init__.py`
- Create: `tests/test_provider_registry.py`
- Modify: `knights/web/runner.py` `build_provider` (delegate to registry by family)

**What changes:** Replace the ad-hoc `build_provider` (Claude only) with a family-keyed dispatcher. Future tasks register OpenAI, Gemini, Grok in this registry.

**Step 1: Failing test**

`tests/test_provider_registry.py`:

```python
import pytest
from knights.providers import register_provider_factory, build_provider, FactoryNotRegistered
from knights.storage.pricing import ModelPrice


def test_registered_factory_is_called(monkeypatch) -> None:
    called = {}

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]):
        called["model"] = model
        called["api_key"] = secrets.get("FAKE_KEY")
        return "INSTANCE"

    register_provider_factory("fakefamily", factory)
    result = build_provider("fakefamily", "model-x", {"FAKE_KEY": "abc"}, {})
    assert result == "INSTANCE"
    assert called == {"model": "model-x", "api_key": "abc"}


def test_unknown_family_raises() -> None:
    with pytest.raises(FactoryNotRegistered):
        build_provider("nope", "x", {}, {})
```

**Step 2: Run** → FAIL.

**Step 3: Implement `knights/providers/__init__.py`**

```python
from __future__ import annotations
from typing import Callable
from knights.providers.base import Provider
from knights.storage.pricing import ModelPrice


class FactoryNotRegistered(KeyError):
    pass


ProviderFactory = Callable[[str, dict[str, str], dict[str, ModelPrice]], Provider]


_FACTORIES: dict[str, ProviderFactory] = {}


def register_provider_factory(family: str, factory: ProviderFactory) -> None:
    _FACTORIES[family] = factory


def build_provider(
    family: str,
    model: str,
    secrets: dict[str, str],
    pricing: dict[str, ModelPrice],
) -> Provider:
    factory = _FACTORIES.get(family)
    if factory is None:
        raise FactoryNotRegistered(f"No factory registered for family {family!r}")
    return factory(model, secrets, pricing)


# Register Claude (Slice 1's only provider). Imports go inside the function to
# avoid circular imports during testing.
def _register_claude() -> None:
    from anthropic import AsyncAnthropic
    from knights.providers.claude import ClaudeProvider

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
        return ClaudeProvider(
            client=AsyncAnthropic(api_key=secrets.get("ANTHROPIC_API_KEY", "")),
            model=model,
            pricing=pricing,
        )

    register_provider_factory("anthropic", factory)


_register_claude()
```

**Step 4: Modify `knights/web/runner.py`:**

Replace the existing `build_provider` function with one that delegates:

```python
def build_provider(model_name: str, secrets: dict[str, str], pricing: dict[str, ModelPrice], settings: Settings) -> Provider:
    """Slice 2: dispatch by family from settings."""
    from knights.providers import build_provider as registry_build
    cfg = settings.models.get(model_name)
    if cfg is None:
        raise ValueError(f"Unknown model: {model_name}")
    return registry_build(cfg.provider, model_name, secrets, pricing)
```

Update callers in `run_session` to pass `settings` to `build_provider`.

Update tests that monkeypatch `runner.build_provider` (test_web_run.py, test_web_sse.py) — the signature is still compatible if we keep settings as a kwarg with a default; but cleaner to update the fake_factory to accept it.

Actually, simplest: keep the *interface* of `runner.build_provider` as `(model, secrets, pricing)`, embed `settings` capture via a closure or class. Or add `settings` and update test fakes — fine for test code to evolve.

**Decide:** add `settings` param. Update test fakes accordingly. Two-line test change.

**Step 5: Run** → 2 new + 23 existing = 25? No wait, prior count was 28. Now 30 with test fakes updated. Confirm.

Actually let me recount. After Task 4 we had 28 (21 + 2 + 1 + 3 + 1 = 28). Plus 2 new from Task 5 = 30. Plus the test_web_run/test_web_sse fakes updated, no new tests. Total 30.

**Step 6: Snapshot.**

---

## Task 6: OpenAI provider

**Files:**
- Create: `knights/providers/openai.py`
- Create: `tests/test_provider_openai.py`
- Modify: `knights/providers/__init__.py` to register the OpenAI factory.

**What changes:** Add an `OpenAIProvider` that streams via `openai.AsyncOpenAI`. The OpenAI Responses API (or Chat Completions API for streaming) is the target. We'll use Chat Completions for now (more stable streaming behavior).

**Step 1: Failing test**

`tests/test_provider_openai.py`:

```python
import pytest
from unittest.mock import MagicMock, AsyncMock
from knights.providers.base import PreparedInput
from knights.providers.openai import OpenAIProvider
from knights.storage.pricing import ModelPrice


def _delta_chunk(text: str) -> MagicMock:
    """Mimic openai's ChatCompletionChunk shape."""
    chunk = MagicMock()
    delta = MagicMock()
    delta.content = text
    choice = MagicMock()
    choice.delta = delta
    chunk.choices = [choice]
    chunk.usage = None
    return chunk


def _final_chunk(in_tokens: int, out_tokens: int) -> MagicMock:
    chunk = MagicMock()
    chunk.choices = []
    usage = MagicMock()
    usage.prompt_tokens = in_tokens
    usage.completion_tokens = out_tokens
    chunk.usage = usage
    return chunk


class _AsyncIter:
    def __init__(self, items): self._items = items
    def __aiter__(self): return self
    async def __anext__(self):
        if not self._items: raise StopAsyncIteration
        return self._items.pop(0)


@pytest.mark.asyncio
async def test_openai_provider_streams_and_records_usage() -> None:
    chunks = [_delta_chunk("Hi"), _delta_chunk(" there"), _final_chunk(10, 3)]
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_AsyncIter(chunks))

    pricing = {"gpt-5": ModelPrice(input_per_mtok=2.5, output_per_mtok=10.0)}
    provider = OpenAIProvider(client=fake_client, model="gpt-5", pricing=pricing)
    received: list[str] = []
    result = await provider.stream(
        system="be brief",
        user_text="say hi",
        prepared=PreparedInput(),
        on_token=received.append,
    )
    assert "".join(received) == "Hi there"
    assert result.text == "Hi there"
    assert result.tokens_in == 10
    assert result.tokens_out == 3
    assert result.cost_usd == pytest.approx(10 / 1_000_000 * 2.5 + 3 / 1_000_000 * 10.0)
    fake_client.chat.completions.create.assert_called_once()
    kwargs = fake_client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "gpt-5"
    assert kwargs["stream"] is True
    assert kwargs["stream_options"] == {"include_usage": True}
    msgs = kwargs["messages"]
    assert msgs[0]["role"] == "system"
    assert msgs[0]["content"] == "be brief"
    assert msgs[1]["role"] == "user"
```

**Step 2: Run** → FAIL.

**Step 3: Implement `knights/providers/openai.py`**

```python
from __future__ import annotations
from typing import Callable
from openai import AsyncOpenAI
from knights.providers.base import PreparedInput, ProviderResult
from knights.storage.pricing import ModelPrice, compute_cost


class OpenAIProvider:
    family = "openai"
    supports_native_pdf = True   # via Files API in Slice 4
    supports_native_images = True

    def __init__(
        self,
        client: AsyncOpenAI,
        model: str,
        pricing: dict[str, ModelPrice],
        max_tokens: int = 4096,
    ) -> None:
        self._client = client
        self.name = model
        self._pricing = pricing
        self._max_tokens = max_tokens

    async def stream(
        self,
        system: str,
        user_text: str,
        prepared: PreparedInput,
        on_token: Callable[[str], None],
    ) -> ProviderResult:
        if prepared.images or prepared.raw_files:
            raise NotImplementedError("Slice 4 will add image/file support")

        user_content = user_text
        if prepared.text_chunks:
            joined = "\n\n".join(prepared.text_chunks)
            user_content = joined + "\n\n" + user_text

        collected: list[str] = []
        usage_in = 0
        usage_out = 0

        stream = await self._client.chat.completions.create(
            model=self.name,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_content},
            ],
            max_tokens=self._max_tokens,
            stream=True,
            stream_options={"include_usage": True},
        )

        async for chunk in stream:
            if chunk.choices:
                delta = chunk.choices[0].delta
                if delta and getattr(delta, "content", None):
                    text = delta.content
                    collected.append(text)
                    on_token(text)
            if chunk.usage is not None:
                usage_in = chunk.usage.prompt_tokens
                usage_out = chunk.usage.completion_tokens

        text = "".join(collected)
        return ProviderResult(
            text=text,
            tokens_in=usage_in,
            tokens_out=usage_out,
            cost_usd=compute_cost(self._pricing, self.name, usage_in, usage_out),
        )
```

**Step 4: Register in `knights/providers/__init__.py`**

After `_register_claude()`:

```python
def _register_openai() -> None:
    from openai import AsyncOpenAI
    from knights.providers.openai import OpenAIProvider

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
        return OpenAIProvider(
            client=AsyncOpenAI(api_key=secrets.get("OPENAI_API_KEY", "")),
            model=model,
            pricing=pricing,
        )

    register_provider_factory("openai", factory)


_register_openai()
```

**Step 5: Run** → 1 new + 30 existing = 31.

**Step 6: Snapshot.**

---

## Task 7: Gemini provider

**Files:**
- Create: `knights/providers/gemini.py`
- Create: `tests/test_provider_gemini.py`
- Modify: `knights/providers/__init__.py` to register the Gemini factory.

**Step 1: Failing test**

`tests/test_provider_gemini.py`:

```python
import pytest
from unittest.mock import MagicMock, AsyncMock
from knights.providers.base import PreparedInput
from knights.providers.gemini import GeminiProvider
from knights.storage.pricing import ModelPrice


def _stream_chunk(text: str) -> MagicMock:
    """Mimic google-genai streaming chunk shape (one .text per yielded chunk)."""
    c = MagicMock()
    c.text = text
    return c


class _AsyncIter:
    def __init__(self, items): self._items = items
    def __aiter__(self): return self
    async def __anext__(self):
        if not self._items: raise StopAsyncIteration
        return self._items.pop(0)


@pytest.mark.asyncio
async def test_gemini_provider_streams_and_records_usage() -> None:
    chunks = [_stream_chunk("Hello"), _stream_chunk(", world")]
    final_response = MagicMock()
    final_response.usage_metadata.prompt_token_count = 5
    final_response.usage_metadata.candidates_token_count = 4

    fake_client = MagicMock()
    fake_client.aio.models.generate_content_stream = AsyncMock(
        return_value=_AsyncIter(chunks),
    )
    # In google-genai, usage is on each chunk; for the test we'll attach
    # usage_metadata to the last chunk:
    chunks[-1].usage_metadata = final_response.usage_metadata
    chunks[0].usage_metadata = None

    pricing = {"gemini-2.5-pro": ModelPrice(input_per_mtok=1.25, output_per_mtok=5.0)}
    provider = GeminiProvider(client=fake_client, model="gemini-2.5-pro", pricing=pricing)
    received: list[str] = []
    result = await provider.stream(
        system="be brief",
        user_text="say hi",
        prepared=PreparedInput(),
        on_token=received.append,
    )
    assert "".join(received) == "Hello, world"
    assert result.tokens_in == 5
    assert result.tokens_out == 4
    fake_client.aio.models.generate_content_stream.assert_called_once()
```

**Step 2: Run** → FAIL.

**Step 3: Implement `knights/providers/gemini.py`**

```python
from __future__ import annotations
from typing import Callable
from google import genai
from knights.providers.base import PreparedInput, ProviderResult
from knights.storage.pricing import ModelPrice, compute_cost


class GeminiProvider:
    family = "google"
    supports_native_pdf = True
    supports_native_images = True

    def __init__(
        self,
        client: genai.Client,
        model: str,
        pricing: dict[str, ModelPrice],
        max_tokens: int = 4096,
    ) -> None:
        self._client = client
        self.name = model
        self._pricing = pricing
        self._max_tokens = max_tokens

    async def stream(
        self,
        system: str,
        user_text: str,
        prepared: PreparedInput,
        on_token: Callable[[str], None],
    ) -> ProviderResult:
        if prepared.images or prepared.raw_files:
            raise NotImplementedError("Slice 4 will add image/file support")

        user_content = user_text
        if prepared.text_chunks:
            joined = "\n\n".join(prepared.text_chunks)
            user_content = joined + "\n\n" + user_text

        collected: list[str] = []
        usage_in = 0
        usage_out = 0

        stream = await self._client.aio.models.generate_content_stream(
            model=self.name,
            contents=user_content,
            config={
                "system_instruction": system,
                "max_output_tokens": self._max_tokens,
            },
        )
        async for chunk in stream:
            text = getattr(chunk, "text", None)
            if text:
                collected.append(text)
                on_token(text)
            usage = getattr(chunk, "usage_metadata", None)
            if usage is not None:
                usage_in = getattr(usage, "prompt_token_count", usage_in) or usage_in
                usage_out = getattr(usage, "candidates_token_count", usage_out) or usage_out

        text_full = "".join(collected)
        return ProviderResult(
            text=text_full,
            tokens_in=usage_in,
            tokens_out=usage_out,
            cost_usd=compute_cost(self._pricing, self.name, usage_in, usage_out),
        )
```

**Step 4: Register in `knights/providers/__init__.py`**

```python
def _register_gemini() -> None:
    from google import genai
    from knights.providers.gemini import GeminiProvider

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
        return GeminiProvider(
            client=genai.Client(api_key=secrets.get("GEMINI_API_KEY", "")),
            model=model,
            pricing=pricing,
        )

    register_provider_factory("google", factory)


_register_gemini()
```

**Step 5: Run** → 1 new + 31 existing = 32.

**Step 6: Snapshot.**

---

## Task 8: Grok provider (via OpenAI-compatible endpoint)

**Files:**
- Create: `knights/providers/grok.py`
- Create: `tests/test_provider_grok.py`
- Modify: `knights/providers/__init__.py` to register the Grok factory.

**Implementation note:** xAI's Grok API is OpenAI-compatible. We use the `openai.AsyncOpenAI` client with `base_url="https://api.x.ai/v1"`. The provider class is functionally identical to `OpenAIProvider` but distinct so future Grok-specific quirks (e.g., PDF handling differences) can be coded in one place.

**Step 1: Failing test**

`tests/test_provider_grok.py`:

```python
import pytest
from unittest.mock import MagicMock, AsyncMock
from knights.providers.base import PreparedInput
from knights.providers.grok import GrokProvider
from knights.storage.pricing import ModelPrice


def _delta_chunk(text: str) -> MagicMock:
    chunk = MagicMock()
    delta = MagicMock(); delta.content = text
    choice = MagicMock(); choice.delta = delta
    chunk.choices = [choice]
    chunk.usage = None
    return chunk


def _final_chunk(in_tokens: int, out_tokens: int) -> MagicMock:
    chunk = MagicMock()
    chunk.choices = []
    usage = MagicMock(); usage.prompt_tokens = in_tokens; usage.completion_tokens = out_tokens
    chunk.usage = usage
    return chunk


class _AsyncIter:
    def __init__(self, items): self._items = items
    def __aiter__(self): return self
    async def __anext__(self):
        if not self._items: raise StopAsyncIteration
        return self._items.pop(0)


@pytest.mark.asyncio
async def test_grok_provider_streams_and_records_usage() -> None:
    chunks = [_delta_chunk("Yo"), _final_chunk(8, 1)]
    fake_client = MagicMock()
    fake_client.chat.completions.create = AsyncMock(return_value=_AsyncIter(chunks))

    pricing = {"grok-4": ModelPrice(input_per_mtok=5.0, output_per_mtok=15.0)}
    provider = GrokProvider(client=fake_client, model="grok-4", pricing=pricing)
    received: list[str] = []
    result = await provider.stream(
        system="be brief", user_text="hi", prepared=PreparedInput(),
        on_token=received.append,
    )
    assert "".join(received) == "Yo"
    assert result.tokens_in == 8
    assert result.tokens_out == 1
```

**Step 2: Run** → FAIL.

**Step 3: Implement `knights/providers/grok.py`**

```python
from __future__ import annotations
from knights.providers.openai import OpenAIProvider


class GrokProvider(OpenAIProvider):
    """xAI Grok via OpenAI-compatible endpoint. Inherits OpenAI streaming behavior;
    differences (e.g., PDF native support) get overridden as they emerge."""
    family = "xai"
    supports_native_pdf = False  # xAI PDF support is inconsistent; safe default
    supports_native_images = True
```

**Step 4: Register in `knights/providers/__init__.py`**

```python
def _register_grok() -> None:
    from openai import AsyncOpenAI
    from knights.providers.grok import GrokProvider

    def factory(model: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
        return GrokProvider(
            client=AsyncOpenAI(
                api_key=secrets.get("XAI_API_KEY", ""),
                base_url="https://api.x.ai/v1",
            ),
            model=model,
            pricing=pricing,
        )

    register_provider_factory("xai", factory)


_register_grok()
```

**Step 5: Run** → 1 new + 32 existing = 33.

**Step 6: Snapshot.**

---

## Task 9: Multi-member runner with parallel `asyncio.gather`

**Files:**
- Modify: `knights/web/runner.py` `run_session`
- Modify: `knights/council/orchestrator.py` (no change needed — `run_first_opinion` already runs one member; we'll call it N times in parallel)
- Create: `tests/test_runner_multi_member.py`

**What changes:** Replace the "first enabled member" hack. Iterate the member map; build providers; gather all `run_first_opinion` calls in parallel.

**Step 1: Failing test**

`tests/test_runner_multi_member.py`:

```python
import json
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web import runner
from tests.fakes.provider import FakeProvider


@pytest.fixture
def client(tmp_path: Path, monkeypatch) -> TestClient:
    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={
            "alpha": ModelConfig(name="alpha", provider="anthropic", enabled=True, default_in_council=True),
            "beta":  ModelConfig(name="beta",  provider="openai",    enabled=True, default_in_council=True),
        },
        council=CouncilDefaults(chair_model="alpha"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={})

    def fake_factory(model_name, secrets, pricing, settings_):
        return FakeProvider(name=model_name, scripted=[f"{model_name}-out"], delay=0.005)
    monkeypatch.setattr(runner, "build_provider", fake_factory)
    return TestClient(app)


def test_two_members_run_in_parallel_and_both_emit_tokens(client: TestClient) -> None:
    r = client.post("/api/council/run",
        data={"query": "Q", "member": ["alpha", "beta"]},
        follow_redirects=False)
    sid = r.headers["location"].split("/")[-1]
    with client.stream("GET", f"/api/council/{sid}/stream") as s:
        events = []
        current = None
        for line in s.iter_lines():
            if not line:
                continue
            if line.startswith("event:"):
                current = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                events.append({"event": current, "data": json.loads(line.split(":", 1)[1].strip())})
                if current == "session_finished":
                    break
    member_ids = {e["data"]["member_id"] for e in events if e["event"] == "token"}
    assert member_ids == {"m1", "m2"}
    finished_for = {e["data"]["member_id"] for e in events if e["event"] == "member_finished"}
    assert finished_for == {"m1", "m2"}
    assert events[-1]["event"] == "session_finished"


def test_session_detail_lists_both_members(client: TestClient) -> None:
    r = client.post("/api/council/run",
        data={"query": "Q", "member": ["alpha", "beta"]},
        follow_redirects=False)
    sid = r.headers["location"].split("/")[-1]
    detail = client.get(f"/sessions/{sid}").text
    assert "alpha" in detail
    assert "beta" in detail
```

**Step 2: Run** → FAIL.

**Step 3: Modify `knights/web/runner.py` run_session:**

Replace the body inside the `try:` block with:

```python
        from knights.council.members import assign_member_ids
        member_map = assign_member_ids(session.enabled_members)

        ctx = OrchestratorContext(
            db=db,
            system_prompt=build_system_prompt(memory=""),
        )

        async def run_one(member_id: str, model_name: str) -> float:
            provider = build_provider(model_name, secrets, pricing, settings)

            def on_token(mid: str, text: str) -> None:
                bus.queue.put_nowait(
                    {"event": "token", "data": {"member_id": mid, "round": 0, "text": text}}
                )

            op = await run_first_opinion(
                ctx=ctx,
                session=session,
                member_id=member_id,
                provider=provider,
                prepared=PreparedInput(),
                on_token=on_token,
            )
            await bus.push({
                "event": "member_finished",
                "data": {
                    "member_id": member_id, "round": 0,
                    "tokens_in": op.tokens_in, "tokens_out": op.tokens_out,
                    "cost_usd": op.cost_usd,
                },
            })
            return op.cost_usd

        await bus.push({"event": "round_started", "data": {"round": 0}})
        costs = await asyncio.gather(
            *[run_one(mid, model) for mid, model in member_map.items()]
        )
        total_cost = sum(costs)
        db.set_session_status(
            session.id, status="consensus",
            stop_reason="all_members_finished_round_0",
            total_cost_usd=total_cost,
        )
        await bus.push({
            "event": "session_finished",
            "data": {"status": "consensus", "total_cost_usd": total_cost},
        })
```

**Step 4: Run** → 2 new + 33 existing = 35.

**Step 5: Snapshot.**

---

## Task 10: Cost dashboard footer in session detail

**Files:**
- Modify: `knights/web/app.py` session_detail (compute totals; pass to template)
- Modify: `knights/web/templates/session.html` (render footer)
- Modify: `knights/web/static/app.css` (style)
- Create: `tests/test_web_cost_footer.py`

**What changes:** Server-rendered cost footer reads from DB and displays per-member tokens + cost, plus total. (Live-update during streaming is a Slice 6 polish item; for now it renders correctly when the page is loaded after completion.)

**Step 1: Failing test**

`tests/test_web_cost_footer.py`:

```python
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database, FirstOpinion, Session
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app


@pytest.fixture
def client_with_session(tmp_path: Path) -> tuple[TestClient, str]:
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    s = Session.new(query="Q", enabled_members=["x", "y"])
    db.create_session(s)
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="x",
        content="A", tokens_in=100, tokens_out=50, cost_usd=0.01,
    ))
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m2", real_model="y",
        content="B", tokens_in=200, tokens_out=80, cost_usd=0.025,
    ))
    db.set_session_status(s.id, status="consensus", stop_reason="ok", total_cost_usd=0.035)
    app = build_app(db=db, settings=settings, secrets={}, pricing={})
    return TestClient(app), s.id


def test_session_detail_renders_cost_footer(client_with_session) -> None:
    client, sid = client_with_session
    body = client.get(f"/sessions/{sid}").text
    assert "$0.035" in body or "0.0350" in body  # total
    assert "100" in body and "50" in body         # m1 tokens
    assert "200" in body and "80" in body         # m2 tokens
    assert "Cost" in body or "cost" in body
```

**Step 2: Run** → FAIL.

**Step 3: Modify `knights/web/app.py` session_detail:**

```python
    @app.get("/sessions/{session_id}", response_class=HTMLResponse)
    def session_detail(session_id: str, request: Request) -> HTMLResponse:
        s = db.get_session(session_id)
        if s is None:
            raise HTTPException(404)
        opinions = db.list_first_opinions(session_id)
        from knights.council.members import assign_member_ids
        member_id_to_model = assign_member_ids(s.enabled_members)
        opinion_by_model = {o.real_model: o for o in opinions}
        per_member = [
            {
                "member_id": mid,
                "model": model,
                "tokens_in": getattr(opinion_by_model.get(model), "tokens_in", 0),
                "tokens_out": getattr(opinion_by_model.get(model), "tokens_out", 0),
                "cost_usd": getattr(opinion_by_model.get(model), "cost_usd", 0.0),
            }
            for mid, model in member_id_to_model.items()
        ]
        total_tokens_in = sum(p["tokens_in"] for p in per_member)
        total_tokens_out = sum(p["tokens_out"] for p in per_member)
        return templates.TemplateResponse(
            request=request, name="session.html",
            context={
                "session": s,
                "opinions": opinions,
                "member_id_to_model": member_id_to_model,
                "per_member": per_member,
                "total_tokens_in": total_tokens_in,
                "total_tokens_out": total_tokens_out,
            },
        )
```

**Step 4: Modify `knights/web/templates/session.html`** — append before `{% endblock %}`:

```html
<section class="cost-footer">
  <h3>Cost &amp; tokens</h3>
  <table>
    <thead><tr><th>Member</th><th>Model</th><th>In</th><th>Out</th><th>Cost</th></tr></thead>
    <tbody>
      {% for p in per_member %}
      <tr>
        <td>{{ p.member_id }}</td>
        <td>{{ p.model }}</td>
        <td>{{ p.tokens_in }}</td>
        <td>{{ p.tokens_out }}</td>
        <td>${{ "%.4f"|format(p.cost_usd) }}</td>
      </tr>
      {% endfor %}
      <tr class="total">
        <td colspan="2"><strong>Total</strong></td>
        <td>{{ total_tokens_in }}</td>
        <td>{{ total_tokens_out }}</td>
        <td><strong>${{ "%.4f"|format(session.total_cost_usd) }}</strong></td>
      </tr>
    </tbody>
  </table>
</section>
```

**Step 5: Add CSS** to `knights/web/static/app.css`:

```css
.cost-footer table { width: 100%; border-collapse: collapse; }
.cost-footer th, .cost-footer td { padding: .4rem .6rem; text-align: left; border-bottom: 1px solid #eee; }
.cost-footer tr.total td { border-top: 2px solid #333; }
```

**Step 6: Run** → 1 new + 35 existing = 36.

**Step 7: Snapshot.**

---

## Task 11: Update `data/settings.toml.example` and `pricing.toml.example` with all four providers

**Files:**
- Modify: `data/settings.toml.example`
- Modify: `data/pricing.toml.example`
- Modify: `data/settings.toml` (your real config — opt in: copy from example)

**Step 1: Update `data/settings.toml.example`**

```toml
[models.claude-opus-4-7]
provider = "anthropic"
enabled = true
default_in_council = true

[models.gpt-5]
provider = "openai"
enabled = true
default_in_council = true

[models.gemini-2.5-pro]
provider = "google"
enabled = true
default_in_council = true

[models.grok-4]
provider = "xai"
enabled = true
default_in_council = true

[council]
max_rounds = 10
stagnation_threshold = 0.92
chair_model = "claude-opus-4-7"
default_normalize_mode = "normalize"
```

**Step 2: Update `data/pricing.toml.example`**

(Use placeholders; you update with real prices when you add keys.)

```toml
["claude-opus-4-7"]
input_per_mtok = 15.0
output_per_mtok = 75.0

["gpt-5"]
input_per_mtok = 2.5
output_per_mtok = 10.0

["gemini-2.5-pro"]
input_per_mtok = 1.25
output_per_mtok = 5.0

["grok-4"]
input_per_mtok = 5.0
output_per_mtok = 15.0
```

**Step 3: Copy to live files**

Copy `settings.toml.example` → `settings.toml` and `pricing.toml.example` → `pricing.toml`. Add stub keys to `secrets.env` (the real values come whenever you add accounts):

```
ANTHROPIC_API_KEY=
OPENAI_API_KEY=
GEMINI_API_KEY=
XAI_API_KEY=
```

**Step 4: Boot check**

Run: `KNIGHTS_PORT=7780 .venv/bin/python -m knights.main &`. Then:

```
curl -s http://127.0.0.1:7780/ | grep -o 'value="[^"]*"' | sort -u
```

Should list all four model names as form values.

Stop the server.

**Step 5: Snapshot.**

---

## Slice 2 acceptance criteria

- [ ] `pytest -v` passes all tests (target ~36).
- [ ] Server boots with all four providers configured.
- [ ] Submitting a query with 2+ members streams tokens from each into its own tab live.
- [ ] Cost footer renders per-member and total at the bottom of the session detail page.
- [ ] `_BUSES` no longer leaks (cleanup runs after grace window).
- [ ] `session_failed` event replaces `error` event for app-level failures.
- [ ] Adding a new provider in the future = drop one file in `providers/` + register.
- [ ] No live-API calls in the test suite (everything mocked).

---

## What's deferred to Slice 3 (next plan)

- Settings UI (Models tab, API keys tab with "test connection", Council tab).
- Debate rounds with anonymization, JSON-block parsing, stagnation detection, synthesis.
- Round-by-round UI with anonymized labels + "show real names" toggle.
- Stop button.

## Cross-cutting reminders

- @superpowers:test-driven-development applies throughout.
- After each task, run `.venv/bin/python -m pytest -v` to confirm nothing regressed.
- Keep adding tests for any non-trivial code path — the suite is your safety net for the increasing concurrency complexity.
