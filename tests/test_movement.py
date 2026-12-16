"""Continuous pathway movement: position, lanes, heterogeneity, interaction.

The contract this file pins:

* with every new mechanism off, the walker reproduces the stage-1
  junction-hopping model **exactly** (golden trip table captured from it);
* a walker is always at a real arclength position on the segment it is
  walking, following the drawn geometry, never a straight-line shortcut;
* keep-left puts opposing flows on opposite sides of one lane;
* jitter is seeded, bounded and absent at zero (so the baseline RNG stream
  is unchanged);
* interaction can only slow people down, never speed them up;
* a closure can never teleport a walker backwards.
"""

from __future__ import annotations

import networkx as nx
import pytest

from kapan_abm.agents import crowd_speed_factor
from kapan_abm.model import KapanModel
from kapan_abm.network import StreetNetwork, build_toy_network


def line_network() -> StreetNetwork:
    """A -200 m- B -200 m- C, straight, 6 m wide."""
    g = nx.Graph()
    for u, v in (("A", "B"), ("B", "C")):
        g.add_edge(
            u, v, length_m=200.0, width_m=6.0, lit=True, steps=False,
            crowding=0.0, passable=True,
        )
    positions = {"A": (0.0, 0.0), "B": (200.0, 0.0), "C": (400.0, 0.0)}
    return StreetNetwork(graph=g, positions=positions, name="line")


#: (origin, destination, route, arrival_min, travelled_m) for toy seed 99,
#: 20 pedestrians - captured from the stage-1 junction walker before the
#: continuous core replaced it. Equality here is the "no regression" proof.
GOLDEN = [
    ("n11", "n12", "n11>n12", 1.389, 100.0),
    ("n11", "n22", "n11>n21>n22", 2.778, 200.0),
    ("n02", "n11", "n02>n01>n11", 2.778, 200.0),
    ("n11", "n12", "n11>n12", 1.389, 100.0),
    ("n22", "n02", "n22>n12>n02", 2.778, 200.0),
    ("n02", "n10", "n02>n01>n10", 3.353, 241.421),
    ("n02", "n10", "n02>n01>n10", 3.353, 241.421),
    ("n22", "n10", "n22>n12>n11>n10", 4.167, 300.0),
    ("n20", "n00", "n20>n10>n00", 2.778, 200.0),
    ("n02", "n20", "n02>n01>n10>n20", 4.742, 341.421),
    ("n11", "n22", "n11>n21>n22", 2.778, 200.0),
    ("n10", "n12", "n10>n11>n12", 2.778, 200.0),
    ("n12", "n11", "n12>n11", 1.389, 100.0),
    ("n01", "n00", "n01>n00", 1.389, 100.0),
    ("n02", "n00", "n02>n01>n00", 2.778, 200.0),
    ("n01", "n02", "n01>n02", 1.389, 100.0),
    ("n12", "n10", "n12>n11>n10", 2.778, 200.0),
    ("n21", "n22", "n21>n22", 1.389, 100.0),
    ("n20", "n12", "n20>n10>n11>n12", 4.167, 300.0),
    ("n20", "n12", "n20>n10>n11>n12", 4.167, 300.0),
]


def test_continuous_state_baseline_matches_stage1_walker():
    model = KapanModel(network=build_toy_network(), n_pedestrians=20, rng=99)
    model.run_until_clear()
    rows = [
        (r.origin, r.destination, r.route, r.arrival_min, r.travelled_m)
        for r in model.trip_table().itertuples()
    ]
    assert rows == GOLDEN
    assert model.mean_travel_min() == 2.725


def test_walker_is_on_the_segment_with_arclength_position():
    model = KapanModel(
        network=line_network(), trips=[("A", "C")], rng=1,
        lane_offset=False,
    )
    agent = model.agents[0]
    model.step()
    assert agent._seg == ("A", "B")
    assert agent.s_m == pytest.approx(72.0)
    assert (agent.x, agent.y) == pytest.approx((72.0, 0.0))
    assert agent.heading == pytest.approx((1.0, 0.0))

    model.step()  # 144 m: still on A-B
    assert agent._seg == ("A", "B")
    model.step()  # 216 m: 16 m into B-C
    assert agent._seg == ("B", "C")
    assert agent.s_m == pytest.approx(16.0)
    assert (agent.x, agent.y) == pytest.approx((216.0, 0.0))


def test_position_follows_the_drawn_geometry_not_a_straight_line():
    g = nx.Graph()
    g.add_edge(
        "A", "B", length_m=200.0, width_m=4.0, lit=True, steps=False,
        crowding=0.0, passable=True,
        geometry=[(0.0, 0.0), (100.0, 0.0), (100.0, 100.0)],
    )
    net = StreetNetwork(graph=g, positions={"A": (0.0, 0.0), "B": (100.0, 100.0)})
    model = KapanModel(network=net, trips=[("A", "B")], rng=1, lane_offset=False)
    agent = model.agents[0]
    model.step()
    model.step()  # 144 m along a 200 m drawn L: 44 m up the second leg
    assert agent.s_m == pytest.approx(144.0)
    assert agent.x == pytest.approx(100.0)
    assert agent.y == pytest.approx(44.0)
    assert agent.heading == pytest.approx((0.0, 1.0))


def test_keep_left_puts_opposing_walkers_on_opposite_sides():
    model = KapanModel(
        network=line_network(), trips=[("A", "C"), ("C", "A")], rng=1,
    )
    model.step()
    forward, backward = model.agents
    # width 6 m -> 1.5 m lateral (clamped), on each walker's own left.
    assert forward.y == pytest.approx(1.5)
    assert backward.y == pytest.approx(-1.5)


def test_lane_offset_changes_no_travel_time():
    def run(lane_offset):
        m = KapanModel(
            network=build_toy_network(), n_pedestrians=20, rng=99,
            lane_offset=lane_offset,
        )
        m.run_until_clear()
        return [r.arrival_min for r in m.trip_table().itertuples()]

    assert run(True) == run(False)


def test_zero_jitter_is_absent_and_positive_jitter_is_seeded_and_bounded():
    def factors(**kw):
        m = KapanModel(network=build_toy_network(), n_pedestrians=30, rng=5, **kw)
        return [a.speed_factor for a in m.agents]

    assert set(factors()) == {1.0}

    spread = factors(speed_jitter=0.4)
    assert len(set(spread)) > 1
    assert all(0.5 <= f <= 1.5 for f in spread)

    again = factors(speed_jitter=0.4)
    assert spread == again  # seeded: same run, same factors
    other = factors(speed_jitter=0.4)  # same seed -> same; different seed below
    assert other == again
    m1 = KapanModel(network=build_toy_network(), n_pedestrians=30, rng=5, speed_jitter=0.4)
    m2 = KapanModel(network=build_toy_network(), n_pedestrians=30, rng=6, speed_jitter=0.4)
    assert [a.speed_factor for a in m1.agents] != [a.speed_factor for a in m2.agents]


def test_crowd_factor_is_a_documented_monotone_prior():
    assert crowd_speed_factor(0.0) == pytest.approx(1.0)
    assert crowd_speed_factor(0.5) == pytest.approx(1.0)  # free-flow density
    assert crowd_speed_factor(3.0) == pytest.approx(0.3)  # floor
    values = [crowd_speed_factor(d) for d in (0.0, 0.7, 1.0, 2.0, 3.0, 9.0)]
    assert values == sorted(values, reverse=True)
    assert all(0.3 <= v <= 1.0 for v in values)


def test_density_interaction_slows_a_crowded_lane():
    def run(interaction):
        g = nx.Graph()
        g.add_edge(
            "A", "B", length_m=200.0, width_m=1.0, lit=True, steps=False,
            crowding=0.0, passable=True,
        )
        net = StreetNetwork(graph=g, positions={"A": (0.0, 0.0), "B": (200.0, 0.0)})
        m = KapanModel(
            network=net, trips=[("A", "B")] * 400, rng=3,
            pedestrian_interaction=interaction,
        )
        m.run_until_clear()
        return [r.travel_min for r in m.trip_table().itertuples()]

    free = run(False)
    queued = run(True)
    # 400 walkers on 200 m x 1 m is 2 walkers/m2: the density prior bites.
    assert sum(queued) > sum(free)


def test_leader_lookahead_caps_only_when_close_and_slower():
    model = KapanModel(
        network=line_network(), trips=[("A", "C")], rng=1,
        pedestrian_interaction=True,
    )
    agent = model.agents[0]
    agent._leader_gap_m, agent._leader_speed = 1.5, 36.0
    assert agent._leader_factor(72.0) == pytest.approx(0.25)
    agent._leader_gap_m = 0.0
    assert agent._leader_factor(72.0) == pytest.approx(0.2)  # documented floor
    agent._leader_gap_m = 3.0
    assert agent._leader_factor(72.0) == 1.0  # at the lookahead gap: no cap
    agent._leader_gap_m, agent._leader_speed = 10.0, 1.0
    assert agent._leader_factor(72.0) == 1.0  # beyond the lookahead gap
    agent._leader_gap_m, agent._leader_speed = 1.0, 90.0
    assert agent._leader_factor(72.0) == 1.0  # a faster leader blocks nobody


def test_substeps_do_not_change_the_baseline():
    def run(substeps):
        m = KapanModel(
            network=build_toy_network(), n_pedestrians=20, rng=99,
            substeps=substeps,
        )
        m.run_until_clear()
        return [r.arrival_min for r in m.trip_table().itertuples()]

    one = run(1)
    many = run(4)
    assert many == pytest.approx(one, abs=1e-6)


def test_a_closure_never_teleports_a_walker():
    model = KapanModel(
        network=line_network(), trips=[("A", "C")], rng=1,
        lane_offset=False,
    )
    agent = model.agents[0]
    model.step()
    model.step()  # 144 m along A-B
    before = agent.x
    model.close_edges([("A", "B")])
    xs = [before]
    for _ in range(6):
        if agent.arrived or agent.stranded:
            break
        model.step()
        xs.append(agent.x)
    assert xs == sorted(xs)  # never walks backwards
    assert agent.arrived  # B -> C remains
    assert agent.reroutes >= 1 or agent.path[:2] == ["A", "B"]


def test_steps_slow_the_walk_when_enabled():
    """A stepped lane is walked slower, at a labelled prior factor."""
    net = line_network()
    net.graph["A"]["B"]["steps"] = True

    def travel(factor):
        m = KapanModel(
            network=net, trips=[("A", "C")], rng=1, step_speed_factor=factor,
        )
        m.run_until_clear()
        row = m.trip_table().iloc[0]
        assert row["steps_m"] == pytest.approx(200.0)
        return float(row["travel_min"])

    # 200 m stepped at half speed + 200 m flat = 600 flat-equivalent metres.
    assert travel(0.5) == pytest.approx(600.0 / 72.0, abs=1e-3)
    assert travel(1.0) == pytest.approx(400.0 / 72.0, abs=1e-3)


def test_step_speed_factor_is_validated():
    with pytest.raises(ValueError, match="step_speed_factor"):
        KapanModel(network=line_network(), trips=[("A", "C")], rng=1, step_speed_factor=0.0)
    with pytest.raises(ValueError, match="step_speed_factor"):
        KapanModel(network=line_network(), trips=[("A", "C")], rng=1, step_speed_factor=1.5)


def test_start_minute_shifts_the_clock_not_the_trip():
    """A run may start at a time of day; travel times are unchanged."""
    def run(**kw):
        m = KapanModel(network=line_network(), trips=[("A", "C")], rng=1, **kw)
        m.run_until_clear()
        return m.trip_table().iloc[0]

    plain = run()
    late = run(start_minute=1060.0)  # 17:40
    assert late.departure_min == pytest.approx(plain.departure_min + 1060.0)
    assert late.arrival_min == pytest.approx(plain.arrival_min + 1060.0)
    assert late.travel_min == pytest.approx(plain.travel_min)


def test_determinism_holds_with_every_mechanism_on():
    def run():
        m = KapanModel(
            network=build_toy_network(), n_pedestrians=25, rng=21,
            speed_jitter=0.2, pedestrian_interaction=True, substeps=3,
        )
        m.run_until_clear()
        return m.trip_table()[["origin", "destination", "route", "arrival_min"]]

    assert run().equals(run())
