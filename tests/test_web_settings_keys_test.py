import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.providers.base import ProviderResult
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web import runner


class _ScriptedProvider:
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False

    def __init__(self, name: str, scripted: str):
        self.name = name
        self._scripted = scripted

    async def stream(self, system, user_text, prepared, on_token):
        for ch in self._scripted:
            on_token(ch)
        return ProviderResult(text=self._scripted, tokens_in=3, tokens_out=2, cost_usd=0.0)


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "claude": ModelConfig(name="claude", provider="anthropic", enabled=True),
            "gpt":    ModelConfig(name="gpt",    provider="openai",    enabled=True),
            "gemini": ModelConfig(name="gemini", provider="google",    enabled=False),
        },
        council=CouncilDefaults(chair_model="claude"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)

    def fake_factory(model_name, secrets, pricing, settings_):
        return _ScriptedProvider(model_name, "ok")
    monkeypatch.setattr(runner, "build_provider", fake_factory)
    return TestClient(app)


def test_test_connection_ok(client: TestClient) -> None:
    r = client.post("/api/v1/settings/keys/test/anthropic")
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is True
    assert d["model"] == "claude"
    assert d["tokens"] == 5  # 3 in + 2 out


def test_test_connection_no_enabled_model(client: TestClient) -> None:
    """gemini is disabled, so testing 'google' returns ok=False."""
    r = client.post("/api/v1/settings/keys/test/google")
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is False
    assert "google" in d["error"]


def test_test_connection_no_models_for_family(client: TestClient) -> None:
    """xai has no models in settings."""
    r = client.post("/api/v1/settings/keys/test/xai")
    assert r.status_code == 200
    assert r.json()["ok"] is False


def test_test_connection_unknown_family(client: TestClient) -> None:
    r = client.post("/api/v1/settings/keys/test/madeup")
    assert r.status_code == 200
    d = r.json()
    assert d["ok"] is False
    assert "Unknown" in d["error"] or "unknown" in d["error"]


def test_test_connection_uses_unsaved_api_key_from_body(tmp_path: Path, monkeypatch) -> None:
    """Paste-and-test: when the SPA sends an unsaved api_key in the body, the
    factory must see it via secrets[FAMILY_ENV_VAR] instead of the persisted
    (empty) value. Otherwise users have to click Save before Test, which is
    confusing and wastes a round-trip."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="google", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    # No persisted GEMINI_API_KEY — production path would fail with the SDK's
    # "No API key was provided" error.
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)

    seen_keys = []
    class _RecordingProvider:
        name = "x"; family = "fake"
        supports_native_pdf = False; supports_native_images = False
        async def stream(self, *a, **kw):
            return ProviderResult(text="ok", tokens_in=1, tokens_out=1, cost_usd=0.0)

    def factory(model, secrets, pricing, settings_):
        seen_keys.append(secrets.get("GEMINI_API_KEY", ""))
        return _RecordingProvider()
    monkeypatch.setattr(runner, "build_provider", factory)

    client = TestClient(app)
    r = client.post(
        "/api/v1/settings/keys/test/google",
        json={"api_key": "AIzaSy-fake-test-key"},
    )
    d = r.json()
    assert d["ok"] is True
    # The factory saw the unsaved key, NOT the empty persisted one.
    assert seen_keys == ["AIzaSy-fake-test-key"]


def test_test_connection_without_body_falls_back_to_persisted(tmp_path: Path, monkeypatch) -> None:
    """No body → use whatever's in live.secrets (existing behavior)."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="google", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(
        db=db, settings=settings,
        secrets={"GEMINI_API_KEY": "persisted-key"},
        pricing={}, data_dir=tmp_path,
    )

    seen_keys = []
    class _P:
        name = "x"; family = "fake"
        supports_native_pdf = False; supports_native_images = False
        async def stream(self, *a, **kw):
            return ProviderResult(text="ok", tokens_in=1, tokens_out=1, cost_usd=0.0)

    def factory(model, secrets, pricing, settings_):
        seen_keys.append(secrets.get("GEMINI_API_KEY", ""))
        return _P()
    monkeypatch.setattr(runner, "build_provider", factory)

    client = TestClient(app)
    r = client.post("/api/v1/settings/keys/test/google")
    assert r.json()["ok"] is True
    assert seen_keys == ["persisted-key"]


def test_test_connection_works_for_keyless_ollama_family(tmp_path: Path, monkeypatch) -> None:
    """ollama is keyless (local daemon — no API key). The /test endpoint
    must accept the family without rejecting it as Unknown, and must not
    require an api_key in the request body."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"llama3.3": ModelConfig(name="llama3.3", provider="ollama", enabled=True)},
        council=CouncilDefaults(chair_model="llama3.3"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)

    class _P:
        name = "llama3.3"; family = "fake"
        supports_native_pdf = False; supports_native_images = False
        async def stream(self, *a, **kw):
            return ProviderResult(text="ok", tokens_in=1, tokens_out=1, cost_usd=0.0)

    monkeypatch.setattr(runner, "build_provider",
        lambda model, secrets, pricing, settings_: _P())
    client = TestClient(app)
    d = client.post("/api/v1/settings/keys/test/ollama").json()
    assert d["ok"] is True
    assert d["model"] == "llama3.3"


def test_test_connection_provider_raises(tmp_path: Path, monkeypatch) -> None:
    """Provider exception is caught and surfaced as ok=False."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)

    class BoomProvider:
        name = "x"; family = "fake"
        supports_native_pdf = False; supports_native_images = False
        async def stream(self, *a, **kw): raise RuntimeError("rate limited")

    monkeypatch.setattr(runner, "build_provider",
        lambda model, secrets, pricing, settings_: BoomProvider())
    client = TestClient(app)
    d = client.post("/api/v1/settings/keys/test/anthropic").json()
    assert d["ok"] is False
    assert "rate limited" in d["error"]


# `test_keys_template_renders_test_buttons` removed: the SPA renders the
# test buttons client-side from /api/v1/settings.
