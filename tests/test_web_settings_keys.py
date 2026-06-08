# Phase D — converted to JSON v1 endpoints. The legacy /settings/keys HTML
# template is gone; the SPA renders password inputs and masking client-side.
import pytest
import os
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults, load_secrets
from knights.web.app import build_app, _mask_key


def test_mask_key_helper() -> None:
    assert _mask_key("") == "(not set)"
    assert _mask_key("abc") == "***"
    assert _mask_key("sk-12345678") == "***"
    assert _mask_key("abcdefghi") == "***"
    assert _mask_key("1234567890123") == "***"
    assert _mask_key("1234567890123456") == "1234567***3456"
    assert _mask_key("sk-ant-1234567890") == "sk-ant-***7890"
    assert _mask_key("sk-ant-abcdefghijklmnop") == "sk-ant-***mnop"


def test_mask_key_never_leaks_plaintext_in_short_inputs() -> None:
    """C1 regression: for any input ≤15 chars the masked form must not leak the original."""
    for s in ("a", "abcdefghi", "sk-12345678", "1234567890123", "123456789012345"):
        masked = _mask_key(s)
        assert masked == "***", f"len {len(s)} leaked: {masked!r}"


@pytest.fixture
def client(tmp_path: Path):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    secrets = {
        "ANTHROPIC_API_KEY": "sk-ant-existinganthropic",
        "OPENAI_API_KEY": "sk-openai-existing12345",
    }
    app = build_app(db=db, settings=settings, secrets=secrets, pricing={}, data_dir=tmp_path)
    return TestClient(app), tmp_path


def test_v1_settings_returns_masked_secrets(client) -> None:
    c, _ = client
    data = c.get("/api/v1/settings").json()
    masked = data["secrets_masked"]
    # Existing keys come back masked
    assert masked["ANTHROPIC_API_KEY"].startswith("sk-ant-***")
    assert "***" in masked["OPENAI_API_KEY"]
    # Plaintext NEVER in the JSON
    assert "existinganthropic" not in str(data)
    assert "existing12345" not in str(data)
    # Unset keys
    assert masked["GEMINI_API_KEY"] == "(not set)"
    assert masked["XAI_API_KEY"] == "(not set)"


def test_save_keys_updates_only_provided_fields(client) -> None:
    c, tmp = client
    r = c.post(
        "/api/v1/settings/keys",
        json={
            "ANTHROPIC_API_KEY": "sk-ant-NEW-VALUE",
            "OPENAI_API_KEY": "",          # blank — preserve existing
            "GEMINI_API_KEY": "sk-gemini-NEW",
            "XAI_API_KEY": "",
        },
    )
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    reloaded = load_secrets(tmp / "secrets.env")
    assert reloaded["ANTHROPIC_API_KEY"] == "sk-ant-NEW-VALUE"
    assert reloaded["OPENAI_API_KEY"] == "sk-openai-existing12345"
    assert reloaded["GEMINI_API_KEY"] == "sk-gemini-NEW"
    assert "XAI_API_KEY" not in reloaded


def test_save_keys_sets_chmod_0600(client) -> None:
    c, tmp = client
    c.post("/api/v1/settings/keys", json={"ANTHROPIC_API_KEY": "x"})
    p = tmp / "secrets.env"
    assert p.exists()
    mode = os.stat(p).st_mode & 0o777
    assert mode == 0o600


def test_save_keys_takes_effect_immediately(client) -> None:
    """A subsequent /api/v1/settings request reflects the saved key in app state."""
    c, _ = client
    c.post("/api/v1/settings/keys", json={"GEMINI_API_KEY": "sk-gemini-abcdef12345"})
    masked = c.get("/api/v1/settings").json()["secrets_masked"]
    # 21 chars → "sk-gemi***2345"
    assert masked["GEMINI_API_KEY"] == "sk-gemi***2345"


def test_keys_response_never_leaks_plaintext(client) -> None:
    """JSON responses must never contain plaintext key bytes."""
    c, _ = client
    body_get = c.get("/api/v1/settings").text
    assert "existinganthropic" not in body_get
    assert "existing12345" not in body_get
    # POSTing also must not echo back plaintext.
    r = c.post("/api/v1/settings/keys", json={"ANTHROPIC_API_KEY": "secret-leaky-value-XYZ"})
    assert "secret-leaky-value-XYZ" not in r.text
    # And subsequent GETs return only the masked form.
    follow = c.get("/api/v1/settings").text
    assert "secret-leaky-value-XYZ" not in follow
