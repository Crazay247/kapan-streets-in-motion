"""The extended behaviour surface: every new term is a prior that defaults
to inert, so the published baseline stays bit-identical, and each term moves
only the attribute it names."""

from dataclasses import replace

import pytest

from kapan_abm.route_choice import RoutePreferences, WIDTH_REF_M

BASE = {"length_m": 100.0, "lit": True, "crowding": 0.0, "width_m": 4.0}


def test_defaults_are_inert():
    p = RoutePreferences()
    assert p.cost(dict(BASE)) == pytest.approx(100.0)
    for attrs in ({"length_m": 100.0, "lit": False, "width_m": 1.5, "surveillance": 0.0},
                  {"length_m": 100.0, "surveillance": 1.0, "crowding": 1.0}):
        assert p.cost(dict(attrs)) == pytest.approx(100.0)


def test_surveillance_is_separate_from_lighting():
    p = replace(RoutePreferences(), w_surveillance=0.5)
    dead = p.cost({**BASE, "surveillance": 0.0})
    busy = p.cost({**BASE, "surveillance": 1.0})
    assert busy == pytest.approx(100.0)
    assert dead == pytest.approx(150.0)
    # lighting does not move the surveillance term: a lit-but-empty lane pays it
    assert p.cost({**BASE, "surveillance": 0.0, "lit": True}) == pytest.approx(dead)


def test_width_avoidance_is_independent_of_vertical_costs():
    p = replace(RoutePreferences(), w_width=1.0)
    assert p.cost({**BASE, "width_m": WIDTH_REF_M}) == pytest.approx(100.0)
    assert p.cost({**BASE, "width_m": 6.0}) == pytest.approx(100.0)
    assert p.cost({**BASE, "width_m": WIDTH_REF_M / 2}) == pytest.approx(150.0)
    # no width attribute -> no penalty (no data, no claim)
    assert p.cost({"length_m": 100.0}) == pytest.approx(100.0)


def test_visibility_concern_peaks_on_conspicuous_lanes():
    p = replace(RoutePreferences(), w_visibility=1.0)
    quiet = p.cost({**BASE, "lit": False, "crowding": 0.0, "width_m": 1.5})
    loud = p.cost({**BASE, "lit": True, "crowding": 1.0, "width_m": 6.0})
    assert loud > quiet
    # it is its own dimension: adding the lighting weight still changes the cost
    assert replace(p, w_unlit=1.0).cost({**BASE, "lit": False}) > p.cost({**BASE, "lit": False})


def test_knowledge_levels_quantise():
    assert RoutePreferences(route_knowledge=0.0).knowledge_level() == 0
    assert RoutePreferences(route_knowledge=0.5).knowledge_level() == 1
    assert RoutePreferences(route_knowledge=1.0).knowledge_level() == 2
