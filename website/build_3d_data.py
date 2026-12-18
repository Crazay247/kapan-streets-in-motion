"""Export real building footprints for the 3D web viewer, via QGIS/GDAL.

Pipeline
--------
1. **QGIS 3.38.1's bundled `ogr2ogr`** (GDAL 3.9.1) reads the cached OSM
   extract (`data/raw/osm/kapan_area.osm` - the same file the simulation
   network was built from), takes the `multipolygons` layer where
   `building` is set, and reprojects to UTM 45N (EPSG:32645) GeoJSON.
2. This script then derives a height per building from the OSM tags and
   writes a compact Polygon-only GeoJSON the page extrudes in Three.js:
   `height` tag if mapped, else `building:levels` x 3.1 m, else a stated
   fallback (institutional amenity 9 m, otherwise a 2-storey 6 m). The
   source of every height is recorded per feature (`src` codes below) and
   in aggregate in `buildings.meta.json` next to the output, so the 3D
   fabric is never mistaken for a measured building-height survey.

Run from the project root::

    uv run python website/build_3d_data.py

Output: `website/static/data/buildings.geojson` (+ `buildings.meta.json`).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
_SRC = PROJECT / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
from kapan_abm import geo  # noqa: E402
OSM_PATH = PROJECT / "data" / "raw" / "osm" / "kapan_area.osm"
OUT_DIR = Path(__file__).resolve().parent / "static" / "data"
OUT_PATH = OUT_DIR / "buildings.geojson"
GREEN_PATH = OUT_DIR / "green.geojson"
TREES_PATH = OUT_DIR / "trees.geojson"
FACILITIES_PATH = OUT_DIR / "facilities.geojson"
RIVER_PATH = OUT_DIR / "river.geojson"
BRIDGES_PATH = OUT_DIR / "bridges.geojson"
CONTOURS_PATH = OUT_DIR / "contours.geojson"
GRID_PATH = OUT_DIR / "elevation_grid.json"
META_PATH = OUT_DIR / "buildings.meta.json"
LAYERS_META_PATH = OUT_DIR / "layers.meta.json"
SEGMENTS_CSV = PROJECT / "data" / "processed" / "kapan_block.csv"

#: OSM green-space tags kept for the viewer (public space + vegetation).
GREEN_KINDS = {
    "park", "garden", "pitch", "playground", "common", "grass", "meadow",
    "recreation_ground", "forest", "wood", "scrub", "cemetery", "orchard",
}

#: Facility categories drawn in the viewer, from OSM amenity/shop tags.
FACILITY_CATEGORIES: dict[str, set[str]] = {
    "education": {"school", "college", "university", "kindergarten", "driving_school"},
    "health": {"hospital", "clinic", "pharmacy", "doctors", "dentist", "health_post"},
    "safety": {"police", "fire_station", "ranger_station"},
    "worship": {"place_of_worship"},
    "civic": {"community_centre", "social_centre", "townhall", "marketplace",
              "bus_station", "bank", "atm", "bureau_de_change", "post_office", "library"},
    "food": {"restaurant", "cafe", "fast_food", "bar", "pub"},
}
FACILITY_LOOKUP = {
    kind: category for category, kinds in FACILITY_CATEGORIES.items() for kind in kinds
}

LEVEL_HEIGHT_M = 3.1
INSTITUTIONAL_AMENITIES = {"school", "hospital", "place_of_worship", "college", "university"}

#: ML-inferred footprints (Microsoft Global Building Footprints, CDLA
#: Permissive 2.0, clipped to the Kapan box from the Nepal quad 123131221).
#: They fill in structures OSM does not map, but they are inferred from
#: imagery, carry no height and are NOT a survey - so they are added only
#: where OSM has no building and are labelled separately in the viewer.
ML_BUILDINGS_PATH = PROJECT / "data" / "raw" / "ml_buildings" / "ms_footprints_kapan.json"
ML_HEIGHT_M = 6.0
ML_MAX_INSIDE_SHARE = 0.30   # candidate area inside OSM buildings -> duplicate
ML_CONTAIN_SHARE = 0.35      # OSM building area inside the candidate -> duplicate
ML_DUP_SHARE = 0.50          # candidate area inside an accepted ML ring -> duplicate

SRC_LABELS = {
    "h": "OSM height tag",
    "l": "OSM building:levels x 3.1 m",
    "a": "amenity fallback (institutional, 9 m)",
    "d": "default 2-storey fallback (6 m)",
    "m": "ML-inferred footprint (Microsoft, default 6 m - not a survey)",
}


def find_ogr2ogr() -> tuple[Path, Path]:
    """Locate QGIS's ogr2ogr and its GDAL_DATA dir (osmconf.ini)."""
    candidates = [
        os.environ.get("QGIS_OGR2OGR", ""),
        r"D:\SOFTWARES\QGIS\bin\ogr2ogr.exe",
        shutil.which("ogr2ogr") or "",
        shutil.which("qgis_process") or "",
    ]
    for candidate in candidates:
        exe = Path(candidate) if candidate else None
        if exe and exe.exists():
            # QGIS layout: <root>\bin\ogr2ogr.exe, data under <root>\apps\gdal\share\gdal
            root = exe.parent.parent
            gdal_data = root / "apps" / "gdal" / "share" / "gdal"
            if (gdal_data / "osmconf.ini").exists():
                return exe, gdal_data
            share = root / "share" / "gdal"
            if (share / "osmconf.ini").exists():
                return exe, share
            return exe, exe.parent
    raise SystemExit(
        "ogr2ogr (QGIS/GDAL) not found. Install QGIS or set QGIS_OGR2OGR "
        "to its ogr2ogr.exe (expected e.g. D:\\SOFTWARES\\QGIS\\bin\\ogr2ogr.exe)."
    )


def parse_other_tags(raw: str | None) -> dict[str, str]:
    if not raw:
        return {}
    return dict(re.findall(r'"([^"]+)"\s*=>\s*"([^"]*)"', raw))


def derive_height(props: dict, tags: dict[str, str]) -> tuple[float, str]:
    raw_height = tags.get("height", "").strip().lower().removesuffix("m").strip()
    try:
        height = float(raw_height)
        if 0 < height <= 200:
            return round(height, 1), "h"
    except ValueError:
        pass
    raw_levels = tags.get("building:levels", "").strip()
    try:
        levels = float(raw_levels)
        if levels > 0:
            return round(min(max(levels * LEVEL_HEIGHT_M, 2.8), 45.0), 1), "l"
    except ValueError:
        pass
    if (props.get("amenity") or "") in INSTITUTIONAL_AMENITIES:
        return 9.0, "a"
    return 6.0, "d"


def _perp_distance(point, start, end) -> float:
    (x0, y0), (x1, y1), (xp, yp) = start, end, point
    dx, dy = x1 - x0, y1 - y0
    denom = (dx * dx + dy * dy) ** 0.5
    if denom == 0:
        return ((xp - x0) ** 2 + (yp - y0) ** 2) ** 0.5
    return abs((xp - x0) * dy - (yp - y0) * dx) / denom


def simplify_ring(ring: list[list[float]], tolerance: float = 0.4) -> list[list[float]]:
    """Douglas-Peucker on an open ring (closing point removed), meters."""
    if len(ring) <= 4:
        return ring
    keep = {0, len(ring) - 1}
    stack = [(0, len(ring) - 1)]
    while stack:
        first, last = stack.pop()
        if last - first < 2:
            continue
        max_dist, max_idx = 0.0, -1
        for i in range(first + 1, last):
            dist = _perp_distance(ring[i], ring[first], ring[last])
            if dist > max_dist:
                max_dist, max_idx = dist, i
        if max_dist > tolerance and max_idx > 0:
            keep.add(max_idx)
            stack.append((first, max_idx))
            stack.append((max_idx, last))
    return [ring[i] for i in sorted(keep)]


def clean_ring(ring: list) -> list[list[float]] | None:
    points = []
    for coord in ring:
        point = [round(float(coord[0]), 1), round(float(coord[1]), 1)]
        if not points or point != points[-1]:
            points.append(point)
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()
    if len(points) < 3:
        return None
    points = simplify_ring(points)
    if len(points) < 3:
        return None
    points.append(points[0])  # close for GeoJSON Polygon convention
    return points


def _ring_area(ring: list[list[float]]) -> float:
    total = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
        total += x0 * y1 - x1 * y0
    return abs(total) / 2.0


def _point_in_ring(x: float, y: float, ring: list[list[float]]) -> bool:
    inside = False
    for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside


def _ring_bbox(ring: list[list[float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def _spatial_index(boxes: list[tuple[float, float, float, float]],
                   cell: float = 50.0) -> dict[tuple[int, int], list[int]]:
    grid: dict[tuple[int, int], list[int]] = {}
    for idx, (x0, y0, x1, y1) in enumerate(boxes):
        for gx in range(int(x0 // cell), int(x1 // cell) + 1):
            for gy in range(int(y0 // cell), int(y1 // cell) + 1):
                grid.setdefault((gx, gy), []).append(idx)
    return grid


def _nearby(grid: dict, box: tuple[float, float, float, float]) -> set[int]:
    x0, y0, x1, y1 = box
    found: set[int] = set()
    for gx in range(int(x0 // 50), int(x1 // 50) + 1):
        for gy in range(int(y0 // 50), int(y1 // 50) + 1):
            found.update(grid.get((gx, gy), ()))
    return found


def _sample_share(ring: list[list[float]], grid: dict, boxes: list, rings: list,
                  k: int = 6) -> float:
    """Share of ``ring``'s sampled area that falls inside any indexed ring."""
    x0, y0, x1, y1 = _ring_bbox(ring)
    sampled = covered = 0
    for i in range(k):
        for j in range(k):
            x = x0 + (i + 0.5) * (x1 - x0) / k
            y = y0 + (j + 0.5) * (y1 - y0) / k
            if not _point_in_ring(x, y, ring):
                continue
            sampled += 1
            for idx in grid.get((int(x // 50), int(y // 50)), ()):
                bx0, by0, bx1, by1 = boxes[idx]
                if bx0 <= x <= bx1 and by0 <= y <= by1 and _point_in_ring(x, y, rings[idx]):
                    covered += 1
                    break
    return covered / sampled if sampled else 0.0


def _share_inside(ring: list[list[float]], container: list[list[float]],
                  k: int = 6) -> float:
    """Share of ``ring``'s sampled area that lies inside ``container``."""
    x0, y0, x1, y1 = _ring_bbox(ring)
    sampled = covered = 0
    for i in range(k):
        for j in range(k):
            x = x0 + (i + 0.5) * (x1 - x0) / k
            y = y0 + (j + 0.5) * (y1 - y0) / k
            if not _point_in_ring(x, y, ring):
                continue
            sampled += 1
            if _point_in_ring(x, y, container):
                covered += 1
    return covered / sampled if sampled else 0.0


def add_ml_buildings(features: list[dict], height_sources: Counter[str]) -> dict:
    """Append ML-inferred footprints where OSM has no building.

    A candidate is dropped when (a) more than ``ML_MAX_INSIDE_SHARE`` of its
    area sits inside OSM footprints, (b) it contains an OSM building (a
    coarser duplicate outline around a mapped house - the one-sided rule
    kept those and they are what reads as overlapping buildings), or
    (c) it duplicates an already accepted ML footprint. Candidates are
    processed largest first so a merged outline wins over its fragments.
    Returns the counts recorded in the metadata.
    """
    if not ML_BUILDINGS_PATH.exists():
        print(f"WARNING: ML footprints missing ({ML_BUILDINGS_PATH}); "
              "only OSM buildings are drawn.", file=sys.stderr)
        return {"candidates": 0, "added": 0, "dropped_as_osm": 0, "dropped_duplicate_ml": 0}
    candidates = json.loads(ML_BUILDINGS_PATH.read_text(encoding="utf-8"))
    rings = [f["geometry"]["coordinates"][0] for f in features]
    boxes = [_ring_bbox(r) for r in rings]
    grid = _spatial_index(boxes)
    kept_rings: list[list[list[float]]] = []
    kept_boxes: list[tuple[float, float, float, float]] = []
    kept_grid: dict[tuple[int, int], list[int]] = {}
    added = dropped_osm = dropped_ml = 0
    ordered = sorted(candidates, key=lambda r: -_ring_area(r))
    for raw_ring in ordered:
        ring = clean_ring(raw_ring)
        if ring is None:
            continue
        if _sample_share(ring, grid, boxes, rings) > ML_MAX_INSIDE_SHARE:
            dropped_osm += 1
            continue
        box = _ring_bbox(ring)
        if any(_share_inside(rings[idx], ring) > ML_CONTAIN_SHARE
               for idx in _nearby(grid, box)):
            dropped_osm += 1
            continue
        if _sample_share(ring, kept_grid, kept_boxes, kept_rings) > ML_DUP_SHARE:
            dropped_ml += 1
            continue
        features.append({
            "type": "Feature",
            "properties": {"h": ML_HEIGHT_M, "src": "m"},
            "geometry": {"type": "Polygon", "coordinates": [ring]},
        })
        height_sources["m"] += 1
        added += 1
        idx = len(kept_rings)
        kept_rings.append(ring)
        kept_boxes.append(box)
        for gx in range(int(box[0] // 50), int(box[2] // 50) + 1):
            for gy in range(int(box[1] // 50), int(box[3] // 50) + 1):
                kept_grid.setdefault((gx, gy), []).append(idx)
    print(f"ML-inferred footprints: {len(candidates)} candidates, "
          f"{dropped_osm} dropped as OSM duplicates, "
          f"{dropped_ml} dropped as ML duplicates, {added} added")
    return {"candidates": len(candidates), "added": added,
            "dropped_as_osm": dropped_osm, "dropped_duplicate_ml": dropped_ml}


def _segment_points(row: dict) -> list[tuple[float, float]]:
    raw = (row.get("geometry") or "").strip()
    points = []
    if raw:
        for chunk in raw.split(";"):
            parts = chunk.split()
            if len(parts) == 2:
                points.append((float(parts[0]), float(parts[1])))
    if len(points) < 2:
        points = [(float(row["u_x"]), float(row["u_y"])),
                  (float(row["v_x"]), float(row["v_y"]))]
    return points


def procedural_street_trees() -> list[list[float]]:
    """Illustrative street trees along the mapped roads (labelled, not OSM).

    OSM maps almost no individual trees in Kapan, so the viewer supplements
    the mapped ones with planting along drivable roads at ~34 m intervals,
    alternating verges. These carry ``src="proc"`` and are counted separately
    in the metadata - they place the greenery; they are not observations.
    """
    import csv as _csv

    trees: list[list[float]] = []
    with SEGMENTS_CSV.open(encoding="utf-8") as handle:
        for row in _csv.DictReader(handle):
            if row.get("highway") in {"footway", "path", "cycleway", "steps"}:
                continue
            width = float(row.get("width_m") or 0.0)
            if width < 3.0:
                continue
            points = _segment_points(row)
            side = 1
            travelled = 16.0  # start clear of the junction
            for (x0, y0), (x1, y1) in zip(points, points[1:]):
                seg_len = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
                if seg_len <= 0:
                    continue
                while travelled < seg_len - 9:
                    t = travelled / seg_len
                    px, py = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
                    dx, dy = (x1 - x0) / seg_len, (y1 - y0) / seg_len
                    off = side * (width / 2 + 1.9)
                    trees.append([round(px - dy * off, 1), round(py + dx * off, 1)])
                    side = -side
                    travelled += 30.0
                travelled -= seg_len
    return trees


def park_trees(green: list[tuple[list[list[float]], str]]) -> list[list[float]]:
    """Illustrative in-park planting, seeded and counted in the metadata."""
    import random as _random

    rng = _random.Random(42)
    trees: list[list[float]] = []
    for ring, kind in green:
        if kind not in {"park", "garden", "wood", "forest", "grass", "meadow", "pitch"}:
            continue
        area = _ring_area(ring)
        wanted = min(50, int(area // 700))
        if wanted <= 0:
            continue
        xs = [p[0] for p in ring], [p[1] for p in ring]
        minx, maxx, miny, maxy = min(xs[0]), max(xs[0]), min(xs[1]), max(xs[1])
        placed, attempts = 0, 0
        while placed < wanted and attempts < wanted * 30:
            attempts += 1
            x, y = rng.uniform(minx, maxx), rng.uniform(miny, maxy)
            if _point_in_ring(x, y, ring):
                trees.append([round(x, 1), round(y, 1)])
                placed += 1
    return trees[:400]


def run_ogr(ogr2ogr: Path, gdal_data: Path, tmp: Path, layer: str,
            where: str | None, name: str) -> dict:
    """One QGIS/GDAL export of an OSM layer, reprojected to UTM 45N."""
    out = tmp / name
    env = dict(os.environ)
    env["GDAL_DATA"] = str(gdal_data)
    cmd = [str(ogr2ogr), "-f", "GeoJSON", str(out), str(OSM_PATH), layer]
    if where:
        cmd += ["-where", where]
    cmd += ["-t_srs", "EPSG:32645", "-lco", "COORDINATE_PRECISION=1"]
    print("Running (QGIS/GDAL):", " ".join(cmd))
    result = subprocess.run(cmd, env=env, cwd=PROJECT,
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(
            f"ogr2ogr failed ({result.returncode}) for layer {layer!r}:\n"
            f"{result.stderr.strip()}"
        )
    return json.loads(out.read_text(encoding="utf-8"))


def _polygon_rings(geometry: dict) -> list[list]:
    if geometry.get("type") == "Polygon":
        return [geometry.get("coordinates", [])]
    if geometry.get("type") == "MultiPolygon":
        return geometry.get("coordinates", [])
    return []


def build_buildings(source: dict) -> tuple[list[dict], Counter[str]]:
    features = []
    height_sources: Counter[str] = Counter()
    for feature in source.get("features", []):
        props = feature.get("properties", {}) or {}
        tags = parse_other_tags(props.get("other_tags"))
        height, src = derive_height(props, tags)
        for polygon in _polygon_rings(feature.get("geometry") or {}):
            if not polygon:
                continue
            ring = clean_ring(polygon[0])  # outer ring only; courtyards skipped
            if ring is None:
                continue
            features.append({
                "type": "Feature",
                "properties": {"h": height, "src": src},
                "geometry": {"type": "Polygon", "coordinates": [ring]},
            })
            height_sources[src] += 1
    return features, height_sources


def build_green(source: dict) -> list[dict]:
    features = []
    for feature in source.get("features", []):
        props = feature.get("properties", {}) or {}
        kind = (props.get("leisure") or props.get("landuse")
                or props.get("natural") or "").strip()
        if kind not in GREEN_KINDS:
            continue
        name = (props.get("name") or "").strip()
        for polygon in _polygon_rings(feature.get("geometry") or {}):
            if not polygon:
                continue
            ring = clean_ring(polygon[0])
            if ring is None:
                continue
            area = _ring_area(ring)
            if area < 60:  # below the viewer's visible scale
                continue
            features.append({
                "type": "Feature",
                "properties": {"kind": kind, "name": name, "area": round(area)},
                "geometry": {"type": "Polygon", "coordinates": [ring]},
            })
    return features


def build_facilities(source: dict) -> list[dict]:
    features = []
    for feature in source.get("features", []):
        geometry = feature.get("geometry") or {}
        if geometry.get("type") != "Point":
            continue
        props = feature.get("properties", {}) or {}
        tags = parse_other_tags(props.get("other_tags"))
        kind = (tags.get("amenity") or tags.get("shop") or tags.get("leisure")
                or tags.get("healthcare") or "").strip()
        category = FACILITY_LOOKUP.get(kind)
        if not category:
            continue
        x, y = geometry.get("coordinates", [0, 0])[:2]
        features.append({
            "type": "Feature",
            "properties": {
                "name": (props.get("name") or "").strip(),
                "kind": kind,
                "cat": category,
            },
            "geometry": {"type": "Point", "coordinates": [round(x, 1), round(y, 1)]},
        })
    return features


def _line_parts(geometry: dict) -> list[list[list[float]]]:
    """LineString/MultiLineString geometry -> list of float point lists."""
    if geometry.get("type") == "LineString":
        raw_parts = [geometry.get("coordinates", [])]
    elif geometry.get("type") == "MultiLineString":
        raw_parts = geometry.get("coordinates", [])
    else:
        return []
    parts = []
    for raw in raw_parts:
        points = [[float(c[0]), float(c[1])] for c in raw if len(c) >= 2]
        points = [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]
        if len(points) >= 2:
            parts.append(points)
    return parts


def _line_length(points: list[list[float]]) -> float:
    return sum(
        ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5
        for a, b in zip(points, points[1:])
    )


def build_river(source: dict) -> list[dict]:
    """Waterway lines (river/stream/...) simplified for the viewer."""
    features = []
    for feature in source.get("features", []):
        props = feature.get("properties", {}) or {}
        kind = (props.get("waterway") or "").strip()
        if not kind:
            continue
        name = (props.get("name") or "").strip()
        for points in _line_parts(feature.get("geometry") or {}):
            simplified = simplify_ring(points, tolerance=1.5)
            if len(simplified) < 2:
                continue
            length = _line_length(simplified)
            if length < 25:  # fragments below the viewer's visible scale
                continue
            features.append({
                "type": "Feature",
                "properties": {"kind": kind, "name": name, "length_m": round(length)},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(x, 1), round(y, 1)] for x, y in simplified],
                },
            })
    return features


def build_bridges(source: dict) -> list[dict]:
    """Ways tagged bridge=* (decks drawn raised over the water/roads)."""
    features = []
    for feature in source.get("features", []):
        props = feature.get("properties", {}) or {}
        # bridge is not a promoted OSM-driver field on lines; it arrives
        # via other_tags (the lines export is unfiltered for this reason —
        # filtering happens here in Python).
        tags = parse_other_tags(props.get("other_tags"))
        bridge = props.get("bridge") or tags.get("bridge")
        if bridge is None or str(bridge).strip().lower() in ("", "no", "none", "0", "false"):
            continue
        kind = (props.get("waterway") or props.get("highway") or "").strip()
        name = (props.get("name") or "").strip()
        for points in _line_parts(feature.get("geometry") or {}):
            simplified = simplify_ring(points, tolerance=1.0)
            if len(simplified) < 2:
                continue
            features.append({
                "type": "Feature",
                "properties": {"kind": kind, "name": name},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[round(x, 1), round(y, 1)] for x, y in simplified],
                },
            })
    return features


CONTOUR_INTERVAL_M = 5


def chaikin(points: list[list[float]], iterations: int = 2) -> list[list[float]]:
    """Chaikin corner-cutting smoothing for polylines (endpoints kept).

    Closed rings (first == last point) stay closed. Two passes turn the
    angular segment chains from the 90 m elevation grid into smooth,
    organic contour curves.
    """
    pts = [list(p) for p in points]
    if len(pts) < 3:
        return pts
    closed = pts[0] == pts[-1]
    for _ in range(iterations):
        ring = pts[:-1] if closed else pts
        out: list[list[float]] = [] if closed else [ring[0]]
        segments = [(ring[i], ring[i + 1]) for i in range(len(ring) - 1)]
        if closed:
            segments.append((ring[-1], ring[0]))
        for a, b in segments:
            out.append([a[0] * 0.75 + b[0] * 0.25, a[1] * 0.75 + b[1] * 0.25])
            out.append([a[0] * 0.25 + b[0] * 0.75, a[1] * 0.25 + b[1] * 0.75])
        if closed:
            out.append(list(out[0]))
        else:
            out.append(ring[-1])
        pts = out
    return pts


def build_contours(grid: dict) -> list[dict]:
    """5 m contour lines from the committed SRTM elevation grid.

    Plan-position linework draped flat on the ground for the viewer;
    the grid is SRTM 90 m, so contours are diagrammatic at this scale
    (recorded as such in the layer metadata).
    """
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    nx, ny = int(grid["nx"]), int(grid["ny"])
    spacing = float(grid["spacing_m"])
    ox, oy = float(grid["origin_x"]), float(grid["origin_y"])
    z = np.asarray(grid["values"], dtype=float).reshape(ny, nx)
    xs = ox + np.arange(nx) * spacing
    ys = oy + np.arange(ny) * spacing
    lo = float(np.ceil(z.min() / CONTOUR_INTERVAL_M) * CONTOUR_INTERVAL_M)
    hi = float(np.floor(z.max() / CONTOUR_INTERVAL_M) * CONTOUR_INTERVAL_M)
    if hi < lo:
        return []
    levels = np.arange(lo, hi + 1, CONTOUR_INTERVAL_M)
    fig, ax = plt.subplots()
    try:
        cs = ax.contour(xs, ys, z, levels=levels)
        if hasattr(cs, "allsegs"):
            segment_groups = [(lv, segs) for lv, segs in zip(cs.levels, cs.allsegs)]
        else:
            segment_groups = [
                (lv, [poly for poly in path.to_polygons()])
                for lv, path in zip(cs.levels, cs.get_paths())
            ]
        features = []
        for level, segments in segment_groups:
            for seg in segments:
                points = [[round(float(x), 1), round(float(y), 1)] for x, y in seg]
                points = [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]
                if len(points) < 3:
                    continue
                simplified = simplify_ring(points, tolerance=4.0)
                if len(simplified) < 2:
                    continue
                simplified = chaikin(simplified)
                if _line_length(simplified) < 40:  # drop specks
                    continue
                features.append({
                    "type": "Feature",
                    "properties": {"ele": float(level)},
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[round(x, 1), round(y, 1)] for x, y in simplified],
                    },
                })
        return features
    finally:
        plt.close(fig)


def dedupe_points(points: list[list[float]], grid: float = 3.5) -> list[list[float]]:
    seen: set[tuple[int, int]] = set()
    kept = []
    for x, y in points:
        key = (round(x / grid), round(y / grid))
        if key in seen:
            continue
        seen.add(key)
        kept.append([x, y])
    return kept


def main() -> int:
    if not OSM_PATH.exists():
        print(f"Missing OSM extract: {OSM_PATH}", file=sys.stderr)
        return 1
    ogr2ogr, gdal_data = find_ogr2ogr()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="kapan_qgis_") as tmp:
        tmp_path = Path(tmp)
        building_source = run_ogr(
            ogr2ogr, gdal_data, tmp_path, "multipolygons",
            "building IS NOT NULL AND building <> ''", "buildings_raw.geojson",
        )
        green_source = run_ogr(
            ogr2ogr, gdal_data, tmp_path, "multipolygons",
            "leisure IS NOT NULL OR landuse IS NOT NULL OR natural IS NOT NULL",
            "green_raw.geojson",
        )
        point_source = run_ogr(
            ogr2ogr, gdal_data, tmp_path, "points", None, "points_raw.geojson",
        )
        lines_source = run_ogr(
            ogr2ogr, gdal_data, tmp_path, "lines",
            None, "water_lines_raw.geojson",
        )

    features, height_sources = build_buildings(building_source)
    osm_count = len(features)
    ml = add_ml_buildings(features, height_sources)
    OUT_PATH.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")),
        encoding="utf-8",
    )

    green = build_green(green_source)
    GREEN_PATH.write_text(
        json.dumps({"type": "FeatureCollection", "features": green}, separators=(",", ":")),
        encoding="utf-8",
    )

    facilities = build_facilities(point_source)
    FACILITIES_PATH.write_text(
        json.dumps({"type": "FeatureCollection", "features": facilities}, separators=(",", ":")),
        encoding="utf-8",
    )

    river = build_river(lines_source)
    RIVER_PATH.write_text(
        json.dumps({"type": "FeatureCollection", "features": river}, separators=(",", ":")),
        encoding="utf-8",
    )

    bridges = build_bridges(lines_source)
    BRIDGES_PATH.write_text(
        json.dumps({"type": "FeatureCollection", "features": bridges}, separators=(",", ":")),
        encoding="utf-8",
    )

    grid = None
    if GRID_PATH.exists():
        grid = json.loads(GRID_PATH.read_text(encoding="utf-8"))
    else:
        print(f"WARNING: elevation grid missing ({GRID_PATH}); run "
              "scripts/fetch_elevation_grid.py — contours will be empty.",
              file=sys.stderr)
    contours = build_contours(grid) if grid else []
    CONTOURS_PATH.write_text(
        json.dumps({"type": "FeatureCollection", "features": contours}, separators=(",", ":")),
        encoding="utf-8",
    )

    # Trees: every mapped OSM tree node, then clearly-labelled illustrative
    # planting for the verges and public green space (OSM has almost none).
    osm_trees = []
    for feature in point_source.get("features", []):
        props = feature.get("properties", {}) or {}
        tags = parse_other_tags(props.get("other_tags"))
        if tags.get("natural") != "tree":
            continue
        geometry = feature.get("geometry") or {}
        if geometry.get("type") == "Point":
            osm_trees.append([round(c, 1) for c in geometry["coordinates"][:2]])
    street_trees = procedural_street_trees()
    green_rings = [(f["geometry"]["coordinates"][0], f["properties"]["kind"]) for f in green]
    in_parks = park_trees(green_rings)
    street_trees = dedupe_points(street_trees)
    in_parks = dedupe_points(in_parks)
    osm_trees = dedupe_points(osm_trees)
    trees = ([{"x": x, "y": y, "src": "osm", "r": 2.4} for x, y in osm_trees]
             + [{"x": x, "y": y, "src": "proc", "r": 2.2} for x, y in street_trees]
             + [{"x": x, "y": y, "src": "proc", "r": 2.6} for x, y in in_parks])
    TREES_PATH.write_text(
        json.dumps({
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {"src": t["src"], "r": t["r"]},
                "geometry": {"type": "Point", "coordinates": [t["x"], t["y"]]},
            } for t in trees],
        }, separators=(",", ":")),
        encoding="utf-8",
    )

    version_line = subprocess.run(
        [str(ogr2ogr), "--version"], capture_output=True, text=True
    ).stdout.strip()
    facility_counts: Counter[str] = Counter(f["properties"]["cat"] for f in facilities)
    meta = {
        "source_osm": str(OSM_PATH.relative_to(PROJECT)).replace("\\", "/"),
        "tool": f"QGIS-bundled ogr2ogr ({version_line})",
        "layer": "multipolygons where building IS NOT NULL",
        "crs": "EPSG:32645 (UTM 45N, metres)",
        "reference": geo.reference_block(),
        "buildings": len(features),
        "buildings_by_source": {"osm": osm_count, "ml_inferred": ml["added"]},
        "ml_footprints": {
            "source": "Microsoft Global Building Footprints, Nepal quad 123131221 "
                      "(dataset 2026-02-03), clipped to the Kapan box",
            "license": "CDLA Permissive 2.0 (Microsoft)",
            "file": str(ML_BUILDINGS_PATH.relative_to(PROJECT)).replace("\\", "/"),
            "candidates": ml["candidates"],
            "dropped_as_osm_duplicates": ml["dropped_as_osm"],
            "dropped_duplicate_ml": ml["dropped_duplicate_ml"],
            "height_m": ML_HEIGHT_M,
            "note": "Inferred from imagery, not surveyed and not OSM; no heights; "
                    "added only where OSM maps no building.",
        },
        "height_sources": {SRC_LABELS[k]: v for k, v in height_sources.items()},
        "output": OUT_PATH.name,
        "output_bytes": OUT_PATH.stat().st_size,
        "green_spaces": {
            "count": len(green),
            "by_kind": dict(Counter(f["properties"]["kind"] for f in green)),
            "output": GREEN_PATH.name,
        },
        "facilities": {
            "count": len(facilities),
            "by_category": dict(facility_counts),
            "output": FACILITIES_PATH.name,
        },
        "trees": {
            "total": len(trees),
            "mapped_osm": len(osm_trees),
            "illustrative_street": len(street_trees),
            "illustrative_park": len(in_parks),
            "output": TREES_PATH.name,
        },
        "river": {
            "count": len(river),
            "total_length_m": round(sum(f["properties"]["length_m"] for f in river)),
            "output": RIVER_PATH.name,
        },
        "bridges": {
            "count": len(bridges),
            "output": BRIDGES_PATH.name,
        },
        "contours": {
            "interval_m": CONTOUR_INTERVAL_M,
            "levels_m": sorted({f["properties"]["ele"] for f in contours}),
            "features": len(contours),
            "source_grid": GRID_PATH.name,
            "dataset": (grid or {}).get("dataset", ""),
            "note": "Plan-position contours from the SRTM 90 m grid, draped flat "
                    "for diagrammatic relief — not a survey DEM.",
            "output": CONTOURS_PATH.name,
        },
    }
    META_PATH.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    LAYERS_META_PATH.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(json.dumps(meta, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
