"""Checks for numeric SYNTHETIC personas."""
import json
from pathlib import Path

import pandas as pd
import pytest

from khusibu_abm.loader import load_inputs
from khusibu_abm.model import LandMarket, MarketScenario, bargain, simulate
from khusibu_abm.persona_experiment import run
from khusibu_abm.synthetic import write_synthetic_dataset

ROOT = Path(__file__).resolve().parents[1]
PERSONAS = ROOT / "data/khusibu/synthetic/personas.json"


@pytest.fixture(scope="module")
def inputs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("synthetic_personas")
    generated = write_synthetic_dataset(folder)
    (folder / "personas.json").write_bytes(PERSONAS.read_bytes())
    return load_inputs(folder), generated["manifest"]["open_space_site_lonlat"]


def test_profiles_are_numeric_and_labelled():
    profiles = json.loads(PERSONAS.read_text(encoding="utf-8"))
    assert profiles["label"] == "SYNTHETIC"
    assert len(profiles["buyers"]) == len(profiles["sellers"]) == 6
    for role in ("buyers", "sellers"):
        for values in profiles[role].values():
            assert all(type(v) in (int, float) for v in values.values())
            assert 0 <= values["urgency"] <= 1


def test_personas_are_seeded_and_apply_limits(inputs):
    data, site = inputs
    config = MarketScenario(*site, personas=True, listing_rate=.25, price_learning=True)
    first = LandMarket(data, config, 1000)
    second = LandMarket(data, config, 1000)
    assert [b.budget for b in first.buyers] == [b.budget for b in second.buyers]
    assert len(set(b.budget for b in first.buyers)) == 6
    assert len(set(s.urgency for s in first.sellers)) == 6
    assert first.listed.sum() == 50
    pd.testing.assert_frame_equal(simulate(data, config, 1000), simulate(data, config, 1000))


def test_personas_off_preserves_default(inputs):
    data, site = inputs
    pd.testing.assert_frame_equal(
        simulate(data, MarketScenario(*site), 1000),
        simulate(data, MarketScenario(*site, personas=False), 1000))
    assert bargain(90, 100, 100, .9, .9) is None
    price = bargain(120, 100, 110, .9, .9)
    assert 100 <= price <= 120


def test_bad_persona_values_rejected(inputs, tmp_path):
    data, site = inputs
    profiles = json.loads(PERSONAS.read_text(encoding="utf-8"))
    profiles["buyers"][next(iter(profiles["buyers"]))]["budget_npr"] = "invented"
    (tmp_path / "personas.json").write_text(json.dumps(profiles), encoding="utf-8")
    from dataclasses import replace
    with pytest.raises(ValueError, match="finite numbers"):
        LandMarket(replace(data, source_dir=tmp_path), MarketScenario(*site, personas=True), 1000)


def test_experiment_reports_both_comparisons(inputs):
    data, site = inputs
    per_seed, summary = run(data, site, seeds=[1000])
    assert len(per_seed) == 20
    assert set(summary.label) == {"SYNTHETIC"}
    assert set(summary.comparison) == {"open_space", "personas"}
    assert set(summary.band) == {"0-75", "75-150", "150-250", "250-inf", "all"}
    assert set(summary.bonus_pct) == {0, 20}
    assert (summary.mean_sales_alternative <= 50).all()
