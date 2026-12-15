"""Pedestrian agents.

A pedestrian holds a destination and a preference profile, picks a
least-perceived-cost route once at departure, then walks it at a fixed
speed. Movement is **distance-budgeted**: each tick an agent accumulates
``speed * step_seconds`` of walking and consumes it segment by segment.

That detail matters. A jump-per-edge model ("one edge per tick") quietly
makes every agent walk at a different real speed depending on segment
length, which destroys any comparison against counted walking times. The
budget version keeps speed in m/min, so travel times are interpretable.
"""

from __future__ import annotations

from typing import Any

from mesa.discrete_space import CellAgent

from kapan_abm.route_choice import RoutePreferences

#: Average Nepali urban walking speed, m/min. 1.2 m/s is the common design
#: value used in pedestrian planning guides; replace with a measured value
#: if the survey records walking times.
DEFAULT_WALK_SPEED_M_PER_MIN = 72.0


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
    ) -> None:
        super().__init__(model)
        self.origin = origin
        self.destination = destination
        self.prefs = prefs or RoutePreferences()
        self.speed_m_per_min = float(speed_m_per_min)

        self.departure_min = self.model.clock_min
        self.arrival_min: float | None = None
        self.arrived = False
        self.stranded = False
        self.reroutes = 0

        self.path: list[str] = []
        self._path_index = 0
        self._budget_m = 0.0
        self.travelled_m = 0.0
        self.segments_walked: list[tuple[str, str]] = []
        #: Metres walked on unlit and on stepped segments. Accumulated during
        #: the walk, against the scenario's *current* street state, because the
        #: graph's ``lit`` flag belongs to the scenario and reading it back
        #: after the run would attribute today's lighting to yesterday's trip.
        self.unlit_m = 0.0
        self.steps_m = 0.0

        self.cell = self.model.space[origin]
        self._plan_route()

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

    def _reroute_from_here(self) -> bool:
        """Replan from the current junction after a segment became impassable."""
        if self.stranded:
            return False
        if self._path_index >= len(self.path) - 1:
            return True
        current = self.path[self._path_index]
        self.path = self.path[self._path_index:]
        self._path_index = 0
        self.reroutes += 1
        self.model.record_reroute()
        remainder = self.model.find_route(self.prefs, current, self.destination)
        if remainder is None:
            self.stranded = True
            self.model.record_stranding(self)
            return False
        self.path = remainder
        self._path_index = 0
        return True

    # -- stepping --------------------------------------------------------
    def step(self) -> None:
        if self.arrived or self.stranded:
            return

        self._budget_m += self.speed_m_per_min * self.model.step_seconds / 60.0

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

            if not segment.get("passable", True):
                if not self._reroute_from_here():
                    return
                continue

            segment_m = float(segment["length_m"])
            if self._budget_m < segment_m:
                break  # partway along the segment; carry the budget over

            self._budget_m -= segment_m
            self.travelled_m += segment_m
            if not segment.get("lit", True):
                self.unlit_m += segment_m
            if segment.get("steps", False):
                self.steps_m += segment_m
            self.segments_walked.append((u, v))
            self._path_index += 1
            self.move_to(self.model.space[v])
            self.model.record_traversal(u, v, self.prefs.label)

            if self._path_index >= len(self.path) - 1:
                self._arrive()
                return

    def _arrive(self) -> None:
        self.arrived = True
        # ``clock_min`` is the *end* of the tick, so the walker stops short of
        # it by whatever distance budget is left over. Subtracting that
        # leftover converts the tick clock into a continuous arrival time.
        # Without it every trip is rounded up to a whole minute, and a 9-minute
        # walk reports a median of 10 - which is a property of the clock, not
        # of the street.
        leftover_min = max(self._budget_m, 0.0) / self.speed_m_per_min
        self.arrival_min = self.model.clock_min - leftover_min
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
            "unlit_m": round(self.unlit_m, 3),
            "steps_m": round(self.steps_m, 3),
            "n_segments": len(self.segments_walked),
            "reroutes": self.reroutes,
            "arrived": self.arrived,
            "stranded": self.stranded,
            "route": ">".join(self.path) if self.path else "",
        }
