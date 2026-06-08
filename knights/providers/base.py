from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol, runtime_checkable, TYPE_CHECKING

if TYPE_CHECKING:
    from knights.files.passthrough import PreparedFile


@dataclass
class PreparedInput:
    text_chunks: list[str] = field(default_factory=list)
    images: list[tuple[bytes, str]] = field(default_factory=list)
    # ^ each entry is (bytes, mime_type). PDF page renders use ("...", "image/png");
    # uploaded images preserve their original mime (e.g., "image/jpeg").
    raw_files: list[Path] = field(default_factory=list)   # legacy, unused after Slice 5
    files: list["PreparedFile"] = field(default_factory=list)
    mode: str = "normalize"   # "normalize" | "native"


@dataclass
class ProviderResult:
    text: str
    tokens_in: int
    tokens_out: int
    cost_usd: float


@runtime_checkable
class Provider(Protocol):
    name: str
    family: str
    supports_native_pdf: bool
    supports_native_images: bool

    async def stream(
        self,
        system: str,
        user_text: str,
        prepared: PreparedInput,
        on_token: Callable[[str], None],
        temperature: float | None = None,
    ) -> ProviderResult: ...
