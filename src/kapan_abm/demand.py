"""Trip demand: who walks from where to where.

Why not uniform origins and destinations
----------------------------------------
The stage-1 model drew origins and destinations uniformly over junctions.
That is fine for testing the routing code and useless for a thesis figure: it
sends as many people to a dead-end lane as to the school gate. A count map
produced from uniform demand is a map of the network's degree, not of Kapan.

What replaces it
----------------
A doubly-constrained gravity model on the *measured* fabric:

* **Origins** are weighted by the number of buildings snapped to each
  junction. Buildings are the residential mass; more buildings, more people
  leaving.
* **Attractions** are weighted by the POI table built in
  ``scripts/build_study_network.py``: schools 8, temples 4, the hospital 5,
  the bazaar shops 3, and so on.
* The number of trips between an origin and a destination falls off with
  distance as ``exp(-d / decay_m)``. With ``decay_m = 350`` a trip to the next
  lane is common and a trip across the neighbourhood is rare, which is what a
  walkable neighbourhood looks like.

None of this is a calibrated demand model. It is a *structured placeholder*
whose inputs are visible in ``data/processed/kapan_nodes.csv`` - which is the
difference between an assumption and a guess.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

#: Kapan-area average household size: 48,463 people in 12,324 households
#: (2011 census, Central Bureau of Statistics 2012) - the figure the project's
#: study-area page already cites. It is an average, not a maximum, and a newer
#: local household survey should replace it.
KAPAN_AVG_HOUSEHOLD_SIZE = 48463 / 12324


def home_capacity(weights, n: int, household_size: float) -> tuple[np.ndarray, float]:
    """Resident capacity per junction for ``n`` walkers, and the scale used.

    ``weights`` are the households (buildings) per junction, so
    ``capacity_j = households_j * household_size``. When the walkers outnumber
    what the junctions can house, every capacity is scaled **uniformly** by
    ``n / total`` - the relative distribution is preserved and the excess is
    stated rather than hidden (a 1,200-walker case against ~684 residents runs
    at 1.75x the census-average capacity). A junction with no households has
    no capacity. The size is an average, so a fractional capacity can admit
    one walker more than its floor.
    """
    if household_size <= 0:
        raise ValueError(f"household_size must be positive, got {household_size!r}.")
    w = np.clip(np.asarray(weights, dtype=float), 0.0, None)
    capacity = w * float(household_size)
    total = float(capacity.sum())
    scale = 1.0 if total <= 0 or n <= total else float(n) / total
    return capacity * scale, scale


def load_node_table(path: str | Path) -> pd.DataFrame:
    table = pd.read_csv(path)
    required = {"node", "x", "y"}
    missing = required - set(table.columns)
    if missing:
        raise ValueError(f"{path} is missing columns {sorted(missing)}")
    for column in ("buildings", "poi_weight", "core_buildings"):
        if column not in table.columns:
            table[column] = 0.0
    return table


def gravity_trips(
    nodes: pd.DataFrame,
    rng: np.random.Generator,
    n: int,
    *,
    decay_m: float = 350.0,
    max_attempts_factor: int = 50,
    origin_column: str = "buildings",
    destination_column: str = "poi_weight",
    node_mask: np.ndarray | None = None,
    origin_mask: np.ndarray | None = None,
    destination_mask: np.ndarray | None = None,
) -> list[tuple[str, str]]:
    """Draw ``n`` origin-destination pairs from a distance-decayed gravity model.

    Parameters
    ----------
    nodes:
        The junction table, with ``node``, ``x``, ``y`` and the two weight
        columns.
    decay_m:
        Distance at which a destination's pull falls to 1/e. 350 m is about
        five minutes' walk - the scale at which a neighbourhood is walkable.
    node_mask:
        Optional boolean mask restricting both origins and destinations. Kept
        for the stage-1 call signature.
    origin_mask, destination_mask:
        Separate masks. The demonstration needs them separate: residents of
        the study block walk *out* to schools and shops elsewhere in the
        neighbourhood, so origins are restricted to the block while
        destinations are not. Restricting both would have manufactured the
        result that nobody leaves the block.
    """
    ids = nodes["node"].to_numpy()
    x = nodes["x"].to_numpy(dtype=float)
    y = nodes["y"].to_numpy(dtype=float)

    if node_mask is not None:
        origin_mask = node_mask if origin_mask is None else origin_mask
        destination_mask = node_mask if destination_mask is None else destination_mask

    origin_allowed = (np.ones(len(nodes), dtype=bool) if origin_mask is None
                      else np.asarray(origin_mask, dtype=bool))
    dest_allowed = (np.ones(len(nodes), dtype=bool) if destination_mask is None
                    else np.asarray(destination_mask, dtype=bool))

    origin_w = nodes[origin_column].to_numpy(dtype=float).clip(min=0.0) * origin_allowed
    if origin_w.sum() <= 0:
        origin_w = origin_allowed.astype(float)
    origin_p = origin_w / origin_w.sum()

    dest_w = nodes[destination_column].to_numpy(dtype=float).clip(min=0.0) * dest_allowed
    if dest_w.sum() <= 0:
        dest_w = dest_allowed.astype(float)
    has_dest = dest_w > 0

    pairs: list[tuple[str, str]] = []
    attempts = 0
    limit = n * max_attempts_factor
    while len(pairs) < n and attempts < limit:
        attempts += 1
        i = int(rng.choice(len(ids), p=origin_p))
        d = np.hypot(x - x[i], y - y[i])
        w = np.where(has_dest, dest_w * np.exp(-d / decay_m), 0.0)
        w[i] = 0.0  # no self-trips
        total = w.sum()
        if total <= 0:
            continue
        j = int(rng.choice(len(ids), p=w / total))
        pairs.append((str(ids[i]), str(ids[j])))

    if len(pairs) < n:
        raise ValueError(
            f"Could only draw {len(pairs)} of {n} trips. Check that the network "
            "has more than one weighted junction."
        )
    return pairs


def home_trips(
    nodes: pd.DataFrame,
    rng: np.random.Generator,
    n: int,
    *,
    node_mask: np.ndarray | None = None,
    core_column: str = "core",
    home_column: str = "core_buildings",
    origin_column: str = "core_buildings",
    household_size: float | None = None,
) -> list[tuple[str, str]]:
    """Draw ``n`` trips that start and end inside the study boundary.

    Every destination is a walker's *home*: a junction inside the boundary
    weighted by the houses snapped to it (``core_buildings``), so the end of a
    run shows where people live. The origin is another allowed junction -
    never the home itself. ``node_mask`` restricts both ends further; the
    website uses it to stay inside the main connected piece of the marked
    block, where routing is also restricted to the block's edges.

    With ``household_size`` (average people per household), homes fill up to
    their resident capacity instead of one junction taking hundreds of
    walkers: each draw is weighted by the capacity still free (see
    :func:`home_capacity`). ``None`` keeps the published behaviour exactly.

    Reproducible by ``rng`` state: the same seed gives every walker the same
    home across resets.
    """
    ids = nodes["node"].to_numpy()
    allowed = np.ones(len(nodes), dtype=bool)
    if core_column in nodes.columns:
        allowed &= nodes[core_column].astype(bool).to_numpy()
    if node_mask is not None:
        allowed &= np.asarray(node_mask, dtype=bool)
    if allowed.sum() < 2:
        raise ValueError(
            "home_trips needs at least two allowed (core) junctions; "
            f"got {int(allowed.sum())}."
        )

    def _weight(column: str) -> np.ndarray:
        weight = nodes[column].to_numpy(dtype=float).clip(min=0.0) * allowed
        if weight.sum() <= 0:
            weight = allowed.astype(float)
        return weight

    home_w = _weight(home_column)
    home_p = home_w / home_w.sum()
    origin_w = _weight(origin_column)
    origin_p = origin_w / origin_w.sum()
    # Free resident capacity per home (None = the published, uncapped draw).
    remaining: np.ndarray | None = None
    if household_size is not None:
        remaining, _scale = home_capacity(home_w, int(n), household_size)

    pairs: list[tuple[str, str]] = []
    for _ in range(int(n)):
        if remaining is not None:
            left = float(remaining.sum())
            draw_p = remaining / left if left > 0 else home_p
        else:
            draw_p = home_p
        home = int(rng.choice(len(ids), p=draw_p))
        if remaining is not None:
            remaining[home] = max(0.0, remaining[home] - 1.0)
        p = origin_p.copy()
        p[home] = 0.0
        if p.sum() <= 0:
            p = allowed.astype(float)
            p[home] = 0.0
        if p.sum() <= 0:
            raise ValueError("home_trips found no origin different from the home junction.")
        origin = int(rng.choice(len(ids), p=p / p.sum()))
        pairs.append((str(ids[origin]), str(ids[home])))
    return pairs


def evacuation_trips(
    nodes: pd.DataFrame,
    rng: np.random.Generator,
    n: int,
    gates: list[str],
    *,
    origin_column: str = "buildings",
    graph=None,
) -> list[tuple[str, str]]:
    """Everyone walks from a building to the nearest gate they can reach.

    Destinations are assigned by *distance* rather than drawn, because "which
    exit would you run for" is a geometry question, not a preference one, and a
    stochastic assignment would hide the very thing the scenario tests.

    When ``graph`` is supplied the distance is **network** distance on the
    passable graph, and the nearest gate is the nearest *reachable* one. That
    matters for the blocked case: a pedestrian whose nearest exit is behind
    rubble walks to the next one, which is what people do. An origin that can
    reach no gate at all keeps its straight-line nearest gate and is recorded
    as stranded - the honest representation of a cut-off lane.
    """
    if not gates:
        raise ValueError("No gates: the evacuation scenario needs boundary exits.")

    ids = nodes["node"].to_numpy()
    x = nodes["x"].to_numpy(dtype=float)
    y = nodes["y"].to_numpy(dtype=float)

    # Gate coordinates come from the graph when one is supplied, so the gate
    # list does not have to be a subset of the origin table - it never is,
    # because gates sit on the boundary and origins sit inside the block.
    gate_xy: dict[str, tuple[float, float]] = {}
    for gate in gates:
        if graph is not None and gate in graph:
            gate_xy[gate] = (float(graph.nodes[gate]["x"]), float(graph.nodes[gate]["y"]))
    if not gate_xy:
        position = nodes.set_index("node")[["x", "y"]]
        gate_xy = {
            gate: (float(position.loc[gate, "x"]), float(position.loc[gate, "y"]))
            for gate in gates if gate in position.index
        }
    if not gate_xy:
        raise ValueError("None of the supplied gates have coordinates in this network.")
    gate_list = list(gate_xy)
    gx = np.array([gate_xy[g][0] for g in gate_list])
    gy = np.array([gate_xy[g][1] for g in gate_list])

    reachable: dict[str, str] = {}
    if graph is not None:
        import networkx as nx

        _dist, paths = nx.multi_source_dijkstra(
            graph, [g for g in gate_list if g in graph], weight="length_m"
        )
        for node, path in paths.items():
            # ``paths[node]`` runs from the gate to ``node``, so the gate is
            # the *first* element. Reading [-1] returns the node itself and
            # silently produces "everyone evacuates to where they already are".
            reachable[str(node)] = str(path[0])

    origin_w = nodes[origin_column].to_numpy(dtype=float).clip(min=0.0)
    if origin_w.sum() <= 0:
        origin_w = np.ones_like(origin_w)
    origin_p = origin_w / origin_w.sum()

    pairs: list[tuple[str, str]] = []
    attempts = 0
    while len(pairs) < n and attempts < n * 50:
        attempts += 1
        i = int(rng.choice(len(ids), p=origin_p))
        origin = str(ids[i])
        destination = reachable.get(origin)
        if destination is None:
            d = np.hypot(gx - x[i], gy - y[i])
            destination = gate_list[int(np.argmin(d))]
        if destination == origin:
            continue
        pairs.append((origin, destination))
    if len(pairs) < n:
        raise ValueError(f"Could only draw {len(pairs)} of {n} evacuation trips.")
    return pairs
