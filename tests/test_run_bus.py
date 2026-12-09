import asyncio
import pytest
from knights.web.runner import RunBus


@pytest.mark.asyncio
async def test_drain_yields_events_in_order_and_terminates_on_sentinel() -> None:
    bus = RunBus()
    await bus.push({"event": "a", "data": {}})
    await bus.push({"event": "b", "data": {}})
    bus.close()
    received: list[dict] = []
    async for evt in bus.drain():
        received.append(evt)
    assert [e["event"] for e in received] == ["a", "b"]


@pytest.mark.asyncio
async def test_drain_blocks_until_close() -> None:
    bus = RunBus()

    async def producer() -> None:
        await asyncio.sleep(0.01)
        await bus.push({"event": "x", "data": {}})
        bus.close()

    received: list[dict] = []

    async def consumer() -> None:
        async for evt in bus.drain():
            received.append(evt)

    await asyncio.gather(producer(), consumer())
    assert [e["event"] for e in received] == ["x"]


@pytest.mark.asyncio
async def test_bus_is_cleaned_up_after_session(monkeypatch) -> None:
    from knights.web import runner
    monkeypatch.setattr(runner, "_BUS_GRACE_SECONDS", 0)
    bus = runner.register_bus("session-A")
    assert runner.get_bus("session-A") is bus
    await runner.cleanup_bus_after("session-A")
    assert runner.get_bus("session-A") is None


@pytest.mark.asyncio
async def test_every_viewer_gets_every_event() -> None:
    """Two tabs used to split one queue between them."""
    bus = RunBus()
    seen: dict[str, list[str]] = {"tab1": [], "tab2": []}

    async def viewer(name: str) -> None:
        async for evt in bus.drain():
            seen[name].append(evt["event"])

    tasks = [asyncio.create_task(viewer(n)) for n in seen]
    await asyncio.sleep(0)  # let both subscribe
    for name in ("token", "token", "round_finished"):
        await bus.push({"event": name, "data": {}})
    bus.close()
    await asyncio.gather(*tasks)
    assert seen["tab1"] == seen["tab2"] == ["token", "token", "round_finished"]


@pytest.mark.asyncio
async def test_late_viewer_replays_from_latest_round_finished() -> None:
    bus = RunBus()
    for evt in ({"event": "round_finished", "data": {"round": 0}},
                {"event": "token", "data": {"round": 1}},
                {"event": "round_finished", "data": {"round": 1}},
                {"event": "token", "data": {"round": 2}}):
        await bus.push(evt)
    bus.close()
    replay = [evt async for evt in bus.drain()]
    assert replay == [{"event": "round_finished", "data": {"round": 1}},
                      {"event": "token", "data": {"round": 2}}]
