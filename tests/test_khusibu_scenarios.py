"""A7 scenario tests. All data is SYNTHETIC.

Hand calculation for the adjustment test:
road +2 m at coef 0.05 -> +0.10; river effective distance -50 m at
coef -0.001 -> +0.05; sun -1 h at coef 0.02 -> -0.02.
Total log adjustment = 0.13, so adjusted = base * exp(0.13).
"""

from __future__ import annotations

import json
import math

import pandas as pd
import pytest

from khusibu_abm.features import build_features
from khusibu_abm.loader import load_inputs
from khusibu_abm.model import MarketScenario
from khusibu_abm.scenarios import (
    BASELINE,
    Scenario,
    apply_scenario,
    main,
    run_scenario_pairs,
)
from khusibu_abm.synthetic import write_synthetic_dataset

COEFS = {
    "road_width_m": (0.05, 0.04, 0.06),
    "dist_river_m": (-0.001, -0.002, 0.0005),  # interval includes zero
    "dist_services_m": (-0.0003, -0.0005, -0.0001),
    "dist_open_space_m": (-0.0004, -0.0006, -0.0002),
    "sun_hours": (0.02, 0.01, 0.03),
}


def _one_plot_features():
    return pd.DataFrame([{
        "plot_id": "P1", "road_width_m": 6.0, "corner": False,
        "dist_river_m": 200.0, "dist_services_m": 300.0,
        "dist_open_space_m": 400.0, "sun_hours": 5.0,
        "centroid_x_utm": 0.0, "centroid_y_utm": 0.0,
    }])


def test_hand_calculated_adjustment():
    scenario = Scenario(
        name="hand",
        road_width_delta_m=2.0,
        river_distance_delta_m=-50.0,
        sun_hours_delta=-1.0,
    )
    adjusted, report = apply_scenario(
        {"P1": 100_000.0}, _one_plot_features(), scenario, COEFS)
    assert report.iloc[0]["log_adjust"] == pytest.approx(0.13)
    assert adjusted["P1"] == pytest.approx(100_000.0 * math.exp(0.13))


def test_zero_scenario_is_identical():
    adjusted, report = apply_scenario(
        {"P1": 100_000.0}, _one_plot_features(), BASELINE, COEFS)
    assert adjusted["P1"] == 100_000.0
    assert report.iloc[0]["log_adjust"] == 0.0


def test_open_space_site_distance_effect():
    feats = _one_plot_features()
    # Site at the plot centroid (0,0 in UTM offsets cannot be a lon/lat;
    # use the Kathmandu origin area and place the centroid there instead).
    feats.loc[0, "centroid_x_utm"] = 338000.0
    feats.loc[0, "centroid_y_utm"] = 3069000.0
    # lon/lat of approximately that UTM point via inverse projection in the
    # implementation is exercised through the public projector here.
    from khusibu_abm.features import project_lonlat
    site = None
    for lon in [85.35, 85.355, 85.357, 85.36]:
        for lat in [27.73, 27.735, 27.74]:
            x, y = project_lonlat(lon, lat)
            if abs(x - 338000) < 2000 and abs(y - 3069000) < 2000:
                site = (lon, lat)
    assert site is not None
    scenario = Scenario(name="park", open_space_site=site)
    adjusted, report = apply_scenario({"P1": 100_000.0}, feats, scenario, COEFS)
    new_dist = report.iloc[0]["dist_open_space_new_m"]
    expected_log = -0.0004 * (float(new_dist) - 400.0)
    assert report.iloc[0]["log_adjust"] == pytest.approx(expected_log)
    assert adjusted["P1"] == pytest.approx(100_000.0 * math.exp(expected_log))


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    folder = tmp_path_factory.mktemp("a7_synthetic")
    generated = write_synthetic_dataset(folder, seed=42)
    dataset = load_inputs(folder)
    feats = build_features(dataset)
    rates = (
        dataset.assessed_rates.sort_values("rate_year")
        .groupby("plot_id")["assessed_rate_npr_per_m2"].last()
    )
    refs = {str(k): float(v) for k, v in rates.items()}
    site = generated["manifest"]["open_space_site_lonlat"]
    return folder, dataset, feats, refs, site


def test_zero_change_gives_zero_difference(synth):
    _, dataset, feats, refs, site = synth
    per_seed, summary = run_scenario_pairs(
        dataset, [BASELINE], feats, refs, COEFS,
        market_site=(float(site[0]), float(site[1])), seeds=[11, 12],
    )
    assert (per_seed["median_change_pct"] == 0).all()
    assert (summary["median_change_pct"] == 0).all()


def test_interval_including_zero_is_reported(synth):
    _, dataset, feats, refs, site = synth
    scenario = Scenario(name="river_up", river_distance_delta_m=-50.0)
    _per_seed, summary = run_scenario_pairs(
        dataset, [scenario], feats, refs, COEFS,
        market_site=(float(site[0]), float(site[1])), seeds=[11],
    )
    row = summary.iloc[0]
    assert row["any_coef_interval_includes_zero"] == True  # noqa: E712
    assert "dist_river_m" in row["terms_used"]


def test_scenario_cli_writes_labelled_outputs(synth, tmp_path):
    folder, _, _, _, _ = synth
    out = tmp_path / "scenario_out"
    assert main(["--data", str(folder), "--out", str(out), "--seeds", "2"]) == 0
    meta = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
    assert meta["label"] == "SYNTHETIC"
    assert (out / "scenario_summary.csv").exists()
    assert (out / "scenario_per_seed.csv").exists()
