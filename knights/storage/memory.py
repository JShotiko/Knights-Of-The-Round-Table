from __future__ import annotations
import os
from pathlib import Path


def load_memory(path: Path) -> str:
    """Return the memory.md contents, or empty string if file is missing.
    Permissive decoding (replace bad bytes) so a manually-edited file with
    odd bytes doesn't crash the runner."""
    if not path.exists():
        return ""
    return path.read_text(errors="replace")


def save_memory(path: Path, text: str) -> None:
    """Atomic write of memory text to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)
