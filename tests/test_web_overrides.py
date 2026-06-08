"""Per-session overrides on POST /api/v1/council/run:
max_rounds_override, stagnation_threshold_override, stagnation_patience_override,
chair_model_override. Each empty/missing → fall back to global settings.council.*."""

import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web import runner
from tests.fakes.provider import FakeProvider


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True),
            "alt-chair": ModelConfig(name="alt-chair", provider="openai", enabled=True),
        },
        council=CouncilDefaults(chair_model="x", max_rounds=10, stagnation_threshold=0.92),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    monkeypatch.setattr(runner, "build_provider",
        lambda name, secrets, pricing, settings_: FakeProvider(name=name, scripted=["ok"]))
    return TestClient(app), db


def test_overrides_persisted_on_session(client) -> None:
    c, db = client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"],
        "max_rounds_override": "3",
        "stagnation_threshold_override": "0.85",
        "stagnation_patience_override": "2",
        "chair_model_override": "alt-chair",
    })
    assert r.status_code == 200, r.text
    sid = r.json()["session_id"]
    s = db.get_session(sid)
    assert s.max_rounds_override == 3
    assert s.stagnation_threshold_override == 0.85
    assert s.stagnation_patience_override == 2
    assert s.chair_model == "alt-chair"


def test_empty_overrides_fall_back_to_global(client) -> None:
    c, db = client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"],
    })
    assert r.status_code == 200
    sid = r.json()["session_id"]
    s = db.get_session(sid)
    assert s.max_rounds_override is None
    assert s.stagnation_threshold_override is None
    assert s.stagnation_patience_override is None
    # chair_model snapshots from global settings.
    assert s.chair_model == "x"


def test_non_integer_max_rounds_rejected(client) -> None:
    c, _ = client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"], "max_rounds_override": "lots",
    })
    assert r.status_code == 400
    assert "integer" in r.json()["detail"].lower()


def test_negative_max_rounds_rejected(client) -> None:
    c, _ = client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"], "max_rounds_override": "-1",
    })
    assert r.status_code == 400


def test_out_of_range_threshold_rejected(client) -> None:
    c, _ = client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"], "stagnation_threshold_override": "0.3",
    })
    assert r.status_code == 400


def test_zero_patience_rejected(client) -> None:
    c, _ = client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"], "stagnation_patience_override": "0",
    })
    assert r.status_code == 400


def test_patience_must_be_less_than_max_rounds(client) -> None:
    """User-requested validation: patience >= max_rounds means stagnation
    never triggers — pointless, so we reject at submit time."""
    c, _ = client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"],
        "max_rounds_override": "3",
        "stagnation_patience_override": "3",  # equals max → invalid
    })
    assert r.status_code == 400
    assert "less than max_rounds" in r.json()["detail"]


def test_patience_against_global_max(client) -> None:
    """If max_rounds_override is empty, patience is validated against the
    global settings.council.max_rounds (10 in this fixture)."""
    c, _ = client
    # Patience 10 vs global max 10 → invalid.
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"], "stagnation_patience_override": "10",
    })
    assert r.status_code == 400
    # Patience 5 vs global max 10 → ok.
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"], "stagnation_patience_override": "5",
    })
    assert r.status_code == 200


def test_unknown_chair_model_override_rejected(client) -> None:
    c, _ = client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"], "chair_model_override": "doesnt-exist",
    })
    assert r.status_code == 400


def test_session_detail_returns_overrides(client) -> None:
    c, _ = client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"],
        "max_rounds_override": "2",
        "stagnation_patience_override": "1",
    })
    sid = r.json()["session_id"]
    body = c.get(f"/api/v1/sessions/{sid}").json()
    assert body["session"]["max_rounds_override"] == 2
    assert body["session"]["stagnation_patience_override"] == 1
    assert body["session"]["stagnation_threshold_override"] is None


def test_rerun_carries_overrides_forward(client) -> None:
    """Rerun must reproduce the original's overrides — otherwise the rerun
    would use global settings, defeating the snapshot intent."""
    c, db = client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"],
        "max_rounds_override": "4",
        "stagnation_patience_override": "2",
        "stagnation_threshold_override": "0.88",
    })
    sid = r.json()["session_id"]
    # Mark the session as finished so rerun is allowed.
    db.set_session_status(sid, status="consensus", stop_reason="ok", total_cost_usd=0.0)
    r2 = c.post(f"/api/v1/sessions/{sid}/rerun")
    assert r2.status_code == 200, r2.text
    new_sid = r2.json()["session_id"]
    new = db.get_session(new_sid)
    assert new.max_rounds_override == 4
    assert new.stagnation_patience_override == 2
    assert new.stagnation_threshold_override == 0.88


# ---- vision_model_override ----

@pytest.fixture
def vision_client(tmp_path: Path, monkeypatch):
    """A client where one model is vision-capable so the override can resolve."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={
            "x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True),
            "llava": ModelConfig(
                name="llava", provider="ollama", enabled=True,
                supports_vision=True,
            ),
            "text-only": ModelConfig(
                name="text-only", provider="ollama", enabled=True,
                supports_vision=False,
            ),
        },
        council=CouncilDefaults(chair_model="x", max_rounds=10, stagnation_threshold=0.92),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    monkeypatch.setattr(runner, "build_provider",
        lambda name, secrets, pricing, settings_: FakeProvider(name=name, scripted=["ok"]))
    return TestClient(app), db


def test_vision_model_override_persisted_on_session(vision_client) -> None:
    c, db = vision_client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"],
        "vision_model_override": "llava",
    })
    assert r.status_code == 200, r.text
    sid = r.json()["session_id"]
    assert db.get_session(sid).vision_model_override == "llava"


def test_empty_vision_model_override_falls_back_to_global(vision_client) -> None:
    c, db = vision_client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"],
    })
    assert r.status_code == 200
    sid = r.json()["session_id"]
    assert db.get_session(sid).vision_model_override == ""


def test_unknown_vision_model_override_rejected(vision_client) -> None:
    c, _ = vision_client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"],
        "vision_model_override": "doesnt-exist",
    })
    assert r.status_code == 400


def test_non_vision_model_for_override_rejected(vision_client) -> None:
    """Picking a text-only model for the vision role is rejected at submit
    time — at runtime select_vision_model would silently skip it, which
    would surprise the user."""
    c, _ = vision_client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"],
        "vision_model_override": "text-only",
    })
    assert r.status_code == 400
    assert "supports_vision=true" in r.json()["detail"]


def test_session_detail_returns_vision_model_override(vision_client) -> None:
    c, _ = vision_client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"],
        "vision_model_override": "llava",
    })
    sid = r.json()["session_id"]
    body = c.get(f"/api/v1/sessions/{sid}").json()
    assert body["session"]["vision_model_override"] == "llava"


def test_rerun_carries_vision_model_override(vision_client) -> None:
    c, db = vision_client
    r = c.post("/api/v1/council/run", data={
        "query": "Q", "member": ["x"],
        "vision_model_override": "llava",
    })
    sid = r.json()["session_id"]
    db.set_session_status(sid, status="consensus", stop_reason="ok", total_cost_usd=0.0)
    r2 = c.post(f"/api/v1/sessions/{sid}/rerun")
    assert r2.status_code == 200
    new_sid = r2.json()["session_id"]
    assert db.get_session(new_sid).vision_model_override == "llava"
