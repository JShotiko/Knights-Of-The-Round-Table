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
def client(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={
            "alpha": ModelConfig(name="alpha", provider="anthropic", enabled=True, default_in_council=True),
            "beta":  ModelConfig(name="beta",  provider="openai",    enabled=True, default_in_council=True),
        },
        council=CouncilDefaults(chair_model="alpha", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={})

    def fake_factory(model_name, secrets, pricing, settings_):
        return FakeProvider(name=model_name, scripted=[f"{model_name}-out"], delay=0.005)
    monkeypatch.setattr(runner, "build_provider", fake_factory)
    with TestClient(app) as c:
        yield c


def test_two_members_run_in_parallel_and_both_emit_tokens(client: TestClient) -> None:
    r = client.post("/api/v1/council/run",
        data={"query": "Q", "member": ["alpha", "beta"]},
        follow_redirects=False)
    sid = r.json()["session_id"]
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
    member_ids_with_tokens = {e["data"]["member_id"] for e in events if e["event"] == "token"}
    assert member_ids_with_tokens == {"m1", "m2"}
    finished_for = {e["data"]["member_id"] for e in events if e["event"] == "member_finished"}
    assert finished_for == {"m1", "m2"}
    assert events[-1]["event"] == "session_finished"


def test_session_detail_lists_both_members(client: TestClient) -> None:
    r = client.post("/api/v1/council/run",
        data={"query": "Q", "member": ["alpha", "beta"]},
        follow_redirects=False)
    sid = r.json()["session_id"]
    body = client.get(f"/api/v1/sessions/{sid}").json()
    models = set(body["member_id_to_model"].values())
    assert "alpha" in models
    assert "beta" in models


@pytest.fixture
def client_with_one_failing(tmp_path: Path, monkeypatch):
    """alpha succeeds, beta raises mid-stream — survivor's work must be preserved."""
    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={
            "alpha": ModelConfig(name="alpha", provider="anthropic", enabled=True),
            "beta":  ModelConfig(name="beta",  provider="openai",    enabled=True),
        },
        council=CouncilDefaults(chair_model="alpha", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={})

    class BoomProvider:
        name = "beta"
        family = "fake"
        supports_native_pdf = False
        supports_native_images = False
        async def stream(self, system, user_text, prepared, on_token):
            raise RuntimeError("beta boom")

    def fake_factory(model_name, secrets, pricing, settings_):
        if model_name == "beta":
            return BoomProvider()
        return FakeProvider(name=model_name, scripted=["alpha-out"], delay=0.0)

    monkeypatch.setattr(runner, "build_provider", fake_factory)
    with TestClient(app) as c:
        yield c, db


def test_partial_failure_at_round_zero_continues_with_survivor(
    client_with_one_failing,
) -> None:
    """Round-0 per-member tolerance: one provider crashing no longer fails the
    session. The survivor's opinion is persisted, the failed member gets a
    stub FirstOpinion (so the debate loop has something to read), and the
    session reaches a normal terminal state."""
    client, db = client_with_one_failing
    r = client.post("/api/v1/council/run",
        data={"query": "Q", "member": ["alpha", "beta"]},
        follow_redirects=False)
    sid = r.json()["session_id"]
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
                if current in ("session_finished", "session_failed"):
                    break
    finished_for = {e["data"]["member_id"] for e in events if e["event"] == "member_finished"}
    assert "m1" in finished_for and "m2" in finished_for
    # The failed member's member_finished payload carries the error message.
    m2_finished = next(
        e for e in events if e["event"] == "member_finished"
        and e["data"]["member_id"] == "m2"
    )
    assert "boom" in m2_finished["data"].get("error", "")
    # Survivor's opinion is persisted.
    ops = db.list_first_opinions(sid)
    by_member = {o.member_id: o for o in ops}
    assert by_member["m1"].real_model == "alpha"
    assert by_member["m1"].content   # non-empty
    # Failed member persisted as a stub whose content carries an error marker
    # (so the chair transcript shows the failure rather than empty silence).
    assert by_member["m2"].real_model == "beta"
    assert "provider error" in by_member["m2"].content
    assert "boom" in by_member["m2"].content
    # Session reaches a terminal state (not failed).
    s = db.get_session(sid)
    assert s.status != "failed"
    assert s.total_cost_usd >= 0.0


def test_round_zero_fails_when_all_members_error(tmp_path, monkeypatch):
    """When EVERY member crashes at round 0 there's no debate to run, so we
    do still emit session_failed."""
    db = Database(tmp_path / "t.db")
    db.init_schema()
    settings = Settings(
        models={
            "alpha": ModelConfig(name="alpha", provider="anthropic", enabled=True),
            "beta":  ModelConfig(name="beta",  provider="openai",    enabled=True),
        },
        council=CouncilDefaults(chair_model="alpha", max_rounds=0),
    )
    app = build_app(db=db, settings=settings, secrets={}, pricing={})

    class BoomProvider:
        def __init__(self, name): self.name, self.family = name, "fake"
        supports_native_pdf = False
        supports_native_images = False
        async def stream(self, system, user_text, prepared, on_token, **kw):
            raise RuntimeError(f"{self.name} boom")

    monkeypatch.setattr(runner, "build_provider",
        lambda name, secrets, pricing, settings_: BoomProvider(name))
    with TestClient(app) as client:
        r = client.post("/api/v1/council/run",
            data={"query": "Q", "member": ["alpha", "beta"]},
            follow_redirects=False)
        sid = r.json()["session_id"]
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
                    if current in ("session_finished", "session_failed"):
                        break
    assert events[-1]["event"] == "session_failed"
    assert "all members failed" in events[-1]["data"]["message"]
    assert db.get_session(sid).status == "failed"
