"""Extract the Kapan study network from the cached neighbourhood OSM extract.

Why this file is separate from ``fetch_osm.py``
-----------------------------------------------
The download is one 1.1 x 0.9 km neighbourhood extract (``data/raw/osm/
kapan_area.osm``).  Cutting the study network out of it is a *modelling*
decision, not a download decision, and it has to be reviewable: this module
states the boundary, the lighting prior, the width fallbacks and the
exclusion rules in one place, and writes them into
``data/processed/kapan_block.attributes.json`` so the report can quote them.

Two rectangles, and why
-----------------------
``CORE_BOX`` is the ~15 ha study block named in the proposal. ``NETWORK_BOX``
is the whole neighbourhood.

The first version simulated the core block alone. That was wrong: cutting the
lanes at the block edge produced **seven mutually disconnected fragments**
(checked geometrically - zero crossings between any pair). The lanes of Kapan
do not close inside a 400 m rectangle; they connect up and down the hill,
outside it. Simulating a network a pedestrian cannot actually walk would have
been the most serious error available in this file, so the model runs on the
connected neighbourhood and reports load on the core block inside it.

Projection
----------
Everything is projected to **EPSG:32645** (UTM zone 45N) before any length is
computed. A block in degrees would put every distance off by a factor of about
100 000 and would still run without an error - the most dangerous kind of
mistake.

Usage::

    uv run python scripts/build_study_network.py
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import networkx as nx
from pyproj import Transformer

REPO = Path(__file__).resolve().parents[1]
import sys as _sys
_SRC = REPO / "src"
if _SRC.is_dir() and str(_SRC) not in _sys.path:
    _sys.path.insert(0, str(_SRC))
from kapan_abm import geo  # noqa: E402
SRC = REPO / "data" / "raw" / "osm" / "kapan_area.osm"
OUT_DIR = REPO / "data" / "processed"
OUT_CSV = OUT_DIR / "kapan_block.csv"
OUT_GEOJSON = OUT_DIR / "kapan_block.geojson"
OUT_ATTRS = OUT_DIR / "kapan_block.attributes.json"
OUT_NODES = OUT_DIR / "kapan_nodes.csv"

#: Core study block: (west, south, east, north) in WGS84. About 15 ha,
#: centred on the Kapan Handball Ground (409 x 371 m, same extent as the
#: original block) so the named green space sits fully inside the block.
CORE_BOX = geo.CORE_BOX_WGS84  # single definition in data/geo_reference.json

#: Simulation extent: the whole neighbourhood extract.
NETWORK_BOX = (85.3520, 27.7300, 85.3620, 27.7380)

UTM = "EPSG:32645"

#: A junction within this distance of the outer boundary is a **gate**: a place
#: where the neighbourhood connects to the rest of Kapan. Gates are the only
#: exits in the evacuation scenario.
GATE_BUFFER_M = 40.0

EXCLUDED = {
    "motorway", "motorway_link", "trunk", "trunk_link",
    "construction", "proposed", "raceway", "bus_guideway",
}

#: Lighting prior by road class - the **optimistic** reading.
#:
#: OSM carries **zero** ``lit`` tags in this extract, so lighting has to come
#: from somewhere. This prior says: the bazaar spine and the vehicle lanes
#: carry street lights, while the pedestrian-only shortcuts - footways, paths,
#: service passages - are the dark ones.
#:
#: It is an assumption, and it is the single largest one in the model. Rather
#: than defend it, the model carries a **second, pessimistic prior** beside it
#: (:data:`LIT_SPINE_ONLY`) and the demonstration reports the night result
#: under both. A finding that survives both priors is worth reporting; one
#: that only survives the optimistic one is a finding about the prior. That is
#: the difference between a sensitivity analysis and a disclaimer.
LIT_BY_CLASS = {
    "primary": True, "secondary": True, "tertiary": True, "tertiary_link": True,
    "residential": True, "living_street": True, "unclassified": True,
    "service": False, "footway": False, "path": False, "steps": False,
    "pedestrian": True, "track": False, "cycleway": True,
}

#: The pessimistic prior: only the vehicle spine is lit, every residential
#: lane and passage is dark. This is the reading a Kapan resident would
#: recognise - street lights follow the bazaar road, the inside lanes go dark
#: when the shops close - and it is the one the night scenario is actually
#: about. It is also the prior under which the lighting intervention has
#: something to fix, which is why the intervention is run against it.
LIT_SPINE_ONLY = {"spine"}

#: Width fallback in metres, by road class, where OSM has no ``width`` tag.
WIDTH_BY_CLASS = {
    "primary": 10.0, "secondary": 8.0, "tertiary": 7.0, "tertiary_link": 6.0,
    "residential": 3.5, "living_street": 3.5, "unclassified": 4.0,
    "service": 2.5, "footway": 1.5, "path": 1.2, "steps": 1.5,
    "pedestrian": 4.0, "track": 2.0, "cycleway": 2.0,
}

def width_for(raw_width, cls: str) -> tuple[float, str]:
    """``(width_m, source)`` for one way.

    OSM ``width`` where the tag parses, otherwise the class fallback. The
    source travels with the value into the edge table (``width_m`` +
    ``width_source``) so a reader can never mistake a fallback for a
    measured width.
    """
    try:
        return float(raw_width), "osm"
    except (TypeError, ValueError):
        return WIDTH_BY_CLASS.get(cls, 4.0), "class_fallback"


KIND_BY_CLASS = {
    "primary": "spine", "secondary": "spine", "tertiary": "spine",
    "tertiary_link": "spine",
    "residential": "lane", "living_street": "lane", "unclassified": "lane",
    "service": "passage", "footway": "passage", "path": "passage",
    "steps": "steps", "pedestrian": "open_space", "track": "lane",
    "cycleway": "lane",
}

#: POI classes that generate trips, with their attraction weight. These are a
#: *demand* assumption, not a behavioural one: a school pulls harder than a
#: corner shop. They set how many trips end at a junction, not how anyone
#: walks there.
ATTRACTOR_CLASSES = {
    "school": 8.0, "college": 6.0, "kindergarten": 5.0,
    "hospital": 5.0, "clinic": 2.0, "pharmacy": 1.0,
    "place_of_worship": 4.0,
    "supermarket": 3.0, "department_store": 3.0, "marketplace": 4.0,
    "bank": 2.0, "atm": 1.0, "bureau_de_change": 1.0,
    "restaurant": 1.5, "fast_food": 1.0, "cafe": 1.5,
    "bus_station": 4.0, "community_centre": 2.0, "social_centre": 1.5,
    "police": 1.5,
}

#: OSM tags that map onto an attractor class.
POI_TAG_MAP = {
    "amenity": {
        "school": "school", "college": "college", "kindergarten": "kindergarten",
        "university": "college", "hospital": "hospital", "clinic": "clinic",
        "pharmacy": "pharmacy", "place_of_worship": "place_of_worship",
        "marketplace": "marketplace", "bank": "bank", "atm": "atm",
        "bureau_de_change": "bureau_de_change", "restaurant": "restaurant",
        "fast_food": "fast_food", "cafe": "cafe", "bus_station": "bus_station",
        "community_centre": "community_centre", "social_centre": "social_centre",
        "police": "police",
    },
    "shop": {
        "supermarket": "supermarket", "department_store": "department_store",
        "convenience": "supermarket", "greengrocer": "supermarket",
        "butcher": "supermarket", "bakery": "supermarket",
    },
}

#: Latin transliterations for the handful of named streets, so a figure or a
#: table can print something a non-Devanagari reader can read. The original
#: name stays in the ``name`` column; nothing is overwritten.
NAME_EN = {
    "सर राज बहादुर रोड": "Sar Raj Bahadur Road",
    "सिधेश्वर मार्ग": "Siddheshwar Marg",
    "सूर्योदय कालोनी रोड": "Suryodaya Colony Road",
}

ASSUMPTIONS = {
    "lit": (
        "No `lit` tag exists anywhere in this OSM extract, so lighting is a prior, not "
        "data. Two priors are carried: OPTIMISTIC (lit_class: spine and residential lanes "
        "lit, footway/path/service passages unlit) and PESSIMISTIC (lit_spine: only the "
        "vehicle spine is lit). The night scenario is run under both, and the lighting "
        "intervention is evaluated against the pessimistic one. A real `lit` tag, if one "
        "is ever mapped, overrides both columns."
    ),
    "width": (
        "OSM `width` where present, otherwise the class fallback in WIDTH_BY_CLASS. "
        "The per-edge `width_source` column (osm | class_fallback) says which, so a "
        "fallback can never be mistaken for a measured width."
    ),
    "steps": (
        "Taken only from `highway=steps`. OSM maps almost none of Kapan's stepped "
        "passages, so the stepped-passage mechanism is exercised as a sensitivity "
        "scenario rather than invented in the geometry."
    ),
    "crowding": (
        "Zero in the geometry file. Crowding is a scenario input, set by road class and "
        "time of day, because a static value in the geometry file would be "
        "indistinguishable from a measured one."
    ),
    "elevation": (
        "Not represented. Kathmandu lanes have real gradients; SRTM 30 m is too coarse for "
        "a 3 m lane, and a slope term would need a weight that does not exist yet."
    ),
    "boundary": (
        "The simulation network is the whole neighbourhood extract, because the core "
        "block's lanes connect to each other outside the block rectangle. The core block "
        "is flagged per segment and is the unit results are reported on."
    ),
}


# --------------------------------------------------------------------------
# parsing
# --------------------------------------------------------------------------
def load_osm(path: Path):
    """Return nodes, highway ways, building centroids and POIs."""
    root = ET.parse(path).getroot()

    nodes: dict[str, tuple[float, float]] = {}
    for node in root.findall("node"):
        nodes[node.get("id")] = (float(node.get("lat")), float(node.get("lon")))

    ways: list[dict] = []
    buildings: list[dict] = []
    pois: list[dict] = []

    for way in root.findall("way"):
        tags = {tag.get("k"): tag.get("v") for tag in way.findall("tag")}
        refs = [nd.get("ref") for nd in way.findall("nd")]

        if "highway" in tags and tags["highway"] not in EXCLUDED:
            kept = [r for r in refs if r in nodes]
            if len(kept) >= 2:
                ways.append({"id": way.get("id"), "tags": tags, "refs": kept})

        pts = [nodes[r] for r in refs if r in nodes]
        if not pts:
            continue

        if "building" in tags:
            buildings.append({
                "id": way.get("id"),
                "lat": sum(p[0] for p in pts) / len(pts),
                "lon": sum(p[1] for p in pts) / len(pts),
                "tags": tags,
            })

        # Schools, temples and clinics are usually mapped as closed ways, not
        # as point nodes. Reading only nodes missed both schools in the block.
        if "highway" not in tags:
            cls = None
            for key, mapping in POI_TAG_MAP.items():
                if tags.get(key) in mapping:
                    cls = mapping[tags[key]]
                    break
            if cls:
                pois.append({
                    "id": way.get("id"), "class": cls,
                    "lat": sum(p[0] for p in pts) / len(pts),
                    "lon": sum(p[1] for p in pts) / len(pts),
                    "name": tags.get("name", ""),
                })

    for node in root.findall("node"):
        tags = {tag.get("k"): tag.get("v") for tag in node.findall("tag")}
        cls = None
        for key, mapping in POI_TAG_MAP.items():
            if tags.get(key) in mapping:
                cls = mapping[tags[key]]
                break
        if cls:
            lat, lon = nodes[node.get("id")]
            pois.append({"id": node.get("id"), "class": cls, "lat": lat, "lon": lon,
                         "name": tags.get("name", "")})

    return nodes, ways, buildings, pois


def inside(lat: float, lon: float, box: tuple[float, float, float, float]) -> bool:
    w, s, e, n = box
    return s <= lat <= n and w <= lon <= e


# --------------------------------------------------------------------------
# graph construction
# --------------------------------------------------------------------------
def build(nodes, ways, transformer, box) -> nx.Graph:
    g = nx.Graph()

    def project(ref: str) -> tuple[float, float]:
        lat, lon = nodes[ref]
        return transformer.transform(lon, lat)

    kept_ways = 0
    for way in ways:
        tags = way["tags"]
        cls = tags["highway"]

        refs = [r for r in way["refs"] if inside(*nodes[r], box)]
        if len(refs) < 2:
            continue
        kept_ways += 1

        lit_tag = tags.get("lit")
        if lit_tag:
            # A real observation beats both priors, in both columns, so no
            # scenario can silently overwrite mapped lighting with a guess.
            lit_class = lit_spine = lit_tag.lower() in {"yes", "true", "1"}
        else:
            lit_class = LIT_BY_CLASS.get(cls, True)
            lit_spine = KIND_BY_CLASS.get(cls, "lane") in LIT_SPINE_ONLY

        width, width_source = width_for(tags.get("width", ""), cls)

        name = tags.get("name", "")

        for a_ref, b_ref in zip(refs, refs[1:]):
            ax, ay = project(a_ref)
            bx, by = project(b_ref)
            length = math.hypot(bx - ax, by - ay)
            if length < 1.0:
                continue  # digitising noise, not an alley

            g.add_node(a_ref, x=ax, y=ay)
            g.add_node(b_ref, x=bx, y=by)

            if g.has_edge(a_ref, b_ref):
                if g[a_ref][b_ref]["length_m"] <= length:
                    continue

            g.add_edge(
                a_ref, b_ref,
                length_m=length,
                width_m=width,
                width_source=width_source,
                lit=lit_class,
                lit_class=lit_class,
                lit_spine=lit_spine,
                steps=(cls == "steps"),
                crowding=0.0,
                passable=True,
                kind=KIND_BY_CLASS.get(cls, "lane"),
                name=name,
                name_en=NAME_EN.get(name, ""),
                highway=cls,
                osm_way=way["id"],
            )
    print(f"  kept {kept_ways} of {len(ways)} highway ways inside the box")
    return g


def _same_link(a: dict, b: dict) -> bool:
    return (
        a.get("lit") == b.get("lit")
        and a.get("steps") == b.get("steps")
        and abs(float(a.get("width_m", 0)) - float(b.get("width_m", 0))) < 1e-9
        and a.get("width_source") == b.get("width_source")
        and a.get("kind") == b.get("kind")
        and a.get("crowding", 0.0) == b.get("crowding", 0.0)
    )


def contract_degree_two(g: nx.Graph) -> nx.Graph:
    """Merge chains of degree-2 nodes that share identical attributes.

    A junction should mean "a place where a pedestrian can choose". A vertex
    in the middle of a bend is geometry, not a decision, and keeping thousands
    of them makes every output table unreadable.

    The polyline is kept as an explicit ``geometry`` attribute so figures
    still show the real street shape.
    """
    g = g.copy()
    for _node, data in g.nodes(data=True):
        data["geometry"] = [(data["x"], data["y"])]
    for u, v, data in g.edges(data=True):
        data["geometry"] = [
            (g.nodes[u]["x"], g.nodes[u]["y"]),
            (g.nodes[v]["x"], g.nodes[v]["y"]),
        ]

    merged = 0
    changed = True
    while changed:
        changed = False
        for node in list(g.nodes):
            if g.degree(node) != 2:
                continue
            a, b = list(g.neighbors(node))
            if a == b:
                continue
            ea, eb = g[a][node], g[node][b]
            if not _same_link(ea, eb):
                continue

            # Check for a parallel edge **before** touching the graph. The
            # first version removed the node first and then bailed out, which
            # silently deleted both incident edges: 3 173 m of street collapsed
            # to 1 026 m and nothing raised an error.
            if g.has_edge(a, b):
                existing = g[a][b]
                if existing["length_m"] <= ea["length_m"] + eb["length_m"]:
                    continue
                g.remove_edge(a, b)

            geometry = list(ea["geometry"]) + list(eb["geometry"])[1:]
            g.remove_node(node)
            attrs = {k: v for k, v in ea.items() if k != "geometry"}
            attrs["length_m"] = ea["length_m"] + eb["length_m"]
            attrs["geometry"] = geometry
            g.add_edge(a, b, **attrs)
            merged += 1
            changed = True
            break
    print(f"  contracted {merged} degree-2 chain vertices")
    return g


# --------------------------------------------------------------------------
# snapping
# --------------------------------------------------------------------------
def nearest_node(positions: dict[str, tuple[float, float]], x: float, y: float) -> tuple[str, float]:
    best, best_d = "", float("inf")
    for node, (nx_, ny_) in positions.items():
        d = math.hypot(nx_ - x, ny_ - y)
        if d < best_d:
            best, best_d = node, d
    return best, best_d


def utm_rect(box: tuple[float, float, float, float], transformer) -> tuple[float, float, float, float]:
    """Project a WGS84 (west, south, east, north) box to a UTM x/y rectangle."""
    w, s, e, n = box
    corners = [transformer.transform(w, s), transformer.transform(e, s),
               transformer.transform(e, n), transformer.transform(w, n)]
    xs = [c[0] for c in corners]
    ys = [c[1] for c in corners]
    return min(xs), max(xs), min(ys), max(ys)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, default=SRC)
    parser.parse_args(argv)

    if not SRC.exists():
        raise SystemExit(f"No OSM extract at {SRC}. Run scripts/fetch_osm.py first.")

    nodes, ways, buildings, pois = load_osm(SRC)
    transformer = Transformer.from_crs("EPSG:4326", UTM, always_xy=True)

    print(f"parsed {len(nodes)} nodes, {len(ways)} highway ways, "
          f"{len(buildings)} buildings, {len(pois)} POIs")

    graph = build(nodes, ways, transformer, NETWORK_BOX)
    raw_length = sum(d["length_m"] for *_, d in graph.edges(data=True))
    print(f"  raw graph: {graph.number_of_nodes()} nodes, "
          f"{graph.number_of_edges()} edges, {raw_length:.0f} m")

    graph = contract_degree_two(graph)

    components = sorted(nx.connected_components(graph), key=len, reverse=True)
    if len(components) > 1:
        print(f"  dropping {len(components) - 1} disconnected fragments "
              f"(sizes {[len(c) for c in components[1:]]})")
        graph = graph.subgraph(components[0]).copy()
    if not nx.is_connected(graph):
        raise SystemExit("Graph still disconnected after pruning - inspect the extract.")

    # A contraction must never change the total street length. Assert it, so
    # the class of bug that silently deleted 2 km during development cannot
    # come back unnoticed.
    contracted_length = sum(d["length_m"] for *_, d in graph.edges(data=True))
    kept_share = contracted_length / raw_length if raw_length else 1.0
    if kept_share < 0.95:
        raise SystemExit(
            f"Contraction lost {100 * (1 - kept_share):.1f}% of street length "
            f"({raw_length:.0f} m -> {contracted_length:.0f} m). Inspect contract_degree_two()."
        )

    positions = {n: (d["x"], d["y"]) for n, d in graph.nodes(data=True)}

    net_rect = utm_rect(NETWORK_BOX, transformer)
    core_rect = utm_rect(CORE_BOX, transformer)
    x_min, x_max, y_min, y_max = net_rect
    cx_min, cx_max, cy_min, cy_max = core_rect

    def in_core(x: float, y: float) -> bool:
        return cx_min <= x <= cx_max and cy_min <= y <= cy_max

    # ---- gates: junctions that touch the outer boundary -------------------
    gates = []
    for node, (x, y) in positions.items():
        margin = min(x - x_min, x_max - x, y - y_min, y_max - y)
        graph.nodes[node]["boundary_m"] = margin
        graph.nodes[node]["gate"] = margin <= GATE_BUFFER_M
        graph.nodes[node]["core"] = in_core(x, y)
        if graph.nodes[node]["gate"]:
            gates.append(node)

    # ---- core flag per segment (midpoint rule) ---------------------------
    for u, v, data in graph.edges(data=True):
        x = (positions[u][0] + positions[v][0]) / 2
        y = (positions[u][1] + positions[v][1]) / 2
        data["core"] = in_core(x, y)

    total = sum(d["length_m"] for *_, d in graph.edges(data=True))
    core_total = sum(d["length_m"] for *_, d in graph.edges(data=True) if d["core"])
    net_area_ha = (x_max - x_min) * (y_max - y_min) / 10_000.0
    core_area_ha = (cx_max - cx_min) * (cy_max - cy_min) / 10_000.0

    print(f"  final graph: {graph.number_of_nodes()} junctions, "
          f"{graph.number_of_edges()} segments, {total:.0f} m of street")
    print(f"  neighbourhood {net_area_ha:.1f} ha, {len(gates)} boundary gates")
    print(f"  core block {core_area_ha:.1f} ha, "
          f"{sum(1 for *_, d in graph.edges(data=True) if d['core'])} segments, "
          f"{core_total:.0f} m")

    kinds = Counter(d["kind"] for *_, d in graph.edges(data=True))
    print("  by kind:", dict(kinds))
    width_sources = Counter(d.get("width_source", "") for *_, d in graph.edges(data=True))
    print("  by width source:", dict(width_sources))
    n_unlit_class = sum(1 for *_, d in graph.edges(data=True) if not d["lit_class"])
    n_unlit_spine = sum(1 for *_, d in graph.edges(data=True) if not d["lit_spine"])
    unlit_len_class = sum(d["length_m"] for *_, d in graph.edges(data=True) if not d["lit_class"])
    unlit_len_spine = sum(d["length_m"] for *_, d in graph.edges(data=True) if not d["lit_spine"])
    print(f"  unlit under optimistic prior: {n_unlit_class} segments, {unlit_len_class:.0f} m")
    print(f"  unlit under pessimistic prior: {n_unlit_spine} segments, {unlit_len_spine:.0f} m")
    print(f"  stepped segments: {sum(1 for *_, d in graph.edges(data=True) if d['steps'])}")

    # ---- junction weights: buildings as origins, POIs as attractors -------
    per_node = {node: {"buildings": 0, "poi_total": 0.0, "core_buildings": 0} for node in positions}
    per_node_class = {node: Counter() for node in positions}

    buildings_total = 0
    for b in buildings:
        x, y = transformer.transform(b["lon"], b["lat"])
        if not (x_min <= x <= x_max and y_min <= y <= y_max):
            continue
        buildings_total += 1
        node, _d = nearest_node(positions, x, y)
        per_node[node]["buildings"] += 1
        if in_core(x, y):
            per_node[node]["core_buildings"] += 1

    snapped_pois = 0
    poi_core = 0
    for p in pois:
        x, y = transformer.transform(p["lon"], p["lat"])
        if not (x_min <= x <= x_max and y_min <= y <= y_max):
            continue
        node, _dist = nearest_node(positions, x, y)
        per_node[node]["poi_total"] += ATTRACTOR_CLASSES.get(p["class"], 0.0)
        per_node_class[node][p["class"]] += 1
        snapped_pois += 1
        if in_core(x, y):
            poi_core += 1

    print(f"  {buildings_total} buildings / {snapped_pois} POIs in the neighbourhood "
          f"({poi_core} POIs inside the core block)")
    print(f"  {sum(v['buildings'] for v in per_node.values())} buildings snapped to "
          f"{sum(1 for v in per_node.values() if v['buildings'])} junctions")

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # ---- edge CSV ---------------------------------------------------------
    rows = []
    for u, v, data in graph.edges(data=True):
        geometry = data.get("geometry", [])
        rows.append({
            "u": f"j{u}", "v": f"j{v}",
            "length_m": round(data["length_m"], 2),
            "u_x": round(positions[u][0], 2), "u_y": round(positions[u][1], 2),
            "v_x": round(positions[v][0], 2), "v_y": round(positions[v][1], 2),
            "geometry": ";".join(f"{x:.1f} {y:.1f}" for x, y in geometry)
            if len(geometry) > 2 else "",
            "width_m": data["width_m"],
            "width_source": data.get("width_source", ""),
            "lit": data["lit"],
            "lit_class": data["lit_class"],
            "lit_spine": data["lit_spine"],
            "steps": data["steps"],
            "crowding": data["crowding"],
            "passable": True,
            "name": data.get("name", ""),
            "name_en": data.get("name_en", ""),
            "kind": data["kind"],
            "highway": data.get("highway", ""),
            "core": data["core"],
        })
    with OUT_CSV.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nwrote {OUT_CSV.relative_to(REPO)} ({len(rows)} segments)")

    # ---- junction CSV -----------------------------------------------------
    node_rows = []
    for node, (x, y) in positions.items():
        node_rows.append({
            "node": f"j{node}",
            "x": round(x, 2), "y": round(y, 2),
            "gate": graph.nodes[node]["gate"],
            "core": graph.nodes[node]["core"],
            "boundary_m": round(graph.nodes[node]["boundary_m"], 2),
            "buildings": per_node[node]["buildings"],
            "core_buildings": per_node[node]["core_buildings"],
            "poi_weight": round(per_node[node]["poi_total"], 2),
            **{f"poi_{cls}": per_node_class[node].get(cls, 0) for cls in sorted(ATTRACTOR_CLASSES)},
        })
    with OUT_NODES.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(node_rows[0].keys()))
        writer.writeheader()
        writer.writerows(node_rows)
    print(f"wrote {OUT_NODES.relative_to(REPO)} ({len(node_rows)} junctions)")

    # ---- GeoJSON for QGIS -------------------------------------------------
    inverse = Transformer.from_crs(UTM, "EPSG:4326", always_xy=True)
    features = []
    for u, v, data in graph.edges(data=True):
        # always_xy: transform already returns (lon, lat) - GeoJSON order. Do not reverse.
        coords = [list(inverse.transform(x, y)) for x, y in data["geometry"]]
        features.append({
            "type": "Feature",
            "geometry": {"type": "LineString",
                         "coordinates": [[round(c[0], 7), round(c[1], 7)] for c in coords]},
            "properties": {
                "u": f"j{u}", "v": f"j{v}",
                "length_m": round(data["length_m"], 1),
                "width_m": data["width_m"],
                "width_source": data.get("width_source", ""),
                "lit": data["lit"], "steps": data["steps"],
                "lit_class": data["lit_class"], "lit_spine": data["lit_spine"],
                "kind": data["kind"], "highway": data.get("highway", ""),
                "name": data.get("name", ""),
                "core": data["core"],
            },
        })
    OUT_GEOJSON.write_text(json.dumps({
        "type": "FeatureCollection",
        "attribution": "(c) OpenStreetMap contributors, ODbL 1.0",
        "crs": "EPSG:4326",
        "features": features,
    }, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT_GEOJSON.relative_to(REPO)} (opens in QGIS)")

    OUT_ATTRS.write_text(json.dumps({
        "source": str(SRC.relative_to(REPO)),
        "network_box_wgs84": dict(zip(("west", "south", "east", "north"), NETWORK_BOX)),
        "core_box_wgs84": dict(zip(("west", "south", "east", "north"), CORE_BOX)),
        "network_area_ha": round(net_area_ha, 2),
        "core_area_ha": round(core_area_ha, 2),
        "crs_model": UTM,
        "junctions": graph.number_of_nodes(),
        "segments": graph.number_of_edges(),
        "total_length_m": round(total, 1),
        "core_segments": sum(1 for *_, d in graph.edges(data=True) if d["core"]),
        "core_length_m": round(core_total, 1),
        "gates": [f"j{g}" for g in gates],
        "kinds": dict(kinds),
        "width_sources": dict(width_sources),
        "unlit_segments": n_unlit_class,
        "unlit_length_m": round(unlit_len_class, 1),
        "unlit_segments_spine_prior": n_unlit_spine,
        "unlit_length_m_spine_prior": round(unlit_len_spine, 1),
        "stepped_segments": sum(1 for *_, d in graph.edges(data=True) if d["steps"]),
        "buildings": buildings_total,
        "pois_snapped": snapped_pois,
        "assumptions": ASSUMPTIONS,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT_ATTRS.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
