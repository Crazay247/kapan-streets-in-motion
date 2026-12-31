"""A3 sunlight: supplied sun hours, or sampled shadow hours, or missing.

``supplied_sun_hours`` reads a numeric ``sun_hours`` property per plot.
``compute_sun_hours`` estimates hourly sun from building footprints with
heights: sample points inside each plot are tested, hour by hour, for
whether the ray toward the sun reaches a building prism of the stated
height. The solar position uses a standard declination approximation in
solar time (no equation of time or timezone shift), stated dates and
hourly instants. Without usable building heights every value stays
missing. Nothing is guessed.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any, Iterable

from .features import (
    Point,
    point_in_ring,
    projected_rings,
    segment_polygon_intersects,
)
from .loader import KhusibuDataset

DEFAULT_LATITUDE = 27.735


def sun_position(day: date, hour: float, latitude_deg: float = DEFAULT_LATITUDE) -> tuple[float, float]:
    """Return (azimuth from north degrees, elevation degrees), solar time.

    Declination uses Cooper's approximation. Hour angle is 15 degrees
    per hour from solar noon.
    """
    day_of_year = day.timetuple().tm_yday
    decl = math.radians(23.45 * math.sin(math.radians(360 * (284 + day_of_year) / 365)))
    phi = math.radians(latitude_deg)
    hour_angle = math.radians(15 * (hour - 12))
    sx = -math.cos(decl) * math.sin(hour_angle)
    sy = math.sin(decl) * math.cos(phi) - math.cos(decl) * math.cos(hour_angle) * math.sin(phi)
    sz = math.sin(decl) * math.sin(phi) + math.cos(decl) * math.cos(hour_angle) * math.cos(phi)
    elevation = math.degrees(math.asin(max(-1.0, min(1.0, sz))))
    azimuth = math.degrees(math.atan2(sx, sy)) % 360.0
    return azimuth, elevation


def _sun_vector_east_north(day: date, hour: float, latitude_deg: float) -> tuple[float, float, float]:
    decl = math.radians(23.45 * math.sin(math.radians(360 * (284 + day.timetuple().tm_yday) / 365)))
    phi = math.radians(latitude_deg)
    h = math.radians(15 * (hour - 12))
    sx = -math.cos(decl) * math.sin(h)
    sy = math.sin(decl) * math.cos(phi) - math.cos(decl) * math.cos(h) * math.sin(phi)
    sz = math.sin(decl) * math.sin(phi) + math.cos(decl) * math.cos(h) * math.cos(phi)
    return sx, sy, sz


def supplied_sun_hours(dataset: KhusibuDataset) -> dict[str, float | None]:
    """Per-plot supplied sun hours from plot properties, else None."""
    out: dict[str, float | None] = {}
    for plot in dataset.plots:
        value: float | None = None
        for key in ("sun_hours", "sunlight_hours", "sunlight"):
            raw = plot.properties.get(key)
            if isinstance(raw, bool):
                continue
            try:
                parsed = float(raw)
            except (TypeError, ValueError):
                continue
            if math.isfinite(parsed) and 0 <= parsed <= 24:
                value = parsed
            break
        out[plot.plot_id] = value
    return out


def _building_height(feature: dict[str, Any]) -> float | None:
    props = feature.get("properties") or {}
    for key in ("height_m", "building_height_m", "height"):
        raw = props.get(key)
        if isinstance(raw, bool):
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and value > 0:
            return value
    return None


def _sample_points(ring: list[Point], spacing: float) -> list[Point]:
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    points: list[Point] = []
    x = min(xs) + spacing / 2
    while x <= max(xs):
        y = min(ys) + spacing / 2
        while y <= max(ys):
            if point_in_ring((x, y), ring):
                points.append((x, y))
            y += spacing
        x += spacing
    return points


def compute_sun_hours(
    dataset: KhusibuDataset,
    buildings: Iterable[dict[str, Any]],
    day: date,
    *,
    latitude_deg: float = DEFAULT_LATITUDE,
    hours: Iterable[float] = range(7, 18),
    sample_spacing_m: float = 10.0,
) -> dict[str, float | None]:
    """Mean sampled sun hours per plot, or None where it cannot be computed.

    Buildings without a usable height are ignored. If no building has a
    height, every value is None (missing), per the A3 contract.
    """
    prisms: list[tuple[list[list[Point]], float]] = []
    for feature in buildings:
        height = _building_height(feature)
        if height is None:
            continue
        rings = projected_rings(feature["geometry"])
        if rings:
            prisms.append((rings, height))

    result: dict[str, float | None] = {}
    hour_list = [float(h) for h in hours]
    for plot in sorted(dataset.plots, key=lambda p: p.plot_id):
        if not prisms:
            result[plot.plot_id] = None
            continue
        rings = projected_rings(plot.geometry)
        if not rings:
            result[plot.plot_id] = None
            continue
        samples: list[Point] = []
        for ring in rings:
            samples.extend(_sample_points(ring, sample_spacing_m))
        if not samples:
            result[plot.plot_id] = None
            continue
        sun_counts: list[float] = []
        for sample in samples:
            count = 0.0
            for hour in hour_list:
                sx, sy, sz = _sun_vector_east_north(day, hour, latitude_deg)
                elevation_rad = math.asin(max(-1.0, min(1.0, sz)))
                if elevation_rad <= 0:
                    continue
                horiz = math.hypot(sx, sy)
                if horiz < 1e-9:
                    continue
                ux, uy = sx / horiz, sy / horiz
                shaded = False
                for building_rings, height in prisms:
                    reach = height / math.tan(elevation_rad)
                    target = (sample[0] + ux * reach, sample[1] + uy * reach)
                    if any(
                        segment_polygon_intersects(sample, target, ring)
                        for ring in building_rings
                    ):
                        shaded = True
                        break
                if not shaded:
                    count += 1.0
            sun_counts.append(count)
        result[plot.plot_id] = sum(sun_counts) / len(sun_counts)
    return result
