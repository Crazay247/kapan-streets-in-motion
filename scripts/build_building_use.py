"""Classify Kapan buildings by their mapped use, as a sidecar for the viewer.

The 3D viewer's ``buildings.geojson`` carries geometry and appearance, not
the OSM building type. This script reads the cached OSM extract, keeps the
buildings with a use tag, projects them to UTM 45N, and matches each one to
the footprint whose centroid it shares (the two come from the same OSM
data, so a match is a metre-level identity, not a guess).

Only NON-residential uses are exported - residential buildings stay in the
untyped majority on purpose: most of the fabric has no mapped type at all,
and painting the untagged ones as houses would invent data. The output is
keyed by centroid (not feature index) so a future rebuild that reorders the
GeoJSON keeps matching the right footprint.

Output: ``website/static/data/building_use.json``

Run: uv run python scripts/build_building_use.py
"""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from pyproj import Transformer

PROJECT = Path(__file__).resolve().parents[1]
OSM_PATH = PROJECT / "data" / "raw" / "osm" / "kapan_area.osm"
BUILDINGS_PATH = PROJECT / "website" / "static" / "data" / "buildings.geojson"
OUT_PATH = PROJECT / "website" / "static" / "data" / "building_use.json"

#: OSM ``building``/amenity values that are NOT residential, by class. The
#: residential values (residential, house, apartments, ...) are deliberately
#: absent: the viewer leaves them untyped.
CLASSES: dict[str, tuple[str, ...]] = {
    "commercial": ("commercial", "retail", "office", "supermarket", "kiosk",
                   "shop", "hotel", "mixed"),
    "education": ("school", "university", "college", "kindergarten",
                  "academic", "dormitory"),
    "health": ("hospital", "clinic", "doctors", "health", "dentist"),
    "industrial": ("industrial", "warehouse", "factory", "manufacture"),
}
CLASS_LABELS = {
    "commercial": "Commercial",
    "education": "School",
    "health": "Health",
    "industrial": "Industrial",
}
#: A matched centroid further apart than this is not the same footprint.
MATCH_TOLERANCE_M = 3.0
UTM = "EPSG:32645"
WGS84 = "EPSG:4326"


def parse_osm() -> tuple[dict[str, tuple[float, float]], list[tuple[list[str], dict[str, str]]]]:
    nodes: dict[str, tuple[float, float]] = {}
    ways: list[tuple[list[str], dict[str, str]]] = []
    for _, el in ET.iterparse(str(OSM_PATH), events=("end",)):
        if el.tag == "node":
            nodes[el.get("id")] = (float(el.get("lat")), float(el.get("lon")))
        elif el.tag == "way":
            tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
            refs = [nd.get("ref") for nd in el.findall("nd")]
            ways.append((refs, tags))
        if el.tag in ("node", "way"):
            el.clear()
    return nodes, ways


def use_class(tags: dict[str, str]) -> str | None:
    for key in ("building", "amenity", "shop", "healthcare", "landuse"):
        value = (tags.get(key) or "").strip()
        if not value:
            continue
        for cls, values in CLASSES.items():
            if value in values:
                return cls
    return None


def ring_centroid(ring: list[tuple[float, float]]) -> tuple[float, float]:
    """Area-weighted centroid of a closed ring (lon/lat or projected)."""
    area = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        cross = x0 * y1 - x1 * y0
        area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(area) < 1e-12:
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        return sum(xs) / len(xs), sum(ys) / len(ys)
    return cx / (3 * area), cy / (3 * area)


def main() -> int:
    if not OSM_PATH.is_file():
        print(f"missing OSM extract: {OSM_PATH}", file=sys.stderr)
        return 1
    nodes, ways = parse_osm()
    to_utm = Transformer.from_crs(WGS84, UTM, always_xy=True)

    typed: list[tuple[tuple[float, float], str]] = []
    skipped_tags: Counter[str] = Counter()
    for refs, tags in ways:
        cls = use_class(tags)
        if not cls:
            if tags.get("building"):
                skipped_tags[tags["building"]] += 1
            continue
        ring = [nodes[r] for r in refs if r in nodes]
        if len(ring) < 3 or refs[0] != refs[-1]:
            continue  # only closed way rings are matched; relations stay untyped
        ring_xy = [to_utm.transform(lon, lat) for lat, lon in ring]
        typed.append((ring_centroid(ring_xy), cls))

    data = json.loads(BUILDINGS_PATH.read_text(encoding="utf-8"))
    centroids = []
    for feature in data["features"]:
        ring = feature["geometry"]["coordinates"][0]
        centroids.append(ring_centroid([(p[0], p[1]) for p in ring]))

    items, taken, misses = [], set(), Counter()
    for (cx, cy), cls in typed:
        best, best_d = -1, MATCH_TOLERANCE_M
        for i, (px, py) in enumerate(centroids):
            if i in taken:
                continue
            d = ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5
            if d <= best_d:
                best, best_d = i, d
        if best < 0:
            misses[cls] += 1
            continue
        taken.add(best)
        items.append({"cx": round(centroids[best][0], 2),
                      "cy": round(centroids[best][1], 2), "use": cls})

    counts = Counter(item["use"] for item in items)
    payload = {
        "crs": UTM,
        "source": "OSM building/amenity tags in data/raw/osm/kapan_area.osm",
        "note": ("Only mapped non-residential uses are listed; residential and "
                 "untagged buildings stay untyped on purpose."),
        "classes": CLASS_LABELS,
        "counts": dict(sorted(counts.items())),
        "buildings_total": len(centroids),
        "items": items,
    }
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"matched {len(items)} of {len(typed)} typed OSM buildings "
          f"({sum(misses.values())} unmatched) of {len(centroids)} footprints -> {OUT_PATH}")
    print("by class:", dict(sorted(counts.items())))
    print("still untyped by OSM value:", dict(skipped_tags.most_common(6)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
