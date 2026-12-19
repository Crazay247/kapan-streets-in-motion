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

    cost(segment) = length_m * (1 + w_unlit * [unlit] + w_crowding * crowding
                              + w_uphill * climb_share + w_downhill * descent_share)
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

#: Gradient (rise/run) at which the uphill/downhill cost share saturates.
#: Beyond a 10% grade the perceived penalty stops growing linearly - a
#: modelling choice, recorded here so it can be swept like any other prior.
GRADIENT_FULL_SHARE = 0.10

#: Lane width (m) below which the width-avoidance term starts to bite. 3 m is
#: the modelled minimum of a shared Kapan lane; a wider lane pays nothing.
WIDTH_REF_M = 3.0

#: Knowledge levels a 0-1 route_knowledge maps onto (0 = visitor, 2 = resident).
KNOWLEDGE_LEVELS = 3


def directional_elevations(
    segment: dict[str, Any], from_node: str, to_node: str
) -> tuple[float, float] | None:
    """``(elev_from, elev_to)`` for one traversal direction, or ``None``.

    Stored ``elev_u``/``elev_v`` belong to the CSV direction (``elev_u_node``
    / ``elev_v_node`` say which junctions those are). Without node tags the
    stored orientation is assumed to start at ``from_node`` - callers that
    iterate stored edges get this right by construction, and row-by-row
    loaders should always write the tags (``network.load_from_csv`` does).
    """
    elev_u = segment.get("elev_u")
    elev_v = segment.get("elev_v")
    if elev_u is None or elev_v is None:
        return None
    if segment.get("elev_u_node") == to_node and segment.get("elev_v_node", from_node) == from_node:
        return float(elev_v), float(elev_u)
    if segment.get("elev_u_node") == to_node:
        return float(elev_v), float(elev_u)
    return float(elev_u), float(elev_v)


def directional_gradient_pct(
    segment: dict[str, Any], from_node: str, to_node: str
) -> float:
    """Signed gradient (rise/run × 100) for ``from_node -> to_node``; 0 if flat/unknown."""
    ends = directional_elevations(segment, from_node, to_node)
    if ends is None:
        return 0.0
    length = float(segment["length_m"])
    if length <= 0:
        return 0.0
    return (ends[1] - ends[0]) / length * 100.0


def directional_ascent_descent(
    segment: dict[str, Any], from_node: str, to_node: str
) -> tuple[float, float]:
    """Cumulative ``(ascent_m, descent_m)`` along one traversal direction.

    Reversing a sampled profile swaps ascent and descent exactly, so the
    stored CSV-direction totals are reused with the tags deciding the swap.
    """
    stored = (float(segment.get("ascent_m", 0.0)), float(segment.get("descent_m", 0.0)))
    if segment.get("elev_u_node") == to_node and segment.get("elev_v_node", from_node) == from_node:
        return stored[1], stored[0]
    if segment.get("elev_u_node") == to_node:
        return stored[1], stored[0]
    return stored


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
    w_uphill / w_downhill:
        Extra perceived length on climbing/descending ground, scaled by
        ``clamp(|gradient| / 0.10, 0, 1)`` so a 10% grade costs the full
        share and steeper grades saturate. ``gradient_pct`` is the signed
        directional gradient on the arc being costed; absent (today's
        networks) it is 0 and the baseline is unchanged.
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
    w_uphill: float = 0.0
    w_downhill: float = 0.0
    step_penalty_m: float = 0.0
    speed_m_per_min: float | None = None
    # -- extension fields (all prior, all zero/neutral by default) -------
    w_surveillance: float = 0.0
    w_width: float = 0.0
    w_visibility: float = 0.0
    w_fatigue: float = 0.0
    route_knowledge: float = 1.0
    route_error_sigma: float = 0.0
    blockage_tolerance: float = 0.0
    reroute_speed: float = 1.0
    panic_crowd: float = 0.0
    #: Narrowest lane (m) this walker treats as usable without extra cost.
    #: 0 = off. Below it, narrow_lane_penalty is added to the perceived
    #: length (or, in the strict sensitivity case, the lane is excluded).
    min_lane_width_m: float = 0.0
    #: Extra perceived-length share on lanes narrower than min_lane_width_m.
    #: 3.0 reads as "a 100 m narrow lane is worth 400 m" - a steep but finite
    #: discouragement: any detour up to 4x the lane is still preferred.
    narrow_lane_penalty: float = 0.0
    accompanied: bool = False
    source: str = field(default="no behavioural estimate yet (all weights 0.0)")

    # -- back-compatibility for the stage-1 API --------------------------
    @property
    def w_steps(self) -> float:
        """Deprecated alias. The step term is additive now; use ``step_penalty_m``."""
        return self.step_penalty_m

    def multiplier(self, attrs: dict[str, Any]) -> float:
        """Length multiplier from the lighting, crowding and gradient terms."""
        m = 1.0
        if not attrs.get("lit", True):
            m += self.w_unlit
        m += self.w_crowding * float(attrs.get("crowding", 0.0))
        gradient = float(attrs.get("gradient_pct", 0.0)) / 100.0
        if gradient > 0:
            m += self.w_uphill * min(gradient / GRADIENT_FULL_SHARE, 1.0)
        elif gradient < 0:
            m += self.w_downhill * min(-gradient / GRADIENT_FULL_SHARE, 1.0)
        # Surveillance is eyes on the street, a separate attribute from
        # lighting: a well-lit empty lane and a dim busy one now differ.
        surveillance = min(1.0, max(0.0, float(attrs.get("surveillance", 0.0))))
        m += self.w_surveillance * (1.0 - surveillance)
        # Width is its own dimension (the survey treats it separately from
        # lighting and crowding): only lanes narrower than the reference cost.
        width = float(attrs.get("width_m", 0.0))
        if width > 0:
            m += self.w_width * max(0.0, (WIDTH_REF_M - width) / WIDTH_REF_M)
            # Below the walker's usable-width floor the lane is priced, not
            # forbidden: the penalty makes it a last resort, never a wall.
            if self.min_lane_width_m > 0 and width < self.min_lane_width_m:
                m += self.narrow_lane_penalty
        # Visibility concern: avoiding being singled out, not generic darkness
        # - a lit, busy, open lane is the conspicuous one.
        if self.w_visibility:
            lit = 1.0 if attrs.get("lit", True) else 0.3
            busy = 0.4 + 0.6 * min(1.0, float(attrs.get("crowding", 0.0)))
            wide = 0.5 + 0.5 * min(1.0, width / 6.0) if width > 0 else 0.6
            m += self.w_visibility * lit * busy * wide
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
            f"w_crowding={self.w_crowding:g}, w_uphill={self.w_uphill:g}, "
            f"w_downhill={self.w_downhill:g}, step_penalty_m={self.step_penalty_m:g}, "
            f"w_surveillance={self.w_surveillance:g}, w_width={self.w_width:g}, "
            f"w_visibility={self.w_visibility:g}, knowledge={self.route_knowledge:g}, "
            f"sigma={self.route_error_sigma:g}"
        )

    def knowledge_level(self) -> int:
        """Quantise ``route_knowledge`` onto the cached routing graphs."""
        k = min(1.0, max(0.0, self.route_knowledge))
        return min(KNOWLEDGE_LEVELS - 1, int(k * KNOWLEDGE_LEVELS))


def make_cost_function(prefs: RoutePreferences):
    """Adapt a preference profile to a NetworkX ``weight`` callable.

    NetworkX calls ``weight(u, v, data)`` for each candidate edge. The returned
    callable is what ``nx.dijkstra_path`` receives.
    """

    def weight(_u: str, _v: str, data: dict[str, Any]) -> float:
        return prefs.cost(data)

    return weight
