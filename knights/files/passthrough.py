from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path


@dataclass
class PreparedFile:
    """An uploaded file ready to be sent to a provider in native mode."""
    name: str           # sanitized filename (also used as on-disk filename)
    original_name: str  # filename as uploaded (may contain unsafe chars)
    mime: str           # e.g. "image/png", "application/pdf", "text/plain"
    data: bytes


def load_native(path: Path, original_name: str, mime: str) -> PreparedFile:
    """Read the file's bytes from disk and wrap as PreparedFile."""
    return PreparedFile(
        name=path.name,
        original_name=original_name,
        mime=mime,
        data=path.read_bytes(),
    )
