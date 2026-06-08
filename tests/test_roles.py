import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from knights.storage.db import Database
from knights.storage.settings import Settings, ModelConfig, CouncilDefaults
from knights.web.app import build_app
from knights.web import runner


def test_role_text_skeptic() -> None:
    from knights.council.prompts import per_member_system_prompt
    out = per_member_system_prompt("BASE", role="skeptic",
                                   is_devils_advocate=False)
    assert "BASE" in out
    assert "skeptic" in out.lower()


def test_role_text_advocate() -> None:
    from knights.council.prompts import per_member_system_prompt
    out = per_member_system_prompt("BASE", role="advocate",
                                   is_devils_advocate=False)
    assert "BASE" in out
    assert "advocate" in out.lower()


def test_role_text_domain_expert() -> None:
    from knights.council.prompts import per_member_system_prompt
    out = per_member_system_prompt("BASE", role="domain-expert",
                                   is_devils_advocate=False)
    assert "BASE" in out
    assert "domain expert" in out.lower() or "specialized" in out.lower()


def test_role_text_default_no_change() -> None:
    from knights.council.prompts import per_member_system_prompt
    out = per_member_system_prompt("BASE", role="default",
                                   is_devils_advocate=False)
    assert out == "BASE"


def test_role_text_none_no_change() -> None:
    from knights.council.prompts import per_member_system_prompt
    out = per_member_system_prompt("BASE", role=None,
                                   is_devils_advocate=False)
    assert out == "BASE"


def test_role_text_unknown_role_no_change() -> None:
    """Unknown roles are silently no-ops at the prompt level (the route
    rejects unknown roles before they reach the orchestrator)."""
    from knights.council.prompts import per_member_system_prompt
    out = per_member_system_prompt("BASE", role="bogus",
                                   is_devils_advocate=False)
    assert out == "BASE"


def test_role_persisted_on_session(tmp_path: Path, monkeypatch) -> None:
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
            data={"query": "Q", "member": ["x"], "role_for_x": "skeptic"},
            follow_redirects=False,
        )
        sid = r.json()["session_id"]
    s = db.get_session(sid)
    # Roles are keyed by member_id (m1, m2, ...) so duplicate model entries
    # can carry different roles per slot.
    assert s.roles == {"m1": "skeptic"}


def test_default_role_not_persisted(tmp_path: Path, monkeypatch) -> None:
    """Members with role 'default' should NOT pollute session.roles."""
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
            data={"query": "Q", "member": ["x"], "role_for_x": "default"},
            follow_redirects=False,
        )
        sid = r.json()["session_id"]
    s = db.get_session(sid)
    assert s.roles == {}


def test_unknown_role_returns_400(tmp_path: Path, monkeypatch) -> None:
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
            data={"query": "Q", "member": ["x"], "role_for_x": "BAD"},
            follow_redirects=False,
        )
        assert r.status_code == 400
