from __future__ import annotations
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ModelPrice:
    input_per_mtok: float
    output_per_mtok: float


def load_pricing(path: Path) -> dict[str, ModelPrice]:
    if not path.exists():
        return {}
    data = tomllib.loads(path.read_text())
    return {
        name: ModelPrice(
            input_per_mtok=cfg["input_per_mtok"],
            output_per_mtok=cfg["output_per_mtok"],
        )
        for name, cfg in data.items()
    }


def compute_cost(
    pricing: dict[str, ModelPrice],
    model: str,
    tokens_in: int,
    tokens_out: int,
) -> float:
    p = pricing.get(model)
    if p is None:
        return 0.0
    return (
        tokens_in / 1_000_000 * p.input_per_mtok
        + tokens_out / 1_000_000 * p.output_per_mtok
    )


def save_pricing(path: Path, pricing: dict[str, ModelPrice]) -> None:
    """Atomic write of pricing TOML with quoted section keys. Defensively
    escapes backslashes/quotes/newlines in model names."""
    from knights.storage.settings import _toml_escape
    lines: list[str] = []
    for name, p in pricing.items():
        lines.append(f'["{_toml_escape(name)}"]')
        lines.append(f"input_per_mtok = {p.input_per_mtok}")
        lines.append(f"output_per_mtok = {p.output_per_mtok}")
        lines.append("")
    body = "\n".join(lines) + ("\n" if lines else "")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(body)
    os.replace(tmp, path)
