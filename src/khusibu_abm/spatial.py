"""Small planar helpers for the Khusibu study.

Local metres use an equirectangular approximation around a reference point.
That is accurate to well under 1% across the few hundred metres of a
neighbourhood study area and needs no extra dependency; it is an assumption
recorded for the SYNTHETIC demonstration, not a survey-grade projection.
"""

from __future__ import annotations

import math
from typing import Any, Iterable

M_PER_DEG_LAT = 110540.0
M_PER_DEG_LON_EQUATOR = 111320.0


def metres_per_deg_lon(lat: float) -> float:
    """Length in metres of one degree of longitude at latitude ``lat``."""
    return M_PER_DEG_LON_EQUATOR * math.cos(math.radians(lat))


def lonlat_to_local(
    lon: float, lat: float, origin_lon: float, origin_lat: float
) -> tuple[float, float]:
    """Convert WGS84 longitude/latitude to local metres around an origin."""
    x = (float(lon) - float(origin_lon)) * metres_per_deg_lon(float(origin_lat))
    y = (float(lat) - float(origin_lat)) * M_PER_DEG_LAT
    return x, y


def local_to_lonlat(
    x: float, y: float, origin_lon: float, origin_lat: float
) -> tuple[float, float]:
    """Convert local metres around an origin back to WGS84 longitude/latitude."""
    lon = float(origin_lon) + float(x) / metres_per_deg_lon(float(origin_lat))
    lat = float(origin_lat) + float(y) / M_PER_DEG_LAT
    return lon, lat


def _ring_points_local(
    ring: list[list[float]], origin_lon: float, origin_lat: float
) -> list[tuple[float, float]]:
    return [
        lonlat_to_local(point[0], point[1], origin_lon, origin_lat)
        for point in ring
    ]


def _shoelace(
    points: list[tuple[float, float]]
) -> tuple[float, tuple[float, float]]:
    """Signed area and centroid of a ring in local metres."""
    if len(points) < 3:
        return 0.0, (0.0, 0.0)
    twice_area = 0.0
    cx = 0.0
    cy = 0.0
    count = len(points)
    for index in range(count):
        x0, y0 = points[index]
        x1, y1 = points[(index + 1) % count]
        cross = x0 * y1 - x1 * y0
        twice_area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(twice_area) < 1e-12:
        mean_x = sum(p[0] for p in points) / count
        mean_y = sum(p[1] for p in points) / count
        return 0.0, (mean_x, mean_y)
    return twice_area / 2.0, (cx / (3.0 * twice_area), cy / (3.0 * twice_area))


def _polygon_rings(geometry: dict[str, Any]) -> list[list[list[float]]]:
    geom_type = geometry.get("type")
    coords = geometry.get("coordinates") or []
    if geom_type == "Polygon":
        return [coords[0]] if coords else []
    if geom_type == "MultiPolygon":
        return [polygon[0] for polygon in coords if polygon]
    return []


def geometry_outer_rings(geometry: dict[str, Any]) -> list[list[list[float]]]:
    """Outer rings of a Polygon/MultiPolygon feature."""
    return _polygon_rings(geometry)


def dataset_origin(plots: Iterable[Any]) -> tuple[float, float]:
    """Bounding-box centre (lon, lat) of all plot outer rings."""
    lons: list[float] = []
    lats: list[float] = []
    for plot in plots:
        for ring in geometry_outer_rings(plot.geometry):
            for point in ring:
                lons.append(float(point[0]))
                lats.append(float(point[1]))
    if not lons or not lats:
        raise ValueError("cannot compute an origin without plot coordinates")
    return (min(lons) + max(lons)) / 2.0, (min(lats) + max(lats)) / 2.0


def geometry_centroid_local(
    geometry: dict[str, Any], origin_lon: float, origin_lat: float
) -> tuple[float, float]:
    """Area centroid in local metres of the largest ring in ``geometry``."""
    best_area = -1.0
    best_centroid = (0.0, 0.0)
    for ring in geometry_outer_rings(geometry):
        points = _ring_points_local(ring, origin_lon, origin_lat)
        signed_area, centroid = _shoelace(points)
        if abs(signed_area) > best_area:
            best_area = abs(signed_area)
            best_centroid = centroid
    return best_centroid


def geometry_area_m2(
    geometry: dict[str, Any], origin_lon: float, origin_lat: float
) -> float:
    """Total outer-ring area in square metres (holes ignored for this helper)."""
    total = 0.0
    for ring in geometry_outer_rings(geometry):
        points = _ring_points_local(ring, origin_lon, origin_lat)
        signed_area, _ = _shoelace(points)
        if not math.isfinite(signed_area):
            continue
        total += abs(signed_area)
    return total


def rectangle_lonlat(
    x_min: float,
    y_min: float,
    x_max: float,
    y_max: float,
    origin_lon: float,
    origin_lat: float,
) -> list[list[float]]:
    """Closed WGS84 ring for a local-metre rectangle."""
    corners = [
        (x_min, y_min),
        (x_max, y_min),
        (x_max, y_max),
        (x_min, y_max),
        (x_min, y_min),
    ]
    ring: list[list[float]] = []
    for x, y in corners:
        lon, lat = local_to_lonlat(x, y, origin_lon, origin_lat)
        ring.append([round(lon, 9), round(lat, 9)])
    # Rounding can make the closing point differ by one unit in the last place.
    ring[-1] = list(ring[0])
    return ring
