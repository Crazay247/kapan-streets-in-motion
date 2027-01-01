"""Build the Khusibu site dataset for the live simulation mode.

The selected site is the provisional Nayabazar pooling boundary from
``khusibu Thesis Main.qgz`` (GeoPackage layers converted to GeoJSON with
ogr2ogr -t_srs EPSG:4326, one layer per file). There is no surveyed plot
layer in that project (the ``plots`` layer in khusibu_study_data.gpkg is
empty), so the 2,801 actual building footprints inside the pooling
boundary are used as plot proxies. Geometry is actual; every price is a
synthetic hedonic prior and every output carries the SYNTHETIC label.

Features are computed in EPSG:32645 with the pure-Python helpers in
``features.py``. Distances to roads, the river and the two demonstration
site points are centroid distances (documented in the manifest); the
corner flag uses exact polygon-to-road distance for the eight nearest
road features, following the 2 m rule in ``features.py``. Road widths are
class assumptions from ``config/khusibu_site.json`` because the road
layers carry names only. Nothing here is a surveyed plot, a transaction,
or a measured price.

Command line (source GeoJSONs produced from the QGZ GeoPackages)::

    python -m khusibu_abm.site --src <geojson-dir> \
        --out data/khusibu/site --web-out website/static/media/khusibu/site
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from pyproj import Transformer

from .features import (
    point_in_ring,
    project_lonlat,
    projected_polylines,
    projected_rings,
    ring_area_centroid,
    ring_perimeter,
    _seg_seg_distance,
)

_INVERSE = Transformer.from_crs("EPSG:32645", "EPSG:4326", always_xy=True)

INPUTS = {
    "buildings.geojson": "nayabazar_pooling_PROVISIONAL.gpkg layer 'Buildings'",
    "pooling_boundary.geojson": "nayabazar_pooling_PROVISIONAL.gpkg layer 'boundary'",
    "study_boundary.geojson": "khusibu_study_data.gpkg layer 'study_boundary'",
    "local_roads.geojson": "nayabazar_pooling_PROVISIONAL.gpkg layer 'Local roads'",
    "major_roads.geojson": "nayabazar_pooling_PROVISIONAL.gpkg layer 'Major roads'",
    "river.geojson": "river_along_khusibun.gpkg layer 'river_along_khusibun'",
}

# Optional surrounding-context layers (khusibu_location.gpkg), kept to a
# buffer around the pooling boundary so the map is not blank outside it.
CONTEXT_INPUTS = {
    "context_buildings.geojson": "khusibu_location.gpkg layer 'Buildings'",
    "context_local_roads.geojson": "khusibu_location.gpkg layer 'Local roads'",
    "context_major_roads.geojson": "khusibu_location.gpkg layer 'Major roads'",
}
CONTEXT_BUFFER_M = 400.0


def load_features(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return list(data.get("features") or [])


def _largest_ring(rings: list[list[tuple[float, float]]]) -> list[tuple[float, float]]:
    best: list[tuple[float, float]] = []
    best_area = -1.0
    for ring in rings:
        area, _ = ring_area_centroid(ring)
        if abs(area) > best_area:
            best_area = abs(area)
            best = ring
    return best


def _segments(lines: list[list[tuple[float, float]]]) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for line in lines:
        segs.extend(zip(line, line[1:]))
    return segs


def _centroid_distances(
    centroids: np.ndarray, seg_starts: np.ndarray, seg_ends: np.ndarray
) -> np.ndarray:
    """(n_plots x n_segments) point-to-segment distances, chunked over plots."""
    if len(seg_starts) == 0:
        return np.empty((len(centroids), 0))
    d = seg_ends - seg_starts
    len_sq = np.einsum("ij,ij->i", d, d)
    out = np.empty((len(centroids), len(seg_starts)))
    for start in range(0, len(centroids), 256):
        chunk = centroids[start:start + 256]
        rel = chunk[:, None, :] - seg_starts[None, :, :]
        t = np.einsum("ijk,jk->ij", rel, d) / np.where(len_sq == 0, 1.0, len_sq)[None, :]
        t = np.clip(t, 0.0, 1.0)
        proj = seg_starts[None, :, :] + t[:, :, None] * d[None, :, :]
        diff = chunk[:, None, :] - proj
        out[start:start + len(chunk)] = np.hypot(diff[:, :, 0], diff[:, :, 1])
    return out


def _polygon_distance_to_segments(
    plot_rings: list[list[tuple[float, float]]],
    road_segs: list[tuple[tuple[float, float], tuple[float, float]]],
) -> float:
    """Exact plot-ring to road-segment distance in projected metres."""
    for a, b in road_segs:
        if any(point_in_ring(a, ring) or point_in_ring(b, ring) for ring in plot_rings):
            return 0.0
    best = math.inf
    for ring in plot_rings:
        for p0, p1 in zip(ring, ring[1:]):
            for a, b in road_segs:
                dist = _seg_seg_distance(p0, p1, a, b)
                if dist < best:
                    best = dist
                    if best == 0.0:
                        return 0.0
    return best


def build_site(src_dir: Path, config: dict[str, Any]) -> dict[str, Any]:
    """Build site plots/features/manifest from source GeoJSONs + config.

    Returns a dict with a features DataFrame (one row per kept building,
    in plot_id order), the manifest dict, and the two GeoJSON dicts for
    the web export (site plots and context layers).
    """
    src_dir = Path(src_dir)
    buildings = load_features(src_dir / "buildings.geojson")
    pooling = load_features(src_dir / "pooling_boundary.geojson")
    study = load_features(src_dir / "study_boundary.geojson")
    local_roads = load_features(src_dir / "local_roads.geojson")
    major_roads = load_features(src_dir / "major_roads.geojson")
    river_feats = load_features(src_dir / "river.geojson")
    if not buildings:
        raise ValueError("no building features in buildings.geojson")
    if not study:
        raise ValueError("no study boundary feature in study_boundary.geojson")

    # Optional surrounding context (khusibu_location layers), clipped to a
    # buffer around the pooling boundary so the map is not blank outside it.
    def _all_coords(geometry):
        coords = (geometry or {}).get("coordinates") or []
        stack = list(coords)
        while stack:
            item = stack.pop()
            if isinstance(item, (list, tuple)):
                if item and isinstance(item[0], (int, float)):
                    yield float(item[0]), float(item[1])
                else:
                    stack.extend(item)

    def _approx_centroid_lonlat(geometry):
        pts = [p for p in _all_coords(geometry)]
        if not pts:
            return None
        # First outer ring only is enough for a buffer inclusion test.
        ring = []
        try:
            ring = geometry["coordinates"][0]
            if geometry["type"] == "MultiPolygon":
                ring = geometry["coordinates"][0][0]
        except Exception:
            ring = pts
        xs = [float(p[0]) for p in ring]
        ys = [float(p[1]) for p in ring]
        return (sum(xs) / len(xs), sum(ys) / len(ys)) if xs else None

    context_buildings: list[dict[str, Any]] = []
    context_roads: list[dict[str, Any]] = []
    context_counts: dict[str, int] = {}
    context_included: dict[str, int] = {}
    if pooling:
        pool_pts = list(_all_coords(pooling[0]["geometry"]))
        if pool_pts:
            min_lon = min(p[0] for p in pool_pts)
            max_lon = max(p[0] for p in pool_pts)
            min_lat = min(p[1] for p in pool_pts)
            max_lat = max(p[1] for p in pool_pts)
            mean_lat = (min_lat + max_lat) / 2.0
            dlat = CONTEXT_BUFFER_M / 110540.0
            dlon = CONTEXT_BUFFER_M / (111320.0 * math.cos(math.radians(mean_lat)))
            box = (min_lon - dlon, min_lat - dlat, max_lon + dlon, max_lat + dlat)

            def _inside(pt):
                return box[0] <= pt[0] <= box[2] and box[1] <= pt[1] <= box[3]

            for fname in ("context_buildings.geojson",):
                path = src_dir / fname
                feats = load_features(path) if path.is_file() else []
                context_counts[fname] = len(feats)
                kept = 0
                for feat in feats:
                    cen = _approx_centroid_lonlat(feat["geometry"])
                    if cen is not None and _inside(cen):
                        context_buildings.append(feat)
                        kept += 1
                context_included[fname] = kept
            for fname in ("context_local_roads.geojson", "context_major_roads.geojson"):
                path = src_dir / fname
                feats = load_features(path) if path.is_file() else []
                context_counts[fname] = len(feats)
                kept = 0
                for feat in feats:
                    if any(_inside(p) for p in _all_coords(feat["geometry"])):
                        context_roads.append(feat)
                        kept += 1
                context_included[fname] = kept

    widths = config["road_width_assumptions"]
    coefs = config["hedonic_coefficients"]
    block_size = float(config.get("block_size_m", 200))
    corner_tol = float(config.get("corner_tolerance_m", 2.0))
    service_lonlat = (
        float(config["service_point"]["lon"]),
        float(config["service_point"]["lat"]),
    )
    service_xy = project_lonlat(*service_lonlat)

    study_rings = projected_rings(study[0]["geometry"])
    study_ring = _largest_ring(study_rings)
    _, study_centroid_utm = ring_area_centroid(study_ring)
    site_lon, site_lat = _INVERSE.transform(*study_centroid_utm)
    open_space_site = (float(site_lon), float(site_lat))

    # Roads: one segment list per feature, tagged by class.
    road_groups: list[dict[str, Any]] = []
    for cls, feats in (("local", local_roads), ("major", major_roads)):
        for i, feat in enumerate(feats):
            lines = projected_polylines(feat["geometry"])
            road_groups.append({
                "fid": f"{cls}:{i}",
                "class": cls,
                "name": str((feat.get("properties") or {}).get("name") or ""),
                "segments": _segments(lines),
            })
    seg_starts_list, seg_ends_list, seg_owner = [], [], []
    for gi, group in enumerate(road_groups):
        for a, b in group["segments"]:
            seg_starts_list.append(a)
            seg_ends_list.append(b)
            seg_owner.append(gi)
    seg_starts = np.asarray(seg_starts_list, dtype=float).reshape(-1, 2)
    seg_ends = np.asarray(seg_ends_list, dtype=float).reshape(-1, 2)
    seg_owner = np.asarray(seg_owner, dtype=int)

    river_segs = _segments(
        [line for feat in river_feats for line in projected_polylines(feat["geometry"])]
    )
    river_starts = np.asarray([a for a, _ in river_segs], dtype=float).reshape(-1, 2)
    river_ends = np.asarray([b for _, b in river_segs], dtype=float).reshape(-1, 2)

    # Per-building geometry, then deterministic ordering by centroid.
    raw: list[dict[str, Any]] = []
    skipped = 0
    for feat in buildings:
        rings = projected_rings(feat["geometry"])
        if not rings:
            skipped += 1
            continue
        area = 0.0
        perimeter = 0.0
        for ring in rings:
            ring_area, _ = ring_area_centroid(ring)
            area += abs(ring_area)
            perimeter += ring_perimeter(ring)
        main_ring = _largest_ring(rings)
        _, centroid = ring_area_centroid(main_ring)
        if area <= 0 or perimeter <= 0:
            skipped += 1
            continue
        raw.append({
            "geometry": feat["geometry"],
            "rings": rings,
            "area_m2": area,
            "perimeter_m": perimeter,
            "compactness": 4.0 * math.pi * area / (perimeter * perimeter),
            "cx": float(centroid[0]),
            "cy": float(centroid[1]),
        })
    raw.sort(key=lambda r: (r["cy"], r["cx"]))

    centroids = np.asarray([[r["cx"], r["cy"]] for r in raw], dtype=float)
    road_dists = _centroid_distances(centroids, seg_starts, seg_ends)
    river_dists = _centroid_distances(centroids, river_starts, river_ends)

    min_cx = float(centroids[:, 0].min()) if len(centroids) else 0.0
    min_cy = float(centroids[:, 1].min()) if len(centroids) else 0.0

    rows: list[dict[str, Any]] = []
    plot_features: list[dict[str, Any]] = []
    for idx, item in enumerate(raw):
        plot_id = f"SITE-{idx + 1:04d}"
        cx, cy = item["cx"], item["cy"]
        # Nearest road features by centroid distance, then exact corner test.
        per_group = np.full(len(road_groups), np.inf)
        if road_dists.shape[1]:
            seg_min = road_dists[idx]
            for gi in range(len(road_groups)):
                mask = seg_owner == gi
                if mask.any():
                    per_group[gi] = float(seg_min[mask].min())
        order = np.argsort(per_group, kind="stable")
        nearest_gi = int(order[0]) if len(order) else -1
        road_class = road_groups[nearest_gi]["class"] if nearest_gi >= 0 else ""
        road_width = float(widths[f"{road_class}_m"]) if road_class in ("major", "local") else math.nan
        near_count = 0
        for gi in order[:8]:
            if not math.isfinite(float(per_group[gi])):
                continue
            dist = _polygon_distance_to_segments(item["rings"], road_groups[int(gi)]["segments"])
            if dist <= corner_tol:
                near_count += 1
        corner = near_count >= 2
        dist_river = float(river_dists[idx].min()) if river_dists.shape[1] else math.nan
        dist_services = float(math.hypot(cx - service_xy[0], cy - service_xy[1]))
        dist_open = float(math.hypot(cx - study_centroid_utm[0], cy - study_centroid_utm[1]))
        khusibu = any(point_in_ring((cx, cy), ring) for ring in study_rings)
        block_id = f"B{int((cx - min_cx) // block_size)}_{int((cy - min_cy) // block_size)}"
        lon, lat = _INVERSE.transform(cx, cy)
        log_ref = (
            float(coefs["const"]["coef"])
            + float(coefs["road_width_m"]["coef"]) * road_width
            + float(coefs["corner"]["coef"]) * (1.0 if corner else 0.0)
            + float(coefs["log_area_m2"]["coef"]) * math.log(item["area_m2"])
            + float(coefs["compactness"]["coef"]) * item["compactness"]
            + float(coefs["dist_river_m"]["coef"]) * dist_river
        )
        ref_price = math.exp(log_ref)
        rows.append({
            "plot_id": plot_id,
            "khusibu": "yes" if khusibu else "no",
            "block_id": block_id,
            "area_m2": round(item["area_m2"], 2),
            "compactness": round(item["compactness"], 6),
            "road_width_m": road_width,
            "road_class": road_class,
            "road_width_source": (
                f"nearest {road_class} road to centroid; width ASSUMPTION "
                f"({road_class} class, config/khusibu_site.json)"
            ),
            "corner": "yes" if corner else "no",
            "corner_source": f">=2 road features within {corner_tol:g} m of footprint (exact, top-8 nearest)",
            "dist_river_m": round(dist_river, 2) if math.isfinite(dist_river) else math.nan,
            "dist_river_source": "centroid to river_along_khusibun line (EPSG:32645)",
            "dist_services_m": round(dist_services, 2),
            "dist_services_source": "centroid to Khusibu (approximate) marker point - demonstration proxy, config/khusibu_site.json",
            "dist_open_space_m": round(dist_open, 2),
            "dist_open_space_source": "centroid to study-boundary centroid site point - demonstration proxy, config/khusibu_site.json",
            "sun_hours": math.nan,
            "sun_hours_source": "missing - no building heights supplied; never guessed",
            "centroid_lon": round(float(lon), 7),
            "centroid_lat": round(float(lat), 7),
            "centroid_x_utm": round(cx, 2),
            "centroid_y_utm": round(cy, 2),
            "ref_price_npr_m2": round(ref_price, 2),
            "ref_price_source": "exp(hedonic priors from synthetic fit; config/khusibu_site.json) - SYNTHETIC",
        })
        plot_features.append({
            "type": "Feature",
            "geometry": item["geometry"],
            "properties": {
                "plot_id": plot_id,
                "khusibu": "yes" if khusibu else "no",
                "block_id": block_id,
                "area_m2": round(item["area_m2"], 1),
                "road_width_m": road_width,
                "corner": "yes" if corner else "no",
                "dist_river_m": round(dist_river, 1) if math.isfinite(dist_river) else None,
                "ref_price_npr_m2": round(ref_price, 0),
            },
        })

    features = pd.DataFrame(rows)
    context_features: list[dict[str, Any]] = []
    for label, feats in (
        ("pooling_boundary", pooling),
        ("study_boundary", study),
        ("major_roads", major_roads),
        ("local_roads", local_roads),
        ("river", river_feats),
    ):
        for feat in feats:
            context_features.append({
                "type": "Feature",
                "geometry": feat["geometry"],
                "properties": {"layer": label},
            })
    for feat in context_buildings:
        context_features.append({
            "type": "Feature",
            "geometry": feat["geometry"],
            "properties": {"layer": "surroundings"},
        })
    for feat in context_roads:
        context_features.append({
            "type": "Feature",
            "geometry": feat["geometry"],
            "properties": {"layer": "surrounding_roads"},
        })

    refs = features["ref_price_npr_m2"]
    manifest = {
        "label": "SYNTHETIC",
        "warning": (
            "Site plots are actual building footprints used as plot proxies "
            "inside the provisional Nayabazar pooling boundary. All prices "
            "are synthetic hedonic priors. Not surveyed plots, not observed "
            "transactions, not Khusibu findings."
        ),
        "inputs": {
            **{
                name: {
                    "source": INPUTS[name],
                    "features": len(load_features(src_dir / name)),
                }
                for name in INPUTS
            },
            **{
                name: {
                    "source": CONTEXT_INPUTS[name],
                    "features": context_counts.get(name, 0),
                    "included_within_buffer": context_included.get(name, 0),
                }
                for name in CONTEXT_INPUTS
                if (src_dir / name).is_file()
            },
        },
        "counts": {
            "buildings_in_source": len(buildings),
            "plots_kept": int(len(features)),
            "plots_skipped_zero_area": int(skipped),
            "khusibu_plots": int((features["khusibu"] == "yes").sum()),
            "context_buildings_included": len(context_buildings),
            "context_roads_included": len(context_roads),
            "context_buffer_m": CONTEXT_BUFFER_M,
        },
        "reference_price_npr_m2": {
            "min": round(float(refs.min()), 0),
            "median": round(float(refs.median()), 0),
            "max": round(float(refs.max()), 0),
        },
        "site_points": {
            "open_space_site_lonlat": [round(open_space_site[0], 7), round(open_space_site[1], 7)],
            "open_space_site_source": "centroid of provisional Khusibu study boundary (demonstration site point)",
            "service_point_lonlat": [service_lonlat[0], service_lonlat[1]],
            "service_point_source": config["service_point"]["source"],
        },
        "assumptions": {
            "road_widths": config["road_width_assumptions"],
            "hedonic": coefs,
            "distances": "centroid distances in EPSG:32645; corner uses exact polygon distance to the eight nearest road features",
            "block_size_m": block_size,
            "corner_tolerance_m": corner_tol,
        },
    }
    return {
        "features": features,
        "manifest": manifest,
        "plots_geojson": {"type": "FeatureCollection", "features": plot_features},
        "context_geojson": {"type": "FeatureCollection", "features": context_features},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Khusibu site dataset (SYNTHETIC prices).")
    parser.add_argument("--src", type=Path, required=True, help="directory of converted source GeoJSONs")
    parser.add_argument("--config", type=Path, default=Path("config/khusibu_site.json"))
    parser.add_argument("--out", type=Path, default=Path("data/khusibu/site"))
    parser.add_argument("--web-out", type=Path, default=Path("website/static/media/khusibu/site"))
    args = parser.parse_args(argv)

    config = json.loads(args.config.read_text(encoding="utf-8"))
    built = build_site(args.src, config)
    for out_dir in (args.out, args.web_out):
        out_dir.mkdir(parents=True, exist_ok=True)
    (args.out / "site_plots.geojson").write_text(
        json.dumps(built["plots_geojson"], separators=(",", ":")), encoding="utf-8")
    (args.out / "site_features.csv").write_text(
        built["features"].to_csv(index=False), encoding="utf-8")
    (args.out / "manifest.json").write_text(
        json.dumps(built["manifest"], indent=2, sort_keys=True), encoding="utf-8")
    (args.web_out / "site-plots.geojson").write_text(
        json.dumps(built["plots_geojson"], separators=(",", ":")), encoding="utf-8")
    (args.web_out / "site-context.geojson").write_text(
        json.dumps(built["context_geojson"], separators=(",", ":")), encoding="utf-8")
    # Web copy drops the verbose per-row source strings (kept in the
    # analysis copy and the manifest); the server only needs the numbers.
    web_cols = [c for c in built["features"].columns if not c.endswith("_source")]
    (args.web_out / "site-features.csv").write_text(
        built["features"][web_cols].to_csv(index=False), encoding="utf-8")
    (args.web_out / "manifest.json").write_text(
        json.dumps(built["manifest"], indent=2, sort_keys=True), encoding="utf-8")
    counts = built["manifest"]["counts"]
    print(
        f"SYNTHETIC site built: {counts['plots_kept']} plots "
        f"({counts['khusibu_plots']} Khusibu) -> {args.out} and {args.web_out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
