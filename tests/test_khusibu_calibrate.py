"""A6 calibration tests. All data is SYNTHETIC.

Hand check for price_error: market {A: 110, B: 90} against observed
{A: 100, B: 100} gives log errors ln(1.1) and ln(0.9), so
MAE_log = (|ln 1.1| + |ln 0.9|) / 2 and MAE in NPR/m2 = 10 exactly.
"""

from __future__ import annotations

import json
import math

import pytest

from khusibu_abm.calibrate import (
    calibration_candidates,
    main,
    price_error,
    run_calibration,
    sensitivity_runs,
    split_blocks,
)
from khusibu_abm.loader import load_inputs
from khusibu_abm.model import MarketScenario
from khusibu_abm.synthetic import write_synthetic_dataset


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    folder = tmp_path_factory.mktemp("a6_synthetic")
    generated = write_synthetic_dataset(folder, seed=42)
    return folder, load_inputs(folder), generated


def _refs_and_observed(dataset):
    rates = (
        dataset.assessed_rates.sort_values("rate_year")
        .groupby("plot_id")["assessed_rate_npr_per_m2"].last()
    )
    refs = {str(k): float(v) for k, v in rates.items()}
    tx = dataset.transactions[dataset.transactions["price_type"] == "recorded_sale"]
    observed = {
        str(k): float(v) for k, v in tx.groupby("plot_id")["price_per_m2"].median().items()
    }
    return refs, observed


def test_split_blocks_deterministic_disjoint():
    blocks = [f"B{i}" for i in range(8)]
    cal, held = split_blocks(blocks, heldout_fraction=0.25)
    assert cal.isdisjoint(held)
    assert cal | held == set(blocks)
    assert len(held) == 2
    cal2, held2 = split_blocks(blocks, heldout_fraction=0.25)
    assert (cal, held) == (cal2, held2)


def test_price_error_hand_calculated():
    err = price_error({"A": 110.0, "B": 90.0}, {"A": 100.0, "B": 100.0, "C": 50.0})
    assert err["n_common"] == 2
    assert err["mae_log"] == pytest.approx((abs(math.log(1.1)) + abs(math.log(0.9))) / 2)
    assert err["rmse_log"] == pytest.approx(
        math.sqrt((math.log(1.1) ** 2 + math.log(0.9) ** 2) / 2))
    assert err["mae_npr_per_m2"] == pytest.approx(10.0)
    empty = price_error({}, {"A": 1.0})
    assert empty["n_common"] == 0
    assert math.isnan(empty["rmse_log"])


def test_run_calibration_saves_all_candidates_and_validates(synth):
    _, dataset, generated = synth
    refs, observed = _refs_and_observed(dataset)
    site = generated["manifest"]["open_space_site_lonlat"]
    scenario = MarketScenario(*site, bonus=0.0)
    result = run_calibration(
        dataset, scenario,
        reference_prices=refs, observed_prices=observed,
        parameter="broker_noise_log_sd", candidates=(0.05, 0.10),
        seed=7,
    )
    assert len(result["candidates"]) == 2  # every candidate saved, incl. worse ones
    assert result["chosen_value"] in (0.05, 0.10)
    assert result["validation"]["market_rmse_log"] == result["validation"]["market_rmse_log"]
    assert result["validation"]["regression_rmse_log"] >= 0
    assert result["validation"]["median_rmse_log"] >= 0
    assert result["calibration_blocks"].isdisjoint(result["heldout_blocks"])


def test_calibration_candidates_helper_and_sensitivity(synth):
    rows = calibration_candidates("broker_noise_log_sd", (0.0, 0.1, 0.2))
    assert [r["value"] for r in rows] == [0.0, 0.1, 0.2]
    _, dataset, generated = synth
    refs, observed = _refs_and_observed(dataset)
    site = generated["manifest"]["open_space_site_lonlat"]
    table = sensitivity_runs(
        dataset, MarketScenario(*site, bonus=0.0),
        reference_prices=refs, observed_prices=observed,
        parameters=("broker_noise_log_sd",), factors=(0.5, 1.0, 2.0), seed=7,
    )
    assert len(table) == 3
    assert set(table["parameter"]) == {"broker_noise_log_sd"}


def test_calibrate_cli_writes_labelled_outputs(synth, tmp_path):
    folder, _, _ = synth
    out = tmp_path / "calibration_out"
    assert main(["--data", str(folder), "--out", str(out),
                 "--candidates", "0.05,0.10", "--seed", "7"]) == 0
    meta = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
    assert meta["label"] == "SYNTHETIC"
    assert (out / "calibration_candidates.csv").exists()
    assert (out / "validation.json").exists()
    assert (out / "sensitivity.csv").exists()
