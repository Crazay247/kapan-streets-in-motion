"""A4 hedonic regression tests with known-coefficient SYNTHETIC data.

The data-generating coefficients below are the independent expected
values: log price/m2 = 10 + 0.05*road - 0.30*corner - 0.10*log(area)
+ 0.20*compactness - 0.0005*dist_river - 0.0003*dist_services
- 0.0004*dist_open + 0.02*sun + 0.05*(year==2024), noise sd 0.02.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from khusibu_abm.hedonic import HedonicError, fit_hedonic, moran_i


def _frame(n=240, seed=7, sun_missing=False, clustered=False):
    rng = np.random.default_rng(seed)
    blocks = rng.integers(0, 8, n)
    year = rng.choice([2023, 2024], n)
    road = rng.uniform(3, 10, n)
    corner = rng.integers(0, 2, n)
    area = rng.uniform(60, 300, n)
    compact = rng.uniform(0.4, 0.9, n)
    d_river = rng.uniform(50, 500, n)
    d_serv = rng.uniform(50, 400, n)
    d_open = rng.uniform(50, 400, n)
    sun = rng.uniform(2, 6, n)
    log_price = (
        10 + 0.05 * road - 0.30 * corner - 0.10 * np.log(area)
        + 0.20 * compact - 0.0005 * d_river - 0.0003 * d_serv
        - 0.0004 * d_open + 0.02 * sun + 0.05 * (year == 2024)
    )
    if clustered:
        log_price = log_price + np.where(blocks < 4, 0.4, -0.4)
    log_price = log_price + rng.normal(0, 0.02, n)
    return pd.DataFrame({
        "plot_id": [f"P{i:03d}" for i in range(n)],
        "price_per_m2": np.exp(log_price),
        "price_type": "recorded_sale",
        "sale_year": year,
        "road_width_m": road,
        "corner": corner,
        "area_m2": area,
        "compactness": compact,
        "dist_river_m": d_river,
        "dist_services_m": d_serv,
        "dist_open_space_m": d_open,
        "sun_hours": np.nan if sun_missing else sun,
        "block_id": [f"B{b}" for b in blocks],
        "centroid_x_utm": (blocks % 4) * 1000 + rng.uniform(0, 50, n),
        "centroid_y_utm": (blocks // 4) * 1000 + rng.uniform(0, 50, n),
    })


def _coef(result, term):
    row = result.coefficients.set_index("term").loc[term]
    return float(row["coef"])


def test_recovers_known_coefficients():
    result = fit_hedonic(_frame())
    assert result.metrics["n"] == 240
    assert result.metrics["r2"] > 0.95
    assert _coef(result, "road_width_m") == pytest.approx(0.05, abs=0.015)
    assert _coef(result, "corner") == pytest.approx(-0.30, abs=0.06)
    assert _coef(result, "log_area_m2") == pytest.approx(-0.10, abs=0.03)
    assert _coef(result, "compactness") == pytest.approx(0.20, abs=0.08)
    assert _coef(result, "dist_river_m") == pytest.approx(-0.0005, abs=0.0002)
    assert _coef(result, "dist_services_m") == pytest.approx(-0.0003, abs=0.0002)
    assert _coef(result, "dist_open_space_m") == pytest.approx(-0.0004, abs=0.0002)
    assert _coef(result, "sun_hours") == pytest.approx(0.02, abs=0.01)
    assert _coef(result, "year_2024") == pytest.approx(0.05, abs=0.03)
    ci = result.coefficients.set_index("term").loc["road_width_m"]
    assert float(ci["ci_low"]) < 0.05 < float(ci["ci_high"])
    assert len(result.predictions) == 240
    assert result.metrics["data_hash"]


def test_block_cross_validation_beats_median_baseline():
    result = fit_hedonic(_frame())
    assert result.metrics["cv_folds"] >= 2
    assert result.metrics["cv_rmse_log"] < result.metrics["cv_baseline_rmse_log"]


def test_refuses_too_few_observations_per_predictor():
    with pytest.raises(HedonicError, match="observations"):
        fit_hedonic(_frame(n=30))


def test_missing_sunlight_predictor_is_dropped_and_recorded():
    result = fit_hedonic(_frame(sun_missing=True))
    assert "sun_hours" in result.metrics["dropped_predictors"]
    assert "sun_hours" not in set(result.coefficients["term"])


def test_price_type_modes():
    frame = _frame()
    frame.loc[frame.index[:40], "price_type"] = "asking"
    # Mixed types without a control must be refused.
    with pytest.raises(HedonicError, match="price_type"):
        fit_hedonic(frame, price_type=None)
    # Default keeps recorded sales only.
    result = fit_hedonic(frame)
    assert result.metrics["n"] == 200
    # With a control, all types are used and the control term is reported.
    controlled = fit_hedonic(frame, price_type=None, include_price_type_control=True)
    assert controlled.metrics["n"] == 240
    assert "price_type_asking" in set(controlled.coefficients["term"])
    assert controlled.metrics["price_type_mode"] == "control"


def test_moran_i_detects_clustered_residuals():
    result = fit_hedonic(_frame(clustered=True))
    assert result.metrics["moran_i"] > 0.3


def test_moran_i_function_zero_for_exact_fit():
    coords = np.column_stack([np.arange(20) * 100.0, np.zeros(20)])
    residuals = np.zeros(20)
    value, _p = moran_i(residuals, coords)
    assert value == 0.0


def test_to_files_writes_labelled_outputs(tmp_path):
    result = fit_hedonic(_frame())
    paths = result.to_files(tmp_path, label="SYNTHETIC")
    assert (tmp_path / "coefficients.csv").exists()
    assert (tmp_path / "predictions.csv").exists()
    metrics = json.loads((tmp_path / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["label"] == "SYNTHETIC"
    assert metrics["data_hash"] == result.metrics["data_hash"]
    assert paths["coefficients"].name == "coefficients.csv"
