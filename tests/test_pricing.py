import textwrap
from pathlib import Path
from knights.storage.pricing import load_pricing, compute_cost


def test_load_pricing_and_compute(tmp_path: Path) -> None:
    p = tmp_path / "pricing.toml"
    p.write_text(textwrap.dedent("""
        ["claude-opus-4-7"]
        input_per_mtok = 15.0
        output_per_mtok = 75.0
    """))
    pricing = load_pricing(p)
    cost = compute_cost(pricing, "claude-opus-4-7", tokens_in=1_000_000, tokens_out=1_000_000)
    assert cost == 90.0


def test_compute_cost_unknown_model_returns_zero(tmp_path: Path) -> None:
    pricing = load_pricing(tmp_path / "missing.toml")
    assert compute_cost(pricing, "nonexistent", 100, 100) == 0.0
