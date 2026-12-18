"""Analysis bookkeeping: lane exposure, density columns and trajectories.

These are observation-only additions, so the tests pin two things at once:
the new numbers are conserved and derived correctly, and turning them on
changes nothing about where pedestrians walk.
"""

from __future__ import annotations

import pandas as pd
import pytest

from kapan_abm.model import KapanModel
from kapan_abm.network import build_toy_network


def _run(ticks: int, **kwargs) -> KapanModel:
    model = KapanModel(network=build_toy_network(), n_pedestrians=12, rng=5, **kwargs)
    for _ in range(ticks):
        model.step()
    return model


def test_exposure_is_conserved_against_the_active_curve():
    """Pedestrian-minutes equal the integral of the active count.

    Every walker on a lane adds one pedestrian-minute per tick, so the sum
    over lanes must equal sum(active per tick) x minutes per tick. A gap
    would mean a walker moved without being counted (or double-counted).
    """
    model = _run(6)
    # The collector also writes a row at spawn (t=0) before any tick runs;
    # exposure integrates only over ticks actually simulated.
    active = model.timeseries()["active"].iloc[1:]
    expected = float(active.sum()) * model.tick_minutes
    assert sum(model.pedestrian_minutes.values()) == pytest.approx(expected, rel=1e-9)
    assert sum(model.pedestrian_minutes.values()) > 0


def test_density_is_exposure_over_elapsed_time_and_area():
    model = _run(6)
    edges = model.edge_counts()
    elapsed = model.steps * model.tick_minutes
    used = edges[edges["pedestrian_minutes"] > 0]
    assert not used.empty
    for _, row in used.iterrows():
        area = row["length_m"] * max(row["width_m"], 0.5)
        assert row["mean_density_per_m2"] == pytest.approx(
            row["pedestrian_minutes"] / (elapsed * area), abs=1e-6)
        assert row["peak_density_per_m2"] == pytest.approx(
            row["peak_pedestrians"] / area, abs=1e-6)
        assert row["peak_pedestrians"] >= 1


def test_recording_changes_nothing_about_the_simulation():
    """Trajectory logging and exposure are observation: identical outcomes."""
    plain = KapanModel(network=build_toy_network(), n_pedestrians=12, rng=5)
    recording = KapanModel(network=build_toy_network(), n_pedestrians=12, rng=5,
                           record_trajectories=True, trajectory_stride=1)
    plain.run_until_clear(max_steps=720)
    recording.run_until_clear(max_steps=720)
    pd.testing.assert_frame_equal(plain.trip_table(), recording.trip_table())
    pd.testing.assert_frame_equal(plain.timeseries(), recording.timeseries())
    assert not recording.trajectory_table().empty
    assert plain.trajectory_table().empty


def test_trajectory_table_shape_and_stride():
    model = KapanModel(network=build_toy_network(), n_pedestrians=12, rng=5,
                       record_trajectories=True, trajectory_stride=2)
    for _ in range(3):
        model.step()
    table = model.trajectory_table()
    assert list(table.columns) == ["tick", "minute", "agent_id", "profile", "x", "y",
                                   "segment_u", "segment_v"]
    # Every tick logs ceil(12 / 2) = 6 agents (agent order is the population).
    assert len(table) == 3 * 6
    assert sorted(table["tick"].unique().tolist()) == [1, 2, 3]
    assert table[["x", "y"]].notna().all().all()
    assert table["profile"].notna().all()


def test_heading_stats_are_per_walker_and_bounded():
    model = _run(6)
    heading = model.heading_stats()
    assert list(heading.columns) == ["agent_id", "heading_mean_deg",
                                     "heading_sd_deg", "heading_n"]
    assert len(heading) >= 1
    assert (heading["heading_n"] > 0).all()
    assert heading["heading_mean_deg"].between(-180, 180).all()
    # Linear SD of a heading in degrees can never be negative or > 180.
    assert heading["heading_sd_deg"].between(0, 180).all()


def test_edge_metadata_and_profile_tables():
    model = _run(4)
    edges = model.edge_counts()
    for column in ("width_m", "width_source", "pedestrian_minutes",
                   "peak_pedestrians", "mean_density_per_m2", "peak_density_per_m2"):
        assert column in edges.columns, column
    # The per-profile split stays entries-only: exposure is a whole-run total.
    by_profile = model.edge_counts_by_profile()
    assert "pedestrian_minutes" not in by_profile.columns
    assert "profile" in by_profile.columns


def test_analysis_columns_are_reproducible():
    a, b = _run(5), _run(5)
    pd.testing.assert_frame_equal(a.edge_counts(), b.edge_counts())
