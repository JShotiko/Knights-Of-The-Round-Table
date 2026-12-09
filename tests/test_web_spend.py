import pytest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database, Session, FirstOpinion
from knights.storage.settings import (
    Settings, ModelConfig, CouncilDefaults, save_settings, load_settings,
)
from knights.web.app import build_app


@pytest.fixture
def tmp_db(tmp_path: Path):
    db = Database(tmp_path / "t.db"); db.init_schema()
    return db, tmp_path


def _make_session(db: Database, *, cost: float, created_at: str | None = None) -> str:
    """Seed a session whose spend reflects the per-row tables (which is what
    spend_since now reads), so the test exercises the production rollup path."""
    s = Session.new(query="Q", enabled_members=["x"])
    if created_at is not None:
        s.created_at = created_at
    db.create_session(s)
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="x",
        content="answer", tokens_in=10, tokens_out=5, cost_usd=cost,
    ))
    db.set_session_status(s.id, status="consensus", stop_reason="ok", total_cost_usd=cost)
    return s.id


def test_spend_endpoint_returns_today_and_month(tmp_db) -> None:
    db, tmp = tmp_db
    # Two sessions today + one yesterday
    now = datetime.now(timezone.utc)
    yesterday = (now - timedelta(days=2)).isoformat()
    _make_session(db, cost=0.05)               # today
    _make_session(db, cost=0.10)               # today
    _make_session(db, cost=2.00, created_at=yesterday)  # not today

    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp)
    c = TestClient(app)
    body = c.get("/api/v1/spend").json()
    assert body["today_usd"] == pytest.approx(0.15)
    # Yesterday's $2.00 may or may not be in the same month depending on day-of-month;
    # today's $0.15 is always in the current month.
    assert body["this_month_usd"] >= 0.15 - 1e-6


def test_spend_caps_default_to_zero(tmp_db) -> None:
    db, tmp = tmp_db
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp)
    body = TestClient(app).get("/api/v1/spend").json()
    assert body["daily_budget_usd"] == 0.0
    assert body["monthly_budget_usd"] == 0.0


def test_council_run_rejects_when_daily_cap_exceeded(tmp_db) -> None:
    db, tmp = tmp_db
    _make_session(db, cost=5.0)  # today
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="x", daily_budget_usd=1.0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp)
    r = TestClient(app).post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
    )
    assert r.status_code == 402
    assert "Daily" in r.json()["detail"]


def test_council_run_rejects_when_monthly_cap_exceeded(tmp_db) -> None:
    db, tmp = tmp_db
    _make_session(db, cost=50.0)  # today, also this month
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="x", monthly_budget_usd=10.0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp)
    r = TestClient(app).post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
    )
    assert r.status_code == 402
    assert "Monthly" in r.json()["detail"]


def test_spend_includes_inflight_session_costs(tmp_db) -> None:
    """A still-running session whose set_session_status hasn't fired must
    still count toward today's cap — otherwise a long run could blow past
    the daily budget."""
    db, tmp = tmp_db
    s = Session.new(query="Q", enabled_members=["x"]); db.create_session(s)
    # Mid-flight: a first opinion landed, but session.total_cost_usd is still 0
    # (set_session_status only fires at finalize).
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="x",
        content="part", tokens_in=100, tokens_out=50, cost_usd=0.42,
    ))
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp)
    body = TestClient(app).get("/api/v1/spend").json()
    assert body["today_usd"] == pytest.approx(0.42)


def test_council_run_passes_when_under_cap(tmp_db, monkeypatch) -> None:
    """daily_budget_usd > today's spend → run is allowed (returns 200, even
    though the runner won't actually be exercised here without a fake provider)."""
    db, tmp = tmp_db
    _make_session(db, cost=0.10)
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True, default_in_council=True)},
        council=CouncilDefaults(chair_model="x", daily_budget_usd=10.0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp)
    from knights.web import runner
    from tests.fakes.provider import FakeProvider
    # monkeypatch reverts the assignment after this test, preventing leak into
    # other tests (the prior version mutated the module attribute directly).
    monkeypatch.setattr(
        runner, "build_provider",
        lambda model_name, secrets, pricing, settings_: FakeProvider(name=model_name, scripted=["ok"]),
    )
    r = TestClient(app).post(
        "/api/v1/council/run",
        data={"query": "Q", "member": ["x"]},
    )
    assert r.status_code == 200
    assert "session_id" in r.json()


def test_settings_round_trip_with_budgets(tmp_path: Path) -> None:
    s = Settings(
        models={},
        council=CouncilDefaults(daily_budget_usd=2.5, monthly_budget_usd=50.0),
    )
    p = tmp_path / "settings.toml"
    save_settings(p, s)
    loaded = load_settings(p)
    assert loaded.council.daily_budget_usd == 2.5
    assert loaded.council.monthly_budget_usd == 50.0


def test_council_save_persists_budgets(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    r = TestClient(app).post(
        "/api/v1/settings/council",
        json={
            "max_rounds": 5,
            "stagnation_threshold": 0.9,
            "chair_model": "x",
            "default_normalize_mode": "normalize",
            "daily_budget_usd": 3.5,
            "monthly_budget_usd": 80.0,
        },
    )
    assert r.status_code == 200
    reloaded = load_settings(tmp_path / "settings.toml")
    assert reloaded.council.daily_budget_usd == 3.5
    assert reloaded.council.monthly_budget_usd == 80.0


def test_local_period_starts_utc_handles_non_utc_tz() -> None:
    """Regression: the bug was that local-tz ISO ("2026-05-06T00:00:00+04:00")
    was string-compared against UTC ISO ("2026-05-05T22:00:00+00:00"), which
    excluded rows whose UTC date prefix was "yesterday" but whose moment-in-time
    was within today's local window.

    For UTC+4 at 02:00 local on 2026-05-06, today's local-midnight is
    2026-05-06T00:00:00+04:00 which is 2026-05-05T20:00:00+00:00 in UTC. A
    row created at 2026-05-05T22:00:00+00:00 must be INCLUDED.
    """
    from datetime import datetime, timezone, timedelta
    from knights.web.app import _local_period_starts_utc

    plus4 = timezone(timedelta(hours=4))
    fake_now = datetime(2026, 5, 6, 2, 0, 0, tzinfo=plus4)
    day_start, month_start = _local_period_starts_utc(now_local=fake_now)
    assert day_start == "2026-05-05T20:00:00+00:00"   # local midnight in UTC
    assert month_start == "2026-04-30T20:00:00+00:00"  # local 2026-05-01 00:00 UTC+4

    # A row created at 2026-05-05T22:00:00+00:00 (i.e. 02:00 May 6 UTC+4)
    # is lexicographically less than "2026-05-06"... but greater than
    # day_start. The string compare done by SQL is correct now.
    row_ts = "2026-05-05T22:00:00+00:00"
    assert row_ts >= day_start


def test_spend_includes_recent_row_smoke(tmp_path: Path) -> None:
    """Smoke test: a row created 30 minutes ago must count toward today.
    The real cross-tz unit test for the local-midnight conversion lives in
    `test_local_period_starts_utc_handles_non_utc_tz` above — this end-to-end
    variant just confirms the wiring isn't broken."""
    from datetime import datetime, timezone, timedelta
    db = Database(tmp_path / "t.db"); db.init_schema()
    # Seed a session 30 min ago (always within today's local window unless the
    # test is run within 30 min of local midnight — acceptable risk).
    s = Session.new(query="Q", enabled_members=["x"])
    s.created_at = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    db.create_session(s)
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="x",
        content="op", tokens_in=10, tokens_out=5, cost_usd=0.07,
    ))
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    body = TestClient(app).get("/api/v1/spend").json()
    assert body["today_usd"] == pytest.approx(0.07)


def test_per_model_breakdown_includes_round_contributions(tmp_db) -> None:
    """Per-model spend used to silently omit round-contribution costs (the bulk
    of any debate). With real_model now persisted on the row, the breakdown
    should include them."""
    from knights.storage.db import RoundContribution
    db, tmp = tmp_db
    s = Session.new(query="Q", enabled_members=["alpha"]); db.create_session(s)
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="alpha",
        content="op", tokens_in=10, tokens_out=5, cost_usd=0.10,
    ))
    db.save_round_contribution(RoundContribution(
        session_id=s.id, round_index=1, member_id="m1", real_model="alpha",
        label_this_round="A", position="p", agree_with_consensus=False,
        dissent_reason="", confidence=5, citations=[], full_content="x",
        tokens_in=10, tokens_out=5, cost_usd=0.50,
    ))
    settings = Settings(
        models={"alpha": ModelConfig(name="alpha", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="alpha"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp)
    body = TestClient(app).get("/api/v1/spend").json()
    assert body["per_model_today"]["alpha"] == pytest.approx(0.60)


def test_rerun_respects_spend_cap(tmp_db) -> None:
    """Rerun used to bypass the spend pre-flight; now it must enforce it."""
    db, tmp = tmp_db
    s = Session.new(query="Q", enabled_members=["x"]); db.create_session(s)
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="x",
        content="prior", tokens_in=10, tokens_out=5, cost_usd=2.0,
    ))
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x", daily_budget_usd=1.0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp)
    r = TestClient(app).post(f"/api/v1/sessions/{s.id}/rerun")
    assert r.status_code == 402


def test_council_save_rejects_negative_budgets(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True)},
        council=CouncilDefaults(chair_model="x"),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={}, data_dir=tmp_path)
    r = TestClient(app).post(
        "/api/v1/settings/council",
        json={
            "max_rounds": 5,
            "stagnation_threshold": 0.9,
            "chair_model": "x",
            "default_normalize_mode": "normalize",
            "daily_budget_usd": -1.0,
            "monthly_budget_usd": 0.0,
        },
    )
    assert r.status_code == 400


def test_image_descriptions_count_toward_spend(tmp_db) -> None:
    """Vision pre-pass calls are billed, so the caps and totals must see them."""
    db, _ = tmp_db
    s = Session.new(query="Q", enabled_members=["alpha"]); db.create_session(s)
    db.save_first_opinion(FirstOpinion(
        session_id=s.id, member_id="m1", real_model="alpha",
        content="op", tokens_in=10, tokens_out=5, cost_usd=0.10,
    ))
    db.save_vision_summary(
        session_id=s.id, source="upload:a.png", summary="a cat",
        real_model="eye", tokens_in=100, tokens_out=20, cost_usd=0.03,
    )
    since = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    assert db.spend_since(since) == pytest.approx(0.13)
    assert db.spend_per_model_since(since) == pytest.approx({"alpha": 0.10, "eye": 0.03})
    assert db.session_spend(s.id) == pytest.approx(0.13)
