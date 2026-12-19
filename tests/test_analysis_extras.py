"""Unit tests for the pure computations in scripts/analysis_extras.py."""

import importlib.util
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_analysis_extras():
    spec = importlib.util.spec_from_file_location(
        "kapan_analysis_extras", REPO_ROOT / "scripts" / "analysis_extras.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_detour_ratio_is_walked_over_shortest():
    ae = load_analysis_extras()
    # Hand values: 100 walked / 80 shortest = 1.25; a zero shortest path is
    # undefined (NaN) rather than an infinite detour.
    out = ae.detour_ratio([100.0, 50.0, 10.0], [80.0, 50.0, 0.0])
    assert out[0] == 1.25
    assert out[1] == 1.0
    assert np.isnan(out[2])


def test_ecdf_is_a_step_function_ending_at_one():
    ae = load_analysis_extras()
    x, y = ae.ecdf([3.0, 1.0, 2.0])
    assert list(x) == [1.0, 2.0, 3.0]
    assert list(np.round(y, 4)) == [0.3333, 0.6667, 1.0]


def test_ols_recovers_a_hand_computed_regression():
    ae = load_analysis_extras()
    # Hand-worked least squares for x=[0,1,2,3], y=[1,3,3,5]:
    # slope = Sxy/Sxx = 6/5 = 1.2, intercept = 3 - 1.2*1.5 = 1.2,
    # SSE = 0.8, dof = 2 -> sigma2 = 0.4, se(slope) = sqrt(0.4 * 4/20) = 0.2828.
    x = np.array([0.0, 1.0, 2.0, 3.0])
    y = np.array([1.0, 3.0, 3.0, 5.0])
    X = np.column_stack([np.ones(4), x])
    coef = ae.ols_with_ci(y, X, ["intercept", "x"])
    assert np.allclose(coef["estimate"], [1.2, 1.2])
    assert np.isclose(coef.loc[coef["term"] == "x", "se"].iloc[0], 0.2828427, atol=1e-6)
    # t(0.975, 2) = 4.30265 -> half width 4.30265 * 0.2828427 = 1.21696.
    assert np.isclose(coef.loc[coef["term"] == "x", "ci_high"].iloc[0], 1.2 + 1.21696, atol=1e-4)


def test_unlit_summary_reports_zero_share_and_quantiles():
    ae = load_analysis_extras()
    shares = [0.0, 0.0, 0.5, 1.0, 0.0, 0.0]
    profiles = ["P0_male"] * 6
    row = ae.unlit_summary(shares, profiles).set_index("profile").loc["P0_male"]
    assert row["n"] == 6
    assert row["zero_unlit_share"] == round(4 / 6, 4)
    assert row["median"] == 0.0
