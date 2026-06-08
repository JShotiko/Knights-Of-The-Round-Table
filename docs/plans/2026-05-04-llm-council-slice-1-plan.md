# Knights of the Round Table — Slice 1 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** A working end-to-end local web app that submits a text query to Claude, streams the response live in the browser via SSE, and persists the session in SQLite.

**Architecture:** FastAPI app with async streaming via Server-Sent Events. Single provider (Claude) implementing a `Provider` protocol that future providers (OpenAI, Gemini, Grok) will plug into. Layered modules: `providers/`, `council/`, `storage/`, `web/`. SQLite via stdlib `sqlite3` in WAL mode. Config in `data/settings.toml` + `data/secrets.env`.

**Tech Stack:** Python 3.14, FastAPI, Uvicorn, asyncio, anthropic SDK, httpx, Jinja2, HTMX, vanilla EventSource, SQLite (stdlib).

**Reference:** `docs/plans/2026-05-04-llm-council-design.md`

**Snapshot points:** Each task ends with a "snapshot point" — a clean working state where everything compiles and tests pass. If you `git init` later, these become the commits.

---

## Slice 1 scope

- One LLM provider (Claude) implementing the `Provider` protocol other providers will follow.
- Single-LLM run only (no rounds, no debate, no anonymization, no synthesis).
- Text-only input (no file uploads yet).
- One session at a time.
- Streaming SSE end-to-end.
- Persistent storage of session + first opinion.
- Minimal Settings page for the API key.

What's intentionally **out** of Slice 1: rounds, multiple LLMs, file uploads, memory, search, export, devil's advocate, role assignments, system prompt editor, FTS, all of `gemini.py`/`openai.py`/`grok.py`. Those land in slices 2–6.

---

## Task 1: Project scaffolding

**Files:**
- Modify: `pyproject.toml`
- Create: `.gitignore`
- Create: `knights/__init__.py`
- Create: `knights/providers/__init__.py`
- Create: `knights/council/__init__.py`
- Create: `knights/storage/__init__.py`
- Create: `knights/web/__init__.py`
- Create: `knights/web/templates/.keep`
- Create: `knights/web/static/.keep`
- Create: `tests/__init__.py`
- Create: `tests/fakes/__init__.py`
- Create: `data/.keep`

**Step 1: Update `pyproject.toml`**

Replace contents with:

```toml
[project]
name = "knights-of-the-round-table"
version = "0.1.0"
description = "Local LLM council web app"
requires-python = ">=3.14"
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.32",
    "anthropic>=0.40",
    "httpx>=0.28",
    "jinja2>=3.1",
    "pydantic>=2.9",
    "python-multipart>=0.0.18",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.3",
    "pytest-asyncio>=0.24",
    "pytest-mock>=3.14",
    "httpx>=0.28",
]

[project.scripts]
knights = "knights.main:main"

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

**Step 2: Create `.gitignore`**

```
.venv/
__pycache__/
*.pyc
.pytest_cache/
.idea/
data/
!data/.keep
*.egg-info/
dist/
build/
```

**Step 3: Install deps**

Run: `cd /Users/sh.javakhishvili/Desktop/Knights-Of-The-Round-Table && .venv/bin/pip install -e ".[dev]"`
Expected: All packages install successfully.

**Step 4: Verify imports work**

Run: `.venv/bin/python -c "import fastapi, anthropic, httpx, jinja2, pydantic; print('OK')"`
Expected: `OK`.

**Step 5: Snapshot point**

Working state: empty package structure, deps installed, tests directory ready.

---

## Task 2: Settings — load `settings.toml` and `secrets.env`

**Files:**
- Create: `tests/test_settings.py`
- Create: `knights/storage/settings.py`
- Create: `data/settings.toml.example`

**Step 1: Write the failing test**

`tests/test_settings.py`:

```python
import textwrap
from pathlib import Path
from knights.storage.settings import load_settings, load_secrets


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
```

**Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest tests/test_settings.py -v`
Expected: FAIL — `ModuleNotFoundError: knights.storage.settings`.

**Step 3: Implement `knights/storage/settings.py`**

```python
from __future__ import annotations
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ModelConfig:
    name: str
    provider: str
    enabled: bool = True
    default_in_council: bool = False


@dataclass(frozen=True)
class CouncilDefaults:
    max_rounds: int = 10
    stagnation_threshold: float = 0.92
    chair_model: str = ""
    default_normalize_mode: str = "normalize"


@dataclass(frozen=True)
class Settings:
    models: dict[str, ModelConfig] = field(default_factory=dict)
    council: CouncilDefaults = field(default_factory=CouncilDefaults)


def load_settings(path: Path) -> Settings:
    if not path.exists():
        return Settings()
    data = tomllib.loads(path.read_text())
    models: dict[str, ModelConfig] = {}
    for name, cfg in (data.get("models") or {}).items():
        models[name] = ModelConfig(
            name=name,
            provider=cfg["provider"],
            enabled=cfg.get("enabled", True),
            default_in_council=cfg.get("default_in_council", False),
        )
    council_data = data.get("council") or {}
    council = CouncilDefaults(
        max_rounds=council_data.get("max_rounds", 10),
        stagnation_threshold=council_data.get("stagnation_threshold", 0.92),
        chair_model=council_data.get("chair_model", ""),
        default_normalize_mode=council_data.get("default_normalize_mode", "normalize"),
    )
    return Settings(models=models, council=council)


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
        out[k.strip()] = v.strip()
    return out
```

**Step 4: Create `data/settings.toml.example`**

```toml
[models.claude-opus-4-7]
provider = "anthropic"
enabled = true
default_in_council = true

[council]
max_rounds = 10
stagnation_threshold = 0.92
chair_model = "claude-opus-4-7"
default_normalize_mode = "normalize"
```

**Step 5: Run tests to verify they pass**

Run: `.venv/bin/pytest tests/test_settings.py -v`
Expected: 3 passed.

**Step 6: Snapshot point**

---

## Task 3: Provider protocol and FakeProvider

**Files:**
- Create: `tests/test_provider_base.py`
- Create: `knights/providers/base.py`
- Create: `tests/fakes/provider.py`

**Step 1: Write the failing test**

`tests/test_provider_base.py`:

```python
import pytest
from knights.providers.base import PreparedInput, ProviderResult
from tests.fakes.provider import FakeProvider


def test_prepared_input_defaults_are_empty() -> None:
    p = PreparedInput()
    assert p.text_chunks == []
    assert p.images == []
    assert p.raw_files == []


@pytest.mark.asyncio
async def test_fake_provider_streams_scripted_tokens() -> None:
    fp = FakeProvider(name="fake-1", scripted=["hello", " ", "world"])
    received: list[str] = []
    result = await fp.stream(
        system="be brief",
        user_text="hi",
        prepared=PreparedInput(),
        on_token=received.append,
    )
    assert "".join(received) == "hello world"
    assert isinstance(result, ProviderResult)
    assert result.text == "hello world"
    assert result.tokens_in > 0
    assert result.tokens_out > 0
```

**Step 2: Run to verify failure**

Run: `.venv/bin/pytest tests/test_provider_base.py -v`
Expected: FAIL — module not found.

**Step 3: Implement `knights/providers/base.py`**

```python
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol, runtime_checkable


@dataclass
class PreparedInput:
    text_chunks: list[str] = field(default_factory=list)
    images: list[bytes] = field(default_factory=list)
    raw_files: list[Path] = field(default_factory=list)


@dataclass
class ProviderResult:
    text: str
    tokens_in: int
    tokens_out: int
    cost_usd: float


@runtime_checkable
class Provider(Protocol):
    name: str
    family: str
    supports_native_pdf: bool
    supports_native_images: bool

    async def stream(
        self,
        system: str,
        user_text: str,
        prepared: PreparedInput,
        on_token: Callable[[str], None],
    ) -> ProviderResult: ...
```

**Step 4: Implement `tests/fakes/provider.py`**

```python
from __future__ import annotations
import asyncio
from typing import Callable
from knights.providers.base import PreparedInput, ProviderResult


class FakeProvider:
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False

    def __init__(self, name: str, scripted: list[str], delay: float = 0.0) -> None:
        self.name = name
        self._scripted = scripted
        self._delay = delay

    async def stream(
        self,
        system: str,
        user_text: str,
        prepared: PreparedInput,
        on_token: Callable[[str], None],
    ) -> ProviderResult:
        for chunk in self._scripted:
            if self._delay:
                await asyncio.sleep(self._delay)
            on_token(chunk)
        text = "".join(self._scripted)
        return ProviderResult(
            text=text,
            tokens_in=max(1, len(user_text.split())),
            tokens_out=max(1, len(text.split())),
            cost_usd=0.0,
        )
```

**Step 5: Run tests**

Run: `.venv/bin/pytest tests/test_provider_base.py -v`
Expected: 2 passed.

**Step 6: Snapshot point**

---

## Task 4: Pricing lookup

**Files:**
- Create: `tests/test_pricing.py`
- Create: `knights/storage/pricing.py`
- Create: `data/pricing.toml.example`

**Step 1: Failing test**

`tests/test_pricing.py`:

```python
import textwrap
from pathlib import Path
from knights.storage.pricing import load_pricing, compute_cost


def test_load_pricing_and_compute(tmp_path: Path) -> None:
    p = tmp_path / "pricing.toml"
    p.write_text(textwrap.dedent("""
        ["claude-opus-4-7"]
        input_per_mtok = 15.0
        output_per_mtok = 75.0
    """))
    pricing = load_pricing(p)
    cost = compute_cost(pricing, "claude-opus-4-7", tokens_in=1_000_000, tokens_out=1_000_000)
    assert cost == 90.0


def test_compute_cost_unknown_model_returns_zero(tmp_path: Path) -> None:
    pricing = load_pricing(tmp_path / "missing.toml")
    assert compute_cost(pricing, "nonexistent", 100, 100) == 0.0
```

**Step 2: Run to verify failure**

Run: `.venv/bin/pytest tests/test_pricing.py -v` → FAIL.

**Step 3: Implement `knights/storage/pricing.py`**

```python
from __future__ import annotations
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ModelPrice:
    input_per_mtok: float
    output_per_mtok: float


def load_pricing(path: Path) -> dict[str, ModelPrice]:
    if not path.exists():
        return {}
    data = tomllib.loads(path.read_text())
    return {
        name: ModelPrice(
            input_per_mtok=cfg["input_per_mtok"],
            output_per_mtok=cfg["output_per_mtok"],
        )
        for name, cfg in data.items()
    }


def compute_cost(
    pricing: dict[str, ModelPrice],
    model: str,
    tokens_in: int,
    tokens_out: int,
) -> float:
    p = pricing.get(model)
    if p is None:
        return 0.0
    return (
        tokens_in / 1_000_000 * p.input_per_mtok
        + tokens_out / 1_000_000 * p.output_per_mtok
    )
```

**Step 4: Create `data/pricing.toml.example`**

```toml
["claude-opus-4-7"]
input_per_mtok = 15.0
output_per_mtok = 75.0
```

(Update with current pricing when running for real.)

**Step 5: Run tests**

Run: `.venv/bin/pytest tests/test_pricing.py -v`
Expected: 2 passed.

**Step 6: Snapshot point**

---

## Task 5: Claude provider

**Files:**
- Create: `tests/test_provider_claude.py`
- Create: `knights/providers/claude.py`

**Step 1: Failing test**

`tests/test_provider_claude.py`:

```python
import pytest
from unittest.mock import AsyncMock, MagicMock
from knights.providers.base import PreparedInput
from knights.providers.claude import ClaudeProvider
from knights.storage.pricing import ModelPrice


class _FakeStream:
    """Async context manager that yields fake stream events."""
    def __init__(self, events):
        self._events = events

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def __aiter__(self):
        for e in self._events:
            yield e

    async def get_final_message(self):
        msg = MagicMock()
        msg.usage.input_tokens = 12
        msg.usage.output_tokens = 7
        return msg


def _delta_event(text: str) -> MagicMock:
    e = MagicMock()
    e.type = "content_block_delta"
    e.delta = MagicMock()
    e.delta.type = "text_delta"
    e.delta.text = text
    return e


@pytest.mark.asyncio
async def test_claude_provider_streams_and_records_usage() -> None:
    events = [_delta_event("Hello"), _delta_event(", world")]
    fake_client = MagicMock()
    fake_client.messages.stream = MagicMock(return_value=_FakeStream(events))

    pricing = {"claude-opus-4-7": ModelPrice(input_per_mtok=15.0, output_per_mtok=75.0)}
    provider = ClaudeProvider(
        client=fake_client,
        model="claude-opus-4-7",
        pricing=pricing,
    )
    received: list[str] = []
    result = await provider.stream(
        system="be brief",
        user_text="hi",
        prepared=PreparedInput(),
        on_token=received.append,
    )
    assert "".join(received) == "Hello, world"
    assert result.text == "Hello, world"
    assert result.tokens_in == 12
    assert result.tokens_out == 7
    assert result.cost_usd == pytest.approx(12 / 1_000_000 * 15.0 + 7 / 1_000_000 * 75.0)
    fake_client.messages.stream.assert_called_once()
    kwargs = fake_client.messages.stream.call_args.kwargs
    assert kwargs["model"] == "claude-opus-4-7"
    assert kwargs["system"] == "be brief"
    assert kwargs["messages"][0]["role"] == "user"
```

**Step 2: Run to verify failure**

Run: `.venv/bin/pytest tests/test_provider_claude.py -v` → FAIL.

**Step 3: Implement `knights/providers/claude.py`**

```python
from __future__ import annotations
from typing import Callable
from anthropic import AsyncAnthropic
from knights.providers.base import PreparedInput, ProviderResult
from knights.storage.pricing import ModelPrice, compute_cost


class ClaudeProvider:
    family = "anthropic"
    supports_native_pdf = True
    supports_native_images = True

    def __init__(
        self,
        client: AsyncAnthropic,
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
        # Slice 1: text-only. PreparedInput images/files ignored until Slice 4.
        content = [{"type": "text", "text": user_text}]
        if prepared.text_chunks:
            joined = "\n\n".join(prepared.text_chunks)
            content.insert(0, {"type": "text", "text": joined})

        collected: list[str] = []
        usage_in = 0
        usage_out = 0
        async with self._client.messages.stream(
            model=self.name,
            system=system,
            messages=[{"role": "user", "content": content}],
            max_tokens=self._max_tokens,
        ) as stream:
            async for event in stream:
                if (
                    getattr(event, "type", None) == "content_block_delta"
                    and getattr(event.delta, "type", None) == "text_delta"
                ):
                    text = event.delta.text
                    collected.append(text)
                    on_token(text)
            final = await stream.get_final_message()
            usage_in = final.usage.input_tokens
            usage_out = final.usage.output_tokens

        text = "".join(collected)
        return ProviderResult(
            text=text,
            tokens_in=usage_in,
            tokens_out=usage_out,
            cost_usd=compute_cost(self._pricing, self.name, usage_in, usage_out),
        )
```

**Step 4: Run tests**

Run: `.venv/bin/pytest tests/test_provider_claude.py -v`
Expected: 1 passed.

**Step 5: Snapshot point**

---

## Task 6: Storage — DB schema and session CRUD

**Files:**
- Create: `tests/test_storage_db.py`
- Create: `knights/storage/db.py`

**Step 1: Failing test**

`tests/test_storage_db.py`:

```python
from pathlib import Path
from knights.storage.db import Database, Session, FirstOpinion


def test_init_creates_schema(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.init_schema()
    tables = db.list_tables()
    assert "sessions" in tables
    assert "first_opinions" in tables


def test_create_and_get_session(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.init_schema()
    s = Session.new(query="What is 2+2?", enabled_members=["claude-opus-4-7"])
    db.create_session(s)
    fetched = db.get_session(s.id)
    assert fetched is not None
    assert fetched.id == s.id
    assert fetched.query == "What is 2+2?"
    assert fetched.enabled_members == ["claude-opus-4-7"]
    assert fetched.status == "running"


def test_save_and_get_first_opinion(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.init_schema()
    s = Session.new(query="Q", enabled_members=["claude-opus-4-7"])
    db.create_session(s)
    op = FirstOpinion(
        session_id=s.id,
        member_id="m1",
        real_model="claude-opus-4-7",
        content="42",
        tokens_in=10,
        tokens_out=2,
        cost_usd=0.01,
    )
    db.save_first_opinion(op)
    ops = db.list_first_opinions(s.id)
    assert len(ops) == 1
    assert ops[0].content == "42"


def test_set_session_status(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.init_schema()
    s = Session.new(query="Q", enabled_members=["m"])
    db.create_session(s)
    db.set_session_status(s.id, status="consensus", stop_reason="single_member_finished", total_cost_usd=0.01)
    fetched = db.get_session(s.id)
    assert fetched.status == "consensus"
    assert fetched.total_cost_usd == 0.01
```

**Step 2: Run to verify failure**

Run: `.venv/bin/pytest tests/test_storage_db.py -v` → FAIL.

**Step 3: Implement `knights/storage/db.py`**

```python
from __future__ import annotations
import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    title TEXT,
    query TEXT NOT NULL,
    normalize_mode TEXT NOT NULL DEFAULT 'normalize',
    enabled_members TEXT NOT NULL,
    devils_advocate INTEGER NOT NULL DEFAULT 0,
    chair_model TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    stop_reason TEXT,
    total_rounds INTEGER NOT NULL DEFAULT 0,
    total_cost_usd REAL NOT NULL DEFAULT 0,
    cancelled INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sessions_created ON sessions(created_at DESC);

CREATE TABLE IF NOT EXISTS first_opinions (
    session_id TEXT NOT NULL,
    member_id TEXT NOT NULL,
    real_model TEXT NOT NULL,
    content TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    cost_usd REAL NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (session_id, member_id),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Session:
    id: str
    created_at: str
    query: str
    enabled_members: list[str]
    title: str = ""
    normalize_mode: str = "normalize"
    devils_advocate: bool = False
    chair_model: str = ""
    status: str = "running"
    stop_reason: str = ""
    total_rounds: int = 0
    total_cost_usd: float = 0.0
    cancelled: bool = False

    @classmethod
    def new(cls, *, query: str, enabled_members: list[str], title: str = "") -> "Session":
        return cls(
            id=str(uuid.uuid4()),
            created_at=_now(),
            query=query,
            enabled_members=list(enabled_members),
            title=title or query[:80],
        )


@dataclass
class FirstOpinion:
    session_id: str
    member_id: str
    real_model: str
    content: str
    tokens_in: int
    tokens_out: int
    cost_usd: float
    created_at: str = field(default_factory=_now)


class Database:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self._conn() as c:
            c.executescript(SCHEMA)

    def list_tables(self) -> list[str]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            return [r["name"] for r in rows]

    def create_session(self, s: Session) -> None:
        with self._conn() as c:
            c.execute(
                """INSERT INTO sessions
                (id, created_at, title, query, normalize_mode, enabled_members,
                 devils_advocate, chair_model, status, stop_reason, total_rounds,
                 total_cost_usd, cancelled)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    s.id, s.created_at, s.title, s.query, s.normalize_mode,
                    json.dumps(s.enabled_members),
                    int(s.devils_advocate), s.chair_model, s.status, s.stop_reason,
                    s.total_rounds, s.total_cost_usd, int(s.cancelled),
                ),
            )

    def get_session(self, session_id: str) -> Session | None:
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM sessions WHERE id=?", (session_id,)
            ).fetchone()
            if row is None:
                return None
            return Session(
                id=row["id"],
                created_at=row["created_at"],
                query=row["query"],
                enabled_members=json.loads(row["enabled_members"]),
                title=row["title"] or "",
                normalize_mode=row["normalize_mode"],
                devils_advocate=bool(row["devils_advocate"]),
                chair_model=row["chair_model"] or "",
                status=row["status"],
                stop_reason=row["stop_reason"] or "",
                total_rounds=row["total_rounds"],
                total_cost_usd=row["total_cost_usd"],
                cancelled=bool(row["cancelled"]),
            )

    def list_recent_sessions(self, limit: int = 20) -> list[Session]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT id FROM sessions ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self.get_session(r["id"]) for r in rows]  # type: ignore[misc]

    def save_first_opinion(self, op: FirstOpinion) -> None:
        with self._conn() as c:
            c.execute(
                """INSERT INTO first_opinions
                (session_id, member_id, real_model, content, tokens_in,
                 tokens_out, cost_usd, created_at)
                VALUES (?,?,?,?,?,?,?,?)""",
                (
                    op.session_id, op.member_id, op.real_model, op.content,
                    op.tokens_in, op.tokens_out, op.cost_usd, op.created_at,
                ),
            )

    def list_first_opinions(self, session_id: str) -> list[FirstOpinion]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM first_opinions WHERE session_id=? ORDER BY created_at",
                (session_id,),
            ).fetchall()
        return [
            FirstOpinion(
                session_id=r["session_id"],
                member_id=r["member_id"],
                real_model=r["real_model"],
                content=r["content"],
                tokens_in=r["tokens_in"],
                tokens_out=r["tokens_out"],
                cost_usd=r["cost_usd"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def set_session_status(
        self,
        session_id: str,
        *,
        status: str,
        stop_reason: str = "",
        total_cost_usd: float = 0.0,
    ) -> None:
        with self._conn() as c:
            c.execute(
                """UPDATE sessions
                   SET status=?, stop_reason=?, total_cost_usd=?
                   WHERE id=?""",
                (status, stop_reason, total_cost_usd, session_id),
            )
```

**Step 4: Run tests**

Run: `.venv/bin/pytest tests/test_storage_db.py -v`
Expected: 4 passed.

**Step 5: Snapshot point**

---

## Task 7: Minimal council orchestrator

**Files:**
- Create: `tests/test_orchestrator.py`
- Create: `knights/council/orchestrator.py`

**Step 1: Failing test**

`tests/test_orchestrator.py`:

```python
import pytest
from pathlib import Path
from knights.council.orchestrator import run_first_opinion, OrchestratorContext
from knights.providers.base import PreparedInput
from knights.storage.db import Database, Session
from tests.fakes.provider import FakeProvider


@pytest.mark.asyncio
async def test_run_first_opinion_streams_and_persists(tmp_path: Path) -> None:
    db = Database(tmp_path / "test.db")
    db.init_schema()
    session = Session.new(query="hi there", enabled_members=["fake-1"])
    db.create_session(session)

    provider = FakeProvider(name="fake-1", scripted=["hello", " world"])
    received: list[str] = []

    ctx = OrchestratorContext(
        db=db,
        system_prompt="be brief",
    )
    await run_first_opinion(
        ctx=ctx,
        session=session,
        member_id="m1",
        provider=provider,
        prepared=PreparedInput(),
        on_token=lambda mid, text: received.append(f"{mid}:{text}"),
    )

    assert received == ["m1:hello", "m1: world"]
    ops = db.list_first_opinions(session.id)
    assert len(ops) == 1
    assert ops[0].content == "hello world"
    assert ops[0].real_model == "fake-1"
    assert ops[0].member_id == "m1"
```

**Step 2: Run to verify failure**

Run: `.venv/bin/pytest tests/test_orchestrator.py -v` → FAIL.

**Step 3: Implement `knights/council/orchestrator.py`**

```python
from __future__ import annotations
from dataclasses import dataclass
from typing import Callable
from knights.providers.base import PreparedInput, Provider
from knights.storage.db import Database, FirstOpinion, Session


@dataclass
class OrchestratorContext:
    db: Database
    system_prompt: str


TokenCallback = Callable[[str, str], None]  # (member_id, text)


async def run_first_opinion(
    *,
    ctx: OrchestratorContext,
    session: Session,
    member_id: str,
    provider: Provider,
    prepared: PreparedInput,
    on_token: TokenCallback,
) -> FirstOpinion:
    def fwd(text: str) -> None:
        on_token(member_id, text)

    result = await provider.stream(
        system=ctx.system_prompt,
        user_text=session.query,
        prepared=prepared,
        on_token=fwd,
    )
    op = FirstOpinion(
        session_id=session.id,
        member_id=member_id,
        real_model=provider.name,
        content=result.text,
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        cost_usd=result.cost_usd,
    )
    ctx.db.save_first_opinion(op)
    return op
```

**Step 4: Run tests**

Run: `.venv/bin/pytest tests/test_orchestrator.py -v`
Expected: 1 passed.

**Step 5: Snapshot point**

---

## Task 8: System prompt template

**Files:**
- Create: `knights/council/prompts.py`
- Create: `tests/test_prompts.py`

**Step 1: Failing test**

`tests/test_prompts.py`:

```python
from knights.council.prompts import build_system_prompt


def test_build_system_prompt_contains_core_rules() -> None:
    p = build_system_prompt(memory="")
    assert "council" in p.lower()
    assert "anonymous" in p.lower()
    assert "JSON" in p


def test_build_system_prompt_injects_memory() -> None:
    p = build_system_prompt(memory="- User prefers concise answers")
    assert "User prefers concise answers" in p
```

**Step 2: Run** → FAIL.

**Step 3: Implement `knights/council/prompts.py`**

```python
from __future__ import annotations


_BASE = """You are a member of an LLM council. Other members are anonymous; you are also \
anonymous to them. Do NOT reveal which model you are or speculate about which model \
wrote any peer response. Argue from substance, not style.

In Slice 1, only your free-form answer is required. In later slices you will also be \
asked to output a JSON block of the form:
{ "position": "...", "agree_with_consensus": true/false, "dissent_reason": "...", \
"confidence": 1-10, "citations": [...] }
followed by your reasoning.
"""


def build_system_prompt(*, memory: str) -> str:
    parts: list[str] = []
    if memory.strip():
        parts.append("Persistent context about the user:\n" + memory.strip())
    parts.append(_BASE)
    return "\n\n".join(parts)
```

**Step 4: Run tests**

Run: `.venv/bin/pytest tests/test_prompts.py -v` → 2 passed.

**Step 5: Snapshot point**

---

## Task 9: Web app — home page + new session form

**Files:**
- Create: `tests/test_web_home.py`
- Create: `knights/web/app.py`
- Create: `knights/web/deps.py`
- Create: `knights/web/templates/base.html`
- Create: `knights/web/templates/home.html`
- Create: `knights/web/static/app.css`

**Step 1: Failing test**

`tests/test_web_home.py`:

```python
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={"claude-opus-4-7": ModelConfig(name="claude-opus-4-7", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="claude-opus-4-7"),
    )
    app = build_app(db=db, settings=settings, secrets={"ANTHROPIC_API_KEY": "sk-test"}, pricing={})
    return TestClient(app)


def test_home_renders_form(client: TestClient) -> None:
    r = client.get("/")
    assert r.status_code == 200
    assert "Knights of the Round Table" in r.text
    assert "claude-opus-4-7" in r.text
    assert '<form' in r.text


def test_recent_sessions_section_present(client: TestClient) -> None:
    r = client.get("/")
    assert "Recent sessions" in r.text
```

**Step 2: Run** → FAIL.

**Step 3: Implement `knights/web/deps.py`**

```python
from __future__ import annotations
from dataclasses import dataclass
from knights.storage.db import Database
from knights.storage.settings import Settings
from knights.storage.pricing import ModelPrice


@dataclass
class AppState:
    db: Database
    settings: Settings
    secrets: dict[str, str]
    pricing: dict[str, ModelPrice]
```

**Step 4: Implement `knights/web/app.py`**

```python
from __future__ import annotations
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from knights.storage.db import Database
from knights.storage.settings import Settings
from knights.storage.pricing import ModelPrice
from knights.web.deps import AppState


def build_app(
    *,
    db: Database,
    settings: Settings,
    secrets: dict[str, str],
    pricing: dict[str, ModelPrice],
) -> FastAPI:
    app = FastAPI(title="Knights of the Round Table")
    state = AppState(db=db, settings=settings, secrets=secrets, pricing=pricing)
    app.state.knights = state

    pkg_dir = Path(__file__).parent
    templates = Jinja2Templates(directory=str(pkg_dir / "templates"))
    app.mount("/static", StaticFiles(directory=str(pkg_dir / "static")), name="static")

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        recent = db.list_recent_sessions(limit=20)
        enabled_models = [m for m in settings.models.values() if m.enabled]
        return templates.TemplateResponse(
            request=request,
            name="home.html",
            context={
                "models": enabled_models,
                "recent_sessions": recent,
            },
        )

    return app
```

**Step 5: Implement `knights/web/templates/base.html`**

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{% block title %}Knights of the Round Table{% endblock %}</title>
  <link rel="stylesheet" href="/static/app.css">
  <script src="https://unpkg.com/htmx.org@2.0.3"></script>
</head>
<body>
  <header><h1>Knights of the Round Table</h1></header>
  <main>{% block content %}{% endblock %}</main>
</body>
</html>
```

**Step 6: Implement `knights/web/templates/home.html`**

```html
{% extends "base.html" %}
{% block content %}
<section class="new-council">
  <h2>New Council</h2>
  <form method="post" action="/api/council/run">
    <label>Your question
      <textarea name="query" rows="6" required placeholder="Ask the council..."></textarea>
    </label>
    <fieldset>
      <legend>Members</legend>
      {% for m in models %}
      <label>
        <input type="checkbox" name="member" value="{{ m.name }}"
               {% if m.default_in_council %}checked{% endif %}>
        {{ m.name }}
      </label>
      {% endfor %}
    </fieldset>
    <button type="submit">Convene the council</button>
  </form>
</section>

<section class="recent">
  <h2>Recent sessions</h2>
  {% if recent_sessions %}
  <ul>
    {% for s in recent_sessions %}
    <li>
      <a href="/sessions/{{ s.id }}">{{ s.title or s.query[:80] }}</a>
      <span class="meta">{{ s.status }} · {{ s.created_at[:19] }}</span>
    </li>
    {% endfor %}
  </ul>
  {% else %}
  <p class="empty">No sessions yet.</p>
  {% endif %}
</section>
{% endblock %}
```

**Step 7: Implement `knights/web/static/app.css`**

```css
:root { font-family: system-ui, sans-serif; max-width: 900px; margin: 2rem auto; padding: 0 1rem; }
header h1 { font-size: 1.5rem; }
section { margin: 2rem 0; padding: 1rem; border: 1px solid #ddd; border-radius: 8px; }
textarea { width: 100%; font-family: inherit; }
fieldset { margin: 1rem 0; }
button { padding: .6rem 1.2rem; font-size: 1rem; cursor: pointer; }
.recent ul { list-style: none; padding: 0; }
.recent li { padding: .4rem 0; border-bottom: 1px solid #eee; }
.meta { color: #888; font-size: .85rem; margin-left: .5rem; }
.empty { color: #888; }
.tabs { display: flex; gap: .25rem; margin: 1rem 0 .5rem; }
.tab { padding: .4rem .8rem; border: 1px solid #ccc; cursor: pointer; background: #f8f8f8; }
.tab.active { background: white; border-bottom-color: white; font-weight: 600; }
.tab-panel { border: 1px solid #ccc; padding: 1rem; min-height: 200px; white-space: pre-wrap; }
.spinner { display: inline-block; animation: spin 1s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
```

**Step 8: Run tests**

Run: `.venv/bin/pytest tests/test_web_home.py -v`
Expected: 2 passed.

**Step 9: Snapshot point**

---

## Task 10: Run-council endpoint + session detail page

**Files:**
- Modify: `knights/web/app.py`
- Create: `knights/web/runner.py`
- Create: `knights/web/templates/session.html`
- Create: `tests/test_web_run.py`

**Step 1: Failing test**

`tests/test_web_run.py`:

```python
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from tests.fakes.provider import FakeProvider


@pytest.fixture
def client(tmp_path: Path, monkeypatch) -> TestClient:
    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={"claude-opus-4-7": ModelConfig(name="claude-opus-4-7", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="claude-opus-4-7"),
    )
    app = build_app(db=db, settings=settings, secrets={"ANTHROPIC_API_KEY": "sk-test"}, pricing={})

    # Replace provider factory with a fake that doesn't hit the network.
    from knights.web import runner
    def fake_factory(model_name: str, secrets, pricing):
        return FakeProvider(name=model_name, scripted=["fake ", "answer"])
    monkeypatch.setattr(runner, "build_provider", fake_factory)
    return TestClient(app)


def test_post_run_creates_session_and_redirects(client: TestClient) -> None:
    r = client.post(
        "/api/council/run",
        data={"query": "What is 2+2?", "member": ["claude-opus-4-7"]},
        follow_redirects=False,
    )
    assert r.status_code in (302, 303)
    assert "/sessions/" in r.headers["location"]


def test_session_detail_renders(client: TestClient) -> None:
    r = client.post(
        "/api/council/run",
        data={"query": "Q", "member": ["claude-opus-4-7"]},
        follow_redirects=False,
    )
    sid = r.headers["location"].split("/")[-1]
    detail = client.get(f"/sessions/{sid}")
    assert detail.status_code == 200
    assert "claude-opus-4-7" in detail.text
    assert sid in detail.text
```

**Step 2: Run** → FAIL.

**Step 3: Implement `knights/web/runner.py`**

```python
from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from typing import AsyncIterator
from anthropic import AsyncAnthropic
from knights.providers.base import PreparedInput, Provider
from knights.providers.claude import ClaudeProvider
from knights.council.orchestrator import OrchestratorContext, run_first_opinion
from knights.council.prompts import build_system_prompt
from knights.storage.db import Database, Session
from knights.storage.pricing import ModelPrice
from knights.storage.settings import Settings


def build_provider(model_name: str, secrets: dict[str, str], pricing: dict[str, ModelPrice]) -> Provider:
    """Slice 1: only Claude. Later slices add others."""
    api_key = secrets.get("ANTHROPIC_API_KEY", "")
    client = AsyncAnthropic(api_key=api_key)
    return ClaudeProvider(client=client, model=model_name, pricing=pricing)


@dataclass
class RunBus:
    """Per-session pub/sub for SSE events. Producer pushes, consumer drains."""
    queue: asyncio.Queue[dict] = field(default_factory=asyncio.Queue)
    finished: bool = False

    async def push(self, event: dict) -> None:
        await self.queue.put(event)

    async def drain(self) -> AsyncIterator[dict]:
        while not (self.finished and self.queue.empty()):
            try:
                evt = await asyncio.wait_for(self.queue.get(), timeout=0.5)
                yield evt
            except asyncio.TimeoutError:
                continue


# Module-level registry of active session buses.
_BUSES: dict[str, RunBus] = {}


def get_bus(session_id: str) -> RunBus | None:
    return _BUSES.get(session_id)


async def run_session(
    *,
    db: Database,
    settings: Settings,
    secrets: dict[str, str],
    pricing: dict[str, ModelPrice],
    session: Session,
) -> None:
    bus = RunBus()
    _BUSES[session.id] = bus
    total_cost = 0.0
    try:
        # Slice 1: exactly one member. Pick the first enabled one.
        member_model = session.enabled_members[0]
        member_id = "m1"
        provider = build_provider(member_model, secrets, pricing)

        ctx = OrchestratorContext(
            db=db,
            system_prompt=build_system_prompt(memory=""),
        )

        loop = asyncio.get_running_loop()

        def on_token(mid: str, text: str) -> None:
            asyncio.run_coroutine_threadsafe(
                bus.push({"event": "token", "data": {"member_id": mid, "round": 0, "text": text}}),
                loop,
            )

        await bus.push({"event": "round_started", "data": {"round": 0}})
        op = await run_first_opinion(
            ctx=ctx,
            session=session,
            member_id=member_id,
            provider=provider,
            prepared=PreparedInput(),
            on_token=on_token,
        )
        total_cost += op.cost_usd
        await bus.push({
            "event": "member_finished",
            "data": {
                "member_id": member_id, "round": 0,
                "tokens_in": op.tokens_in, "tokens_out": op.tokens_out,
                "cost_usd": op.cost_usd,
            },
        })
        db.set_session_status(
            session.id, status="consensus",
            stop_reason="single_member_finished",
            total_cost_usd=total_cost,
        )
        await bus.push({
            "event": "session_finished",
            "data": {"status": "consensus", "total_cost_usd": total_cost},
        })
    except Exception as e:
        db.set_session_status(session.id, status="failed", stop_reason=str(e), total_cost_usd=total_cost)
        await bus.push({"event": "error", "data": {"message": str(e)}})
    finally:
        bus.finished = True
```

**Step 4: Modify `knights/web/app.py` to add run + session detail routes**

Add these imports at the top:

```python
from fastapi import Form, HTTPException
from fastapi.responses import RedirectResponse
import asyncio
from knights.storage.db import Session
from knights.web import runner
```

Add inside `build_app` after the home route:

```python
    @app.post("/api/council/run")
    async def run_council(
        query: str = Form(...),
        member: list[str] = Form(...),
    ) -> RedirectResponse:
        if not member:
            raise HTTPException(400, "Pick at least one member")
        session = Session.new(query=query, enabled_members=member)
        db.create_session(session)
        asyncio.create_task(runner.run_session(
            db=db, settings=settings, secrets=secrets, pricing=pricing, session=session,
        ))
        return RedirectResponse(url=f"/sessions/{session.id}", status_code=303)

    @app.get("/sessions/{session_id}", response_class=HTMLResponse)
    def session_detail(session_id: str, request: Request) -> HTMLResponse:
        s = db.get_session(session_id)
        if s is None:
            raise HTTPException(404)
        opinions = db.list_first_opinions(session_id)
        return templates.TemplateResponse(
            request=request, name="session.html",
            context={"session": s, "opinions": opinions},
        )
```

**Step 5: Implement `knights/web/templates/session.html`**

```html
{% extends "base.html" %}
{% block content %}
<a href="/">← Back</a>
<h2>{{ session.title }}</h2>
<p class="meta">Status: <span id="status">{{ session.status }}</span> · {{ session.created_at[:19] }}</p>

<section>
  <h3>First Opinions</h3>
  <div class="tabs" id="tabs">
    {% for member in session.enabled_members %}
    <button class="tab{% if loop.first %} active{% endif %}" data-member="{{ member }}">{{ member }}</button>
    {% endfor %}
  </div>
  {% for member in session.enabled_members %}
  <div class="tab-panel" id="panel-{{ member }}" {% if not loop.first %}style="display:none"{% endif %}>
    <pre id="content-{{ member }}">{% for o in opinions %}{% if o.real_model == member %}{{ o.content }}{% endif %}{% endfor %}</pre>
  </div>
  {% endfor %}
</section>

<script>
const tabs = document.querySelectorAll('.tab');
tabs.forEach(t => t.addEventListener('click', () => {
  tabs.forEach(x => x.classList.remove('active'));
  t.classList.add('active');
  document.querySelectorAll('.tab-panel').forEach(p => p.style.display = 'none');
  document.getElementById('panel-' + t.dataset.member).style.display = 'block';
}));

const memberToModel = {};
{% for m in session.enabled_members %}memberToModel["m{{ loop.index }}"] = "{{ m }}";{% endfor %}

const status = document.getElementById('status');
if ("{{ session.status }}" === "running") {
  const es = new EventSource("/api/council/{{ session.id }}/stream");
  es.addEventListener('token', e => {
    const d = JSON.parse(e.data);
    const model = memberToModel[d.member_id];
    const pre = document.getElementById('content-' + model);
    if (pre) pre.textContent += d.text;
  });
  es.addEventListener('session_finished', e => {
    status.textContent = JSON.parse(e.data).status;
    es.close();
  });
  es.addEventListener('error', e => {
    status.textContent = 'error';
    es.close();
  });
}
</script>
{% endblock %}
```

**Step 6: Run tests**

Run: `.venv/bin/pytest tests/test_web_run.py -v`
Expected: 2 passed.

**Step 7: Snapshot point**

---

## Task 11: SSE stream endpoint

**Files:**
- Modify: `knights/web/app.py`
- Create: `knights/web/sse.py`
- Create: `tests/test_web_sse.py`

**Step 1: Failing test**

`tests/test_web_sse.py`:

```python
import json
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from tests.fakes.provider import FakeProvider


@pytest.fixture
def client(tmp_path: Path, monkeypatch) -> TestClient:
    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={"claude-opus-4-7": ModelConfig(name="claude-opus-4-7", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="claude-opus-4-7"),
    )
    app = build_app(db=db, settings=settings, secrets={"ANTHROPIC_API_KEY": "sk-test"}, pricing={})
    from knights.web import runner
    monkeypatch.setattr(runner, "build_provider",
        lambda model_name, secrets, pricing: FakeProvider(name=model_name, scripted=["streamed!"]))
    return TestClient(app)


def test_sse_endpoint_emits_events(client: TestClient) -> None:
    r = client.post(
        "/api/council/run",
        data={"query": "Q", "member": ["claude-opus-4-7"]},
        follow_redirects=False,
    )
    sid = r.headers["location"].split("/")[-1]
    with client.stream("GET", f"/api/council/{sid}/stream") as s:
        events: list[dict] = []
        current_event = None
        for line in s.iter_lines():
            if not line:
                continue
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                payload = json.loads(line.split(":", 1)[1].strip())
                events.append({"event": current_event, "data": payload})
                if current_event == "session_finished":
                    break
    assert any(e["event"] == "token" and "streamed!" in e["data"]["text"] for e in events)
    assert events[-1]["event"] == "session_finished"
```

**Step 2: Run** → FAIL.

**Step 3: Implement `knights/web/sse.py`**

```python
from __future__ import annotations
import json
from typing import AsyncIterator
from knights.web.runner import RunBus


async def sse_stream(bus: RunBus) -> AsyncIterator[bytes]:
    async for evt in bus.drain():
        name = evt["event"]
        data = json.dumps(evt["data"])
        yield f"event: {name}\ndata: {data}\n\n".encode()
```

**Step 4: Add SSE route to `knights/web/app.py`**

Add import:

```python
from fastapi.responses import StreamingResponse
from knights.web.sse import sse_stream
```

Add route inside `build_app`:

```python
    @app.get("/api/council/{session_id}/stream")
    async def stream(session_id: str) -> StreamingResponse:
        bus = runner.get_bus(session_id)
        if bus is None:
            raise HTTPException(404, "Session not running or already finished")
        return StreamingResponse(
            sse_stream(bus),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
```

**Step 5: Run tests**

Run: `.venv/bin/pytest tests/test_web_sse.py -v`
Expected: 1 passed.

**Step 6: Run the full test suite**

Run: `.venv/bin/pytest -v`
Expected: All tests pass.

**Step 7: Snapshot point**

---

## Task 12: Main entry point + manual smoke test

**Files:**
- Create: `knights/main.py`
- Create: `data/settings.toml` (real, populated from `.example`)
- Create: `data/secrets.env` (real, with your actual key)
- Create: `data/pricing.toml` (real)

**Step 1: Implement `knights/main.py`**

```python
from __future__ import annotations
import os
import sys
from pathlib import Path
import uvicorn
from knights.storage.db import Database
from knights.storage.settings import load_settings, load_secrets
from knights.storage.pricing import load_pricing
from knights.web.app import build_app


def main() -> None:
    data_dir = Path(os.environ.get("KNIGHTS_DATA", "data")).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    settings = load_settings(data_dir / "settings.toml")
    secrets = load_secrets(data_dir / "secrets.env")
    pricing = load_pricing(data_dir / "pricing.toml")

    db = Database(data_dir / "sessions.db")
    db.init_schema()

    app = build_app(db=db, settings=settings, secrets=secrets, pricing=pricing)

    host = os.environ.get("KNIGHTS_HOST", "127.0.0.1")
    port = int(os.environ.get("KNIGHTS_PORT", "7777"))
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
```

**Step 2: Populate `data/settings.toml`** (copy from `.example`, edit if needed).

**Step 3: Populate `data/secrets.env`**

```
ANTHROPIC_API_KEY=sk-ant-<your-real-key>
```

Run: `chmod 600 data/secrets.env`

**Step 4: Populate `data/pricing.toml`** (copy from `.example`, update with current Anthropic prices).

**Step 5: Start the server**

Run: `.venv/bin/python -m knights.main`
Expected: `Uvicorn running on http://127.0.0.1:7777`

**Step 6: Manual smoke test**

1. Open `http://127.0.0.1:7777` in browser.
2. Confirm the form shows `claude-opus-4-7` with checkbox checked.
3. Type a short question (e.g. "What is 2+2? Be brief.").
4. Click "Convene the council".
5. Confirm redirect to `/sessions/<id>`.
6. Confirm tokens stream into the panel as Claude responds.
7. Confirm status changes to `consensus` when done.
8. Reload the page — confirm the answer is still there (loaded from DB).
9. Go back to `/`, confirm the session appears in "Recent sessions".
10. Stop and restart the server; reload `/`; confirm session still listed (memory persistence works).

**Step 7: Snapshot point — Slice 1 complete.**

---

## Slice 1 acceptance criteria

- [ ] `pytest -v` passes all tests.
- [ ] Server starts cleanly with `python -m knights.main`.
- [ ] Submitting a query streams Claude's answer live into the browser via SSE.
- [ ] Session is persisted in `data/sessions.db` and survives server restart.
- [ ] `data/secrets.env` is chmod 0600.
- [ ] No API key appears in any HTTP response or DB row.

---

## Roadmap (slices 2–6)

These each get their own detailed plan written when we're about to start them. High-level only:

### Slice 2 — Multi-LLM first opinions
- Add `providers/openai.py`, `providers/gemini.py`, `providers/grok.py` (each TDD'd with mocked clients).
- Provider registry in `providers/__init__.py`.
- Orchestrator: `asyncio.gather` parallel calls.
- Settings page (Models tab + API keys tab, "test connection" button).
- Multi-tab UI in session detail.
- Cost dashboard footer.

### Slice 3 — Debate loop
- Anonymizer (`council/anonymizer.py`) + label_maps table.
- JSON-block parser with retry on malformed.
- `RoundContribution` storage.
- Stagnation detector (`council/stagnation.py`) using `SequenceMatcher`.
- Synthesizer (`council/synthesizer.py`).
- Round-by-round UI with anonymized labels + "show real names" toggle.
- Stop button.

### Slice 4 — Files
- File uploads in form (multipart, server-side filename sanitization).
- `files/normalize.py` (PyMuPDF) + `files/passthrough.py`.
- `session_files` table, `data/uploads/<session-id>/` filesystem.
- Native passthrough vs Normalize toggle.
- Per-provider safeguards (Grok PDF skip, page caps, context-window pre-flight).

### Slice 5 — Memory
- `data/memory.md` injection into system prompt for every session.
- Post-session "propose memories" call → `memory_candidates` table.
- Memory tab in Settings (markdown editor, candidate save/discard toasts).

### Slice 6 — Polish
- FTS5 search across sessions.
- Markdown export.
- Re-run a session.
- Devil's advocate mode.
- Per-member role assignments + temperature/variant overrides.
- System prompt template editor.
- Pricing tab in Settings.
- Tests filled out across all slices.

---

## Cross-cutting reminders

- @superpowers:test-driven-development applies throughout.
- @superpowers:verification-before-completion before declaring any slice done.
- After each task, run the full suite (`pytest -v`) — not just the latest test.
- No `git commit` requirement (user opted out); reach the listed "Snapshot point" cleanly.
- Keep `data/` out of any future git tracking — `.gitignore` is already configured.
