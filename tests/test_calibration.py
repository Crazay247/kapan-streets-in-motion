"""Phase 3 tooling tests: calibration harness, sensitivity, ensemble intervals.

Metrics expected values are derived by hand in each docstring. Synthetic
fixtures are labelled synthetic in the data itself (``data_kind=synthetic``)
and must never be reportable as calibration.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(
        f"kapan_{name}_test", REPO_ROOT / "scripts" / filename
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


calibrate = _load("calibrate", "calibrate.py")
sensitivity = _load("sensitivity", "sensitivity.py")
run_ensemble_cli = _load("run_ensemble_cli", "run_ensemble.py")


def _observed(rows, kind="synthetic"):
    frame = pd.DataFrame(rows, columns=["edge_u", "edge_v", "count"])
    frame["data_kind"] = kind
    return calibrate.normalise_observed(frame)


def test_metrics_hand_values():
    """Observed shares (10,20,30)/60 vs simulated (12,18,30)/60.

    Diffs: -1/30, +1/30, 0 -> RMSE = sqrt((2*(1/30)^2)/3) = 0.02722.
    Ranks agree perfectly, so Spearman = 1.0.
    """
    obs = [10 / 60, 20 / 60, 30 / 60]
    sim = [12 / 60, 18 / 60, 30 / 60]
    m = calibrate.pair_metrics(obs, sim)
    assert m["n"] == 3
    assert m["rmse_share"] == pytest.approx(((2 * (1 / 30) ** 2) / 3) ** 0.5, abs=1e-6)
    assert m["spearman"] == pytest.approx(1.0)
    assert m["pearson"] > 0.98


def test_compare_splits_and_refuses_synthetic_label():
    observed = _observed([(f"n{i}", f"n{i+1}", 10 * (i + 1)) for i in range(10)])
    simulated = {(f"n{i}", f"n{i+1}"): 10 * (i + 1) for i in range(10)}
    report = calibrate.compare(observed, simulated, seed=7, holdout_frac=0.3)
    assert report["status"] == "synthetic_test_only"
    assert report["calibrated"] is False
    assert len(report["holdout_segments"]) == 3
    assert len(report["train_segments"]) == 7
    assert set(report["holdout_segments"]).isdisjoint(report["train_segments"])
    # Deterministic split for the same seed.
    again = calibrate.compare(observed, simulated, seed=7, holdout_frac=0.3)
    assert again["holdout_segments"] == report["holdout_segments"]


def test_real_data_is_the_only_way_to_be_labelled_calibrated():
    observed = _observed([("a", "b", 5), ("b", "c", 9), ("a", "c", 4)], kind="real")
    simulated = {("a", "b"): 5, ("b", "c"): 9, ("a", "c"): 4}
    report = calibrate.compare(observed, simulated, seed=1, holdout_frac=0.34)
    assert report["calibrated"] is True
    assert report["status"] == "calibrated_on_real_data"


def test_unmatched_observed_segment_is_an_error():
    observed = _observed([("x", "y", 3)])
    with pytest.raises(ValueError, match="not in the simulated"):
        calibrate.compare(observed, {}, seed=1)


def test_sensitivity_tornado_on_toy_network():
    """Toy diamond from test_terrain: w_unlit sweeps share of the diagonal.

    Base prefs P1-like; varying w_unlit 0 -> 2 must move share_unlit, and
    the tornado range for w_unlit must be positive. Same trips every run
    (paired), seeds fixed -> deterministic rows.
    """
    nx = pytest.importorskip("networkx")
    from kapan_abm.network import build_toy_network
    from kapan_abm.route_choice import RoutePreferences

    net = build_toy_network()
    trips = [("n00", "n22"), ("n02", "n20"), ("n01", "n10")] * 4
    frame = sensitivity.run_sensitivity(
        net,
        base_prefs=RoutePreferences(label="base", w_crowding=0.0),
        trips=trips,
        seeds=[1, 2],
        parameters={"w_unlit": [0.0, 2.0]},
    )
    assert set(frame["parameter"]) == {"w_unlit"}
    assert len(frame) == 4  # 2 values x 2 seeds
    tornado = sensitivity.tornado_summary(frame, metric="share_unlit")
    row = tornado[tornado["parameter"] == "w_unlit"].iloc[0]
    assert row["effect"] > 0


def test_ensemble_intervals_hand_values():
    """Series 1..10: median 5.5, p10 1.9, p90 9.1 (linear interpolation)."""
    frame = pd.DataFrame({"metric": [float(i) for i in range(1, 11)]})
    intervals = run_ensemble_cli.summarize_intervals(frame)
    assert intervals["metric"]["median"] == pytest.approx(5.5)
    assert intervals["metric"]["p10"] == pytest.approx(1.9, abs=1e-9)
    assert intervals["metric"]["p90"] == pytest.approx(9.1, abs=1e-9)
