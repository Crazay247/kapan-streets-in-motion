"""The analysis export harness: manifest, tidy tables, street attributes.

Runs one tiny real-network export (1 seed, 12 trips) so the contract the R
pipeline reads is pinned end to end, then checks the derived tables.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_script():
    spec = importlib.util.spec_from_file_location(
        "kapan_export_analysis", REPO_ROOT / "scripts" / "export_analysis.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    module = load_script()
    out = tmp_path_factory.mktemp("analysis")
    rc = module.main(["--seeds", "1", "--trips", "12", "--scenarios", "midday",
                     "--out-dir", str(out), "--experiment-id", "tiny"])
    assert rc == 0
    return out / "tiny"


def test_manifest_records_provenance_crs_units_and_evidence(exported):
    manifest = json.loads((exported / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["kind"] == "analysis_export"
    assert manifest["seeds"] == [0]
    assert manifest["coordinate_reference_systems"]["model_tables"].startswith("EPSG:32645")
    assert manifest["coordinate_reference_systems"]["viewer_geojson"].startswith("EPSG:4326")
    assert "density" in manifest["units"] and "min" in manifest["units"]["time"]
    # The manifest must never let a simulated table pass as observed data.
    assert "not observed data" in manifest["evidence"]["tables"]
    assert "none" in manifest["evidence"]["calibration"]


def test_tidy_tables_have_the_r_pipeline_contract(exported):
    trips = pd.read_csv(exported / "raw" / "trips.csv")
    for column in ("agent_id", "profile", "travel_min", "arrived",
                   "run_id", "scenario_id", "seed"):
        assert column in trips.columns, column
    assert trips["scenario_id"].eq("midday").all()

    edges = pd.read_csv(exported / "processed" / "edges_mean.csv")
    for column in ("mean_count", "sd_count", "mean_density_per_m2",
                   "mean_flow_per_m_per_min", "n_runs", "width_m"):
        assert column in edges.columns, column
    assert edges["n_runs"].eq(1).all()
    assert (edges["mean_count"] >= 0).all()

    summary = pd.read_csv(exported / "processed" / "experiment_summary.csv")
    assert len(summary) == 1 and summary["seed"].eq(0).all()

    # The four walking criteria, one row per run.
    criteria = pd.read_csv(exported / "processed" / "evaluation_criteria.csv")
    for column in ("incoherence_deg", "coverage_share", "completion_share",
                   "completion_within_30min", "pace_m_per_min"):
        assert column in criteria.columns, column
    assert len(criteria) == 1
    assert 0 <= criteria["coverage_share"].iloc[0] <= 1
    assert 0 <= criteria["completion_share"].iloc[0] <= 1


def test_street_attributes_are_complete_and_georeferenced(exported):
    streets = pd.read_csv(exported / "processed" / "street_attributes.csv")
    assert len(streets) == 397
    assert streets["betweenness"].between(0, 1).all()
    assert streets["geometry_wkt"].str.startswith("LINESTRING (").all()
    # One row per unordered end pair: the R join relies on it.
    pairs = streets["u"] + "|" + streets["v"]
    assert pairs.is_unique
    assert (streets["u"] <= streets["v"]).all()
