"""Route-choice arithmetic tests.

Every expected value below is derived by hand from the stated segment
lengths and weights - not from a previous run of this code. If the formula
in ``route_choice.py`` changes, these numbers must be re-derived on paper
before the test is updated.
"""

from __future__ import annotations

import networkx as nx
import pytest

from kapan_abm.route_choice import RoutePreferences, make_cost_function


def diamond(*, ab_len=100.0, abd_extra=100.0, ac_len=90.0, cd_len=90.0, **edge_attrs):
    """A-B-D (longer, comfortable) versus A-C-D (shorter, penalised).

    ``ab`` and ``ac`` receive ``edge_attrs`` so a test can penalise one arm.
    """
    g = nx.Graph()
    g.add_edge("A", "B", length_m=ab_len, lit=True, steps=False, crowding=0.0)
    g.add_edge("B", "D", length_m=abd_extra, lit=True, steps=False, crowding=0.0)
    g.add_edge("A", "C", length_m=ac_len, **{"lit": True, "steps": False, "crowding": 0.0, **edge_attrs})
    g.add_edge("C", "D", length_m=cd_len, lit=True, steps=False, crowding=0.0)
    return g


def test_zero_weights_is_pure_shortest_path():
    """A-C-D = 90 + 90 = 180 m beats A-B-D = 100 + 100 = 200 m."""
    g = diamond()
    path = nx.dijkstra_path(g, "A", "D", weight=make_cost_function(RoutePreferences()))
    assert path == ["A", "C", "D"]


def test_unlit_penalty_diverts_to_longer_route():
    """w_unlit=0.5 makes A-C cost 90 * 1.5 = 135, so A-C-D = 135 + 90 = 225 m.

    225 > 200 (A-B-D), so the pedestrian takes the longer lit route.
    """
    prefs = RoutePreferences(w_unlit=0.5)
    g = diamond(lit=False)
    path = nx.dijkstra_path(g, "A", "D", weight=make_cost_function(prefs))
    assert path == ["A", "B", "D"]


def test_steps_penalty_diverts_to_longer_route():
    """A fixed step penalty, not a length multiplier.

    A-C-D is 90 + 90 = 180 m; a 60 m step penalty on A-C makes it
    90 + 60 + 90 = 240 > 200 (A-B-D), so the pedestrian takes the long way.
    """
    prefs = RoutePreferences(step_penalty_m=60.0)
    g = diamond(steps=True)
    path = nx.dijkstra_path(g, "A", "D", weight=make_cost_function(prefs))
    assert path == ["A", "B", "D"]


def test_step_penalty_does_not_scale_with_segment_length():
    """The bug this replaced: a long stepped lane used to cost more than a short one.

    Two stepped segments, 50 m and 500 m, same single flight of stairs:
    with a fixed penalty both cost ``length + 60``.
    """
    prefs = RoutePreferences(step_penalty_m=60.0)
    short = {"length_m": 50.0, "lit": True, "steps": True, "crowding": 0.0}
    long = {"length_m": 500.0, "lit": True, "steps": True, "crowding": 0.0}
    assert prefs.cost(short) == pytest.approx(110.0)
    assert prefs.cost(long) == pytest.approx(560.0)
    # The difference is exactly the difference in length, so the step penalty
    # is the same 60 m in both cases.
    assert prefs.cost(long) - prefs.cost(short) == pytest.approx(450.0)


def test_crowding_penalty_inactive_below_threshold():
    """w_crowding=0.4 on a segment with crowding=0.0 adds nothing: A-C-D stays 180 m."""
    prefs = RoutePreferences(w_crowding=0.4)
    g = diamond()
    path = nx.dijkstra_path(g, "A", "D", weight=make_cost_function(prefs))
    assert path == ["A", "C", "D"]


def test_cost_arithmetic():
    """100 m unlit segment, crowding 0.5, w_unlit=0.2, w_crowding=0.4:

        1.0 (base) + 0.2 (unlit) + 0.4*0.5 (crowding) = 1.4
        100 * 1.4 = 140 perceived metres
    """
    prefs = RoutePreferences(w_unlit=0.2, w_crowding=0.4)
    attrs = {"length_m": 100.0, "lit": False, "steps": False, "crowding": 0.5}
    assert prefs.cost(attrs) == pytest.approx(140.0)


def test_missing_length_is_an_error_not_a_default():
    """A silent 0-length default would make a blocked segment free to cross."""
    with pytest.raises(KeyError):
        RoutePreferences().cost({"lit": True, "steps": False, "crowding": 0.0})
