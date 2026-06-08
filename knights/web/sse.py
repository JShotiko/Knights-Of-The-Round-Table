from __future__ import annotations
import json
from typing import AsyncIterator
from knights.web.runner import RunBus


async def sse_stream(bus: RunBus) -> AsyncIterator[bytes]:
    async for evt in bus.drain():
        name = evt["event"]
        data = json.dumps(evt["data"])
        yield f"event: {name}\ndata: {data}\n\n".encode()
