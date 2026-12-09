from __future__ import annotations
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, get_args

# Where a price came from: the LiteLLM price list (replaceable by the next
# fetch), typed by the user (never overwritten), or a free local model.
PriceSource = Literal["litellm", "manual", "local"]
_SOURCES: frozenset[str] = frozenset(get_args(PriceSource))


@dataclass(frozen=True)
class ModelPrice:
    input_per_mtok: float
    output_per_mtok: float
    source: PriceSource = "litellm"
    # ISO-8601 UTC time the source last confirmed this price; None if never.
    updated_at: str | None = None


def load_pricing(path: Path) -> dict[str, ModelPrice]:
    if not path.exists():
        return {}
    data = tomllib.loads(path.read_text())
    return {
        name: ModelPrice(
            input_per_mtok=cfg["input_per_mtok"],
            output_per_mtok=cfg["output_per_mtok"],
            # Entries written before sources existed are replaceable seeds.
            source=cfg.get("source") if cfg.get("source") in _SOURCES else "litellm",
            updated_at=cfg.get("updated_at"),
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
        lines.append(f'source = "{p.source}"')
        if p.updated_at:
            lines.append(f'updated_at = "{_toml_escape(p.updated_at)}"')
        lines.append("")
    body = "\n".join(lines) + ("\n" if lines else "")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(body)
    os.replace(tmp, path)
