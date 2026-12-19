"""Blockage semantics: reroute first, then attempt-or-give-up by tolerance.

The rule (2026-12-19): a closed lane carries a ``blockage`` severity (0-1).
At the junction a walker first tries to re-plan around it; with no
alternative, it crosses only when ``blockage_tolerance >= blockage`` (and
then slowly), otherwise it is stranded. Deterministic, no probability.
"""

from __future__ import annotations

import networkx as nx

from kapan_abm.model import KapanModel
from kapan_abm.network import StreetNetwork
from kapan_abm.route_choice import RoutePreferences


def line_network() -> StreetNetwork:
    """A -200 m- B -200 m- C, a single corridor with no alternative."""
    g = nx.Graph()
    g.add_edge("A", "B", length_m=200.0, lit=True, steps=False, crowding=0.0, passable=True)
    g.add_edge("B", "C", length_m=200.0, lit=True, steps=False, crowding=0.0, passable=True)
    positions = {"A": (0.0, 0.0), "B": (200.0, 0.0), "C": (400.0, 0.0)}
    return StreetNetwork(graph=g, positions=positions, name="line")


def prefs(tolerance: float, speed: float | None = 72.0) -> RoutePreferences:
    return RoutePreferences(label=f"tol{tolerance}", blockage_tolerance=tolerance,
                            speed_m_per_min=speed)


def run_one(tolerance: float, blockage: float, close: bool = True) -> KapanModel:
    model = KapanModel(network=line_network(), trips=[("A", "C")],
                       profile_mix=[(prefs(tolerance), 1.0)], rng=1)
    if close:
        model.close_edges([("B", "C")], blockage=blockage)
    model.run_until_clear(max_steps=240)
    return model


def test_low_tolerance_gives_up_when_no_alternative_exists():
    # 0.05 < 0.25: the PWD-like walker cannot get past the debris.
    model = run_one(tolerance=0.05, blockage=0.25)
    summary = model.summary()
    assert summary["stranded"] == 1
    assert summary["arrived"] == 0


def test_high_tolerance_crosses_but_slower_than_an_open_lane():
    open_run = run_one(tolerance=0.9, blockage=0.25, close=False)
    closed_run = run_one(tolerance=0.9, blockage=0.25)
    open_trip = open_run.trip_table().iloc[0]
    closed_trip = closed_run.trip_table().iloc[0]
    assert bool(closed_trip["arrived"])
    # Speed factor = 0.9 / (0.9 + 0.25) on the blocked leg: its 200 m consume
    # 255.3 flat-equivalent m, i.e. 55.3 extra m at 72 m/min = 0.768 min more
    # than the open run (hand-computed, not read off the output).
    delta = float(closed_trip["travel_min"]) - float(open_trip["travel_min"])
    assert abs(delta - 0.768) < 0.05


def test_structural_block_stops_everyone():
    # Severity 1.0 (a collapsed structure): no profile prior is >= 1.
    model = run_one(tolerance=0.9, blockage=1.0)
    assert model.summary()["stranded"] == 1


def test_reroute_is_tried_before_giving_up():
    # Two parallel routes A-B-C (400 m) and A-D-C (420 m). The walker plans
    # the shorter one, then B-C is closed mid-run: it must reroute rather
    # than give up, even with the lowest tolerance prior.
    g = nx.Graph()
    for u, v, length in (("A", "B", 200.0), ("B", "C", 200.0),
                        ("A", "D", 210.0), ("D", "C", 210.0)):
        g.add_edge(u, v, length_m=length, lit=True, steps=False,
                   crowding=0.0, passable=True)
    net = StreetNetwork(graph=g, positions={
        "A": (0.0, 0.0), "B": (200.0, 0.0), "C": (400.0, 0.0),
        "D": (200.0, 120.0)}, name="two-route")
    model = KapanModel(network=net, trips=[("A", "C")],
                       profile_mix=[(prefs(0.01), 1.0)], rng=1)
    model.step()
    model.close_edges([("B", "C")], blockage=0.25)
    model.run_until_clear(max_steps=240)
    summary = model.summary()
    assert summary["stranded"] == 0
    assert summary["reroutes"] == 1
