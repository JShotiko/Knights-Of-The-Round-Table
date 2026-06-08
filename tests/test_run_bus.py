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
