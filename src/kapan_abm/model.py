"""The Kapan pedestrian model (Mesa 3.x).

Scope, stated plainly
---------------------
* **Demand**: trips drawn from a gravity model on measured buildings and POIs
  (:mod:`kapan_abm.demand`), or supplied explicitly as ``(origin,
  destination)`` pairs. All trips depart at t = 0 minus a departure offset, so
  the model is a *snapshot*, not a daily profile. A time-of-day demand curve is
  a later milestone and any "peak hour" claim is unsupported until it exists.
* **Behaviour**: each pedestrian carries one of the profiles in
  :mod:`kapan_abm.profiles` and takes the least-*perceived*-cost route given
  it. With the all-zero profile this is a plain shortest-path model.
* **Output**: space-time paths, per-segment traversal counts (the quantity that
  can actually be compared with a field count), per-profile counts (so the
  'who uses which lane' question has an answer), and per-trip travel times.

Time
----
One tick = ``step_seconds`` (default 60 s). ``clock_min`` is the only clock the
model reports in, so travel times are always minutes. Mesa's own ``Model.time``
is kept in sync; :meth:`run_until_clear` drives the loop directly rather than
via ``run_for`` so time bookkeeping stays in one place.
"""

from __future__ import annotations

import math
import warnings
from collections import Counter, defaultdict
from dataclasses import replace
from typing import Any, Iterable, Sequence

import mesa
import networkx as nx
import numpy as np
import pandas as pd
from mesa.discrete_space import Network as MesaNetwork

from kapan_abm.agents import DEFAULT_WALK_SPEED_M_PER_MIN, Pedestrian, crowd_speed_factor
from kapan_abm.geometry import Polyline
from kapan_abm.network import StreetNetwork, build_toy_network
from kapan_abm.route_choice import (
    RoutePreferences,
    directional_elevations,
    directional_gradient_pct,
)
from kapan_abm.variation import build_variants, sample_variation, spread_for

#: DEM postings at or above this spacing are diagrammatic only (SRTM is
#: 90 m): the model refuses them as lane-level slope and forces every
#: gradient term to zero, with a warning. See scripts/build_terrain.py.
COARSE_DEM_MAX_RESOLUTION_M = 50.0


class KapanModel(mesa.Model):
    """Pedestrian movement on one street network."""

    def __init__(
        self,
        network: StreetNetwork | None = None,
        *,
        n_pedestrians: int = 40,
        trips: Iterable[tuple[str, str]] | None = None,
        node_weights: dict[str, float] | None = None,
        prefs: RoutePreferences | None = None,
        profile_mix: Sequence[tuple[RoutePreferences, float]] | None = None,
        step_seconds: float = 60.0,
        walk_speed_m_per_min: float = DEFAULT_WALK_SPEED_M_PER_MIN,
        rng: int | None = 42,
        departure_window_min: float = 0.0,
        lighting_by_time: bool = False,
        dusk_minute: float | None = None,
        emergent_crowding: bool = False,
        lane_offset: bool = True,
        speed_jitter: float = 0.0,
        pedestrian_interaction: bool = False,
        substeps: int = 1,
        step_speed_factor: float = 1.0,
        start_minute: float = 0.0,
        heterogeneity: float = 0.0,
        stress_mode: bool = False,
        allowed_edges: Iterable[tuple[str, str]] | None = None,
        choice_noise_m: float = 0.0,
        strict_accessibility: bool = False,
        record_trajectories: bool = False,
        trajectory_stride: int = 1,
    ) -> None:
        super().__init__(rng=rng)

        self.network = network or build_toy_network()
        self.graph: nx.Graph = self.network.graph
        self.positions = self.network.positions
        self.step_seconds = float(step_seconds)
        self.walk_speed = float(walk_speed_m_per_min)
        self.prefs = prefs or RoutePreferences()
        self.seed = rng
        # Dynamic-realism flags (all default off; the published baseline is
        # every trip at t=0 under one static lighting prior):
        # - departure_window_min > 0 draws each departure uniformly in
        #   [0, window] from the model RNG at spawn;
        # - lighting_by_time flips ``lit`` from the class prior to the
        #   spine prior once the clock passes ``dusk_minute``;
        # - emergent_crowding recomputes each segment's crowding from the
        #   agents currently on it, every tick.
        self.departure_window_min = float(departure_window_min)
        self.lighting_by_time = bool(lighting_by_time)
        self.dusk_minute = None if dusk_minute is None else float(dusk_minute)
        if self.lighting_by_time and self.dusk_minute is None:
            raise ValueError("lighting_by_time=True needs dusk_minute.")
        self.emergent_crowding = bool(emergent_crowding)
        self._dusk_applied = False
        #: Sensitivity switch for the usable-width floor: False (default)
        #: prices lanes below a walker's floor with a steep finite penalty;
        #: True excludes them outright ("strict wheelchair-accessibility
        #: assumption"). See notes/impl_route_choice.md.
        self.strict_accessibility = bool(strict_accessibility)

        # Continuous movement (see notes/impl_movement.md). Lanes are a
        # diagrammatic keep-left prior and change no travel time; jitter and
        # interaction are off by default so the published baseline stays
        # exactly reproducible; sub-steps only change integration resolution.
        self.lane_offset = bool(lane_offset)
        self.speed_jitter = float(speed_jitter)
        self.pedestrian_interaction = bool(pedestrian_interaction)
        self.substeps = max(1, int(substeps))
        #: Speed multiplier on stepped segments (stairs are slower than a
        #: level lane). A labelled prior: 1.0 is the published baseline.
        if not (0.0 < float(step_speed_factor) <= 1.0):
            raise ValueError(
                f"step_speed_factor must be in (0, 1], got {step_speed_factor!r}"
            )
        self.step_speed_factor = float(step_speed_factor)
        #: Minutes after midnight the run starts at (0 = a bare elapsed clock).
        #: Travel times are differences, so they do not change with it.
        self.start_minute = float(start_minute)

        # Terrain gate: gradient terms are honoured only when the network
        # carries fine-DEM elevations. SRTM-tagged or >=50 m postings are
        # diagrammatic - warn once and force every slope term to zero so a
        # coarse grid can never masquerade as lane-level slope.
        self.terrain_source = ""
        coarse_reason = ""
        has_elevation = False
        for _u, _v, _data in self.graph.edges(data=True):
            if _data.get("elev_u") is None:
                continue
            has_elevation = True
            source = str(_data.get("elev_source") or "")
            if not self.terrain_source:
                self.terrain_source = source
            resolution = _data.get("dem_resolution_m")
            if "srtm" in source.lower():
                coarse_reason = f"SRTM-tagged elevation (elev_source={source!r})"
            elif resolution is not None and float(resolution) >= COARSE_DEM_MAX_RESOLUTION_M:
                coarse_reason = (
                    f"coarse DEM resolution {float(resolution):g} m "
                    f"(>= {COARSE_DEM_MAX_RESOLUTION_M:g} m) from {source or 'unknown source'}"
                )
        self.terrain_enabled = has_elevation and not coarse_reason
        if coarse_reason:
            warnings.warn(
                f"{coarse_reason} refused as lane-level slope: gradient weights "
                "forced to 0 and Tobler speed factors disabled. Supply a DEM of "
                "5 m or finer (scripts/build_terrain.py) to enable terrain.",
                UserWarning,
                stacklevel=2,
            )

        if profile_mix:
            labels = [p.label for p, _w in profile_mix]
            weights = np.array([float(w) for _p, w in profile_mix], dtype=float)
            if weights.sum() <= 0:
                raise ValueError("profile_mix weights must sum to a positive number.")
            self._profile_choices = [p for p, _w in profile_mix]
            self._profile_probs = weights / weights.sum()
            self.profile_mix = {label: float(w) for label, w in zip(labels, self._profile_probs)}
        else:
            self._profile_choices = [self.prefs]
            self._profile_probs = np.array([1.0])
            self.profile_mix = {self.prefs.label: 1.0}

        #: Optional routing restriction: only these undirected segments may be
        #: used. The viewer still draws the whole network; walkers are
        #: confined to the subset (the website uses the marked block's edges
        #: so agents never leave the red boundary).
        self.allowed_edges = (
            None if allowed_edges is None
            else {frozenset((str(u), str(v))) for u, v in allowed_edges}
        )

        # Per-walker behavioural variation (see kapan_abm.variation and
        # notes/impl_heterogeneity.md). A spread of 0 draws nothing, so the
        # published baseline stays bit-identical; when on, each profile gets
        # three routing variants, which bounds the route-tree cache at
        # 3 x profiles instead of one entry per walker.
        self.heterogeneity = float(heterogeneity)
        #: Earthquake/evacuation behaviour set: crowding is read from each
        #: profile's panic prior instead of its everyday crowd preference.
        self.stress_mode = bool(stress_mode)
        if not 0.0 <= self.heterogeneity <= 1.0:
            raise ValueError(
                f"heterogeneity must be in [0, 1], got {heterogeneity!r}"
            )
        self._variant_cache: dict[RoutePreferences, tuple[RoutePreferences, ...]] = {}
        for _prefs in self._profile_choices:
            _spread = spread_for(_prefs, self.heterogeneity)
            if _spread > 0:
                self._variant_cache[_prefs] = build_variants(_prefs, min(1.0, _spread))

        # Mesa space: cells mirror the junctions; the metric positions keep the
        # network spatial so find_nearest_cell() works for point data imported
        # from the field survey.
        self.space = MesaNetwork(self.graph, layout=self.positions, random=self.random)

        self._route_graph: nx.Graph | None = None
        #: Per-profile routing graphs with the perceived cost precomputed into
        #: an edge attribute (see :meth:`weighted_graph_for`). Keyed by the
        #: frozen :class:`RoutePreferences`, so equal profiles share a graph.
        self._weighted_graphs: dict[RoutePreferences, nx.DiGraph] = {}
        #: Single-source Dijkstra path trees, keyed ``(prefs, source)``. One
        #: tree answers every destination from that source for that profile,
        #: which replaces one Dijkstra per pedestrian at spawn - the measured
        #: bottleneck (see notes/impl_mesa_performance.md).
        self._route_trees: dict[
            tuple[RoutePreferences, str], dict[str, tuple[str, ...]]
        ] = {}
        #: Perceived distance-to-source for the same trees, needed by the
        #: bounded-rational choice below.
        self._route_dists: dict[tuple[RoutePreferences, str], dict[str, float]] = {}
        #: Bounded-rational route choice: the softmax scale in metres over the
        #: options at each junction. 0 disables it and draws no random number,
        #: so the published baseline is unchanged (notes/impl_bounded_choice.md).
        self.choice_noise_m = max(0.0, float(choice_noise_m))
        #: Both-directions lookup of the *live* edge attribute dicts. The
        #: values are the same dict objects stored in ``self.graph``, so a
        #: mid-run ``passable`` flip is visible through this cache; the cached
        #: routing trees above are what must be invalidated on such a flip.
        self.edge_data: dict[tuple[str, str], dict[str, Any]] = {}
        for _u, _v, _data in self.graph.edges(data=True):
            self.edge_data[(_u, _v)] = _data
            self.edge_data[(_v, _u)] = _data
        #: Drawn geometry per directed segment, oriented u->v. The stored
        #: geometry follows the CSV direction, so the reverse direction is its
        #: reversal. Distances along a segment stay in model metres
        #: (``length_m``) and are mapped onto this polyline by fraction.
        self._segments: dict[tuple[str, str], Polyline] = {}
        for _u, _v, _data in self.graph.edges(data=True):
            _line = Polyline.through(self.positions, _u, _v, _data)
            self._segments[(_u, _v)] = _line
            self._segments[(_v, _u)] = _line.reversed()
        #: Per-segment walker counts and per-direction queues for the
        #: interaction term, refreshed at the start of every sub-step
        #: (synchronous update: agents move against a frozen environment).
        self._seg_occupancy: Counter[tuple[str, str]] = Counter()
        self._dir_queues: dict[tuple[str, str], list[Pedestrian]] = {}
        #: Minutes left in the current tick after the running sub-step, so an
        #: arrival can be corrected from the end-of-tick clock to a continuous
        #: time (see Pedestrian._arrive).
        self._tick_remaining_min = 0.0
        #: Ids of finished (arrived or stranded) agents, for O(1) active
        #: counts. ``stranded_agents`` (a list) stays for reporting order.
        self._finished_ids: set[int] = set()
        self._stranded_ids: set[int] = set()
        self._arrival_time_sum = 0.0
        self._arrival_time_count = 0
        #: Directional traversal counts, keyed (u, v). Kept directional so a
        #: morning-peak direction can be read off; edge_counts() aggregates to
        #: the undirected segment for comparison with a field count.
        self.traversals: Counter[tuple[str, str]] = Counter()
        #: The same counts split by behavioural profile - this is what answers
        #: "which lanes do women avoid after dark", and it cannot be recovered
        #: from the aggregate. ``defaultdict`` because a plain Counter returns
        #: an int for a missing key, and ``counter[key][pair] += 1`` then fails
        #: with 'int is not subscriptable'.
        self.traversals_by_profile: dict[str, Counter[tuple[str, str]]] = defaultdict(Counter)
        self.arrivals: list[dict[str, Any]] = []
        self.stranded_agents: list[str] = []
        self.n_reroutes = 0
        self._all_pedestrians: list[Pedestrian] = []

        # -- analysis bookkeeping (observation only) --------------------------
        # None of this draws a random number or touches a route, so simulated
        # positions are bit-identical with or without it.
        #: Pedestrian-minutes on each undirected lane and the peak number of
        #: walkers seen there at once: traversal entries give flow, but only
        #: exposure over time gives density.
        self.pedestrian_minutes: Counter[tuple[str, str]] = Counter()
        self.peak_pedestrians: dict[tuple[str, str], int] = {}
        #: Optional per-tick trajectory log (off by default: the online
        #: snapshot carries no trajectories and stays the same size).
        self.record_trajectories = bool(record_trajectories)
        self.trajectory_stride = max(1, int(trajectory_stride))
        self.trajectories: list[tuple] = []

        self.datacollector = mesa.DataCollector(
            model_reporters={
                "minute": lambda m: round(m.clock_min, 3),
                "active": lambda m: m.n_active,
                "arrived": lambda m: len(m.arrivals),
                #: Share of the population still inside the study area. For the
                #: evacuation scenario this is the clearing curve; a stranded
                #: pedestrian stays inside for ever, which is the point of
                #: measuring it.
                "share_inside": lambda m: round(
                    (len(m._all_pedestrians) - len(m.arrivals))
                    / max(len(m._all_pedestrians), 1), 4
                ),
                "mean_travel_min": lambda m: m.mean_travel_min(),
            }
        )

        self._spawn_pedestrians(n_pedestrians, trips, node_weights)
        self.datacollector.collect(self)

    # -- clock -----------------------------------------------------------
    @property
    def clock_min(self) -> float:
        """Minutes elapsed at the *end* of the current tick.

        ``steps`` is incremented by Mesa before ``step()`` runs, so during the
        first tick this reads one tick's worth of minutes. A pedestrian that
        departs at 0 and arrives during tick 3 has therefore walked 3 minutes.
        """
        return self.start_minute + self.steps * self.step_seconds / 60.0

    @property
    def tick_minutes(self) -> float:
        """Simulated minutes per tick (one ``step_seconds``)."""
        return self.step_seconds / 60.0

    # -- routing graph ---------------------------------------------------
    @property
    def route_graph(self) -> nx.Graph:
        """Passable subgraph, cached until a scenario closes or reopens an edge."""
        if self._route_graph is None:
            self._route_graph = self.network.passable_graph
        return self._route_graph

    def invalidate_route_graph(self) -> None:
        self._route_graph = None
        self._weighted_graphs.clear()
        self._route_trees.clear()
        self._route_dists.clear()

    def weighted_graph_for(self, prefs: RoutePreferences) -> nx.DiGraph:
        """Directed passable graph with perceived cost precomputed per arc.

        Gradient makes the two directions of one segment different routes
        with different prices, so the routing graph is a ``DiGraph``: each
        undirected segment contributes both arcs, costed with that arc's
        signed ``gradient_pct``. The undirected graph stays the record for
        counts and reporting. With no terrain (or refused coarse terrain)
        every arc pair costs the same as before and gradient weights are
        forced to zero, so flat-baseline routes are unchanged.

        Precomputing once per profile into an attribute (instead of a
        ``weight`` callable per relaxation) is what kept the performance
        pass bit-identical; that property is preserved arc by arc.
        """
        weighted = self._weighted_graphs.get(prefs)
        if weighted is None:
            effective = prefs
            if not self.terrain_enabled:
                effective = replace(prefs, w_uphill=0.0, w_downhill=0.0)
            level = effective.knowledge_level()
            weighted = nx.DiGraph()
            weighted.add_nodes_from(self.route_graph.nodes)
            for u, v, data in self.route_graph.edges(data=True):
                if self.allowed_edges is not None and frozenset((u, v)) not in self.allowed_edges:
                    continue
                # Route knowledge restricts the graph to the lanes a visitor
                # could know: level 0 spine only, level 1 spine + wide lanes.
                if level < 2 and _knowledge_rank(data) < (2 if level == 0 else 1):
                    continue
                # A walker's own usable-width floor (feasibility, not
                # knowledge): a mobility-limited walker needs a wider lane
                # than the knowledge prior's 2.5 m. By default the floor is
                # priced in the cost (narrow_lane_penalty); only the strict
                # accessibility sensitivity case excludes the lanes outright.
                if (self.strict_accessibility and effective.min_lane_width_m > 0
                        and data.get("kind") != "spine"
                        and float(data.get("width_m", 0.0)) < effective.min_lane_width_m):
                    continue
                for a, b in ((u, v), (v, u)):
                    arc = dict(data)
                    arc["gradient_pct"] = (
                        directional_gradient_pct(data, a, b) if self.terrain_enabled else 0.0
                    )
                    weighted.add_edge(a, b, perceived_cost_m=effective.cost(arc))
            if effective.blockage_tolerance > 0:
                # A tolerant agent will still attempt a closed lane, paying a
                # debris multiplier that falls to 1 at full tolerance.
                penalty = 1.0 + (1.0 - effective.blockage_tolerance) * 999.0
                for u, v, data in self.graph.edges(data=True):
                    if data.get("passable", True):
                        continue
                    if self.allowed_edges is not None and frozenset((u, v)) not in self.allowed_edges:
                        continue
                    for a, b in ((u, v), (v, u)):
                        arc = dict(data)
                        arc["gradient_pct"] = 0.0
                        weighted.add_edge(a, b, perceived_cost_m=effective.cost(arc) * penalty)
            self._weighted_graphs[prefs] = weighted
        return weighted

    def find_route(
        self, prefs: RoutePreferences, start: str, destination: str
    ) -> list[str] | None:
        """Least-perceived-cost route from ``start`` to ``destination``.

        Answers come from a single-source Dijkstra tree cached per
        ``(profile, source)``: the first pedestrian leaving a junction with a
        given profile pays for one search of the whole network, and every
        later pedestrian from the same junction and profile reads their route
        out of that tree. The predecessor tree NetworkX returns is the one
        target-terminated ``dijkstra_path`` follows, so these routes are the
        routes the per-pedestrian search produced - verified identical on
        every origin-destination pair of the Kapan demonstration (see
        ``notes/impl_mesa_performance.md``), not a redefinition of the cost.
        Returns ``None`` when no passable route exists.
        """
        key = (prefs, start)
        tree = self._route_trees.get(key)
        if tree is None:
            distances, paths = nx.single_source_dijkstra(
                self.weighted_graph_for(prefs), start,
                weight="perceived_cost_m",
            )
            tree = {node: tuple(path) for node, path in paths.items()}
            self._route_trees[key] = tree
            self._route_dists[key] = distances
        if self.choice_noise_m > 0 and destination in tree:
            return self._sample_route(prefs, start, destination)
        path = tree.get(destination)
        if path is None and prefs.route_knowledge < 1.0:
            # A visitor's restricted knowledge must never strand them: the
            # full graph answers for this origin-destination pair.
            return self.find_route(replace(prefs, route_knowledge=1.0), start, destination)
        return list(path) if path is not None else None

    def _sample_route(self, prefs: RoutePreferences, start: str,
                      destination: str) -> list[str] | None:
        """Bounded-rational route: a softmax over the options at each junction.

        The local-choice mechanism of Wozniak & Dziecielski (2023) adapted to
        a graph: at every junction the walker weighs each passable outgoing
        lane by its perceived cost plus the remaining distance-to-destination,
        so it sometimes takes a slightly worse lane and recovers later.
        ``choice_noise_m`` is the logit scale in metres; it is drawn from the
        model's seeded RNG, so a run stays reproducible. Falls back to the
        least-cost path when the sampled walk cannot reach the destination.
        """
        graph = self.weighted_graph_for(prefs)
        dist = self._route_dists[(prefs, start)]
        node, path, seen = start, [start], {start}
        while node != destination and len(path) <= len(dist) + 5:
            options = []
            for neighbour, data in graph[node].items():
                if neighbour in seen:
                    continue
                downstream = dist.get(neighbour)
                if downstream is None or downstream == float("inf"):
                    continue
                options.append(
                    (float(data["perceived_cost_m"]) + float(downstream), neighbour))
            if not options:
                break
            best = min(cost for cost, _ in options)
            weights = [math.exp(-(cost - best) / self.choice_noise_m)
                       for cost, _ in options]
            draw = float(self.random.random()) * sum(weights)
            acc = 0.0
            node = options[-1][1]
            for (cost, neighbour), weight in zip(options, weights):
                acc += weight
                if draw <= acc:
                    node = neighbour
                    break
            seen.add(node)
            path.append(node)
        if path[-1] != destination:
            fallback = self._route_trees[(prefs, start)].get(destination)
            return list(fallback) if fallback is not None else None
        return path

    def segment_polyline(self, u: str, v: str) -> Polyline:
        """Drawn geometry of segment ``u -> v`` (built once at construction)."""
        line = self._segments.get((u, v))
        if line is None:
            data = self.graph[u][v]
            line = Polyline.through(self.positions, u, v, data)
            self._segments[(u, v)] = line
        return line

    def close_edges(self, edges: Iterable[tuple[str, str]], blockage: float = 1.0) -> None:
        """Make segments impassable (earthquake scenario, lane closure).

        ``blockage`` is the obstruction's severity on a 0-1 scale (1.0 = a
        full structural block). A walker's ``blockage_tolerance`` is the
        highest severity it can get past; see :meth:`Pedestrian.advance`.

        Existing pedestrians replan from their current junction on their next
        tick; see :meth:`Pedestrian.step`.
        """
        blockage = min(1.0, max(0.0, float(blockage)))
        for u, v in edges:
            if self.graph.has_edge(u, v):
                self.graph[u][v]["passable"] = False
                self.graph[u][v]["blockage"] = blockage
            else:
                raise ValueError(f"Cannot close {u!r}-{v!r}: not in the network.")
        self.invalidate_route_graph()

    def reopen_edges(self, edges: Iterable[tuple[str, str]]) -> None:
        for u, v in edges:
            self.graph[u][v]["passable"] = True
            self.graph[u][v].pop("blockage", None)
        self.invalidate_route_graph()

    def set_crowding(self, by_kind: dict[str, float]) -> None:
        """Set the crowding attribute on every segment from its road class.

        Crowding is a scenario input, not a measured attribute, because a static
        value written into the geometry file would be indistinguishable from a
        field observation. Call this before the model is constructed.
        """
        for _u, _v, data in self.graph.edges(data=True):
            data["crowding"] = float(by_kind.get(data.get("kind", "lane"), 0.0))
        self.invalidate_route_graph()

    # -- demand ----------------------------------------------------------
    def _spawn_pedestrians(
        self,
        n_pedestrians: int,
        trips: Iterable[tuple[str, str]] | None,
        node_weights: dict[str, float] | None,
    ) -> None:
        if trips is None:
            pairs = self._draw_trips(n_pedestrians, node_weights)
        else:
            pairs = list(trips)

        for trip in pairs:
            origin, destination = str(trip[0]), str(trip[1])
            departure = float(trip[2]) if len(trip) > 2 else None
            if departure is None and self.departure_window_min > 0:
                departure = float(self.rng.uniform(0.0, self.departure_window_min))
            for node in (origin, destination):
                if node not in self.graph:
                    raise ValueError(f"Trip endpoint {node!r} is not a junction in the network.")
            if origin == destination:
                raise ValueError(f"Trip {origin!r}->{destination!r} has no movement.")

            prefs = self._profile_choices[
                int(self.rng.choice(len(self._profile_choices), p=self._profile_probs))
            ]
            extra: dict[str, Any] = {}
            if self.stress_mode:
                # Earthquake/evacuation: crowding tolerance is its own prior,
                # not the everyday crowd preference reused.
                prefs = replace(prefs, w_crowding=prefs.panic_crowd)
            if prefs in self._variant_cache:
                variation = sample_variation(
                    prefs.label, self._variant_cache[prefs], self.rng
                )
                prefs = variation.prefs
                extra = dict(
                    leader_gap_m=variation.leader_gap_m,
                    lane_factor=variation.lane_factor,
                    accompanied=variation.accompanied,
                    variant=variation.variant,
                )
            agent = Pedestrian(
                self,
                origin=origin,
                destination=destination,
                prefs=prefs,
                speed_m_per_min=prefs.speed_m_per_min or self.walk_speed,
                departure_min=departure,
                **extra,
            )
            self._all_pedestrians.append(agent)

    def _draw_trips(
        self, n: int, node_weights: dict[str, float] | None
    ) -> list[tuple[str, str]]:
        nodes = list(self.graph.nodes)
        if node_weights is None:
            weights = [1.0] * len(nodes)
        else:
            unknown = set(node_weights) - set(nodes)
            if unknown:
                raise ValueError(f"node_weights names unknown junctions: {sorted(unknown)}")
            weights = [float(node_weights.get(node, 0.0)) for node in nodes]
        if sum(weights) <= 0:
            raise ValueError("node_weights must contain at least one positive weight.")

        probabilities = [w / sum(weights) for w in weights]
        pairs: list[tuple[str, str]] = []
        attempts = 0
        while len(pairs) < n:
            attempts += 1
            if attempts > n * 100:
                raise ValueError("Could not draw distinct origin/destination pairs.")
            origin, destination = self.rng.choice(nodes, size=2, p=probabilities)
            if origin == destination:
                continue
            pairs.append((str(origin), str(destination)))
        return pairs

    # -- recording -------------------------------------------------------
    def record_traversal(self, u: str, v: str, profile: str | None = None) -> None:
        """Count one pedestrian entering the segment u->v."""
        self.traversals[(u, v)] += 1
        if profile is not None:
            self.traversals_by_profile[profile][(u, v)] += 1

    def record_arrival(self, agent: Pedestrian) -> None:
        record = agent.record()
        self.arrivals.append(record)
        self._finished_ids.add(agent.unique_id)
        if record["travel_min"] is not None:
            self._arrival_time_sum += float(record["travel_min"])
            self._arrival_time_count += 1

    def record_stranding(self, agent: Pedestrian) -> None:
        if agent.unique_id not in self._stranded_ids:
            self._stranded_ids.add(agent.unique_id)
            self.stranded_agents.append(agent.unique_id)
        self._finished_ids.add(agent.unique_id)

    def record_reroute(self) -> None:
        self.n_reroutes += 1

    # -- running ---------------------------------------------------------
    def _refresh_movement_env(self) -> None:
        """Snapshot who is on which segment, for the interaction term.

        Agents move against this frozen environment for one sub-step
        (synchronous update), so results do not depend on agent order. Per
        directed lane the queue is sorted by position; each walker learns the
        gap to and the desired speed of the walker directly ahead.
        """
        self._seg_occupancy = Counter()
        queues: dict[tuple[str, str], list[Pedestrian]] = {}
        for agent in self._all_pedestrians:
            if agent.arrived or agent.stranded or agent._seg is None:
                continue
            u, v = agent._seg
            key = (u, v) if u <= v else (v, u)
            self._seg_occupancy[key] += 1
            queues.setdefault((u, v), []).append(agent)
        for queue in queues.values():
            queue.sort(key=lambda a: a.s_m)
            for i, agent in enumerate(queue):
                if i + 1 < len(queue):
                    leader = queue[i + 1]
                    agent._leader_gap_m = max(0.0, leader.s_m - agent.s_m)
                    agent._leader_speed = leader.speed_m_per_min * leader.speed_factor
                else:
                    agent._leader_gap_m = math.inf
                    agent._leader_speed = math.inf
        self._dir_queues = queues

    def crowd_factor(self, agent: Pedestrian) -> float:
        """Density speed multiplier for one walker (1.0 when alone)."""
        if agent._seg is None:
            return 1.0
        u, v = agent._seg
        key = (u, v) if u <= v else (v, u)
        data = self.edge_data.get((u, v), {})
        width = max(float(data.get("width_m", 6.0)), 0.5)
        area = max(float(data.get("length_m", 0.0)) * width, 1.0)
        return crowd_speed_factor(self._seg_occupancy.get(key, 0) / area)

    def step(self) -> None:
        """Run one tick.

        Mesa 3.5 wraps this method: ``Model.__init__`` stashes the subclass
        ``step`` as ``_user_step`` and replaces ``self.step`` with a wrapper
        that advances ``time`` by 1 and increments ``steps`` before calling it.
        Incrementing either counter here would double-count - which is exactly
        what happened during development (a 200 m trip at 72 m/min reported 6
        minutes instead of 3).
        """
        if (
            self.lighting_by_time
            and not self._dusk_applied
            and self.dusk_minute is not None
            and self.clock_min >= self.dusk_minute
        ):
            for _u, _v, _data in self.graph.edges(data=True):
                _data["lit"] = bool(_data.get("lit_spine", _data.get("lit", True)))
            self._dusk_applied = True
            self.invalidate_route_graph()
        if self.emergent_crowding:
            self._update_emergent_crowding()
        dt_min = self.tick_minutes / self.substeps
        for k in range(self.substeps):
            self._tick_remaining_min = (self.substeps - 1 - k) * dt_min
            if self.pedestrian_interaction:
                self._refresh_movement_env()
            self.agents.do("advance", dt_min=dt_min)
        self._tick_remaining_min = 0.0
        self._accumulate_exposure()
        self.datacollector.collect(self)

    def _accumulate_exposure(self) -> None:
        """Book this tick's lane exposure: pedestrian-minutes and peak occupancy.

        Runs after movement as pure bookkeeping. Density is derived at export
        time: pedestrian-minutes / (elapsed minutes x length x width).
        """
        dt = self.tick_minutes
        seen: Counter[tuple[str, str]] = Counter()
        for agent in self._all_pedestrians:
            if agent.arrived or agent.stranded or agent._seg is None:
                continue
            u, v = agent._seg
            seen[(u, v) if u <= v else (v, u)] += 1
        # Heading variation per walker (the walking literature's
        # "incoherence"): sums only, exported separately so trips.csv keeps
        # its format. Degrees, linear SD - a circular caveat is documented.
        for agent in self._all_pedestrians:
            if agent.arrived or agent.stranded or agent._seg is None:
                continue
            hx, hy = getattr(agent, "heading", (0.0, 0.0))
            if not (hx or hy):
                continue  # no direction yet: do not count a fake 0 degree
            hdg = math.degrees(math.atan2(hx, hy))  # the viewer's yaw convention
            agent._heading_n = getattr(agent, "_heading_n", 0) + 1
            agent._heading_sum = getattr(agent, "_heading_sum", 0.0) + hdg
            agent._heading_sq = getattr(agent, "_heading_sq", 0.0) + hdg * hdg
        for key, n in seen.items():
            self.pedestrian_minutes[key] += n * dt
            if n > self.peak_pedestrians.get(key, 0):
                self.peak_pedestrians[key] = n
        if self.record_trajectories:
            minute = round(self.clock_min, 3)
            for k, agent in enumerate(self._all_pedestrians):
                if k % self.trajectory_stride:
                    continue
                x, y = agent.pos_xy
                u, v = agent._seg if agent._seg is not None else (None, None)
                self.trajectories.append((
                    int(self.steps), minute, agent.unique_id, agent.prefs.label,
                    round(float(x), 2), round(float(y), 2), u, v,
                ))

    def _update_emergent_crowding(self) -> None:
        """Recompute segment crowding from who is standing on it right now.

        Occupancy is agents whose current segment is the edge (both
        directions); crowding saturates at 1.0 when occupancy reaches five
        walkers per metre of width — a stated prior for the flag-on
        experiment, not a measured capacity. Routes are not replanned
        mid-walk (pedestrians replan only on closure), so the loop closes
        through reroutes and later departures, exactly as flagged.
        """
        occupancy: Counter[tuple[str, str]] = Counter()
        for agent in self._all_pedestrians:
            if agent.arrived or agent.stranded:
                continue
            if agent._path_index < len(agent.path) - 1:
                a, b = agent.path[agent._path_index], agent.path[agent._path_index + 1]
                occupancy[(a, b) if a <= b else (b, a)] += 1
        for u, v, data in self.graph.edges(data=True):
            key = (u, v) if u <= v else (v, u)
            width = max(float(data.get("width_m", 6.0)), 0.5)
            data["crowding"] = min(1.0, occupancy.get(key, 0) / (5.0 * width))
        self.invalidate_route_graph()

    @property
    def active_pedestrians(self) -> list[Pedestrian]:
        return [a for a in self._all_pedestrians if not a.arrived and not a.stranded]

    @property
    def n_active(self) -> int:
        """Pedestrians still walking, O(1). Used by the run loop and the
        DataCollector instead of filtering the whole population every tick."""
        return len(self._all_pedestrians) - len(self._finished_ids)

    def run_until_clear(self, max_steps: int = 720) -> int:
        """Step until every pedestrian has arrived or become stranded."""
        steps = 0
        while self.n_active and steps < max_steps:
            self.step()
            steps += 1
        return steps

    # -- reporting -------------------------------------------------------
    def mean_travel_min(self) -> float | None:
        # Running sum accumulated in :meth:`record_arrival` in arrival order,
        # so this stays the same number it was when it was recomputed from
        # ``self.arrivals`` on every call - without the O(arrivals) rescan the
        # DataCollector used to pay every tick.
        if not self._arrival_time_count:
            return None
        return round(self._arrival_time_sum / self._arrival_time_count, 3)

    def trip_table(self) -> pd.DataFrame:
        return pd.DataFrame([a.record() for a in self._all_pedestrians])

    def timeseries(self) -> pd.DataFrame:
        return self.datacollector.get_model_vars_dataframe()

    def heading_stats(self) -> pd.DataFrame:
        """Per-walker heading variation (degrees), one row per sampled walker.

        ``heading_sd_deg`` is the linear standard deviation of the heading
        samples - the paper convention (Wozniak & Dziecielski 2023) - not a
        circular statistic, so a walker crossing the 0/360 seam reads as high
        variation; treat it as a comparative indicator only.
        """
        rows = []
        for agent in self._all_pedestrians:
            n = getattr(agent, "_heading_n", 0)
            if not n:
                continue
            mean = agent._heading_sum / n
            var = max(0.0, agent._heading_sq / n - mean * mean)
            rows.append({"agent_id": agent.unique_id,
                         "heading_mean_deg": round(mean, 3),
                         "heading_sd_deg": round(math.sqrt(var), 3),
                         "heading_n": int(n)})
        return pd.DataFrame(rows, columns=["agent_id", "heading_mean_deg",
                                           "heading_sd_deg", "heading_n"])

    def trajectory_table(self) -> pd.DataFrame:
        """Per-tick positions, empty unless ``record_trajectories=True``.

        One row per sampled agent per tick: the lane being walked and its
        UTM position. This is the raw material for trajectory analysis and
        deliberately never rides in the online snapshot.
        """
        return pd.DataFrame(self.trajectories, columns=[
            "tick", "minute", "agent_id", "profile", "x", "y",
            "segment_u", "segment_v",
        ])

    def _edge_rows(self, traversals: Counter, profile: str | None = None) -> list[dict[str, Any]]:
        # Exposure is a whole-run quantity: only the aggregate table takes it.
        elapsed_min = self.steps * self.tick_minutes
        by_segment: dict[tuple[str, str], dict[str, int]] = {}
        for (u, v), count in traversals.items():
            key = (u, v) if u <= v else (v, u)
            bucket = by_segment.setdefault(
                key, {"count": 0, "count_uv": 0, "count_vu": 0, "uphill": 0, "downhill": 0}
            )
            bucket["count"] += count
            if (u, v) == key:
                bucket["count_uv"] += count
            else:
                bucket["count_vu"] += count
            data = self.graph[u][v] if self.graph.has_edge(u, v) else self.graph[v][u]
            ends = directional_elevations(data, u, v)
            if ends is not None:
                if ends[1] > ends[0] + 1e-9:
                    bucket["uphill"] += count
                elif ends[0] > ends[1] + 1e-9:
                    bucket["downhill"] += count

        rows = []
        for (u, v), counts in by_segment.items():
            data = self.graph[u][v]
            ends = directional_elevations(data, u, v)
            row = {
                "u": u, "v": v,
                "count": counts["count"],
                "count_uv": counts["count_uv"],
                "count_vu": counts["count_vu"],
                "traversals_uphill": counts["uphill"],
                "traversals_downhill": counts["downhill"],
                "elev_from_m": None if ends is None else round(ends[0], 2),
                "elev_to_m": None if ends is None else round(ends[1], 2),
                "gradient_pct": None if ends is None else round(directional_gradient_pct(data, u, v), 2),
                "length_m": data["length_m"],
                "width_m": round(float(data.get("width_m", 6.0)), 2),
                "width_source": data.get("width_source", ""),
                "name": data.get("name", ""),
                "kind": data.get("kind", "street"),
                "lit": data.get("lit", True),
                "steps": data.get("steps", False),
                "passable": data.get("passable", True),
                "core": data.get("core", False),
            }
            if profile is not None:
                row["profile"] = profile
            else:
                # Exposure turns entries into density: pedestrian-minutes on
                # the lane over elapsed time and lane area. Peak density is
                # the busiest instant seen there (a bottleneck indicator).
                minutes = self.pedestrian_minutes.get((u, v), 0.0)
                area = max(float(data["length_m"]) * max(float(data.get("width_m", 6.0)), 0.5), 1e-9)
                elapsed = max(elapsed_min, 1e-9)
                row["pedestrian_minutes"] = round(minutes, 3)
                row["peak_pedestrians"] = int(self.peak_pedestrians.get((u, v), 0))
                row["mean_density_per_m2"] = round(minutes / (elapsed * area), 6)
                row["peak_density_per_m2"] = round(row["peak_pedestrians"] / area, 6)
            rows.append(row)
        return rows

    def edge_counts(self) -> pd.DataFrame:
        """Undirected per-segment traversal counts - compare with field counts.

        ``count`` is the total number of pedestrian entries into the segment;
        ``count_uv`` / ``count_vu`` keep the two directions separate so a
        directional field count can be compared like for like.
        """
        rows = self._edge_rows(self.traversals)
        if not rows:
            return pd.DataFrame(
                columns=["u", "v", "count", "count_uv", "count_vu",
                         "traversals_uphill", "traversals_downhill",
                         "elev_from_m", "elev_to_m", "gradient_pct", "length_m",
                         "width_m", "width_source", "name", "kind", "lit",
                         "steps", "passable", "core", "pedestrian_minutes",
                         "peak_pedestrians", "mean_density_per_m2",
                         "peak_density_per_m2"]
            )
        return pd.DataFrame(rows).sort_values("count", ascending=False).reset_index(drop=True)

    def edge_counts_by_profile(self) -> pd.DataFrame:
        """Per-segment counts split by behavioural profile, long format."""
        frames = []
        for profile, counter in self.traversals_by_profile.items():
            rows = self._edge_rows(counter, profile=profile)
            if rows:
                frames.append(pd.DataFrame(rows))
        if not frames:
            return pd.DataFrame()
        return pd.concat(frames, ignore_index=True)

    def summary(self) -> dict[str, Any]:
        trips = self.trip_table()
        arrived = trips[trips["arrived"]]
        arrived_times = arrived["travel_min"]
        segments_used = len({(u, v) if u <= v else (v, u) for (u, v) in self.traversals})
        walked_m = float(arrived["travelled_m"].sum())
        unlit_m = float(arrived["unlit_m"].sum())
        n = len(self._all_pedestrians) or 1
        def _mean(column: str) -> float | None:
            return round(float(arrived[column].mean()), 2) if not arrived.empty else None

        return {
            "network": self.network.name,
            "seed": self.seed,
            "terrain": {
                "enabled": self.terrain_enabled,
                "source": self.terrain_source,
            },
            "profile": self.prefs.label if len(self._profile_choices) == 1 else "mixed",
            "profile_mix": self.profile_mix,
            "n_pedestrians": len(self._all_pedestrians),
            "arrived": int(trips["arrived"].sum()),
            "stranded": int(trips["stranded"].sum()),
            "unfinished": int((~trips["arrived"] & ~trips["stranded"]).sum()),
            "share_inside_end": round(float(1 - trips["arrived"].sum() / n), 4),
            "mean_travel_min": None if arrived_times.empty else round(float(arrived_times.mean()), 3),
            "median_travel_min": None if arrived_times.empty else round(float(arrived_times.median()), 3),
            "p90_travel_min": None if arrived_times.empty else round(float(arrived_times.quantile(0.9)), 3),
            "mean_travelled_m": round(float(arrived["travelled_m"].mean()), 2)
            if not arrived.empty else None,
            "mean_unlit_m": round(float(arrived["unlit_m"].mean()), 2)
            if not arrived.empty else None,
            "mean_climb_m": _mean("climb_m"),
            "mean_descent_m": _mean("descent_m"),
            "mean_gradient_pct": _mean("mean_gradient_pct"),
            "share_unlit": round(unlit_m / walked_m, 4) if walked_m else None,
            "reroutes": self.n_reroutes,
            "segments_used": segments_used,
            "segment_entries": int(sum(self.traversals.values())),
        }


def _knowledge_rank(data: dict[str, Any]) -> int:
    """How well a lane is 'known' to a visitor: spine 2, wide lane 1, else 0.

    A prior, not a finding: major streets and lanes wide enough to be a
    through-route are the ones a non-resident can find.
    """
    if data.get("kind") == "spine":
        return 2
    return 1 if float(data.get("width_m", 0.0)) >= 2.5 else 0
