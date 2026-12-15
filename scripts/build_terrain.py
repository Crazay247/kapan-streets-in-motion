"""Build lane-level terrain attributes from a DEM - the only sanctioned path.

Usage::

    uv sync --extra terrain
    uv run python scripts/build_terrain.py --dem data/raw/dem/kapan_5m.tif

The author places a DEM GeoTIFF (target 5 m or finer: rasterised survey
contours or a drone DSM/DTM) in ``data/raw/dem/`` (git-ignored, registered in
``data/README.md``). This script samples it along every edge of
``data/processed/kapan_block.csv`` and writes::

    data/processed/kapan_block_terrain.csv   network + terrain columns
    website/static/data/heightmap.json       compact viewer heightmap (<2 MB)

Per edge (stored direction = CSV ``u -> v``): ``elev_u``, ``elev_v``,
``slope_pct`` (mean absolute gradient along the sampled profile),
``ascent_m``, ``descent_m``, ``elev_source``, ``dem_resolution_m``.
Endpoint elevations come from the profile samples themselves, so
``elev_v - elev_u == ascent_m - descent_m`` telescopes exactly.

Honest fallbacks, by design:

* **No DEM, no flag** - the script refuses and lists what to supply. It
  never invents elevations.
* **``--srtm-fallback``** - tags every value ``elev_source="srtm90m"`` and
  ``dem_resolution_m=90``. The model then *refuses* those values as
  lane-level slope (see ``KapanModel``): 90 m postings are coarser than
  most Kapan lanes and are fit only for the diagrammatic contours.
* A DEM coarser than 50 m is written but warned about for the same reason.

Rasterio is needed only here (the ``terrain`` extra); the pure profile
helpers below import without it so their tests run everywhere.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Callable, Iterable, Sequence

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_NETWORK = REPO_ROOT / "data" / "processed" / "kapan_block.csv"
DEFAULT_OUT = REPO_ROOT / "data" / "processed" / "kapan_block_terrain.csv"
DEFAULT_HEIGHTMAP = REPO_ROOT / "website" / "static" / "data" / "heightmap.json"
DEFAULT_SRTM_GRID = REPO_ROOT / "website" / "static" / "data" / "elevation_grid.json"
DEM_DIR = REPO_ROOT / "data" / "raw" / "dem"
TARGET_CRS = "EPSG:32645"


# ---------------------------------------------------------------------------
# Pure profile arithmetic (tested without rasterio)
# ---------------------------------------------------------------------------
def profile_stats(elevations: Sequence[float]) -> dict[str, float]:
    """Cumulative ascent/descent of a sampled elevation profile."""
    ascent = 0.0
    descent = 0.0
    for a, b in zip(elevations, elevations[1:]):
        diff = float(b) - float(a)
        if diff > 0:
            ascent += diff
        else:
            descent -= diff
    first = float(elevations[0]) if elevations else 0.0
    last = float(elevations[-1]) if elevations else 0.0
    return {
        "ascent_m": round(ascent, 3),
        "descent_m": round(descent, 3),
        "net_m": round(last - first, 3),
        "variation_m": round(ascent + descent, 3),
    }


def mean_slope_pct(elevations: Sequence[float], length_m: float) -> float:
    """Mean absolute gradient (%) = total variation / length × 100."""
    if length_m <= 0:
        raise ValueError(f"length_m must be positive, got {length_m}.")
    return round(profile_stats(elevations)["variation_m"] / float(length_m) * 100.0, 3)


def sample_profile(
    points: Sequence[tuple[float, float]],
    sampler: Callable[[float, float], float],
    *,
    spacing_m: float = 5.0,
) -> tuple[list[tuple[float, float]], list[float]]:
    """Sample ``sampler`` along a polyline every ``spacing_m``, ends included."""
    if spacing_m <= 0:
        raise ValueError(f"spacing_m must be positive, got {spacing_m}.")
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) < 2:
        raise ValueError("A profile needs at least two points.")
    # Cumulative arclength breakpoints: regular spacing plus the final point.
    targets: list[float] = [0.0]
    total = 0.0
    segment_starts: list[float] = [0.0]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        total += math.hypot(x1 - x0, y1 - y0)
        segment_starts.append(total)
    step = float(spacing_m)
    t = step
    while t < total - 1e-9:
        targets.append(t)
        t += step
    targets.append(total)

    sampled: list[tuple[float, float]] = []
    seg = 0
    for target in targets:
        while seg < len(segment_starts) - 2 and segment_starts[seg + 1] < target:
            seg += 1
        x0, y0 = pts[seg]
        x1, y1 = pts[seg + 1]
        seg_len = segment_starts[seg + 1] - segment_starts[seg]
        frac = 0.0 if seg_len <= 0 else (target - segment_starts[seg]) / seg_len
        sampled.append((x0 + frac * (x1 - x0), y0 + frac * (y1 - y0)))
    return sampled, [float(sampler(x, y)) for x, y in sampled]


def build_heightmap(
    *,
    sampler: Callable[[float, float], float],
    bounds: tuple[float, float, float, float],
    spacing_m: float,
    source: str,
    resolution_m: float,
) -> dict:
    """Regular elevation grid over ``bounds`` = (min_x, max_x, min_y, max_y).

    Row 0 is the southernmost row (``min_y``); the viewer reads it that way.
    """
    min_x, max_x, min_y, max_y = (float(v) for v in bounds)
    cols = int(math.floor((max_x - min_x) / spacing_m)) + 1
    rows = int(math.floor((max_y - min_y) / spacing_m)) + 1
    values = [
        [round(float(sampler(min_x + c * spacing_m, min_y + r * spacing_m)), 1)
         for c in range(cols)]
        for r in range(rows)
    ]
    return {
        "source": source,
        "resolution_m": float(resolution_m),
        "crs": TARGET_CRS,
        "origin": [round(min_x, 1), round(min_y, 1)],
        "spacing_m": float(spacing_m),
        "cols": cols,
        "rows": rows,
        "values": values,
    }


# ---------------------------------------------------------------------------
# DEM sampling (rasterio, lazy)
# ---------------------------------------------------------------------------
class DemSampler:
    """Bilinear sampler over a DEM GeoTIFF, expected in/near EPSG:32645."""

    def __init__(self, path: Path) -> None:
        try:
            import numpy as np
            import rasterio
            from rasterio.warp import transform as warp_transform
        except ImportError as exc:  # pragma: no cover - environment dependent
            raise SystemExit(
                "rasterio is required for DEM sampling. Run: uv sync --extra terrain"
            ) from exc
        self._np = np
        self._warp_transform = warp_transform
        self.path = Path(path)
        self.dataset = rasterio.open(self.path)
        band = self.dataset.read(1).astype(float)
        self._nodata = self.dataset.nodata
        if self._nodata is not None:
            band[band == self._nodata] = np.nan
        self._band = band
        res_x, res_y = self.dataset.res
        self.resolution_m = float(abs(res_x) + abs(res_y)) / 2.0
        self.crs = self.dataset.crs

    def close(self) -> None:
        self.dataset.close()

    def __call__(self, x: float, y: float) -> float:
        xs, ys = [float(x)], [float(y)]
        if self.crs is not None and str(self.crs) != TARGET_CRS:
            xs, ys = self._warp_transform([TARGET_CRS], [self.crs], xs, ys)
        # Fractional pixel coordinates (pixel centres at integers + 0.5).
        inv = ~self.dataset.transform
        col_f, row_f = inv * (xs[0], ys[0])
        col = col_f - 0.5
        row = row_f - 0.5
        band = self._band
        n_rows, n_cols = band.shape
        c0 = int(math.floor(col)); r0 = int(math.floor(row))
        fc = col - c0; fr = row - r0
        total = 0.0
        weight_sum = 0.0
        for r, wr in ((r0, 1.0 - fr), (r0 + 1, fr)):
            for c, wc in ((c0, 1.0 - fc), (c0 + 1, fc)):
                if 0 <= r < n_rows and 0 <= c < n_cols:
                    value = band[r, c]
                    w = wr * wc
                    if w > 0 and not math.isnan(value):
                        total += float(value) * w
                        weight_sum += w
        if weight_sum <= 0:
            raise ValueError(
                f"Point ({x}, {y}) falls outside DEM {self.path.name} or on nodata."
            )
        return total / weight_sum


class SrtmGridSampler:
    """Bilinear sampler over the committed SRTM 90 m grid (fallback only)."""

    def __init__(self, grid_path: Path = DEFAULT_SRTM_GRID) -> None:
        grid = json.loads(Path(grid_path).read_text(encoding="utf-8"))
        self.origin_x = float(grid["origin_x"])
        self.origin_y = float(grid["origin_y"])
        self.spacing = float(grid["spacing_m"])
        self.nx = int(grid["nx"]); self.ny = int(grid["ny"])
        # Row-major from the south-west origin, x fastest (fetch script order).
        self.values = [float(v) for v in grid["values"]]

    def __call__(self, x: float, y: float) -> float:
        fx = (float(x) - self.origin_x) / self.spacing
        fy = (float(y) - self.origin_y) / self.spacing
        fx = min(max(fx, 0.0), self.nx - 1.0)
        fy = min(max(fy, 0.0), self.ny - 1.0)
        c0 = int(math.floor(fx)); r0 = int(math.floor(fy))
        c1 = min(c0 + 1, self.nx - 1); r1 = min(r0 + 1, self.ny - 1)
        fc = fx - c0; fr = fy - r0
        v00 = self.values[r0 * self.nx + c0]; v10 = self.values[r0 * self.nx + c1]
        v01 = self.values[r1 * self.nx + c0]; v11 = self.values[r1 * self.nx + c1]
        return (
            v00 * (1 - fc) * (1 - fr) + v10 * fc * (1 - fr)
            + v01 * (1 - fc) * fr + v11 * fc * fr
        )


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------
def _geometry_points(row) -> list[tuple[float, float]]:
    u = (float(row["u_x"]), float(row["u_y"]))
    v = (float(row["v_x"]), float(row["v_y"]))
    raw = row.get("geometry")
    if isinstance(raw, str) and raw.strip():
        points = []
        for chunk in raw.split(";"):
            parts = chunk.split()
            if len(parts) == 2:
                points.append((float(parts[0]), float(parts[1])))
        if len(points) >= 2:
            return [u, *points[1:-1], v]
    return [u, v]


def build_terrain_table(
    network_csv: Path,
    sampler: Callable[[float, float], float],
    *,
    spacing_m: float = 5.0,
    elev_source: str = "dem:unknown",
    resolution_m: float | None = None,
) -> pd.DataFrame:
    """Enrich the network CSV with terrain columns sampled from ``sampler``."""
    table = pd.read_csv(network_csv)
    required = {"u", "v", "length_m", "u_x", "u_y", "v_x", "v_y"}
    missing = required - set(table.columns)
    if missing:
        raise ValueError(f"{network_csv.name} is missing columns: {sorted(missing)}")

    elev_u, elev_v, slope, ascent, descent = [], [], [], [], []
    for _idx, row in table.iterrows():
        points = _geometry_points(row)
        sampled, elevations = sample_profile(points, sampler, spacing_m=spacing_m)
        stats = profile_stats(elevations)
        path_length = sum(
            math.hypot(x1 - x0, y1 - y0)
            for (x0, y0), (x1, y1) in zip(sampled, sampled[1:])
        )
        elev_u.append(round(elevations[0], 3))
        elev_v.append(round(elevations[-1], 3))
        ascent.append(stats["ascent_m"])
        descent.append(stats["descent_m"])
        slope.append(mean_slope_pct(elevations, path_length if path_length > 0 else float(row["length_m"])))

    out = table.copy()
    out["elev_u"] = elev_u
    out["elev_v"] = elev_v
    out["slope_pct"] = slope
    out["ascent_m"] = ascent
    out["descent_m"] = descent
    out["elev_source"] = elev_source
    out["dem_resolution_m"] = resolution_m
    return out


def network_bounds(table: pd.DataFrame) -> tuple[float, float, float, float]:
    xs = pd.concat([table["u_x"], table["v_x"]])
    ys = pd.concat([table["u_y"], table["v_y"]])
    return float(xs.min()), float(xs.max()), float(ys.min()), float(ys.max())


def find_dem(explicit: Path | None) -> Path:
    """Locate the DEM: explicit path, else the single raster in data/raw/dem/."""
    if explicit is not None:
        if not Path(explicit).exists():
            raise SystemExit(f"DEM not found: {explicit}")
        return Path(explicit)
    candidates = sorted(
        p for p in DEM_DIR.glob("*") if p.suffix.lower() in {".tif", ".tiff", ".vrt"}
    ) if DEM_DIR.exists() else []
    if len(candidates) == 1:
        return candidates[0]
    raise SystemExit(
        "No DEM supplied. Place a 5 m (or finer) DEM GeoTIFF in data/raw/dem/ "
        f"(found {len(candidates)} raster(s) there), or re-run with --dem <path>, "
        "or --srtm-fallback to write SRTM-tagged diagrammatic values the model refuses."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sample a DEM into lane-level terrain attributes.")
    parser.add_argument("--dem", type=Path, default=None, help="DEM GeoTIFF (EPSG:32645 preferred)")
    parser.add_argument("--network", type=Path, default=DEFAULT_NETWORK)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--heightmap", type=Path, default=DEFAULT_HEIGHTMAP)
    parser.add_argument("--spacing", type=float, default=5.0, help="profile sampling spacing (m)")
    parser.add_argument("--heightmap-spacing", type=float, default=10.0)
    parser.add_argument("--srtm-fallback", action="store_true",
                        help="use the committed SRTM 90 m grid, tagged srtm90m (model refuses it)")
    args = parser.parse_args(argv)

    sampler: Callable[[float, float], float]
    close: Callable[[], None] = lambda: None
    if args.srtm_fallback:
        sampler = SrtmGridSampler()
        elev_source, resolution = "srtm90m", 90.0
        print("WARNING: SRTM 90 m fallback - values are diagrammatic and the model "
              "will refuse them as lane-level slope.")
    else:
        dem_path = find_dem(args.dem)
        dem = DemSampler(dem_path)
        sampler, close = dem, dem.close
        elev_source, resolution = f"dem:{dem_path.name}", dem.resolution_m
        if resolution >= 50.0:
            print(f"WARNING: DEM resolution {resolution:g} m is coarse; the model "
                  "refuses postings >= 50 m as lane-level slope.")

    try:
        table = build_terrain_table(
            args.network, sampler, spacing_m=args.spacing,
            elev_source=elev_source, resolution_m=resolution,
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        table.to_csv(args.out, index=False)

        heightmap = build_heightmap(
            sampler=sampler,
            bounds=network_bounds(table),
            spacing_m=args.heightmap_spacing,
            source=elev_source,
            resolution_m=resolution,
        )
        args.heightmap.parent.mkdir(parents=True, exist_ok=True)
        args.heightmap.write_text(json.dumps(heightmap), encoding="utf-8")
    finally:
        close()

    size_kb = args.heightmap.stat().st_size / 1024.0
    print(f"wrote {args.out} ({len(table)} segments, source={elev_source})")
    print(f"wrote {args.heightmap} ({size_kb:.0f} KB, "
          f"{heightmap['cols']}x{heightmap['rows']} at {args.heightmap_spacing:g} m)")
    if size_kb > 2048:
        print("WARNING: heightmap exceeds 2 MB - increase --heightmap-spacing.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
