import textwrap
from pathlib import Path
from knights.storage.pricing import ModelPrice, load_pricing, compute_cost, save_pricing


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


def test_legacy_pricing_entry_loads_as_auto(tmp_path: Path) -> None:
    p = tmp_path / "pricing.toml"
    p.write_text('["m"]\ninput_per_mtok = 1.0\noutput_per_mtok = 2.0\n')
    price = load_pricing(p)["m"]
    assert (price.source, price.updated_at) == ("litellm", None)


def test_pricing_round_trips_source_and_date(tmp_path: Path) -> None:
    p = tmp_path / "pricing.toml"
    save_pricing(p, {
        "a": ModelPrice(1.0, 2.0, "manual", "2026-12-09T10:00:00+00:00"),
        "b": ModelPrice(0.0, 0.0, "local", None),
    })
    loaded = load_pricing(p)
    assert loaded["a"] == ModelPrice(1.0, 2.0, "manual", "2026-12-09T10:00:00+00:00")
    assert loaded["b"] == ModelPrice(0.0, 0.0, "local", None)


def test_unknown_source_value_loads_as_auto(tmp_path: Path) -> None:
    p = tmp_path / "pricing.toml"
    p.write_text('["m"]\ninput_per_mtok = 1.0\noutput_per_mtok = 2.0\nsource = "bogus"\n')
    assert load_pricing(p)["m"].source == "litellm"
