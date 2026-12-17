"""Phase 3 tooling tests: calibration harness, sensitivity, ensemble intervals.

Metrics expected values are derived by hand in each docstring. Synthetic
fixtures are labelled synthetic in the data itself (``data_kind=synthetic``)
and must never be reportable as calibration.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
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
seed_convergence = _load("seed_convergence", "seed_convergence.py")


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


def test_count_metrics_hand_values():
    """Observed (10,20,30) vs simulated (12,18,30).

    Diffs -2,+2,0 -> MAE = 4/3 = 1.333333, RMSE = sqrt(8/3) = 1.632993.
    Totals are equal, so scale = 1 and the scaled metrics repeat the raw ones.
    MAPE = (2/10 + 2/20 + 0/30)/3 = 0.1 over three segments.
    """
    m = calibrate.count_metrics([10, 20, 30], [12, 18, 30])
    assert m["scale"] == pytest.approx(1.0)
    assert m["mae_count"] == pytest.approx(4 / 3, abs=1e-6)
    assert m["rmse_count"] == pytest.approx((8 / 3) ** 0.5, abs=1e-6)
    assert m["mae_count_scaled"] == pytest.approx(4 / 3, abs=1e-6)
    assert m["mape"] == pytest.approx(0.1, abs=1e-6)
    assert m["n_mape"] == 3
    assert m["bias_count"] == pytest.approx(0.0)


def test_count_metrics_scaling_and_mape_zero_rule():
    """Simulated triple the observed: scale = 1/3 restores the shares.

    Raw counts (24,36,60) vs (10,20,30): MAE = (14+16+30)/3 = 20,
    RMSE = sqrt(1352/3) = 21.22875. Scaled back they are the 1.333/1.633
    case above. MAPE skips a zero observed count (2 segments -> n=1, 0.0).
    """
    m = calibrate.count_metrics([10, 20, 30], [24, 36, 60])
    assert m["scale"] == pytest.approx(0.5)
    assert m["mae_count"] == pytest.approx(20.0)
    assert m["rmse_count"] == pytest.approx((1352 / 3) ** 0.5, abs=1e-6)
    assert m["mae_count_scaled"] == pytest.approx(4 / 3, abs=1e-6)
    z = calibrate.count_metrics([0, 10], [5, 10])
    assert z["n_mape"] == 1
    assert z["mape"] == pytest.approx(0.0)


def test_segment_table_rows_shares_and_split():
    observed = _observed([(f"n{i}", f"n{i+1}", 10 * (i + 1)) for i in range(4)])
    simulated = {(f"n{i}", f"n{i+1}"): 5 * (i + 1) for i in range(4)}
    table = calibrate.segment_table(
        observed, simulated,
        train=[("n0", "n1"), ("n1", "n2")],
        holdout=[("n2", "n3")],
    )
    assert len(table) == 4
    assert table["observed_share"].sum() == pytest.approx(1.0)
    assert table["simulated_share"].sum() == pytest.approx(1.0)
    assert np.allclose(
        table["residual_share"].astype(float),
        table["observed_share"] - table["simulated_share"],
        atol=1e-7,
    )
    assert dict(zip(table["u"], table["split"], strict=True)) == {
        "n0": "train", "n1": "train", "n2": "holdout", "n3": "",
    }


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


def test_running_stats_hand_values():
    """Values 10,20,30: n=2 sd = sqrt(50) -> half = 1.96*5 = 9.8;
    n=3 sd = 10 -> half = 1.96*10/sqrt(3) = 11.3167; p10/p90 at n=3 are
    the linearly interpolated 12 and 28."""
    stats = seed_convergence.running_stats([10, 20, 30])
    assert stats["n"].tolist() == [1, 2, 3]
    assert stats["mean"].tolist() == pytest.approx([10, 15, 20])
    assert stats["median"].tolist() == pytest.approx([10, 15, 20])
    assert pd.isna(stats.loc[0, "ci95_halfwidth"])  # n=1: no variance estimate
    assert stats.loc[1, "ci95_halfwidth"] == pytest.approx(9.8)
    assert stats.loc[2, "ci95_halfwidth"] == pytest.approx(1.96 * 10 / 3 ** 0.5, abs=1e-6)
    assert stats.loc[2, "p10"] == pytest.approx(12.0)
    assert stats.loc[2, "p90"] == pytest.approx(28.0)


def test_seeds_for_precision_is_a_sticking_heuristic():
    """10,20,30: relative half-width 0.653 at n=2 and 0.566 at n=3, so it
    never sticks at 50 % but does at 60 % (n=3). A constant series is
    precise from the first seed that has a variance estimate (n=2)."""
    stats = seed_convergence.running_stats([10, 20, 30])
    assert seed_convergence.seeds_for_precision(stats, tolerance=0.5) is None
    assert seed_convergence.seeds_for_precision(stats, tolerance=0.6) == 3
    flat = seed_convergence.running_stats([5, 5, 5])
    assert seed_convergence.seeds_for_precision(flat, tolerance=0.05) == 2


def test_lhs_design_uses_every_stratum_once():
    """Range 0-10 in 4 strata: [0,2.5), [2.5,5), [5,7.5), [7.5,10] each hold
    exactly one sample; the same seed reproduces the design, another changes it."""
    design = sensitivity.lhs_design({"p": (0.0, 10.0)}, 4, np.random.default_rng(3))
    strata = np.floor(design["p"].to_numpy() / 2.5)
    assert sorted(strata.tolist()) == [0.0, 1.0, 2.0, 3.0]
    again = sensitivity.lhs_design({"p": (0.0, 10.0)}, 4, np.random.default_rng(3))
    pd.testing.assert_frame_equal(design, again)
    other = sensitivity.lhs_design({"p": (0.0, 10.0)}, 4, np.random.default_rng(4))
    assert not design["p"].equals(other["p"])


def test_rank_effects_hand_values():
    """metric = 2*p1 exactly, p2 = [1,4,2,3].

    Ranks: metric [1,2,3,4] = p1 ranks -> rho(p1) = 1.
    p2 ranks [1,4,2,3]: Pearson with [1,2,3,4] = 2/sqrt(5*5) = 0.4.
    With 4 samples and 2 parameters the R² is refused (overdetermined fit).
    """
    frame = pd.DataFrame({"p1": [1, 2, 3, 4], "p2": [1, 4, 2, 3], "m": [2, 4, 6, 8]})
    effects = sensitivity.rank_effects(frame, ["p1", "p2"], metric="m")
    by = dict(zip(effects["parameter"], effects["spearman"], strict=True))
    assert by["p1"] == pytest.approx(1.0)
    assert by["p2"] == pytest.approx(0.4)
    assert effects["r2_rank_linear"].isna().all()


def test_rank_effects_r2_and_standardised_betas():
    """Eight samples with metric = 2*p1 exactly: the rank-linear model is
    exact (R² = 1) and only p1 carries a standardised coefficient."""
    frame = pd.DataFrame({
        "p1": list(range(1, 9)),
        "p2": [1, 4, 2, 3, 5, 8, 6, 7],
        "m": [2 * i for i in range(1, 9)],
    })
    effects = sensitivity.rank_effects(frame, ["p1", "p2"], metric="m")
    assert set(effects["r2_rank_linear"]) == {1.0}
    std = dict(zip(effects["parameter"], effects["std_beta"], strict=True))
    assert std["p1"] == pytest.approx(1.0)
    assert std["p2"] == pytest.approx(0.0, abs=1e-9)


def test_run_samples_toy_network():
    """Toy network, one parameter, two joint samples, one seed: the sampled
    value is applied and metrics are recorded. More unlit avoidance cannot
    increase unlit exposure on this diamond (same assertion family as
    test_terrain)."""
    from kapan_abm.network import build_toy_network
    from kapan_abm.route_choice import RoutePreferences

    net = build_toy_network()
    samples = pd.DataFrame({"w_unlit": [0.0, 2.0]})
    frame = sensitivity.run_samples(
        net,
        base_prefs=RoutePreferences(label="base"),
        trips=[("n00", "n22"), ("n02", "n20")] * 2,
        seeds=[1],
        samples=samples,
    )
    assert len(frame) == 2
    assert frame["w_unlit"].tolist() == [0.0, 2.0]
    assert frame["share_unlit"].notna().all()
    assert frame.loc[0, "share_unlit"] >= frame.loc[1, "share_unlit"]


def test_seed_convergence_svg_is_written(tmp_path):
    stats = seed_convergence.running_stats([3, 4, 5, 6])
    path = tmp_path / "convergence.svg"
    seed_convergence.write_convergence_svg(stats, metric="mean_travel_min", path=path)
    svg = path.read_text(encoding="utf-8")
    assert "<svg" in svg and "polyline" in svg and "mean_travel_min" in svg
