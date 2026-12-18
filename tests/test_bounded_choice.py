"""Bounded-rational route choice: opt-in, reproducible, still arrives."""

from __future__ import annotations

from kapan_abm.model import KapanModel
from kapan_abm.network import build_toy_network
from kapan_abm.route_choice import RoutePreferences


def _pair(model):
    nodes = list(model.graph.nodes)
    return nodes[0], nodes[-1]


def test_zero_noise_is_the_least_cost_route():
    """choice_noise_m=0 must equal the plain tree route (baseline rule)."""
    plain = KapanModel(network=build_toy_network(), n_pedestrians=1, rng=11)
    quiet = KapanModel(network=build_toy_network(), n_pedestrians=1, rng=11,
                       choice_noise_m=0.0)
    prefs = RoutePreferences()
    a, b = _pair(plain)
    assert plain.find_route(prefs, a, b) == quiet.find_route(prefs, a, b)


def test_noise_explores_alternatives_that_stay_valid():
    model = KapanModel(network=build_toy_network(), n_pedestrians=1, rng=3,
                       choice_noise_m=20.0)
    prefs = RoutePreferences()
    start, dest = _pair(model)
    paths = {tuple(model.find_route(prefs, start, dest)) for _ in range(80)}
    assert len(paths) > 1, "noise should sometimes take a different lane"
    for path in paths:
        assert path[0] == start and path[-1] == dest
        for u, v in zip(path, path[1:]):
            assert model.graph.has_edge(u, v)


def test_same_seed_same_choices():
    def draws(seed):
        model = KapanModel(network=build_toy_network(), n_pedestrians=1, rng=seed,
                           choice_noise_m=20.0)
        start, dest = _pair(model)
        return [tuple(model.find_route(RoutePreferences(), start, dest))
                for _ in range(6)]
    assert draws(7) == draws(7)
