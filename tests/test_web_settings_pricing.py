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
