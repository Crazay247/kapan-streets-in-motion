"""Model-level tests: conservation, determinism, timing, barrier behaviour.

These are the invariants that make the model's output trustworthy:

* every metre walked is counted exactly once (conservation);
* with zero behavioural weights the route equals the geometric shortest path;
* reported travel time is consistent with distance and speed;
* a closed segment produces a reroute or a stranded pedestrian - never a
  pedestrian that teleports across it.
"""

from __future__ import annotations

import networkx as nx
import pytest

from kapan_abm.model import KapanModel
from kapan_abm.network import StreetNetwork, build_toy_network
from kapan_abm.route_choice import RoutePreferences


def line_network() -> StreetNetwork:
    """A -200 m- B -200 m- C, a single corridor with no alternative."""
    g = nx.Graph()
    g.add_edge("A", "B", length_m=200.0, lit=True, steps=False, crowding=0.0, passable=True)
    g.add_edge("B", "C", length_m=200.0, lit=True, steps=False, crowding=0.0, passable=True)
    positions = {"A": (0.0, 0.0), "B": (200.0, 0.0), "C": (400.0, 0.0)}
    return StreetNetwork(graph=g, positions=positions, name="line")


def test_every_pedestrian_arrives_on_an_open_network():
    model = KapanModel(network=build_toy_network(), n_pedestrians=25, rng=7)
    ticks = model.run_until_clear(max_steps=720)

    summary = model.summary()
    assert summary["arrived"] == 25
    assert summary["stranded"] == 0
    assert summary["unfinished"] == 0
    assert ticks <= 720


def test_traversals_are_conserved():
    """Total segment entries must equal the sum of each trip's segment count.

    A mismatch means a pedestrian moved without being counted, or was counted
    twice - the classic silent bug in a network ABM.
    """
    model = KapanModel(network=build_toy_network(), n_pedestrians=25, rng=11)
    model.run_until_clear()

    trips = model.trip_table()
    assert int(model.edge_counts()["count"].sum()) == int(trips["n_segments"].sum())


def test_zero_weights_walk_the_geometric_shortest_path():
    model = KapanModel(network=build_toy_network(), n_pedestrians=15, rng=3)
    model.run_until_clear()

    for trip in model.trip_table().itertuples():
        expected = nx.shortest_path_length(model.graph, trip.origin, trip.destination, weight="length_m")
        # travelled_m is recorded rounded to 3 decimals; 1 mm tolerance.
        assert trip.travelled_m == pytest.approx(expected, abs=1e-3)


def test_travel_time_matches_distance_and_speed():
    """Walking 72 m/min means time == distance / 72.

    The arrival is detected at the end of a tick, but ``_arrive`` subtracts the
    unspent distance budget, so the recorded time is the time actually walked.
    ``trip_table`` rounds to three decimals, hence the 1 ms tolerance.
    """
    model = KapanModel(network=build_toy_network(), n_pedestrians=20, rng=5, walk_speed_m_per_min=72.0)
    model.run_until_clear()

    for trip in model.trip_table().itertuples():
        exact_min = trip.travelled_m / 72.0
        assert trip.travel_min == pytest.approx(exact_min, abs=1e-3)


def test_same_seed_gives_identical_run():
    def run(seed):
        model = KapanModel(network=build_toy_network(), n_pedestrians=20, rng=seed)
        model.run_until_clear()
        return model.trip_table()[["origin", "destination", "route", "arrival_min"]]

    assert run(99).equals(run(99))


def test_different_seeds_give_different_trips():
    a = KapanModel(network=build_toy_network(), n_pedestrians=20, rng=1)
    b = KapanModel(network=build_toy_network(), n_pedestrians=20, rng=2)
    a.run_until_clear()
    b.run_until_clear()
    assert list(a.trip_table()["route"]) != list(b.trip_table()["route"])


def test_knowledge_rank_keeps_its_own_width_prior():
    from kapan_abm.model import _knowledge_rank
    assert _knowledge_rank({"kind": "lane", "width_m": 2.4}) == 0
    assert _knowledge_rank({"kind": "lane", "width_m": 2.5}) == 1
    # A spine is known regardless of width.
    assert _knowledge_rank({"kind": "spine", "width_m": 1.2}) == 2


def test_pwd_width_floor_prices_narrow_lanes_by_default():
    from kapan_abm.profiles import PROFILES
    net = build_toy_network()
    u, v = next(iter(net.graph.edges()))
    net.graph[u][v]["width_m"] = 2.8
    model = KapanModel(network=net, trips=[("n01", "n10")], rng=1)
    male_graph = model.weighted_graph_for(PROFILES["P0_male"].prefs)
    pwd_graph = model.weighted_graph_for(PROFILES["P4_pwd"].prefs)
    # Default: the lane stays usable for PWD, priced with a steep finite penalty.
    assert male_graph.has_edge(u, v) and pwd_graph.has_edge(u, v)
    male_cost = male_graph[u][v]["perceived_cost_m"]
    pwd_cost = pwd_graph[u][v]["perceived_cost_m"]
    assert pwd_cost > male_cost * 2.5
    assert pwd_cost < 1e5  # finite: a last resort, not a wall
    # PWD is the only profile with a floor; the others keep none.
    assert PROFILES["P4_pwd"].prefs.min_lane_width_m == 3.0
    assert PROFILES["P4_pwd"].prefs.narrow_lane_penalty == 3.0
    for name in ("P0_male", "P1_female", "P2_child", "P3_elderly", "P5_sexual_minority"):
        assert PROFILES[name].prefs.min_lane_width_m == 0.0, name


def test_strict_accessibility_excludes_lanes_below_the_floor():
    from kapan_abm.profiles import PROFILES
    net = build_toy_network()
    u, v = next(iter(net.graph.edges()))
    net.graph[u][v]["width_m"] = 2.8
    model = KapanModel(network=net, trips=[("n01", "n10")], rng=1,
                       strict_accessibility=True)
    pwd_graph = model.weighted_graph_for(PROFILES["P4_pwd"].prefs)
    assert not pwd_graph.has_edge(u, v) and not pwd_graph.has_edge(v, u)


def test_closing_a_segment_strands_a_pedestrian_with_no_alternative():
    model = KapanModel(network=line_network(), n_pedestrians=1, trips=[("A", "C")], rng=1)
    model.close_edges([("B", "C")])
    model.run_until_clear(max_steps=60)

    summary = model.summary()
    assert summary["stranded"] == 1
    assert summary["arrived"] == 0


def test_closing_a_segment_triggers_a_reroute_when_one_exists():
    """Toy block: with the diagonal passage closed, nobody may use it and
    every trip must still arrive."""
    net = build_toy_network()
    net.graph["n01"]["n10"]["passable"] = False

    model = KapanModel(network=net, n_pedestrians=25, rng=13)
    model.run_until_clear()

    assert model.summary()["stranded"] == 0
    assert model.traversals.get(("n01", "n10"), 0) == 0
    assert model.traversals.get(("n10", "n01"), 0) == 0


def test_unknown_trip_endpoint_is_rejected():
    with pytest.raises(ValueError, match="not a junction"):
        KapanModel(network=line_network(), trips=[("A", "Z")], rng=1)


def test_profile_label_reaches_the_output():
    prefs = RoutePreferences(label="lit_averse_test", w_unlit=0.5)
    model = KapanModel(network=build_toy_network(), n_pedestrians=5, prefs=prefs, rng=1)
    assert set(model.trip_table()["profile"]) == {"lit_averse_test"}


def test_unlit_steps_penalty_empties_the_trade_off_segment():
    """The mechanism the thesis depends on, stated as arithmetic:

    passage     141.42 m * (1 + 0.5 unlit) + 60 m steps = 272.13 perceived m
    street detour n01-n00-n10                          = 100 + 100 = 200

    So with an unlit weight of 0.5 and a 60 m step penalty the passage is
    never chosen, while the zero-weight baseline uses it (checked in the same
    test).
    """
    baseline = KapanModel(network=build_toy_network(), n_pedestrians=40, rng=17)
    baseline.run_until_clear()
    assert baseline.traversals.get(("n01", "n10"), 0) + baseline.traversals.get(("n10", "n01"), 0) > 0

    averse = KapanModel(
        network=build_toy_network(),
        n_pedestrians=40,
        prefs=RoutePreferences(label="lit_steps_averse", w_unlit=0.5, step_penalty_m=60.0),
        rng=17,
    )
    averse.run_until_clear()
    assert averse.traversals.get(("n01", "n10"), 0) == 0
    assert averse.traversals.get(("n10", "n01"), 0) == 0
    assert averse.summary()["arrived"] == 40
