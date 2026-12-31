"""A5 market-config tests. All data is SYNTHETIC.

Independent expectations: the synthetic_demo preset keeps the pre-A5
demonstration multiplier 1.9 (labelled SYNTHETIC demo, not evidence);
the evidence preset has no multiplier and reference prices of
3 x assessed rate must produce reference totals of exactly
3 x assessed_rate_per_m2 x area for every plot.
"""

from __future__ import annotations

import csv

import pytest
import yaml

from khusibu_abm.loader import load_inputs
from khusibu_abm.market_config import default_market_config_path, load_market_config
from khusibu_abm.model import LandMarket, MarketScenario, bargain, simulate
from khusibu_abm.synthetic import write_synthetic_dataset


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    folder = tmp_path_factory.mktemp("a5_synthetic")
    write_synthetic_dataset(folder, seed=42)
    return folder, load_inputs(folder)


def test_every_config_number_has_a_source():
    raw = yaml.safe_load(default_market_config_path().read_text(encoding="utf-8"))
    for section in ("synthetic_demo", "evidence", "scenario_defaults"):
        assert section in raw, section
        for name, spec in raw[section].items():
            assert isinstance(spec, dict), (section, name)
            assert "value" in spec and "source" in spec and str(spec["source"]).strip(), (
                section, name)
    # The evidence preset must not carry the old fixed price multiplier.
    assert "assessed_multiplier" not in raw["evidence"]
    assert raw["synthetic_demo"]["assessed_multiplier"]["value"] == pytest.approx(1.9)


def test_preset_loading(synth):
    demo = load_market_config(preset="synthetic_demo")
    assert demo.assessed_multiplier == pytest.approx(1.9)
    assert demo.preset == "synthetic_demo"
    assert all(demo.sources.values())
    evidence = load_market_config(preset="evidence")
    assert evidence.assessed_multiplier is None
    assert evidence.preset == "evidence"
    assert all(evidence.sources.values())
    with pytest.raises(ValueError):
        load_market_config(preset="no_such_preset")


def test_evidence_preset_requires_and_uses_reference_prices(synth):
    _, dataset = synth
    rates = (
        dataset.assessed_rates.sort_values("rate_year")
        .groupby("plot_id")["assessed_rate_npr_per_m2"].last()
    )
    scenario = MarketScenario(85.314, 27.735, bonus=0.0)
    with pytest.raises(ValueError, match="reference"):
        LandMarket(dataset, scenario, 7, preset="evidence")

    refs = {pid: float(rate) * 3.0 for pid, rate in rates.items()}
    model = LandMarket(dataset, scenario, 7, preset="evidence", reference_prices=refs)
    expected = {}
    areas = dataset.transactions.groupby("plot_id")["area_m2"].median()
    for pid in rates.index:
        expected[pid] = refs[pid] * float(areas[pid])
    for seller, pid in zip(model.sellers, [s.plot_id for s in model.sellers]):
        assert seller.reference == pytest.approx(expected[pid])
    table = simulate(dataset, scenario, 7, preset="evidence", reference_prices=refs)
    assert table["sold"].any()


def test_demo_preset_keeps_old_multiplier_behaviour(synth):
    _, dataset = synth
    rates = (
        dataset.assessed_rates.sort_values("rate_year")
        .groupby("plot_id")["assessed_rate_npr_per_m2"].last()
    )
    areas = dataset.transactions.groupby("plot_id")["area_m2"].median()
    model = LandMarket(dataset, MarketScenario(85.314, 27.735, bonus=0.0), 7)
    for seller in model.sellers:
        pid = seller.plot_id
        assert seller.reference == pytest.approx(
            float(rates[pid]) * float(areas[pid]) * 1.9)


def test_plot_without_transaction_or_rate_uses_fallbacks(synth, tmp_path):
    folder, _ = synth
    target = tmp_path / "sparse"
    import shutil

    shutil.copytree(folder, target)
    victim = "SYN-KH-001"

    def drop_plot(path, key):
        rows = list(csv.reader(path.open(newline="", encoding="utf-8")))
        kept = [rows[0]] + [r for r in rows[1:] if r[0] != key]
        with path.open("w", newline="", encoding="utf-8") as fh:
            csv.writer(fh, lineterminator="\n").writerows(kept)

    drop_plot(target / "transactions.csv", victim)
    drop_plot(target / "assessed_rates.csv", victim)
    dataset = load_inputs(target)
    model = LandMarket(
        dataset, MarketScenario(85.314, 27.735, bonus=0.0), 3,
        preset="evidence",
        reference_prices={pid: 100_000.0 for pid in rates_ids(dataset)},
    )
    # Polygon area fallback and block-median rate zone are recorded.
    assert model.area_sources[victim] == "polygon area"
    assert "block median" in model.rate_sources[victim]
    seller = next(s for s in model.sellers if s.plot_id == victim)
    assert seller.area > 0
    assert seller.reference == pytest.approx(100_000.0 * seller.area)


def rates_ids(dataset):
    return [p.plot_id for p in dataset.plots]


def test_bargain_rounds_are_configurable():
    # Hand check with one round: cap 100, reservation 90, quote 100.
    # offer = 92, ask = 108; one concession step: offer 96.4, ask 98.1,
    # still offer < ask, so no sale within 1 round.
    assert bargain(100, 90, 100, rounds=1) is None
    price = bargain(120, 100, 110)
    assert price is not None and 100 <= price <= 120
