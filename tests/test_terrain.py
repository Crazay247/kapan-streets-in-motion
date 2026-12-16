"""Terrain (gradient) behaviour tests - hand-derived expected values.

Every number below is computed on paper from the stated segment lengths,
elevations and weights. The gradient cost term is, by design::

    share  = clamp(|gradient| / 0.10, 0, 1)        # gradient as a fraction
    cost  += length * w_uphill * share             # if climbing
    cost  += length * w_downhill * share           # if descending

so a 10% climb costs the full ``w_uphill`` share and the term saturates
there. Speed uses Tobler's hiking function normalised to 1.0 on the flat
(see ``agents.tobler_speed_factor``): factor(S) = exp(-3.5*|S+0.05|) /
exp(-3.5*0.05), clamped to [0.25, 1.20]. Hence factor(0) = 1 exactly,
factor(+0.10) = exp(-0.35) = 0.7047 and factor(-0.10) = 1.0 (because
|-0.10 + 0.05| = 0.05, the flat value).
"""

from __future__ import annotations

import warnings

import networkx as nx
import pytest

from kapan_abm.agents import tobler_speed_factor
from kapan_abm.model import KapanModel
from kapan_abm.network import StreetNetwork, validate_network
from kapan_abm.profiles import PROFILES
from kapan_abm.route_choice import RoutePreferences


def _edge(length, elev_u, elev_v, **extra):
    return {
        "length_m": float(length), "lit": True, "steps": False, "crowding": 0.0,
        "passable": True, "kind": "street", "name": "",
        "elev_u": float(elev_u), "elev_v": float(elev_v),
        "ascent_m": max(float(elev_v) - float(elev_u), 0.0),
        "descent_m": max(float(elev_u) - float(elev_v), 0.0),
        "slope_pct": abs(float(elev_v) - float(elev_u)) / float(length) * 100.0,
        **extra,
    }


def diamond_with_hill():
    """A-B-D over a hill (200 m) versus A-C-D gentle (280 m), D 10 m above A.

    A=100, B=125, C=105, D=110. Forward : A-B is +25 m over 100 m (25%),
    B-D is -15 m over 100 m. Reverse swaps the signs. A-C and C-D are each
    +5 m over 140 m (3.571%).
    """
    g = nx.Graph()
    pos = {"A": (0.0, 0.0), "B": (100.0, 0.0), "C": (70.0, 80.0), "D": (200.0, 0.0)}
    for n, (x, y) in pos.items():
        g.add_node(n, x=x, y=y)
    g.add_edge("A", "B", **_edge(100, 100, 125), elev_u_node="A", elev_v_node="B")
    g.add_edge("B", "D", **_edge(100, 125, 110), elev_u_node="B", elev_v_node="D")
    g.add_edge("A", "C", **_edge(140, 100, 105), elev_u_node="A", elev_v_node="C")
    g.add_edge("C", "D", **_edge(140, 105, 110), elev_u_node="C", elev_v_node="D")
    return StreetNetwork(graph=g, positions=pos, name="hill_diamond")


def test_gradient_cost_arithmetic_by_hand():
    """100 m at +10% with w_uphill=1: share = 0.10/0.10 = 1, cost 100*2 = 200.

    At +5%: share 0.5, cost 150. At -20% with w_downhill=0.6: share capped
    at 1, cost 100*1.6 = 160. Flat always costs length.
    """
    prefs = RoutePreferences(w_uphill=1.0, w_downhill=0.6)
    base = {"length_m": 100.0, "lit": True, "steps": False, "crowding": 0.0}
    assert prefs.cost({**base, "gradient_pct": 10.0}) == pytest.approx(200.0)
    assert prefs.cost({**base, "gradient_pct": 5.0}) == pytest.approx(150.0)
    assert prefs.cost({**base, "gradient_pct": -20.0}) == pytest.approx(160.0)
    assert prefs.cost({**base, "gradient_pct": 0.0}) == pytest.approx(100.0)
    # No gradient attribute (today's networks): unchanged baseline cost.
    assert prefs.cost(base) == pytest.approx(100.0)


def test_uphill_detour_and_direction_asymmetry():
    """w_uphill=1.0, w_downhill=0 on the hill diamond.

    Forward A->D : hill route 100*2 + 100 = 300; gentle route
    2 * 140 * (1 + 5/140/0.10) = 2 * 140 * 1.3571 = 380. Hill route wins.
    Reverse D->A : hill route is still 200 + 100 = 300, but the gentle
    route is now all downhill (280). Gentle route wins. Same pair,
    opposite directions, different choice - zero weights pick the hill
    route (200 m) both ways.
    """
    net = diamond_with_hill()
    model = KapanModel(network=net, trips=[("A", "D")], rng=1)
    zero = RoutePreferences(label="zero")
    assert model.find_route(zero, "A", "D") == ["A", "B", "D"]
    assert model.find_route(zero, "D", "A") == ["D", "B", "A"]

    climber = RoutePreferences(label="climber", w_uphill=1.0, w_downhill=0.0)
    assert model.find_route(climber, "A", "D") == ["A", "B", "D"]
    assert model.find_route(climber, "D", "A") == ["D", "C", "A"]


def test_tobler_factor_hand_values():
    assert tobler_speed_factor(0.0) == 1.0
    assert tobler_speed_factor(0.10) == pytest.approx(0.7047, abs=1e-3)   # exp(-0.35)
    assert tobler_speed_factor(-0.10) == pytest.approx(1.0)               # |-0.05| = flat
    assert tobler_speed_factor(-0.05) == pytest.approx(1.191, abs=1e-3)   # exp(+0.175), Tobler peak
    # Monotonic slowing uphill from the flat, and clamped at both ends.
    assert tobler_speed_factor(0.05) < 1.0
    assert tobler_speed_factor(0.20) < tobler_speed_factor(0.10)
    assert tobler_speed_factor(2.0) == 0.25


def test_uphill_trip_takes_longer_by_tobler_hand_value():
    """One 100 m edge climbing 10 m (S = +0.10) at 72 m/min.

    Factor exp(-0.35) = 0.7047, so the segment consumes 100/0.7047 = 141.9
    flat-equivalent metres: travel time 141.9/72 = 1.971 min, against
    100/72 = 1.389 min on the flat (and on the -10% reverse, whose factor
    is exactly 1.0).
    """
    g = nx.Graph()
    g.add_node("A", x=0.0, y=0.0); g.add_node("B", x=100.0, y=0.0)
    g.add_edge("A", "B", **_edge(100, 100, 110), elev_u_node="A", elev_v_node="B")
    net = StreetNetwork(graph=g, positions={"A": (0.0, 0.0), "B": (100.0, 0.0)}, name="one_hill")

    up = KapanModel(network=net, trips=[("A", "B")], rng=1)
    up.run_until_clear()
    assert up.trip_table().iloc[0]["travel_min"] == pytest.approx(1.971, abs=0.01)
    assert up.trip_table().iloc[0]["climb_m"] == pytest.approx(10.0)
    assert up.trip_table().iloc[0]["descent_m"] == pytest.approx(0.0)

    down = KapanModel(network=net, trips=[("B", "A")], rng=1)
    down.run_until_clear()
    assert down.trip_table().iloc[0]["travel_min"] == pytest.approx(100 / 72, abs=0.01)
    assert down.trip_table().iloc[0]["descent_m"] == pytest.approx(10.0)


def test_flat_elevation_is_bit_identical_to_no_terrain():
    """Same trips, same seed: flat elevation data must change nothing.

    The reference run has no elevation attributes and zero weights; the
    terrain run has every junction at 100 m and nonzero gradient weights.
    Routes and travel times must match exactly, trip for trip.
    """
    trips = [("A", "D"), ("D", "A"), ("A", "B"), ("C", "B")]

    plain_net = diamond_with_hill()
    for _u, _v, d in plain_net.graph.edges(data=True):
        for k in ("elev_u", "elev_v", "ascent_m", "descent_m", "slope_pct",
                  "elev_u_node", "elev_v_node"):
            d.pop(k, None)
    plain = KapanModel(network=plain_net, trips=trips,
                       prefs=RoutePreferences(label="zero"), rng=3)
    plain.run_until_clear()

    flat_net = diamond_with_hill()
    for _u, _v, d in flat_net.graph.edges(data=True):
        d.update(elev_u=100.0, elev_v=100.0, ascent_m=0.0, descent_m=0.0, slope_pct=0.0)
    flat = KapanModel(network=flat_net, trips=trips,
                      prefs=RoutePreferences(label="grad", w_uphill=2.0, w_downhill=1.0), rng=3)
    flat.run_until_clear()

    a = plain.trip_table()[["origin", "destination", "travel_min", "travelled_m", "route"]]
    b = flat.trip_table()[["origin", "destination", "travel_min", "travelled_m", "route"]]
    assert a.equals(b)


def test_srtm_elevation_is_refused_for_lane_slope():
    """Coarse SRTM-tagged elevation must not steer routes or speed.

    With w_uphill=3 the hill route would be avoided if the gradient were
    trusted; refusal means the zero-weight (shortest) route is kept, the
    trip takes flat time, and a warning names the reason.
    """
    g = nx.Graph()
    g.add_node("A", x=0.0, y=0.0); g.add_node("B", x=100.0, y=0.0)
    coarse = {"elev_source": "srtm90m", "dem_resolution_m": 90.0}
    g.add_edge("A", "B", **_edge(100, 100, 110), elev_u_node="A", elev_v_node="B", **coarse)
    net = StreetNetwork(graph=g, positions={"A": (0.0, 0.0), "B": (100.0, 0.0)}, name="coarse")
    prefs = RoutePreferences(label="climber", w_uphill=3.0)
    with pytest.warns(UserWarning, match="SRTM|coarse|resolution"):
        model = KapanModel(network=net, trips=[("A", "B")], prefs=prefs, rng=1)
        assert model.terrain_enabled is False
        model.run_until_clear()
    assert model.trip_table().iloc[0]["travel_min"] == pytest.approx(100 / 72, abs=0.01)


def test_validate_network_flags_inconsistent_terrain():
    """ascent - descent must reproduce elev_v - elev_u (10 m here, not 25)."""
    g = nx.Graph()
    g.add_node("A", x=0.0, y=0.0); g.add_node("B", x=100.0, y=0.0)
    bad = _edge(100, 100, 110)
    bad["ascent_m"] = 25.0
    g.add_edge("A", "B", **bad, elev_u_node="A", elev_v_node="B")
    with pytest.raises(ValueError, match="ascent|elev"):
        validate_network(g)

    steep = _edge(100, 100, 180)  # 80% grade, no steps flag
    g2 = nx.Graph()
    g2.add_node("A", x=0.0, y=0.0); g2.add_node("B", x=100.0, y=0.0)
    g2.add_edge("A", "B", **steep, elev_u_node="A", elev_v_node="B")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(UserWarning, match="80|60|steps"):
            validate_network(g2)


def test_profile_gradient_priors_are_ordered_and_labelled():
    """PWD is the most gradient-sensitive, then elderly; male is mildest."""
    assert PROFILES["P0_male"].prefs.w_uphill == 0.4
    assert (
        PROFILES["P4_pwd"].prefs.w_uphill
        > PROFILES["P3_elderly"].prefs.w_uphill
        > PROFILES["P1_female"].prefs.w_uphill
        > PROFILES["P0_male"].prefs.w_uphill
        > 0.0
    )
    assert PROFILES["P1_female"].prefs.w_unlit == pytest.approx(1.10)
    assert PROFILES["P4_pwd"].prefs.speed_m_per_min == 45.0
    for name in ("P1_female", "P4_pwd"):
        assert "prior" in PROFILES[name].prefs.source.lower()
        assert "gradient" in PROFILES[name].rationale.lower()


def _two_node(**edge_extra):
    g = nx.Graph()
    g.add_node("A", x=0.0, y=0.0); g.add_node("B", x=100.0, y=0.0)
    attrs = {"length_m": 100.0, "lit": True, "lit_class": True, "lit_spine": False,
             "steps": False, "crowding": 0.0, "passable": True, "kind": "street", "name": ""}
    attrs.update(edge_extra)
    g.add_edge("A", "B", **attrs)
    return StreetNetwork(graph=g, positions={"A": (0.0, 0.0), "B": (100.0, 0.0)}, name="two")


def test_staggered_departure_waits_then_walks():
    """Departure at t=5 on a 100 m edge at 72 m/min: no movement before
    the clock reaches 5, then 100/72 = 1.389 min of walking."""
    model = KapanModel(network=_two_node(), trips=[("A", "B", 5.0)], rng=1)
    agent = model._all_pedestrians[0]
    assert agent.departure_min == pytest.approx(5.0)
    for _ in range(4):
        model.step()
    assert agent.travelled_m == 0.0
    model.run_until_clear()
    assert agent.travel_min() == pytest.approx(100 / 72, abs=0.01)


def test_lighting_by_time_flips_at_dusk():
    """lit_class=True before dusk, lit_spine=False from dusk_minute=2.5
    (the tick whose end-of-tick clock first reaches 2.5, i.e. tick 3)."""
    model = KapanModel(network=_two_node(), trips=[("A", "B")], rng=1,
                       lighting_by_time=True, dusk_minute=2.5)
    model.step(); model.step()
    assert model.graph["A"]["B"]["lit"] is True
    model.step()
    assert model.graph["A"]["B"]["lit"] is False


def test_emergent_crowding_sees_occupancy():
    """Four walkers all starting A->D on the hill diamond sit on A-B after
    tick 1 (100 m edges, 72 m budget), so A-B crowding must be > 0 from
    tick 1's update and the unused gentle edge stays at 0."""
    net = diamond_with_hill()
    for _u, _v, d in net.graph.edges(data=True):
        d.pop("slope_pct", None)
    model = KapanModel(network=net, trips=[("A", "D")] * 4, rng=1,
                       emergent_crowding=True)
    model.step()
    assert model.graph["A"]["B"]["crowding"] > 0.0
    assert model.graph["A"]["C"]["crowding"] == 0.0


# ---------------------------------------------------------------------------
# scripts/build_terrain.py pure helpers (no rasterio needed)
# ---------------------------------------------------------------------------
import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_build_terrain():
    spec = importlib.util.spec_from_file_location(
        "kapan_build_terrain_test", REPO_ROOT / "scripts" / "build_terrain.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_profile_stats_hand_values():
    """Samples 100, 102, 99, 103: +2, -3, +4 -> ascent 6, descent 3, net +3.

    Total variation 9 m over a 30 m edge is a mean absolute gradient of
    9/30 = 30%.
    """
    bt = _load_build_terrain()
    stats = bt.profile_stats([100.0, 102.0, 99.0, 103.0])
    assert stats["ascent_m"] == pytest.approx(6.0)
    assert stats["descent_m"] == pytest.approx(3.0)
    assert stats["net_m"] == pytest.approx(3.0)
    assert bt.mean_slope_pct([100.0, 102.0, 99.0, 103.0], 30.0) == pytest.approx(30.0)


def test_sample_profile_hits_endpoints_and_spacing():
    """A straight 20 m profile at 5 m spacing samples 0, 5, 10, 15, 20 m."""
    bt = _load_build_terrain()
    points, elevations = bt.sample_profile(
        [(0.0, 0.0), (20.0, 0.0)], sampler=lambda x, y: 100.0 + x * 0.5, spacing_m=5.0
    )
    assert [p[0] for p in points] == [0.0, 5.0, 10.0, 15.0, 20.0]
    assert elevations == pytest.approx([100.0, 102.5, 105.0, 107.5, 110.0])


def test_build_heightmap_shape_and_source(tmp_path):
    """5x4 grid at 10 m over a 40x30 m bbox following elev = 100 + x/10."""
    bt = _load_build_terrain()
    grid = bt.build_heightmap(
        sampler=lambda x, y: 100.0 + x / 10.0,
        bounds=(0.0, 40.0, 0.0, 30.0),
        spacing_m=10.0,
        source="synthetic-test-dem",
        resolution_m=10.0,
    )
    assert grid["cols"] == 5 and grid["rows"] == 4
    assert grid["values"][0][0] == pytest.approx(100.0)
    assert grid["values"][0][-1] == pytest.approx(104.0)
    assert grid["source"] == "synthetic-test-dem"
    assert grid["resolution_m"] == 10.0

