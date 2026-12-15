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

from collections import Counter, defaultdict
from typing import Any, Iterable, Sequence

import mesa
import networkx as nx
import numpy as np
import pandas as pd
from mesa.discrete_space import Network as MesaNetwork

from kapan_abm.agents import DEFAULT_WALK_SPEED_M_PER_MIN, Pedestrian
from kapan_abm.network import StreetNetwork, build_toy_network
from kapan_abm.route_choice import RoutePreferences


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
    ) -> None:
        super().__init__(rng=rng)

        self.network = network or build_toy_network()
        self.graph: nx.Graph = self.network.graph
        self.positions = self.network.positions
        self.step_seconds = float(step_seconds)
        self.walk_speed = float(walk_speed_m_per_min)
        self.prefs = prefs or RoutePreferences()
        self.seed = rng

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

        # Mesa space: cells mirror the junctions; the metric positions keep the
        # network spatial so find_nearest_cell() works for point data imported
        # from the field survey.
        self.space = MesaNetwork(self.graph, layout=self.positions, random=self.random)

        self._route_graph: nx.Graph | None = None
        #: Per-profile routing graphs with the perceived cost precomputed into
        #: an edge attribute (see :meth:`weighted_graph_for`). Keyed by the
        #: frozen :class:`RoutePreferences`, so equal profiles share a graph.
        self._weighted_graphs: dict[RoutePreferences, nx.Graph] = {}
        #: Single-source Dijkstra path trees, keyed ``(prefs, source)``. One
        #: tree answers every destination from that source for that profile,
        #: which replaces one Dijkstra per pedestrian at spawn - the measured
        #: bottleneck (see notes/impl_mesa_performance.md).
        self._route_trees: dict[
            tuple[RoutePreferences, str], dict[str, tuple[str, ...]]
        ] = {}
        #: Both-directions lookup of the *live* edge attribute dicts. The
        #: values are the same dict objects stored in ``self.graph``, so a
        #: mid-run ``passable`` flip is visible through this cache; the cached
        #: routing trees above are what must be invalidated on such a flip.
        self.edge_data: dict[tuple[str, str], dict[str, Any]] = {}
        for _u, _v, _data in self.graph.edges(data=True):
            self.edge_data[(_u, _v)] = _data
            self.edge_data[(_v, _u)] = _data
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
        return self.steps * self.step_seconds / 60.0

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

    def weighted_graph_for(self, prefs: RoutePreferences) -> nx.Graph:
        """Passable graph with each segment's perceived cost precomputed.

        NetworkX calls a ``weight`` callable once per edge relaxation, so
        routing 1,200 pedestrians on a 397-segment network meant ~376k Python
        calls into :meth:`RoutePreferences.cost`. Computing the same numbers
        once per profile into an attribute and routing on the string name
        returns bit-identical paths (same Dijkstra, same weights, same
        exploration order) without the per-relaxation function call. Cached
        per profile and rebuilt whenever the routing graph is invalidated.
        """
        weighted = self._weighted_graphs.get(prefs)
        if weighted is None:
            weighted = nx.Graph()
            weighted.add_nodes_from(self.route_graph.nodes)
            for u, v, data in self.route_graph.edges(data=True):
                weighted.add_edge(u, v, perceived_cost_m=prefs.cost(data))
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
            paths = nx.single_source_dijkstra_path(
                self.weighted_graph_for(prefs), start,
                weight="perceived_cost_m",
            )
            tree = {node: tuple(path) for node, path in paths.items()}
            self._route_trees[key] = tree
        path = tree.get(destination)
        return list(path) if path is not None else None

    def close_edges(self, edges: Iterable[tuple[str, str]]) -> None:
        """Make segments impassable (earthquake scenario, lane closure).

        Existing pedestrians replan from their current junction on their next
        tick; see :meth:`Pedestrian.step`.
        """
        for u, v in edges:
            if self.graph.has_edge(u, v):
                self.graph[u][v]["passable"] = False
            else:
                raise ValueError(f"Cannot close {u!r}-{v!r}: not in the network.")
        self.invalidate_route_graph()

    def reopen_edges(self, edges: Iterable[tuple[str, str]]) -> None:
        for u, v in edges:
            self.graph[u][v]["passable"] = True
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

        for origin, destination in pairs:
            for node in (origin, destination):
                if node not in self.graph:
                    raise ValueError(f"Trip endpoint {node!r} is not a junction in the network.")
            if origin == destination:
                raise ValueError(f"Trip {origin!r}->{destination!r} has no movement.")

            prefs = self._profile_choices[
                int(self.rng.choice(len(self._profile_choices), p=self._profile_probs))
            ]
            agent = Pedestrian(
                self,
                origin=origin,
                destination=destination,
                prefs=prefs,
                speed_m_per_min=prefs.speed_m_per_min or self.walk_speed,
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
    def step(self) -> None:
        """Run one tick.

        Mesa 3.5 wraps this method: ``Model.__init__`` stashes the subclass
        ``step`` as ``_user_step`` and replaces ``self.step`` with a wrapper
        that advances ``time`` by 1 and increments ``steps`` before calling it.
        Incrementing either counter here would double-count - which is exactly
        what happened during development (a 200 m trip at 72 m/min reported 6
        minutes instead of 3).
        """
        self.agents.do("step")
        self.datacollector.collect(self)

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

    def _edge_rows(self, traversals: Counter, profile: str | None = None) -> list[dict[str, Any]]:
        by_segment: dict[tuple[str, str], dict[str, int]] = {}
        for (u, v), count in traversals.items():
            key = (u, v) if u <= v else (v, u)
            bucket = by_segment.setdefault(key, {"count": 0, "count_uv": 0, "count_vu": 0})
            bucket["count"] += count
            if (u, v) == key:
                bucket["count_uv"] += count
            else:
                bucket["count_vu"] += count

        rows = []
        for (u, v), counts in by_segment.items():
            data = self.graph[u][v]
            row = {
                "u": u, "v": v,
                "count": counts["count"],
                "count_uv": counts["count_uv"],
                "count_vu": counts["count_vu"],
                "length_m": data["length_m"],
                "name": data.get("name", ""),
                "kind": data.get("kind", "street"),
                "lit": data.get("lit", True),
                "steps": data.get("steps", False),
                "passable": data.get("passable", True),
                "core": data.get("core", False),
            }
            if profile is not None:
                row["profile"] = profile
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
                columns=["u", "v", "count", "count_uv", "count_vu", "length_m",
                         "name", "kind", "lit", "steps", "passable", "core"]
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
        return {
            "network": self.network.name,
            "seed": self.seed,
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
            "share_unlit": round(unlit_m / walked_m, 4) if walked_m else None,
            "reroutes": self.n_reroutes,
            "segments_used": segments_used,
            "segment_entries": int(sum(self.traversals.values())),
        }
