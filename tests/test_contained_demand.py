"""Contained home-based demand: every walker starts and ends in the study block.

The website uses this so paths can be read inside the red boundary; the
thesis baseline keeps the gravity demand and is untouched. Home assignment
is houses-weighted (`core_buildings`), reproducible by seed, and every
destination is a walker's home - the end state of the run.
"""

from collections import Counter

import numpy as np
import pandas as pd
import pytest

from kapan_abm.demand import KAPAN_AVG_HOUSEHOLD_SIZE, home_capacity, home_trips


def _nodes() -> pd.DataFrame:
    return pd.DataFrame({
        "node": ["a", "b", "c", "d"],
        "x": [0.0, 100.0, 200.0, 300.0],
        "y": [0.0, 0.0, 0.0, 0.0],
        "core": [True, True, True, False],
        "core_buildings": [10.0, 1.0, 0.0, 50.0],
        "buildings": [10.0, 5.0, 2.0, 50.0],
    })


def test_trips_stay_inside_the_core_and_are_reproducible():
    pairs = home_trips(_nodes(), np.random.default_rng(7), 300)
    assert len(pairs) == 300
    assert {o for o, _ in pairs} <= {"a", "b", "c"}
    assert {d for _, d in pairs} <= {"a", "b", "c"}
    assert all(o != d for o, d in pairs)
    assert pairs == home_trips(_nodes(), np.random.default_rng(7), 300)


def test_homes_follow_houses():
    # a has 10 houses, b has 1, c has none: c is never a home, a dominates.
    pairs = home_trips(_nodes(), np.random.default_rng(3), 600)
    homes = Counter(d for _, d in pairs)
    assert homes["c"] == 0
    assert homes["a"] > homes["b"] > 0


def test_model_routes_only_on_allowed_edges():
    from kapan_abm.model import KapanModel
    from kapan_abm.network import build_toy_network

    net = build_toy_network()
    free = KapanModel(network=net, trips=[("n00", "n11")] * 3, rng=1)
    free.run_until_clear()
    # Exclude the edge the model actually walks first, not a guessed one.
    excluded = frozenset(free._all_pedestrians[0].segments_walked[0])
    allowed = [tuple(e) for e in net.graph.edges() if frozenset(e) != excluded]

    bounded = KapanModel(network=net, trips=[("n00", "n11")] * 3, rng=1,
                         allowed_edges=allowed)
    bounded.run_until_clear()
    assert all(a.arrived for a in bounded._all_pedestrians)
    assert not any(excluded == frozenset(seg)
                   for a in bounded._all_pedestrians for seg in a.segments_walked)


def test_home_trips_respects_a_node_mask():
    nodes = _nodes()
    mask = np.array([True, False, True, False])
    pairs = home_trips(nodes, np.random.default_rng(1), 100, node_mask=mask)
    assert {o for o, _ in pairs} <= {"a", "c"}
    assert {d for _, d in pairs} <= {"a", "c"}


def test_requires_core_junctions():
    empty = _nodes()
    empty["core"] = False
    with pytest.raises(ValueError):
        home_trips(empty, np.random.default_rng(0), 5)
    single = _nodes()
    single["core"] = [True, False, False, False]
    with pytest.raises(ValueError):
        home_trips(single, np.random.default_rng(0), 5)


def test_home_trips_without_household_size_is_unchanged():
    """Golden output of the published draw (seed 7), captured before the
    household-capacity option existed - the default path must stay identical."""
    nodes = pd.DataFrame({
        "node": ["a", "b", "c", "d"],
        "x": [0.0, 100.0, 200.0, 300.0], "y": [0.0, 0.0, 0.0, 0.0],
        "core": [True, True, True, False],
        "core_buildings": [10.0, 5.0, 1.0, 8.0],
    })
    golden = [
        ("a", "b"), ("a", "b"), ("c", "a"), ("b", "a"), ("a", "b"), ("b", "a"),
        ("b", "a"), ("b", "a"), ("b", "c"), ("c", "a"), ("b", "a"), ("b", "a"),
    ]
    assert home_trips(nodes, np.random.default_rng(7), 12) == golden


def test_home_capacity_is_households_times_size():
    """Weights (10, 5, 1) at 4 people per household = capacity (40, 20, 4)."""
    capacity, scale = home_capacity(np.array([10.0, 5.0, 1.0]), 10, 4.0)
    assert capacity.tolist() == [40.0, 20.0, 4.0]
    assert scale == 1.0
    with pytest.raises(ValueError):
        home_capacity(np.array([1.0]), 5, 0.0)


def test_home_capacity_scales_uniformly_above_capacity():
    """32 walkers against 16 capacity: every home scales by exactly 2."""
    capacity, scale = home_capacity(np.array([10.0, 5.0, 1.0]), 32, 1.0)
    assert capacity.tolist() == [20.0, 10.0, 2.0]
    assert scale == 2.0


def test_home_trips_fills_homes_without_exceeding_capacity():
    """16 walkers, capacity (10, 5, 1): the total equals the capacity sum,
    so each home must end exactly at its cap - and d (not core) is never a home."""
    nodes = _nodes()
    nodes["core_buildings"] = [10.0, 5.0, 1.0, 50.0]
    pairs = home_trips(nodes, np.random.default_rng(3), 16, household_size=1.0)
    homes = Counter(d for _, d in pairs)
    assert homes == Counter({"a": 10, "b": 5, "c": 1})
    assert all(o != d for o, d in pairs)


def test_the_kapan_household_average_is_the_census_ratio():
    # 48,463 people / 12,324 households (2011 census, CBS 2012).
    assert KAPAN_AVG_HOUSEHOLD_SIZE == pytest.approx(48463 / 12324)
