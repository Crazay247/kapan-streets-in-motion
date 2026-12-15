"""Street-network construction for the Kapan pedestrian model.

Two entry points
----------------
``build_toy_network()``
    Hand-built 9-junction block used for stage-1 development and tests.
    It contains one deliberate trade-off (a short, dark, stepped mid-block
    passage versus the lit street route) so that route-choice weights have
    something to act on.

``load_from_csv(path)``
    The real path forward. Digitise the Kapan study block once in QGIS,
    export the edges table as CSV in the contract documented below, and the
    same model runs on the study area with no code change.

Edge CSV contract
-----------------
Required columns, one row per undirected street segment::

    u, v, length_m, u_x, u_y, v_x, v_y
    width_m, lit, steps, crowding, passable, name, kind   (optional)

* ``u`` / ``v`` are junction ids (any string, unique per junction).
* ``u_x``, ``u_y`` etc. are projected coordinates in **metres**
  (UTM 45N / EPSG:32645 for Kapan). Do not export lat/lon - a degree is not
  a metre and the whole model is in metres.
* ``length_m`` must be the plan length of the segment.
* ``lit`` is True/False. ``steps`` is True/False.
* ``crowding`` is 0-1 (share of the segment's comfortable width occupied).
* ``passable`` is False for segments closed in a scenario (barrier, rubble).

Validation is deliberate: a disconnected network or a zero-length edge is
almost always a GIS export mistake, and it silently produces nonsense routes.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import networkx as nx
import pandas as pd

#: Attributes every edge must carry after construction.
DEFAULT_EDGE_ATTRS: dict[str, Any] = {
    "width_m": 6.0,
    "lit": True,
    "lit_class": True,
    "lit_spine": True,
    "steps": False,
    "crowding": 0.0,
    "passable": True,
    "kind": "street",
    "name": "",
}


@dataclass
class StreetNetwork:
    """A street graph plus the metric positions of its junctions."""

    graph: nx.Graph
    positions: dict[str, tuple[float, float]]
    name: str = "study_area"

    def __post_init__(self) -> None:
        validate_network(self.graph)

    @property
    def passable_graph(self) -> nx.Graph:
        """The graph with impassable segments removed.

        Scenarios (a collapsed wall, a closed lane) should be expressed by
        flipping ``passable`` on the edge, then re-reading this property -
        never by deleting edges, so the baseline geometry stays auditable.
        """
        g = nx.Graph()
        g.add_nodes_from(self.graph.nodes(data=True))
        for u, v, data in self.graph.edges(data=True):
            if data.get("passable", True):
                g.add_edge(u, v, **data)
        return g

    def total_length_m(self) -> float:
        """Total length of passable street, in metres."""
        return sum(float(d["length_m"]) for *_, d in self.passable_graph.edges(data=True))


def validate_network(graph: nx.Graph) -> None:
    """Raise with an actionable message when the network cannot be simulated."""
    if graph.number_of_nodes() == 0:
        raise ValueError("Network has no junctions.")
    if graph.number_of_edges() == 0:
        raise ValueError("Network has no street segments.")

    for u, v, data in graph.edges(data=True):
        if u == v:
            raise ValueError(f"Self-loop at junction {u!r} - check the GIS export.")
        length = float(data.get("length_m", 0.0))
        if length <= 0:
            raise ValueError(
                f"Edge {u!r}-{v!r} has length_m={length}. Every segment needs a "
                "positive plan length in metres."
            )

    if not nx.is_connected(graph):
        components = list(nx.connected_components(graph))
        sizes = sorted((len(c) for c in components), reverse=True)
        raise ValueError(
            f"Network is disconnected ({len(components)} components, sizes {sizes}). "
            "Pedestrians cannot reach every destination. Check for junctions that "
            "should share an id, or snap tolerance in the GIS export."
        )


def build_toy_network() -> StreetNetwork:
    r"""A 3x3 block, 100 m spacing, with one diagonal footpath as a trade-off.

    Layout (metres, y increases north)::

        n02 ---- n12 ---- n22
         |        |        |
        n01 ---- n11 ---- n21
         | \               |
        n00 ---- n10 ---- n20

    The extra edge n01-n10 is a diagonal mid-block footpath: 141 m against
    200 m by the streets, but stepped and unlit. It is the one segment that
    makes route choice observable in the toy model.
    """
    g = nx.Graph()

    coords = {
        f"n{x}{y}": (x * 100.0, y * 100.0) for x in range(3) for y in range(3)
    }
    for node, (x, y) in coords.items():
        g.add_node(node, x=x, y=y)

    # 12 street segments of 100 m.
    for x in range(3):
        for y in range(3):
            if x < 2:
                g.add_edge(
                    f"n{x}{y}", f"n{x + 1}{y}",
                    length_m=100.0, width_m=12.0 if y == 1 else 6.0,
                    lit=True, steps=False, crowding=0.0, passable=True,
                    kind="street", name=f"E-W lane at y={y * 100:.0f}",
                )
            if y < 2:
                g.add_edge(
                    f"n{x}{y}", f"n{x}{y + 1}",
                    length_m=100.0, width_m=12.0 if x == 1 else 6.0,
                    lit=True, steps=False, crowding=0.0, passable=True,
                    kind="street", name=f"N-S lane at x={x * 100:.0f}",
                )

    # Deliberate trade-off: 41% shorter than going round, but stepped and unlit.
    # Diagonal of a 100 m x 100 m block = 141.42 m.
    g.add_edge(
        "n01", "n10",
        length_m=100.0 * 2 ** 0.5, width_m=1.5,
        lit=False, steps=True, crowding=0.0, passable=True,
        kind="passage", name="diagonal stair passage",
    )

    # The toy block has no bazaar spine, so the two lighting priors are the
    # same street for street: the only dark segment stays the passage under
    # both. Copying ``lit`` into both columns keeps the prior switch a no-op
    # here, which is what a unit test wants.
    for _u, _v, data in g.edges(data=True):
        data["lit_class"] = data["lit"]
        data["lit_spine"] = data["lit"]

    return StreetNetwork(graph=g, positions=coords, name="toy_3x3_block")


def _as_bool(value: Any, *, column: str, row: int) -> bool:
    """Parse the loose boolean spellings that survive a CSV round trip."""
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y", "t"}:
        return True
    if text in {"false", "0", "no", "n", "f", "", "nan"}:
        return False
    raise ValueError(f"Row {row}: could not read {column}={value!r} as a boolean.")


def load_from_csv(path: str | Path, *, name: str | None = None) -> StreetNetwork:
    """Build a :class:`StreetNetwork` from the edge CSV contract above."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"No edge table at {path}. Export the study block's segments from QGIS "
            "using the column contract in the module docstring."
        )

    table = pd.read_csv(path)
    required = {"u", "v", "length_m", "u_x", "u_y", "v_x", "v_y"}
    missing = required - set(table.columns)
    if missing:
        raise ValueError(
            f"{path.name} is missing required columns: {sorted(missing)}. "
            f"Present: {sorted(table.columns)}"
        )

    g = nx.Graph()
    positions: dict[str, tuple[float, float]] = {}

    for row_index, row in table.iterrows():
        u, v = str(row["u"]).strip(), str(row["v"]).strip()
        g.add_node(u)
        g.add_node(v)
        positions[u] = (float(row["u_x"]), float(row["u_y"]))
        positions[v] = (float(row["v_x"]), float(row["v_y"]))

        length = float(row["length_m"])
        if length <= 0:
            # Derive from coordinates rather than silently dropping the row:
            # this is the one numeric error that is always recoverable.
            length = (
                (positions[u][0] - positions[v][0]) ** 2
                + (positions[u][1] - positions[v][1]) ** 2
            ) ** 0.5

        attrs = dict(DEFAULT_EDGE_ATTRS)
        if "width_m" in table.columns and pd.notna(row["width_m"]):
            attrs["width_m"] = float(row["width_m"])
        if "crowding" in table.columns and pd.notna(row["crowding"]):
            attrs["crowding"] = float(row["crowding"])
        if "lit" in table.columns:
            attrs["lit"] = _as_bool(row["lit"], column="lit", row=row_index)
        if "steps" in table.columns:
            attrs["steps"] = _as_bool(row["steps"], column="steps", row=row_index)
        if "passable" in table.columns:
            attrs["passable"] = _as_bool(row["passable"], column="passable", row=row_index)
        if "name" in table.columns and pd.notna(row["name"]):
            attrs["name"] = str(row["name"])
        if "kind" in table.columns and pd.notna(row["kind"]):
            attrs["kind"] = str(row["kind"])

        # Two lighting priors travel with the geometry (see
        # ``scripts/build_study_network.py``): the optimistic class prior and
        # the pessimistic spine-only prior. ``lit`` is the one a scenario is
        # currently using; ``lit_class`` / ``lit_spine`` are the sources, so a
        # scenario can switch prior without the geometry being rewritten.
        attrs["lit_class"] = (
            _as_bool(row["lit_class"], column="lit_class", row=row_index)
            if "lit_class" in table.columns else attrs["lit"]
        )
        attrs["lit_spine"] = (
            _as_bool(row["lit_spine"], column="lit_spine", row=row_index)
            if "lit_spine" in table.columns else attrs["kind"] == "spine"
        )
        if "name_en" in table.columns and pd.notna(row["name_en"]):
            attrs["name_en"] = str(row["name_en"])
        if "highway" in table.columns and pd.notna(row["highway"]):
            attrs["highway"] = str(row["highway"])
        if "core" in table.columns:
            attrs["core"] = _as_bool(row["core"], column="core", row=row_index)
        if "geometry" in table.columns and pd.notna(row["geometry"]) and str(row["geometry"]).strip():
            points = []
            for chunk in str(row["geometry"]).split(";"):
                parts = chunk.split()
                if len(parts) == 2:
                    points.append((float(parts[0]), float(parts[1])))
            if len(points) >= 2:
                attrs["geometry"] = points

        attrs["length_m"] = length
        g.add_edge(u, v, **attrs)

    return StreetNetwork(graph=g, positions=positions, name=name or path.stem)


def attach_node_table(network: StreetNetwork, path: str | Path) -> dict[str, Any]:
    """Copy the junction table (gates, building counts, POI weights) onto the graph.

    The edge CSV carries geometry and street attributes; the node CSV carries
    what is *around* each junction - how many buildings it serves, which
    attractors are snapped to it, and whether it sits on the boundary. Keeping
    them in two tables means a junction can gain a school without every
    incident segment being rewritten.
    """
    path = Path(path)
    table = pd.read_csv(path)
    if "node" not in table.columns:
        raise ValueError(f"{path.name} has no 'node' column.")

    meta: dict[str, Any] = {"gates": [], "nodes_with_buildings": 0}
    for row in table.itertuples(index=False):
        node = str(row.node)
        if node not in network.graph:
            continue
        data = network.graph.nodes[node]
        for column in ("x", "y", "buildings", "core_buildings", "poi_weight", "boundary_m"):
            if hasattr(row, column):
                data[column] = float(getattr(row, column))
        if hasattr(row, "gate"):
            data["gate"] = _as_bool(getattr(row, "gate"), column="gate", row=node)
            if data["gate"]:
                meta["gates"].append(node)
        if hasattr(row, "core"):
            data["core"] = _as_bool(getattr(row, "core"), column="core", row=node)
        if data.get("buildings", 0) > 0:
            meta["nodes_with_buildings"] += 1

    meta["n_gates"] = len(meta["gates"])
    return meta
