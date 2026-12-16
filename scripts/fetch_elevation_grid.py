"""Fetch a coarse SRTM elevation grid for the Kapan 3D viewer contours.

Samples SRTM elevations from the free OpenTopoData API
(https://api.opentopodata.org/v1/<dataset>) on a regular UTM grid covering
the modelled neighbourhood (bounds from data/processed/kapan_nodes.csv plus
a margin), and writes website/static/data/elevation_grid.json. The grid is
committed so website/build_3d_data.py stays offline/reproducible;
re-running this script refreshes it (source + date are recorded inside).

Defaults reproduce the original 90 m SRTM grid. For the finer DEM maps:
``--dataset srtm30m --spacing 30 --out website/static/data/elevation_grid_30m.json``.
Neither grid is lane-level slope: 30 m postings still exceed Kapan lane
widths, and the model refuses coarse grids as gradient input regardless.

Run from the project root::

    uv run python scripts/fetch_elevation_grid.py
    uv run python scripts/fetch_elevation_grid.py --dataset srtm30m --spacing 30 --out website/static/data/elevation_grid_30m.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from pyproj import Transformer

PROJECT = Path(__file__).resolve().parents[1]
NODES_CSV = PROJECT / "data" / "processed" / "kapan_nodes.csv"
OUT_PATH = PROJECT / "website" / "static" / "data" / "elevation_grid.json"
API_BASE = "https://api.opentopodata.org/v1"
SPACING_M = 90
MARGIN_M = 270
BATCH = 100


def fetch_batch(locations: list[tuple[float, float]], api_url: str) -> list[float | None]:
    query = urllib.parse.urlencode(
        {"locations": "|".join(f"{lat:.6f},{lon:.6f}" for lat, lon in locations)}
    )
    url = f"{api_url}?{query}"
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "kapan-abm-docs/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return [
                float(r["elevation"]) if r.get("elevation") is not None else None
                for r in data["results"]
            ]
        except Exception as exc:  # retry transient API/network failures
            last_exc = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"OpenTopoData request failed after 3 attempts: {last_exc}")


def fill_missing(values: list[float | None], nx: int, ny: int) -> tuple[list[float], int]:
    """Fill null cells from the nearest valid neighbour (iterative dilation)."""
    grid = list(values)
    filled = 0
    for _ in range(nx + ny):
        updates: dict[int, float] = {}
        for y in range(ny):
            for x in range(nx):
                idx = y * nx + x
                if grid[idx] is not None:
                    continue
                neighbours = [
                    grid[yy * nx + xx]
                    for xx, yy in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))
                    if 0 <= xx < nx and 0 <= yy < ny and grid[yy * nx + xx] is not None
                ]
                if neighbours:
                    updates[idx] = sum(neighbours) / len(neighbours)
        if not updates:
            break
        for idx, val in updates.items():
            grid[idx] = val
            filled += 1
    if any(v is None for v in grid):
        raise RuntimeError("Elevation grid still has null cells after filling")
    return [float(v) for v in grid], filled


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch an OpenTopoData elevation grid over the study extent.")
    parser.add_argument("--dataset", default="srtm90m", help="OpenTopoData dataset (srtm90m, srtm30m, aster30m, ...)")
    parser.add_argument("--spacing", type=int, default=SPACING_M, help="grid spacing in metres")
    parser.add_argument("--margin", type=int, default=MARGIN_M)
    parser.add_argument("--out", type=Path, default=OUT_PATH)
    args = parser.parse_args()
    spacing = int(args.spacing)
    api_url = f"{API_BASE}/{args.dataset}"
    with NODES_CSV.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    xs = [float(r["x"]) for r in rows]
    ys = [float(r["y"]) for r in rows]
    min_x, max_x = min(xs) - args.margin, max(xs) + args.margin
    min_y, max_y = min(ys) - args.margin, max(ys) + args.margin
    nx = int((max_x - min_x) / spacing) + 1
    ny = int((max_y - min_y) / spacing) + 1
    origin_x, origin_y = min_x, min_y

    to_latlon = Transformer.from_crs("EPSG:32645", "EPSG:4326", always_xy=True)
    points: list[tuple[float, float]] = []
    for iy in range(ny):  # south -> north rows
        for ix in range(nx):
            lon, lat = to_latlon.transform(origin_x + ix * spacing, origin_y + iy * spacing)
            points.append((lat, lon))
    print(f"Grid {nx}x{ny} = {len(points)} points ({args.dataset} @ {spacing} m)")
    print(f"Dataset: {api_url}")

    values: list[float | None] = []
    for start in range(0, len(points), BATCH):
        batch = points[start:start + BATCH]
        values.extend(fetch_batch(batch, api_url))
        print(f"  fetched {min(start + BATCH, len(points))}/{len(points)}")
    values, filled = fill_missing(values, nx, ny)

    payload = {
        "dataset": f"{args.dataset} via OpenTopoData ({api_url})",
        "source_url": api_url,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "crs": "EPSG:32645 (UTM 45N, metres)",
        "spacing_m": spacing,
        "origin_x": round(origin_x, 1),
        "origin_y": round(origin_y, 1),
        "nx": nx,
        "ny": ny,
        "values": [round(v, 1) for v in values],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {args.out} ({args.out.stat().st_size} bytes)")
    print(f"Elevation min {min(values):.1f} max {max(values):.1f} (nulls filled: {filled})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
