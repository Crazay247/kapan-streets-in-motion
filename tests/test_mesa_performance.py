"""Mesa performance-path tests: the fast paths must be the same paths.

The routing cache (single-source Dijkstra trees per profile and source) and
the O(1) active/arrival bookkeeping are optimisation-only changes. Their
correctness contract is equivalence with the straightforward computation:

* ``find_route`` returns exactly what a per-trip ``nx.dijkstra_path`` with a
  ``RoutePreferences.cost`` callable returns (cross-checked below against
  NetworkX directly - two independent routes to the same answer);
* closing a segment invalidates the cache, so no stale route survives;
* the running arrival-time mean equals the mean recomputed from the trip
  table;
* a parallel ensemble returns the serial ensemble's results, because the
  per-seed models - and therefore their RNG streams - do not change when
  they run in worker processes.
"""

from __future__ import annotations

import networkx as nx
import pandas as pd
import pytest

from kapan_abm.ensemble import run_ensemble
from kapan_abm.model import KapanModel
from kapan_abm.network import build_toy_network
from kapan_abm.route_choice import RoutePreferences, make_cost_function


@pytest.mark.parametrize(
    "prefs",
    [
        RoutePreferences(label="zero"),
        RoutePreferences(label="averse", w_unlit=0.5, w_crowding=0.3, step_penalty_m=60.0),
        RoutePreferences(label="night", w_unlit=1.1, w_crowding=-0.35, step_penalty_m=30.0),
    ],
)
def test_find_route_matches_direct_dijkstra(prefs):
    model = KapanModel(network=build_toy_network(), n_pedestrians=1, rng=1)
    nodes = sorted(model.graph.nodes)
    for origin in nodes:
        for destination in nodes:
            if origin == destination:
                continue
            expected = nx.dijkstra_path(
                model.route_graph, origin, destination,
                weight=make_cost_function(prefs),
            )
            assert model.find_route(prefs, origin, destination) == expected


def test_route_cache_is_invalidated_by_closure():
    model = KapanModel(network=build_toy_network(), n_pedestrians=1, rng=1)
    prefs = RoutePreferences(label="zero")

    assert model.find_route(prefs, "n01", "n10") == ["n01", "n10"]

    model.close_edges([("n01", "n10")])
    rerouted = model.find_route(prefs, "n01", "n10")
    assert rerouted is not None
    assert ("n01", "n10") not in list(zip(rerouted, rerouted[1:]))
    # Either way round the block is 100 + 100 m of street.
    walked = sum(model.graph[u][v]["length_m"] for u, v in zip(rerouted, rerouted[1:]))
    assert walked == pytest.approx(200.0)

    model.reopen_edges([("n01", "n10")])
    assert model.find_route(prefs, "n01", "n10") == ["n01", "n10"]


def test_unreachable_route_returns_none_and_strands():
    model = KapanModel(
        network=build_toy_network(), n_pedestrians=1, trips=[("n01", "n10")], rng=1
    )
    model.close_edges(
        [("n01", "n10"), ("n01", "n00"), ("n01", "n11"), ("n01", "n02")]
    )
    assert model.find_route(RoutePreferences(), "n01", "n10") is None


def test_active_count_and_running_mean_match_trip_table():
    model = KapanModel(network=build_toy_network(), n_pedestrians=20, rng=5)
    assert model.n_active == 20

    model.run_until_clear()
    trips = model.trip_table()
    arrived = trips[trips["arrived"]]

    assert model.n_active == 0
    assert model.mean_travel_min() == pytest.approx(
        round(float(arrived["travel_min"].mean()), 3), abs=1e-9
    )
    assert model.summary()["arrived"] == int(arrived.shape[0])


def test_parallel_ensemble_matches_serial():
    kwargs = dict(network=build_toy_network(), n_pedestrians=15)
    serial = run_ensemble(seeds=(0, 1, 2), **kwargs)
    parallel = run_ensemble(seeds=(0, 1, 2), n_workers=2, **kwargs)

    pd.testing.assert_frame_equal(serial["summary"], parallel["summary"])

    serial_edges = serial["edges"].sort_values(["u", "v"]).reset_index(drop=True)
    parallel_edges = parallel["edges"].sort_values(["u", "v"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(serial_edges, parallel_edges)

    serial_trips = serial["trips"].sort_values(["seed", "agent_id"]).reset_index(drop=True)
    parallel_trips = parallel["trips"].sort_values(["seed", "agent_id"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(serial_trips, parallel_trips)
