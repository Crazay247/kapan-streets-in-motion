"""Route-choice cost model - the single place where behaviour enters.

Why this module is separate
---------------------------
Mesa runs a simulation; it does not estimate behaviour. The numbers in
:class:`RoutePreferences` are the *only* channel through which behavioural
evidence enters the model. Keeping them in one file means that when someone
asks "where did the 0.45 come from?", the answer is one table, one paper,
one date.

The cost function
-----------------
::

    cost(segment) = length_m * (1 + w_unlit * [unlit] + w_crowding * crowding)
                    + step_penalty_m * [steps]

Two kinds of term, on purpose:

* **Multiplicative** for lighting and crowding. A 20 m dark lane and a 100 m
  dark lane should both feel proportionally worse, so the penalty scales with
  length. ``w_unlit = 0.5`` means "I would walk 50 % further to stay lit".
* **Additive** for steps. The disutility of a stair flight is mostly fixed -
  it is the climb, not the metres - so a fixed cost in perceived metres is
  the right shape. The earlier version multiplied the step penalty by the
  segment length, which made a long stepped lane look worse than a short one
  with the same flight of stairs. That was wrong, and it is fixed here.

Units
-----
Cost is in **perceived metres**. ``w_unlit = 0.4`` on a 100 m unlit segment
makes the pedestrian treat it as 140 m. ``step_penalty_m = 60`` adds 60
perceived metres to any segment carrying steps, whatever its length.

The honest baseline
-------------------
Every number defaults to zero. With those defaults the model is a plain
shortest-path model, and every output is labelled ``baseline_shortest_path``
so a geometry artefact can never be mistaken for a behavioural finding.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: Edge attribute names the cost function reads. Changing these means changing
#: the network export contract in ``network.py`` as well.
REQUIRED_EDGE_ATTRS = ("length_m",)


@dataclass(frozen=True)
class RoutePreferences:
    """Perceived-cost parameters for one behavioural profile.

    Attributes
    ----------
    label:
        Human-readable name, written into every output row so a run can be
        traced back to a set of weights.
    w_unlit:
        Extra perceived length, as a share of segment length, on unlit
        segments. ``0.5`` = "would walk 50 % further to stay lit".
    w_crowding:
        Extra perceived length per unit of crowding (crowding is 0-1, the
        share of comfortable width occupied).
    step_penalty_m:
        Fixed perceived-metres penalty for a segment with steps.
    speed_m_per_min:
        Walking speed for this profile. ``None`` uses the model default
        (72 m/min). A mobility-limited walker is slower, and speed is part of
        the profile because it is a property of the person, not the street.
    source:
        Where the numbers came from. This string reaches the run metadata, so
        an unsourced weight is visible in the output rather than buried here.
    """

    label: str = "baseline_shortest_path"
    w_unlit: float = 0.0
    w_crowding: float = 0.0
    step_penalty_m: float = 0.0
    speed_m_per_min: float | None = None
    source: str = field(default="no behavioural estimate yet (all weights 0.0)")

    # -- back-compatibility for the stage-1 API --------------------------
    @property
    def w_steps(self) -> float:
        """Deprecated alias. The step term is additive now; use ``step_penalty_m``."""
        return self.step_penalty_m

    def multiplier(self, attrs: dict[str, Any]) -> float:
        """Length multiplier from the lighting and crowding terms."""
        m = 1.0
        if not attrs.get("lit", True):
            m += self.w_unlit
        m += self.w_crowding * float(attrs.get("crowding", 0.0))
        return m

    def cost(self, attrs: dict[str, Any]) -> float:
        """Perceived cost of walking one segment, in perceived metres."""
        cost = float(attrs["length_m"]) * self.multiplier(attrs)
        if attrs.get("steps", False):
            cost += self.step_penalty_m
        return cost

    def describe(self) -> str:
        return (
            f"{self.label}: w_unlit={self.w_unlit:g}, "
            f"w_crowding={self.w_crowding:g}, step_penalty_m={self.step_penalty_m:g}"
        )


def make_cost_function(prefs: RoutePreferences):
    """Adapt a preference profile to a NetworkX ``weight`` callable.

    NetworkX calls ``weight(u, v, data)`` for each candidate edge. The returned
    callable is what ``nx.dijkstra_path`` receives.
    """

    def weight(_u: str, _v: str, data: dict[str, Any]) -> float:
        return prefs.cost(data)

    return weight
