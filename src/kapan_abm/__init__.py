"""Kapan pedestrian ABM - prototype package.

Stage 1 of the thesis model: a transparent, calibratable route-choice
pedestrian model on a street network. Built with Mesa 3.x + NetworkX.

Design rule for this package: Mesa simulates, it does not estimate
behaviour. Every behavioural number enters through ``route_choice``.
"""

from kapan_abm.agents import Pedestrian
from kapan_abm.model import KapanModel
from kapan_abm.network import StreetNetwork, build_toy_network
from kapan_abm.route_choice import RoutePreferences

__all__ = [
    "KapanModel",
    "Pedestrian",
    "RoutePreferences",
    "StreetNetwork",
    "build_toy_network",
]
