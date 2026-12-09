# Phase D — converted to JSON v1 endpoint.
import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.storage.pricing import ModelPrice, load_pricing
from knights.web.app import build_app


@pytest.fixture
def client_with_state(tmp_path: Path):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "a": ModelConfig(name="a", provider="anthropic", enabled=True),
            "b": ModelConfig(name="b", provider="openai",    enabled=True),
        },
        council=CouncilDefaults(chair_model="a"),
    )
    pricing = {
        "a": ModelPrice(input_per_mtok=15.0, output_per_mtok=75.0),
        # 'b' has no pricing yet
    }
    app = build_app(db=db, settings=settings, secrets={}, pricing=pricing, data_dir=tmp_path)
    return TestClient(app), tmp_path


def test_v1_settings_lists_pricing_rows(client_with_state) -> None:
    client, _ = client_with_state
    rows = client.get("/api/v1/settings").json()["pricing_rows"]
    by_name = {r["name"]: r for r in rows}
    assert by_name["a"]["input_per_mtok"] == 15.0
    assert by_name["a"]["output_per_mtok"] == 75.0
    # Missing pricing for 'b' defaults to 0.0
    assert by_name["b"]["input_per_mtok"] == 0.0
    assert by_name["b"]["output_per_mtok"] == 0.0


def test_save_pricing_persists_all_rows(client_with_state) -> None:
    client, tmp = client_with_state
    r = client.post(
        "/api/v1/settings/pricing",
        json={"pricing": [
            {"name": "a", "input_per_mtok": 10.5, "output_per_mtok": 50.0},
            {"name": "b", "input_per_mtok": 2.0,  "output_per_mtok": 8.0},
        ]},
    )
    assert r.status_code == 200
    reloaded = load_pricing(tmp / "pricing.toml")
    assert reloaded["a"].input_per_mtok == 10.5
    assert reloaded["a"].output_per_mtok == 50.0
    assert reloaded["b"].input_per_mtok == 2.0
    assert reloaded["b"].output_per_mtok == 8.0


def test_save_pricing_rejects_negative(client_with_state) -> None:
    client, _ = client_with_state
    r = client.post(
        "/api/v1/settings/pricing",
        json={"pricing": [{"name": "a", "input_per_mtok": -1.0, "output_per_mtok": 5.0}]},
    )
    assert r.status_code == 400


def test_save_pricing_bad_shape_rejected(client_with_state) -> None:
    client, _ = client_with_state
    # Missing required fields
    r = client.post(
        "/api/v1/settings/pricing",
        json={"pricing": [{"name": "a"}]},
    )
    assert r.status_code == 400


def test_save_pricing_takes_effect_immediately(client_with_state) -> None:
    client, _ = client_with_state
    client.post(
        "/api/v1/settings/pricing",
        json={"pricing": [
            {"name": "a", "input_per_mtok": 99.99, "output_per_mtok": 100.0},
            {"name": "b", "input_per_mtok": 1.0,   "output_per_mtok": 2.0},
        ]},
    )
    rows = client.get("/api/v1/settings").json()["pricing_rows"]
    by_name = {r["name"]: r for r in rows}
    assert by_name["a"]["input_per_mtok"] == 99.99
    assert by_name["a"]["output_per_mtok"] == 100.0


def test_pricing_with_no_models(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(models={}, council=CouncilDefaults())
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    client = TestClient(app)
    rows = client.get("/api/v1/settings").json()["pricing_rows"]
    assert rows == []


# ---------------------------------------------------------------- automatic pricing
import time
from unittest.mock import AsyncMock

from knights.storage.settings import PricingConfig, load_settings
from tests.test_pricing_sync import LIST


def _auto_client(tmp_path: Path, *, pricing=None, fetch=None, price_sync=False):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "gemini-2.5-flash": ModelConfig(name="gemini-2.5-flash", provider="google", enabled=True),
            "b": ModelConfig(name="b", provider="anthropic", enabled=True),
            "qwen3:8b": ModelConfig(name="qwen3:8b", provider="ollama", enabled=True),
        },
        council=CouncilDefaults(chair_model="b"),
        pricing=PricingConfig(source_url="https://x.test/p.json"),
    )
    fetch = fetch or AsyncMock(return_value=LIST)
    app = build_app(db=db, settings=settings, secrets={}, pricing=dict(pricing or {}),
                    data_dir=tmp_path, price_fetcher=fetch, price_sync=price_sync)
    return app, fetch


def test_refresh_endpoint_prices_models(tmp_path: Path) -> None:
    app, _ = _auto_client(tmp_path)
    client = TestClient(app)
    body = client.post("/api/v1/settings/pricing/refresh").json()
    assert body["changed"] == ["gemini-2.5-flash", "qwen3:8b"]
    rows = {r["name"]: r for r in client.get("/api/v1/settings").json()["pricing_rows"]}
    assert rows["gemini-2.5-flash"]["input_per_mtok"] == pytest.approx(0.3)
    assert (rows["gemini-2.5-flash"]["source"], rows["gemini-2.5-flash"]["known"]) == ("litellm", True)
    assert rows["gemini-2.5-flash"]["updated_at"] == body["pricing_status"]["last_success_at"]


def test_local_model_reads_local_before_any_fetch(tmp_path: Path) -> None:
    app, _ = _auto_client(tmp_path)
    rows = {r["name"]: r for r in TestClient(app).get("/api/v1/settings").json()["pricing_rows"]}
    assert (rows["qwen3:8b"]["source"], rows["qwen3:8b"]["known"]) == ("local", True)


def test_save_marks_posted_rows_manual_and_keeps_others(tmp_path: Path) -> None:
    app, _ = _auto_client(tmp_path, pricing={
        "gemini-2.5-flash": ModelPrice(0.3, 2.5), "b": ModelPrice(5.0, 25.0),
    })
    client = TestClient(app)
    r = client.post("/api/v1/settings/pricing", json={"pricing": [
        {"name": "b", "input_per_mtok": 1, "output_per_mtok": 2},
    ]})
    assert r.status_code == 200
    p = load_pricing(tmp_path / "pricing.toml")
    assert (p["b"].input_per_mtok, p["b"].source) == (1.0, "manual")
    assert p["gemini-2.5-flash"] == ModelPrice(0.3, 2.5, "litellm", None)


def test_reset_returns_row_to_auto(tmp_path: Path) -> None:
    app, _ = _auto_client(tmp_path, pricing={"b": ModelPrice(1.0, 2.0, "manual", "2026-12-03T00:00:00+00:00")})
    client = TestClient(app)
    client.post("/api/v1/settings/pricing", json={"pricing": [], "reset": ["b"]})
    price = load_pricing(tmp_path / "pricing.toml")["b"]
    assert price.source == "litellm"
    # The list never confirmed the typed price: it must not read "auto · 3 Dec".
    assert price.updated_at is None


def test_zero_placeholder_row_reads_unknown(tmp_path: Path) -> None:
    """The old Pricing tab saved $0/$0 for unpriced models; that is not a price."""
    app, _ = _auto_client(tmp_path, pricing={"b": ModelPrice(0.0, 0.0, "litellm", None)})
    client = TestClient(app)
    data = client.get("/api/v1/settings").json()
    row = {r["name"]: r for r in data["pricing_rows"]}["b"]
    assert row["known"] is False
    assert "b" in data["pricing_status"]["unknown_models"]


def test_settings_and_spend_report_unknown_models(tmp_path: Path) -> None:
    app, _ = _auto_client(tmp_path, pricing={"gemini-2.5-flash": ModelPrice(0.3, 2.5)})
    client = TestClient(app)
    status = client.get("/api/v1/settings").json()["pricing_status"]
    assert status["unknown_models"] == ["b"]
    assert status["auto_update"] is True
    assert client.get("/api/v1/spend").json()["unknown_models"] == ["b"]


def test_auto_update_switch_persists(tmp_path: Path) -> None:
    app, _ = _auto_client(tmp_path)
    r = TestClient(app).post("/api/v1/settings/pricing/auto-update", json={"enabled": False})
    assert r.status_code == 200
    assert load_settings(tmp_path / "settings.toml").pricing.auto_update is False


def test_auto_update_switch_rejects_non_bool(tmp_path: Path) -> None:
    app, _ = _auto_client(tmp_path)
    r = TestClient(app).post("/api/v1/settings/pricing/auto-update", json={"enabled": "yes"})
    assert r.status_code == 400


def test_app_without_price_sync_never_fetches(tmp_path: Path) -> None:
    fetch = AsyncMock(side_effect=AssertionError("network"))
    app, _ = _auto_client(tmp_path, fetch=fetch)
    with TestClient(app) as c:
        c.post("/api/v1/settings/models", json={"name": "z", "provider": "anthropic"})
        c.post("/api/v1/settings/pricing", json={"pricing": [], "reset": ["b"]})
    fetch.assert_not_called()


def test_price_sync_refreshes_at_startup(tmp_path: Path) -> None:
    app, fetch = _auto_client(tmp_path, price_sync=True)
    with TestClient(app):
        deadline = time.monotonic() + 2
        while fetch.await_count == 0 and time.monotonic() < deadline:
            time.sleep(0.02)
    assert fetch.await_count == 1
    assert load_pricing(tmp_path / "pricing.toml")["gemini-2.5-flash"].source == "litellm"
