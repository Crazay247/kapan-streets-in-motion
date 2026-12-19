"""Pedestrian agents.

A pedestrian holds a destination and a preference profile, picks a
least-perceived-cost route once at departure, then walks it at a fixed
speed. Movement is **distance-budgeted**: each tick an agent accumulates
``speed * step_seconds`` of walking and consumes it segment by segment.

That detail matters. A jump-per-edge model ("one edge per tick") quietly
makes every agent walk at a different real speed depending on segment
length, which destroys any comparison against counted walking times. The
budget version keeps speed in m/min, so travel times are interpretable.

Since the continuous-movement core (see ``notes/impl_movement.md``) the
walker also carries its real position in Mesa: the segment it is on, metres
along it, and a keep-left lateral offset. Optional heterogeneity (seeded
speed jitter) and interaction (density slowdown, one-leader lookahead) are
off by default, so the published baseline stays exactly reproducible.
"""

from __future__ import annotations

import math
from typing import Any

from mesa.discrete_space import CellAgent

from kapan_abm.route_choice import (
    RoutePreferences,
    directional_ascent_descent,
    directional_gradient_pct,
)
from kapan_abm.variation import ACCOMPANIED_SPEED_FACTOR

#: Average Nepali urban walking speed, m/min. 1.2 m/s is the common design
#: value used in pedestrian planning guides; replace with a measured value
#: if the survey records walking times.
DEFAULT_WALK_SPEED_M_PER_MIN = 72.0

#: Tobler's hiking function (Tobler 1993, NCGIA Technical Report 93-1):
#: ``W = 6 * exp(-3.5 * |S + 0.05|)`` km/h for gradient S = rise/run,
#: estimated from Imhof's Swiss hiking data. It is a trail-hiking pace,
#: not an urban-lane measurement - crossings, surfaces and crowds are all
#: absent from it - so it enters this model only as a labelled prior,
#: normalised to 1.0 on the flat (where Tobler gives 6*exp(-0.175) =
#: 5.04 km/h) and clamped to a documented range.
_TOBLER_FLAT = math.exp(-3.5 * 0.05)
TOBLER_FACTOR_MIN = 0.25
TOBLER_FACTOR_MAX = 1.20


def tobler_speed_factor(slope_fraction: float) -> float:
    """Speed multiplier for gradient ``S`` (rise/run), 1.0 on the flat.

    ``factor(0)`` is exactly 1.0 (identical numerator and denominator),
    the peak is at S = -0.05 (≈1.191), and steep grades clamp at
    :data:`TOBLER_FACTOR_MIN` rather than approaching a standstill.
    """
    factor = math.exp(-3.5 * abs(float(slope_fraction) + 0.05)) / _TOBLER_FLAT
    return max(TOBLER_FACTOR_MIN, min(TOBLER_FACTOR_MAX, factor))


# ---------------------------------------------------------------------------
# Movement priors. Every number below is a labelled prior, not a measurement:
# none is estimated from Kapan data, and all are switchable off.
# ---------------------------------------------------------------------------

#: Keep-left (Nepal drives on the left): each direction walks this share of
#: the lane width to its own left, clamped to a walkable band. Diagrammatic
#: - a real lane split is not measured.
LANE_SHARE = 0.25
LANE_MIN_M = 0.3
LANE_MAX_M = 1.5

#: Linear speed-density rule for the interaction term, a prior rather than a
#: calibrated fundamental diagram: free flow below ``CROWD_FREE_DENSITY``
#: walkers/m², then ``CROWD_SLOPE`` speed loss per walker/m², floored.
#: At 1,200 walkers over ~400 segments this only bites in bottlenecks.
CROWD_FREE_DENSITY = 0.5
CROWD_SLOPE = 0.35
CROWD_FLOOR = 0.3

#: One-leader lookahead: within this gap a walker is capped to the speed of
#: the walker ahead (proportionally, never below ``FOLLOW_MIN_FACTOR``).
FOLLOW_GAP_M = 3.0
FOLLOW_MIN_FACTOR = 0.2

#: Seeded speed heterogeneity: multiplier uniform in
#: ``1 ± speed_jitter``, clipped to this band.
JITTER_MIN_FACTOR = 0.5
JITTER_MAX_FACTOR = 1.5


def crowd_speed_factor(density_per_m2: float) -> float:
    """Speed multiplier from pedestrian density (walkers per m²)."""
    excess = max(0.0, float(density_per_m2) - CROWD_FREE_DENSITY)
    return max(CROWD_FLOOR, min(1.0, 1.0 - CROWD_SLOPE * excess))


def lane_offset_m(width_m: float) -> float:
    """Lateral offset from the centreline for keep-left walking."""
    return min(max(LANE_SHARE * float(width_m), LANE_MIN_M), LANE_MAX_M)


class Pedestrian(CellAgent):
    """One person walking from an origin junction to a destination junction."""

    def __init__(
        self,
        model: Any,
        *,
        origin: str,
        destination: str,
        prefs: RoutePreferences | None = None,
        speed_m_per_min: float = DEFAULT_WALK_SPEED_M_PER_MIN,
        departure_min: float | None = None,
        leader_gap_m: float = FOLLOW_GAP_M,
        lane_factor: float = 1.0,
        accompanied: bool = False,
        variant: str = "typical",
    ) -> None:
        super().__init__(model)
        self.origin = origin
        self.destination = destination
        self.prefs = prefs or RoutePreferences()
        self.speed_m_per_min = float(speed_m_per_min)
        #: Per-walker variation (see kapan_abm.variation). Defaults reproduce
        #: the published baseline: 3 m lookahead, no lane scaling, unaccompanied.
        self.leader_gap_m = float(leader_gap_m)
        self.lane_factor = float(lane_factor)
        self.accompanied = bool(accompanied)
        self.variant = variant

        self.departure_min = self.model.clock_min if departure_min is None else float(departure_min)
        self.arrival_min: float | None = None
        self.arrived = False
        self.stranded = False
        self.reroutes = 0
        self._reroute_wait = 0
        self._seg_factor = 1.0

        self.path: list[str] = []
        self._path_index = 0
        self._budget_m = 0.0
        self.travelled_m = 0.0
        self.segments_walked: list[tuple[str, str]] = []

        #: Continuous state: the segment being walked (None at a junction),
        #: metres along it from its first node, display position and heading.
        self._seg: tuple[str, str] | None = None
        self.s_m = 0.0
        self.x, self.y = (float(c) for c in self.model.positions[origin])
        self.heading: tuple[float, float] = (0.0, 0.0)

        #: Seeded personal speed multiplier. At jitter 0 nothing is drawn, so
        #: the RNG stream of the published baseline does not change.
        self.speed_factor = 1.0
        if self.model.speed_jitter > 0:
            draw = float(self.model.rng.uniform(-1.0, 1.0))
            self.speed_factor = min(
                JITTER_MAX_FACTOR,
                max(JITTER_MIN_FACTOR, 1.0 + self.model.speed_jitter * draw),
            )
        self._last_speed = self.speed_m_per_min * self.speed_factor
        self._leader_gap_m = math.inf
        self._leader_speed = math.inf

        #: Metres walked on unlit and on stepped segments. Accumulated during
        #: the walk, against the scenario's *current* street state, because the
        #: graph's ``lit`` flag belongs to the scenario and reading it back
        #: after the run would attribute today's lighting to yesterday's trip.
        self.unlit_m = 0.0
        self.steps_m = 0.0
        #: Cumulative climbed/descended metres along the walked route
        #: (directional; a reversed profile swaps the two totals).
        self.climb_m = 0.0
        self.descent_m = 0.0

        self.cell = self.model.space[origin]
        self._plan_route()

    # -- position --------------------------------------------------------
    @property
    def pos_xy(self) -> tuple[float, float]:
        """Continuous metric position (lane-offset applied), UTM metres."""
        return self.x, self.y

    def _sync_position(self) -> None:
        """Recompute ``x, y, heading`` from (segment, s_m)."""
        if self._seg is None:
            node = self.path[self._path_index] if self.path else self.origin
            x, y = self.model.positions[node]
            self.x, self.y = float(x), float(y)
            self.heading = (0.0, 0.0)
            return
        u, v = self._seg
        data = self.model.edge_data[(u, v)]
        length = float(data.get("length_m", 0.0)) or 1.0
        frac = min(max(self.s_m / length, 0.0), 1.0)
        (px, py), (hx, hy) = self.model.segment_polyline(u, v).at_fraction(frac)
        offset = 0.0
        if self.model.lane_offset:
            offset = lane_offset_m(float(data.get("width_m", 3.5))) * self.lane_factor
        # Left of the travel direction is (-hy, hx): opposing flows on one
        # lane land on opposite sides.
        self.x = px - hy * offset
        self.y = py + hx * offset
        self.heading = (hx, hy)

    # -- routing ---------------------------------------------------------
    def _plan_route(self) -> None:
        """Set ``self.path`` from the current position to the destination."""
        start = self.path[self._path_index] if self.path else self.origin
        # Route through the model's cached single-source trees: every
        # pedestrian from this junction with this profile shares one Dijkstra
        # search instead of paying for their own (see KapanModel.find_route).
        path = self.model.find_route(self.prefs, start, self.destination)
        if path is None:
            self.path = []
            self.stranded = True
            self.model.record_stranding(self)
        else:
            self.path = path
            self._path_index = 0
            self._seg = None
            self.s_m = 0.0
            self._sync_position()

    def _reroute_from_here(self, blocked: tuple[str, str] | None = None) -> bool:
        """Replan from the current junction after a segment became impassable.

        ``blocked`` is the closed segment being faced: a plan that starts by
        walking straight back onto it is not an alternative, so it is
        rejected (the caller then applies the walker's blockage decision).
        Returns True only when a genuinely different route was adopted.
        """
        if self.stranded:
            return False
        if self._path_index >= len(self.path) - 1:
            return True
        current = self.path[self._path_index]
        remainder = self.model.find_route(self.prefs, current, self.destination)
        if remainder is None:
            return False
        if blocked is not None and tuple(remainder[:2]) == tuple(blocked):
            return False
        self.path = remainder
        self._path_index = 0
        self._seg = None
        self.s_m = 0.0
        self.reroutes += 1
        self.model.record_reroute()
        self._sync_position()
        return True

    # -- speed -----------------------------------------------------------
    def _leader_factor(self, speed: float) -> float:
        """Cap to the walker ahead when it is close and slower."""
        gap = self._leader_gap_m
        if gap >= self.leader_gap_m or self._leader_speed >= speed:
            return 1.0
        share = max(FOLLOW_MIN_FACTOR, min(1.0, gap / self.leader_gap_m))
        return max(FOLLOW_MIN_FACTOR, min(1.0, self._leader_speed * share / speed))

    def _effective_speed_m_per_min(self) -> float:
        speed = self.speed_m_per_min * self.speed_factor
        if self.accompanied:
            speed *= ACCOMPANIED_SPEED_FACTOR
        if self.prefs.w_fatigue:
            # Fatigue: the further this trip has gone, the slower it gets.
            # A prior (0 recovers the baseline); route-cost fatigue would
            # need a per-agent routing graph and is not modelled.
            speed /= 1.0 + self.prefs.w_fatigue * self.travelled_m / 1000.0
        if not self.model.pedestrian_interaction:
            return speed
        speed *= self.model.crowd_factor(self)
        speed *= self._leader_factor(speed)
        return speed

    # -- stepping --------------------------------------------------------
    def step(self) -> None:
        """Mesa protocol: advance one full tick (the model drives sub-steps)."""
        self.advance(self.model.tick_minutes)

    def advance(self, dt_min: float) -> None:
        """Walk ``dt_min`` minutes of distance budget along the route."""
        if self.arrived or self.stranded:
            return
        if self.model.clock_min <= self.departure_min + 1e-9:
            return  # not departed yet (staggered-demand runs only); the
            # strict inequality matches the end-of-tick clock: a t=5
            # departure walks during the minute ending at t=6.

        speed = self._effective_speed_m_per_min()
        self._last_speed = speed
        self._budget_m += speed * dt_min

        # The guard is not decorative: a zero-length edge (caught by network
        # validation) or a pathological reroute loop would otherwise spin here.
        guard = 0
        while self._budget_m > 1e-9:
            guard += 1
            if guard > len(self.path) + 10:
                break

            if self._path_index >= len(self.path) - 1:
                self._arrive()
                return

            u = self.path[self._path_index]
            v = self.path[self._path_index + 1]

            # One live attribute dict per segment, fetched once: the model's
            # edge_data cache points at the same dicts the graph holds, so a
            # mid-run closure is still seen here on the next tick.
            segment = self.model.edge_data.get((u, v))
            if segment is None:
                segment = self.model.graph[u][v]

            # Only the segment ahead is gated by closure: a walker already on
            # a segment finishes it (no teleporting back to the junction).
            #
            # Blockage semantics (2026-12-19): every walker first tries to
            # re-plan around the closed lane after a profile-dependent wait
            # (reroute_speed). With no alternative, the closure's severity
            # decides: a walker may attempt it only when its blockage
            # tolerance covers the severity, crossing slowly; otherwise it
            # gives up and is stranded. Tolerance is a capacity, not a
            # probability - the outcome is deterministic and reproducible.
            factor = 1.0
            closed = not segment.get("passable", True)
            if closed and self.s_m <= 0.0:
                if self._reroute_wait > 0:
                    self._reroute_wait -= 1
                    self._budget_m = 0.0
                    return
                self._reroute_wait = int(round((1.0 - self.prefs.reroute_speed) * 3))
                if self._reroute_from_here(blocked=(u, v)):
                    continue
                blockage = float(segment.get("blockage", 1.0))
                if self.prefs.blockage_tolerance < blockage:
                    self.stranded = True
                    self._sync_position()
                    self.model.record_stranding(self)
                    return

            if self._seg != (u, v):
                self._seg = (u, v)
                self.s_m = 0.0
                # The debris slowdown is fixed when the crossing starts and
                # holds for its whole length; a lane closed under a walker
                # who is already on it is finished at normal speed.
                self._seg_factor = (
                    self.prefs.blockage_tolerance / (
                        self.prefs.blockage_tolerance + float(segment.get("blockage", 1.0)))
                    if closed else 1.0)
            factor = self._seg_factor

            segment_m = float(segment["length_m"])
            # Gradient slows/speeds the walk (Tobler prior). The budget is
            # flat-equivalent metres, so the segment consumes
            # length/factor of it; with no terrain (or coarse terrain the
            # model has refused) the factor is 1 and the baseline stands.
            if getattr(self.model, "terrain_enabled", True):
                factor = tobler_speed_factor(
                    directional_gradient_pct(segment, u, v) / 100.0
                )
            if segment.get("steps", False):
                # Stairs are walked slower than a level lane (prior; 1.0
                # recovers the published baseline).
                factor *= self.model.step_speed_factor
            consume_m = (segment_m - self.s_m) / factor
            if self._budget_m < consume_m:
                # Partway along the segment: spend the rest of the budget
                # into walked metres. The leftover is then always from the
                # current tick, which keeps the arrival-time correction exact
                # even when interaction changes the speed between ticks.
                self.s_m += self._budget_m * factor
                self._budget_m = 0.0
                self._sync_position()
                break

            self._budget_m -= consume_m
            self.travelled_m += segment_m
            self.s_m = segment_m
            if not segment.get("lit", True):
                self.unlit_m += segment_m
            if segment.get("steps", False):
                self.steps_m += segment_m
            climbed, descended = directional_ascent_descent(segment, u, v)
            self.climb_m += climbed
            self.descent_m += descended
            self.segments_walked.append((u, v))
            self._path_index += 1
            self._seg = None
            self.s_m = 0.0
            self.move_to(self.model.space[v])
            self.model.record_traversal(u, v, self.prefs.label)
            self._sync_position()

            if self._path_index >= len(self.path) - 1:
                self._arrive()
                return

    def _arrive(self) -> None:
        self.arrived = True
        self._seg = None
        self.s_m = 0.0
        self._sync_position()
        #: ``clock_min`` is the *end* of the tick, so the walker stops short of
        #: it by whatever distance budget is left over. Subtracting that
        #: leftover converts the tick clock into a continuous arrival time.
        #: Without it every trip is rounded up to a whole minute, and a 9-minute
        #: walk reports a median of 10 - which is a property of the clock, not
        #: of the street. The leftover is divided by the speed that produced it
        #: (the effective speed of this tick, jitter and interaction included),
        #: and the rest of the tick's sub-steps are refunded too.
        remaining_min = float(getattr(self.model, "_tick_remaining_min", 0.0))
        leftover_min = (
            max(self._budget_m, 0.0) / self._last_speed if self._last_speed > 0 else 0.0
        )
        self.arrival_min = self.model.clock_min - remaining_min - leftover_min
        self.model.record_arrival(self)

    # -- reporting -------------------------------------------------------
    def travel_min(self) -> float | None:
        if self.arrival_min is None:
            return None
        return self.arrival_min - self.departure_min

    def record(self) -> dict[str, Any]:
        """Flat dict for CSV export and the trip table."""
        return {
            "agent_id": self.unique_id,
            "origin": self.origin,
            "destination": self.destination,
            "profile": self.prefs.label,
            "departure_min": round(self.departure_min, 3),
            "arrival_min": None if self.arrival_min is None else round(self.arrival_min, 3),
            "travel_min": None if self.travel_min() is None else round(self.travel_min(), 3),
            "travelled_m": round(self.travelled_m, 3),
            "climb_m": round(self.climb_m, 3),
            "descent_m": round(self.descent_m, 3),
            "mean_gradient_pct": round(
                (self.climb_m + self.descent_m) / self.travelled_m * 100.0, 3
            ) if self.travelled_m > 0 else 0.0,
            "unlit_m": round(self.unlit_m, 3),
            "steps_m": round(self.steps_m, 3),
            "n_segments": len(self.segments_walked),
            "reroutes": self.reroutes,
            "variant": self.variant,
            "leader_gap_m": round(self.leader_gap_m, 3),
            "lane_factor": round(self.lane_factor, 3),
            "accompanied": self.accompanied,
            "arrived": self.arrived,
            "stranded": self.stranded,
            "route": ">".join(self.path) if self.path else "",
        }
