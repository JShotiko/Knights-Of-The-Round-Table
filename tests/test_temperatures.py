import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.providers.base import ProviderResult
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web import runner


def test_temp_persisted_on_session(tmp_path: Path, monkeypatch) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True,
                                 default_in_council=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={},
                    data_dir=tmp_path)
    from tests.fakes.provider import FakeProvider
    monkeypatch.setattr(
        runner, "build_provider",
        lambda model_name, secrets, pricing, settings_:
            FakeProvider(name=model_name, scripted=["ok"]),
    )

    with TestClient(app) as c:
        r = c.post(
            "/api/v1/council/run",
            data={
                "query": "Q",
                "member": ["x"],
                "temp_for_x": "0.3",
                "role_for_x": "default",
            },
            follow_redirects=False,
        )
        sid = r.json()["session_id"]
    s = db.get_session(sid)
    # Temperatures are keyed by member_id so duplicate model slots can carry
    # different values.
    assert s.temperatures == {"m1": 0.3}


def test_blank_temp_not_persisted(tmp_path: Path, monkeypatch) -> None:
    """An empty temperature input is treated as 'use default'."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True,
                                 default_in_council=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={},
                    data_dir=tmp_path)
    from tests.fakes.provider import FakeProvider
    monkeypatch.setattr(
        runner, "build_provider",
        lambda model_name, secrets, pricing, settings_:
            FakeProvider(name=model_name, scripted=["ok"]),
    )

    with TestClient(app) as c:
        r = c.post(
            "/api/v1/council/run",
            data={
                "query": "Q",
                "member": ["x"],
                "temp_for_x": "",
                "role_for_x": "default",
            },
            follow_redirects=False,
        )
        sid = r.json()["session_id"]
    s = db.get_session(sid)
    assert s.temperatures == {}


def test_temp_out_of_range_rejected(tmp_path: Path, monkeypatch) -> None:
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True,
                                 default_in_council=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={},
                    data_dir=tmp_path)
    from tests.fakes.provider import FakeProvider
    monkeypatch.setattr(
        runner, "build_provider",
        lambda model_name, secrets, pricing, settings_:
            FakeProvider(name=model_name, scripted=["ok"]),
    )

    with TestClient(app) as c:
        for bad in ("3.0", "-1", "abc"):
            r = c.post(
                "/api/v1/council/run",
                data={
                    "query": "Q",
                    "member": ["x"],
                    "temp_for_x": bad,
                    "role_for_x": "default",
                },
                follow_redirects=False,
            )
            assert r.status_code == 400, f"temp={bad!r} should be rejected"


def test_temperature_passed_to_provider(tmp_path: Path, monkeypatch) -> None:
    """The runner should call provider.stream(...) with the per-member
    temperature kwarg."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True,
                                 default_in_council=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={},
                    data_dir=tmp_path)

    captured: list[float | None] = []

    class _P:
        name = "x"
        family = "fake"
        supports_native_pdf = False
        supports_native_images = False

        async def stream(self, system, user_text, prepared, on_token,
                         temperature=None):
            captured.append(temperature)
            on_token("ok")
            return ProviderResult(text="ok", tokens_in=1, tokens_out=1,
                                  cost_usd=0.0)

    monkeypatch.setattr(
        runner, "build_provider",
        lambda model_name, secrets, pricing, settings_: _P(),
    )

    with TestClient(app) as c:
        r = c.post(
            "/api/v1/council/run",
            data={
                "query": "Q",
                "member": ["x"],
                "temp_for_x": "0.7",
                "role_for_x": "default",
            },
            follow_redirects=False,
        )
        sid = r.json()["session_id"]
        with c.stream("GET", f"/api/council/{sid}/stream") as s:
            for line in s.iter_lines():
                if line.startswith("event:") and (
                    "session_finished" in line or "session_failed" in line
                ):
                    break

    assert any(t == 0.7 for t in captured), (
        f"Expected temperature=0.7 in {captured}"
    )


def test_no_temp_means_no_temperature_kwarg(
    tmp_path: Path, monkeypatch
) -> None:
    """When the user doesn't override the temperature, the runner should
    NOT pass `temperature=` to the provider — leave the SDK default in place."""
    db = Database(tmp_path / "t.db"); db.init_schema()
    settings = Settings(
        models={"x": ModelConfig(name="x", provider="anthropic", enabled=True,
                                 default_in_council=True)},
        council=CouncilDefaults(chair_model="x", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={},
                    data_dir=tmp_path)

    captured_kwargs: list[dict] = []

    class _P:
        name = "x"
        family = "fake"
        supports_native_pdf = False
        supports_native_images = False

        async def stream(self, system, user_text, prepared, on_token,
                         **kwargs):
            captured_kwargs.append(kwargs)
            on_token("ok")
            return ProviderResult(text="ok", tokens_in=1, tokens_out=1,
                                  cost_usd=0.0)

    monkeypatch.setattr(
        runner, "build_provider",
        lambda model_name, secrets, pricing, settings_: _P(),
    )

    with TestClient(app) as c:
        r = c.post(
            "/api/v1/council/run",
            data={"query": "Q", "member": ["x"]},
            follow_redirects=False,
        )
        sid = r.json()["session_id"]
        with c.stream("GET", f"/api/council/{sid}/stream") as s:
            for line in s.iter_lines():
                if line.startswith("event:") and (
                    "session_finished" in line or "session_failed" in line
                ):
                    break

    assert captured_kwargs, "provider.stream was never called"
    for kw in captured_kwargs:
        assert "temperature" not in kw, (
            f"Expected no temperature kwarg, got {kw}"
        )
