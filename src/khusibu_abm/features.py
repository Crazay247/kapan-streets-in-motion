"""A3: GIS variables per plot in UTM zone 45N (EPSG:32645).

Every variable carries a ``*_source`` column saying where it came from.
Road width falls back to the transaction median only when the nearest
road feature has no width property. Distances to river, services and
open space use the amenity layer classes documented below; when no
matching feature exists the value is missing, never guessed. The river
distance falls back to a transaction ``dist_river_m`` median only when
the amenity layer has no river feature.

Command line::

    python -m khusibu_abm.features --data data/khusibu/synthetic --out outputs/khusibu_features.csv
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Any

import pandas as pd
from pyproj import Transformer

from .loader import KhusibuDataset
from .spatial import geometry_outer_rings

_TRANSFORMER = Transformer.from_crs("EPSG:4326", "EPSG:32645", always_xy=True)
Point = tuple[float, float]

RIVER_TOKENS = ("river", "stream", "khola")
OPEN_SPACE_TOKENS = (
    "open_space", "open space", "park", "playground", "public_space", "public space",
)
SERVICE_TOKENS = (
    "school", "health", "hospital", "clinic", "shop", "temple", "service", "bus",
)
CORNER_TOLERANCE_M = 2.0


def project_lonlat(lon: float, lat: float) -> Point:
    """Project one WGS84 point to UTM 45N metres."""
    x, y = _TRANSFORMER.transform(float(lon), float(lat))
    return float(x), float(y)


def projected_rings(geometry: dict[str, Any]) -> list[list[Point]]:
    """Outer rings of a polygon geometry, projected to UTM metres."""
    rings: list[list[Point]] = []
    for ring in geometry_outer_rings(geometry):
        rings.append([project_lonlat(pt[0], pt[1]) for pt in ring])
    return rings


def projected_polylines(geometry: dict[str, Any]) -> list[list[Point]]:
    """Line geometries as projected polylines."""
    geom_type = geometry.get("type")
    coords = geometry.get("coordinates") or []
    lines: list[list[Any]] = []
    if geom_type == "LineString":
        lines = [coords]
    elif geom_type == "MultiLineString":
        lines = list(coords)
    elif geom_type in ("Polygon", "MultiPolygon"):
        return projected_rings(geometry)
    elif geom_type == "Point":
        return [[project_lonlat(coords[0], coords[1])]]
    elif geom_type == "MultiPoint":
        return [[project_lonlat(pt[0], pt[1])] for pt in coords]
    return [[project_lonlat(pt[0], pt[1]) for pt in line] for line in lines]


def ring_area_centroid(ring: list[Point]) -> tuple[float, Point]:
    """Signed area and centroid of a projected ring (shoelace)."""
    if len(ring) < 3:
        return 0.0, (0.0, 0.0)
    twice = 0.0
    cx = 0.0
    cy = 0.0
    n = len(ring)
    for i in range(n):
        x0, y0 = ring[i]
        x1, y1 = ring[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        twice += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(twice) < 1e-12:
        return 0.0, (sum(p[0] for p in ring) / n, sum(p[1] for p in ring) / n)
    return twice / 2.0, (cx / (3 * twice), cy / (3 * twice))


def ring_perimeter(ring: list[Point]) -> float:
    total = 0.0
    for a, b in zip(ring, ring[1:]):
        total += math.hypot(b[0] - a[0], b[1] - a[1])
    return total


def ring_segments(ring: list[Point]) -> list[tuple[Point, Point]]:
    return list(zip(ring, ring[1:]))


def point_in_ring(point: Point, ring: list[Point]) -> bool:
    """Ray-casting point-in-polygon for a projected ring."""
    x, y = point
    inside = False
    pts = ring[:-1] if len(ring) > 1 and ring[0] == ring[-1] else ring
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            x_at = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
            if x < x_at:
                inside = not inside
    return inside


def _orient(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a: Point, b: Point, c: Point) -> bool:
    return (
        min(a[0], c[0]) - 1e-9 <= b[0] <= max(a[0], c[0]) + 1e-9
        and min(a[1], c[1]) - 1e-9 <= b[1] <= max(a[1], c[1]) + 1e-9
    )


def segments_intersect(a: Point, b: Point, c: Point, d: Point) -> bool:
    o1, o2, o3, o4 = _orient(a, b, c), _orient(a, b, d), _orient(c, d, a), _orient(c, d, b)
    if o1 == 0 and _on_segment(a, c, b):
        return True
    if o2 == 0 and _on_segment(a, d, b):
        return True
    if o3 == 0 and _on_segment(c, a, d):
        return True
    if o4 == 0 and _on_segment(c, b, d):
        return True
    return (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0)


def segment_polygon_intersects(a: Point, b: Point, ring: list[Point]) -> bool:
    """True when segment a-b touches or crosses a projected ring."""
    if point_in_ring(a, ring) or point_in_ring(b, ring):
        return True
    return any(
        segments_intersect(a, b, s, e) for s, e in ring_segments(ring)
    )


def _dist_point_segment(p: Point, a: Point, b: Point) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(p[0] - ax, p[1] - ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length_sq))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _seg_seg_distance(a: Point, b: Point, c: Point, d: Point) -> float:
    if segments_intersect(a, b, c, d):
        return 0.0
    return min(
        _dist_point_segment(a, c, d),
        _dist_point_segment(b, c, d),
        _dist_point_segment(c, a, b),
        _dist_point_segment(d, a, b),
    )


def _polyline_segments(lines: list[list[Point]]) -> list[tuple[Point, Point]]:
    segs: list[tuple[Point, Point]] = []
    for line in lines:
        segs.extend(zip(line, line[1:]))
        if len(line) == 1:
            segs.append((line[0], line[0]))
    return segs


def distance_plot_to_geometry(
    plot_rings: list[list[Point]], geometry: dict[str, Any]
) -> float:
    """Minimum projected distance from plot outer rings to a geometry."""
    geom_type = geometry.get("type")
    plot_segs: list[tuple[Point, Point]] = []
    for ring in plot_rings:
        plot_segs.extend(ring_segments(ring))
    if geom_type in ("Point", "MultiPoint"):
        best = math.inf
        for line in projected_polylines(geometry):
            for pt in line:
                if any(point_in_ring(pt, ring) for ring in plot_rings):
                    return 0.0
                for a, b in plot_segs:
                    best = min(best, _dist_point_segment(pt, a, b))
        return best
    if geom_type in ("Polygon", "MultiPolygon"):
        other_rings = projected_rings(geometry)
        for ring in other_rings:
            for a, b in ring_segments(ring):
                if any(point_in_ring(a, r) or point_in_ring(b, r) for r in plot_rings):
                    return 0.0
            for ring_p in plot_rings:
                if ring_p and point_in_ring(ring_p[0], ring):
                    return 0.0
        other_segs: list[tuple[Point, Point]] = []
        for ring in other_rings:
            other_segs.extend(ring_segments(ring))
        return min(
            (_seg_seg_distance(a, b, c, d) for a, b in plot_segs for c, d in other_segs),
            default=math.inf,
        )
    other_segs = _polyline_segments(projected_polylines(geometry))
    return min(
        (_seg_seg_distance(a, b, c, d) for a, b in plot_segs for c, d in other_segs),
        default=math.inf,
    )


def _feature_text(feature: dict[str, Any]) -> str:
    props = feature.get("properties") or {}
    return f"{props.get('category', '')} {props.get('name', '')}".lower()


def _classify(features: list[dict[str, Any]], tokens: tuple[str, ...]) -> list[dict[str, Any]]:
    return [f for f in features if any(tok in _feature_text(f) for tok in tokens)]


def _nearest_distance(
    plot_rings: list[list[Point]], features: list[dict[str, Any]]
) -> tuple[float, str]:
    best_dist = math.inf
    best_name = ""
    for feature in features:
        dist = distance_plot_to_geometry(plot_rings, feature["geometry"])
        name = str((feature.get("properties") or {}).get("name", "unnamed"))
        if dist < best_dist or (dist == best_dist and name < best_name):
            best_dist = dist
            best_name = name
    if not math.isfinite(best_dist):
        return math.nan, "missing: no matching feature"
    return best_dist, f"nearest amenity {best_name} in EPSG:32645"


def _txn_medians(dataset: KhusibuDataset) -> tuple[dict[str, float], dict[str, bool], dict[str, float]]:
    tx = dataset.transactions
    widths: dict[str, float] = {}
    corners: dict[str, bool] = {}
    rivers: dict[str, float] = {}
    if tx is None or len(tx) == 0:
        return widths, corners, rivers
    if "road_width_m" in tx:
        for pid, value in tx.groupby("plot_id")["road_width_m"].median().items():
            widths[str(pid)] = float(value)
    if "corner" in tx:
        for pid, value in tx.groupby("plot_id")["corner"].median().items():
            corners[str(pid)] = bool(float(value) > 0.5)
    if "dist_river_m" in tx:
        for pid, value in tx.groupby("plot_id")["dist_river_m"].median().items():
            rivers[str(pid)] = float(value)
    return widths, corners, rivers


def build_features(dataset: KhusibuDataset) -> pd.DataFrame:
    """One row per plot with A3 variables and their sources."""
    roads = dataset.roads or []
    amenities = dataset.amenities or []
    river_feats = _classify(amenities, RIVER_TOKENS)
    service_feats = _classify(amenities, SERVICE_TOKENS)
    open_feats = _classify(amenities, OPEN_SPACE_TOKENS)
    txn_widths, txn_corners, txn_rivers = _txn_medians(dataset)

    rows: list[dict[str, Any]] = []
    for plot in sorted(dataset.plots, key=lambda p: p.plot_id):
        rings = projected_rings(plot.geometry)
        if not rings:
            continue
        best_area, centroid = max(
            (ring_area_centroid(ring) for ring in rings), key=lambda t: abs(t[0])
        )
        area_m2 = sum(abs(ring_area_centroid(ring)[0]) for ring in rings)
        main_ring = max(rings, key=lambda r: abs(ring_area_centroid(r)[0]))
        perimeter = ring_perimeter(main_ring)
        compactness = (
            4 * math.pi * area_m2 / (perimeter * perimeter) if perimeter > 0 else math.nan
        )

        # Roads: nearest distance/width and corner count.
        road_rows = []
        for road in roads:
            dist = distance_plot_to_geometry(rings, road["geometry"])
            props = road.get("properties") or {}
            try:
                width = float(props.get("road_width_m"))
            except (TypeError, ValueError):
                width = math.nan
            road_rows.append((dist, str(props.get("name", "unnamed road")), width))
        road_rows.sort(key=lambda t: (t[0], t[1]))
        if road_rows:
            road_distance_m = road_rows[0][0]
            nearest_name = road_rows[0][1]
            corner_count = sum(1 for dval, _, _ in road_rows if dval <= CORNER_TOLERANCE_M)
            corner = corner_count >= 2
            corner_source = (
                f"GIS rule: {corner_count} road(s) within {CORNER_TOLERANCE_M:g} m"
            )
        else:
            road_distance_m = math.nan
            nearest_name = ""
            corner = txn_corners.get(plot.plot_id, False)
            corner_source = "transaction corner column" if plot.plot_id in txn_corners else "missing"

        if road_rows and math.isfinite(road_rows[0][2]):
            road_width = road_rows[0][2]
            road_width_source = f"nearest road {road_rows[0][1]} width property"
        elif plot.plot_id in txn_widths:
            road_width = txn_widths[plot.plot_id]
            road_width_source = "transaction road_width_m median"
        else:
            road_width = math.nan
            road_width_source = (
                f"missing: nearest road {nearest_name} has no width property"
                if road_rows else "missing: no road features"
            )

        river_dist, river_source = _nearest_distance(rings, river_feats)
        if not math.isfinite(river_dist) and plot.plot_id in txn_rivers:
            river_dist = txn_rivers[plot.plot_id]
            river_source = "transaction dist_river_m median"
        service_dist, service_source = _nearest_distance(rings, service_feats)
        open_dist, open_source = _nearest_distance(rings, open_feats)

        rows.append({
            "plot_id": plot.plot_id,
            "khusibu": bool(plot.khusibu),
            "area_group": str(plot.properties.get("area_group", "")),
            "block_id": str(plot.properties.get("block_id", "")),
            "area_m2": area_m2,
            "perimeter_m": perimeter,
            "compactness": compactness,
            "centroid_x_utm": centroid[0],
            "centroid_y_utm": centroid[1],
            "road_width_m": road_width,
            "road_width_source": road_width_source,
            "road_distance_m": road_distance_m,
            "corner": bool(corner),
            "corner_source": corner_source,
            "dist_river_m": river_dist,
            "dist_river_source": river_source,
            "dist_services_m": service_dist,
            "dist_services_source": service_source,
            "dist_open_space_m": open_dist,
            "dist_open_space_source": open_source,
        })
    return pd.DataFrame(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build A3 GIS variables per plot.")
    parser.add_argument("--data", type=Path, default=Path("data/khusibu/synthetic"))
    parser.add_argument("--out", type=Path, default=Path("outputs/khusibu_features.csv"))
    args = parser.parse_args(argv)
    from .loader import load_inputs

    dataset = load_inputs(args.data)
    frame = build_features(dataset)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(args.out, index=False)
    label = "SYNTHETIC " if str(args.data).replace("\\", "/").rstrip("/").endswith("synthetic") else ""
    print(f"{label}features written to {args.out.resolve()} ({len(frame)} plots)")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
