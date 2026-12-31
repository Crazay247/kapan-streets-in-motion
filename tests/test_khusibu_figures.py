"""A8 figure and rebuild tests. All data is SYNTHETIC."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from khusibu_abm import figures
from khusibu_abm.loader import load_inputs
from khusibu_abm.rebuild import rebuild_all
from khusibu_abm.synthetic import write_synthetic_dataset

REPO_ROOT = Path(__file__).resolve().parents[1]


def _png(path):
    assert path.exists()
    data = Path(path).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(data) > 5000
    return path


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    folder = tmp_path_factory.mktemp("a8_synthetic")
    write_synthetic_dataset(folder, seed=42)
    return folder, load_inputs(folder)


def test_figure_functions_write_pngs(synth, tmp_path):
    folder, dataset = synth
    yearly = pd.DataFrame([
        {"year": 2024, "area_group": "khusibu", "price_type": "recorded_sale",
         "market_median_npr_m2": 150000.0, "govt_median_npr_m2": 80000.0,
         "n_market": 200, "n_govt": 200},
        {"year": 2025, "area_group": "khusibu", "price_type": "recorded_sale",
         "market_median_npr_m2": 160000.0, "govt_median_npr_m2": 85000.0,
         "n_market": 10, "n_govt": 200},
    ])
    _png(figures.fig_price_over_time(yearly, tmp_path / "time.png",
                                     label="SYNTHETIC", source_note="Source: test fixture n=210"))
    _png(figures.fig_price_gap_map(dataset, tmp_path / "map.png",
                                   label="SYNTHETIC", source_note="Source: test fixture"))
    feats = pd.DataFrame({
        "dist_river_m": [100.0, 200.0, 300.0],
        "price_per_m2": [200000.0, 150000.0, 100000.0],
    })
    _png(figures.fig_price_vs_river(feats, tmp_path / "river.png",
                                    label="SYNTHETIC", source_note="Source: test fixture n=3"))
    coefs = pd.DataFrame([
        {"term": "road_width_m", "coef": 0.05, "ci_low": 0.04, "ci_high": 0.06},
        {"term": "dist_river_m", "coef": -0.001, "ci_low": -0.002, "ci_high": 0.0005},
    ])
    _png(figures.fig_coefficient_plot(coefs, tmp_path / "coef.png",
                                      label="SYNTHETIC", source_note="Source: test fixture"))
    preds = pd.DataFrame({
        "observed_price_per_m2": [100000.0, 200000.0],
        "predicted_price_per_m2": [110000.0, 190000.0],
    })
    _png(figures.fig_predicted_vs_observed(preds, tmp_path / "pred.png",
                                           label="SYNTHETIC", source_note="Source: test fixture n=2"))
    scen = pd.DataFrame([
        {"scenario": "baseline", "median_change_pct": 0.0,
         "p10_change_pct": 0.0, "p90_change_pct": 0.0},
        {"scenario": "wider_road", "median_change_pct": 5.0,
         "p10_change_pct": 1.0, "p90_change_pct": 9.0},
    ])
    _png(figures.fig_scenario_ranges(scen, tmp_path / "scen.png",
                                     label="SYNTHETIC", source_note="Source: test fixture"))


def test_rebuild_all_one_command(synth, tmp_path):
    folder, _dataset = synth
    out = tmp_path / "rebuild_out"
    summary = rebuild_all(
        folder, out, seeds=2, seed_start=2000,
        calibration_candidates=(0.10,), sensitivity_factors=(1.0,),
    )
    assert summary["label"] == "SYNTHETIC"
    for rel in [
        "gap/yearly_gap.csv", "gap/period_gap.csv",
        "features.csv",
        "hedonic/coefficients.csv", "hedonic/metrics.json",
        "calibration/calibration_candidates.csv", "calibration/validation.json",
        "scenarios/scenario_summary.csv",
        "figures/price_over_time.png", "figures/price_gap_map.png",
        "figures/price_vs_river.png", "figures/coefficients.png",
        "figures/predicted_vs_observed.png", "figures/scenario_ranges.png",
        "metadata.json",
    ]:
        assert (out / rel).exists(), rel
    meta = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
    assert meta["label"] == "SYNTHETIC"
    assert meta["seeds"] == 2
    assert "SYNTHETIC" in meta["warning"]


def test_odd_document_exists_with_protocol_sections():
    doc = REPO_ROOT / "docs" / "khusibu_model_odd.md"
    text = doc.read_text(encoding="utf-8")
    for heading in ("Overview", "Design concepts", "Details", "Initialization",
                    "Input data", "Submodels"):
        assert heading in text
    assert "SYNTHETIC" in text
    assert "ASSUMPTION" in text
