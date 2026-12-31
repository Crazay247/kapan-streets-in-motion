"""Checks for the explicitly SYNTHETIC market demonstration."""
from __future__ import annotations

import json

import pandas as pd
import pytest

from khusibu_abm.loader import load_inputs
from khusibu_abm.model import MarketScenario, bargain, simulate
from khusibu_abm.run import main, run_experiment
from khusibu_abm.synthetic import (
    generate_synthetic_dataset,
    is_synthetic_dataset_dir,
    write_synthetic_dataset,
)


@pytest.fixture(scope="module")
def synthetic_inputs(tmp_path_factory):
    folder = tmp_path_factory.mktemp("synthetic_khusibu")
    generated = write_synthetic_dataset(folder, seed=42)
    return folder, generated, load_inputs(folder)


def test_seeded_files_validate_and_are_labelled(synthetic_inputs, tmp_path):
    folder, generated, dataset = synthetic_inputs
    assert is_synthetic_dataset_dir(folder)
    assert dataset.readiness.plots == dataset.readiness.transactions == 200
    assert all(p.plot_id.startswith("SYN-") for p in dataset.plots)
    assert generated == generate_synthetic_dataset(42)
    write_synthetic_dataset(tmp_path, seed=42)
    for name in ("plots.geojson", "transactions.csv", "assessed_rates.csv",
                 "price_index.csv", "roads.geojson", "amenities.geojson",
                 "manifest.json"):
        assert (folder / name).read_bytes() == (tmp_path / name).read_bytes()
    for name in ("plots.geojson", "roads.geojson", "amenities.geojson"):
        data = json.loads((folder / name).read_text(encoding="utf-8"))
        assert data["source"] == "SYNTHETIC"
        assert all(f["properties"]["source"] == "SYNTHETIC" for f in data["features"])
    assert generated != generate_synthetic_dataset(43)


def test_same_seed_and_zero_bonus(synthetic_inputs):
    _, generated, data = synthetic_inputs
    site = generated["manifest"]["open_space_site_lonlat"]
    scenario = MarketScenario(*site, bonus=0)
    pd.testing.assert_frame_equal(simulate(data, scenario, 123), simulate(data, scenario, 123))
    per_seed, summary = run_experiment(data, site, seeds=[123, 124], bonus=0)
    assert (per_seed["median_change_pct"].dropna() == 0).all()
    assert (summary["median_change_pct"].dropna() == 0).all()
    assert set(per_seed["label"]) == set(summary["label"]) == {"SYNTHETIC"}
    assert (per_seed["sold_without"] == per_seed["sold_with"]).all()


def test_bonus_fades_and_sales_respect_limits(synthetic_inputs):
    _, generated, data = synthetic_inputs
    site = generated["manifest"]["open_space_site_lonlat"]
    scenario = MarketScenario(*site, bonus=0.2, fade_distance_m=150)
    assert scenario.fade_distance_m == 150
    assert bargain(90, 100, 100) is None
    price = bargain(120, 100, 110)
    assert 100 <= price <= 120
    results = simulate(data, scenario, 123)
    assert results["sold"].any()
    assert results.loc[results["sold"], "price_npr"].gt(0).all()
    assert results.loc[~results["sold"], "price_npr"].isna().all()
    with pytest.raises(ValueError):
        MarketScenario(*site, fade_distance_m=0)


def test_cli_labels_outputs(synthetic_inputs, tmp_path, capsys):
    folder, _, _ = synthetic_inputs
    assert main(["--data", str(folder), "--out", str(tmp_path), "--seeds", "1"]) == 0
    assert "SYNTHETIC" in capsys.readouterr().out
    for name in ("SYNTHETIC_per_seed.csv", "SYNTHETIC_summary.csv"):
        assert set(pd.read_csv(tmp_path / name)["label"]) == {"SYNTHETIC"}
    metadata = json.loads((tmp_path / "SYNTHETIC_metadata.json").read_text(encoding="utf-8"))
    assert metadata["label"] == "SYNTHETIC"
    assert metadata["seeds"] == 1
