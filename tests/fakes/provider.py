from __future__ import annotations
import asyncio
from typing import Callable
from knights.providers.base import PreparedInput, ProviderResult


class FakeProvider:
    family = "fake"
    supports_native_pdf = False
    supports_native_images = False

    def __init__(self, name: str, scripted: list[str], delay: float = 0.0,
                 cost_usd: float = 0.0) -> None:
        self.name = name
        self._scripted = scripted
        self._delay = delay
        self._cost = cost_usd

    async def stream(
        self,
        system: str,
        user_text: str,
        prepared: PreparedInput,
        on_token: Callable[[str], None],
        temperature: float | None = None,
    ) -> ProviderResult:
        for chunk in self._scripted:
            if self._delay:
                await asyncio.sleep(self._delay)
            on_token(chunk)
        text = "".join(self._scripted)
        return ProviderResult(
            text=text,
            tokens_in=max(1, len(user_text.split())),
            tokens_out=max(1, len(text.split())),
            cost_usd=self._cost,
        )
