"""Render DEM maps (elevation + hillshade) from a committed elevation grid.

Inputs are the OpenTopoData grids fetched by ``scripts/fetch_elevation_grid.py``
(90 m default; 30 m generated with ``--dataset srtm30m --spacing 30``).
Outputs are labelled PNGs in ``website/static/data/`` for the website/docs:

    dem-elevation.png    tinted elevation with 10 m contours
    dem-hillshade.png    hillshade (azimuth 315 deg, altitude 45 deg)

Honesty, baked into every figure's caption: these grids are diagrammatic
relief. SRTM postings (even 30 m) are coarser than Kapan's lanes and are
never used as lane-level slope in the model — that needs a supplied ≤5 m
DEM through ``scripts/build_terrain.py``. The maps show where the
neighbourhood sits in the terrain (Dhobi Khola dip to the west, rising
ground north/east), nothing more.

Usage::

    uv run python scripts/build_dem_maps.py [--grid <grid.json>] [--out-dir website/static/data]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
STATIC_DATA = REPO_ROOT / "website" / "static" / "data"
DEFAULT_GRIDS = [STATIC_DATA / "elevation_grid_30m.json", STATIC_DATA / "elevation_grid.json"]

_CAPTION = "Demonstration model — priors, not measured behaviour."


def load_grid(path: Path) -> dict:
    """Load a fetch_elevation_grid payload into a 2-D array (row 0 = south)."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    values = np.asarray(payload["values"], dtype=float).reshape(
        int(payload["ny"]), int(payload["nx"])
    )
    return {
        "values": values,
        "nx": int(payload["nx"]),
        "ny": int(payload["ny"]),
        "spacing_m": float(payload["spacing_m"]),
        "origin_x": float(payload["origin_x"]),
        "origin_y": float(payload["origin_y"]),
        "dataset": str(payload.get("dataset", "unknown")),
    }


def hillshade(values: np.ndarray, *, spacing_m: float, azimuth_deg: float = 315.0,
              altitude_deg: float = 45.0) -> np.ndarray:
    """Standard 3-D hillshade of a grid whose rows run south -> north.

    Array axis 0 is +y (north), axis 1 is +x (east). The surface normal is
    ``(-dz/dx, -dz/dy, 1)`` normalised; the sun vector for azimuth (from
    north, clockwise) and altitude a is
    ``(cos a * sin az, cos a * cos az, sin a)``.
    """
    dz_dy, dz_dx = np.gradient(values, spacing_m, spacing_m)
    normal_x = -dz_dx
    normal_y = -dz_dy
    length = np.sqrt(normal_x ** 2 + normal_y ** 2 + 1.0)
    az = math.radians(azimuth_deg)
    alt = math.radians(altitude_deg)
    sun_x = math.cos(alt) * math.sin(az)
    sun_y = math.cos(alt) * math.cos(az)
    sun_z = math.sin(alt)
    shade = (normal_x * sun_x + normal_y * sun_y + sun_z) / length
    return np.clip(shade, 0.0, 1.0)


def _decorate(ax, grid: dict, title: str) -> None:
    spacing = grid["spacing_m"]
    min_x = grid["origin_x"]
    min_y = grid["origin_y"]
    max_x = min_x + (grid["nx"] - 1) * spacing
    max_y = min_y + (grid["ny"] - 1) * spacing
    ax.set_title(title, fontsize=13, fontweight="bold", loc="left")
    ax.set_xlabel("UTM 45N eastings (m)")
    ax.set_ylabel("UTM 45N northings (m)")
    ax.ticklabel_format(useOffset=False, style="plain")
    # North arrow.
    ax.annotate("", xy=(0.965, 0.94), xytext=(0.965, 0.855),
                xycoords="axes fraction", textcoords="axes fraction",
                arrowprops={"arrowstyle": "-|>", "lw": 1.6, "color": "black"})
    ax.text(0.965, 0.955, "N", transform=ax.transAxes, ha="center", va="bottom",
            fontsize=11, fontweight="bold")
    # 500 m scale bar in data coordinates.
    y_bar = min_y + 0.03 * (max_y - min_y)
    ax.plot([min_x + 40, min_x + 540], [y_bar, y_bar], color="black", lw=3,
            solid_capstyle="butt")
    ax.text(min_x + 290, y_bar + 0.012 * (max_y - min_y), "500 m",
            ha="center", va="bottom", fontsize=10,
            bbox={"facecolor": "white", "alpha": 0.75, "edgecolor": "none", "pad": 1.5})


def render_maps(grid: dict, out_dir: Path) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    values = grid["values"]
    spacing = grid["spacing_m"]
    extent = [
        grid["origin_x"], grid["origin_x"] + (grid["nx"] - 1) * spacing,
        grid["origin_y"], grid["origin_y"] + (grid["ny"] - 1) * spacing,
    ]
    source_line = (
        f"{grid['dataset'].split(' (')[0]} · {spacing:g} m postings · "
        "diagrammatic relief — not lane-level slope"
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    fig, ax = plt.subplots(figsize=(10, 8))
    image = ax.imshow(values, extent=extent, origin="lower", cmap="terrain",
                      interpolation="bilinear", aspect="equal")
    levels = np.arange(math.ceil(values.min() / 10) * 10, values.max(), 10)
    if len(levels):
        ax.contour(values, extent=extent, origin="lower", levels=levels,
                   colors="black", linewidths=0.35, alpha=0.45)
    _decorate(ax, grid, "Kapan — elevation (SRTM via OpenTopoData)")
    fig.colorbar(image, ax=ax, label="Elevation (m)", shrink=0.85)
    fig.text(0.01, 0.028, source_line, fontsize=9)
    fig.text(0.01, 0.005, _CAPTION, fontsize=9)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    elevation_path = out_dir / "dem-elevation.png"
    fig.savefig(elevation_path, dpi=150)
    plt.close(fig)
    written.append(elevation_path)

    shade = hillshade(values, spacing_m=spacing)
    fig, ax = plt.subplots(figsize=(10, 8))
    ax.imshow(shade, extent=extent, origin="lower", cmap="gray_r",
              interpolation="bilinear", aspect="equal", vmin=0, vmax=1)
    if len(levels):
        ax.contour(values, extent=extent, origin="lower", levels=levels,
                   colors="white", linewidths=0.35, alpha=0.4)
    _decorate(ax, grid, "Kapan — relief hillshade (azimuth 315°, altitude 45°)")
    fig.text(0.01, 0.028, source_line, fontsize=9)
    fig.text(0.01, 0.005, _CAPTION, fontsize=9)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    hillshade_path = out_dir / "dem-hillshade.png"
    fig.savefig(hillshade_path, dpi=150)
    plt.close(fig)
    written.append(hillshade_path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render DEM elevation/hillshade maps.")
    parser.add_argument("--grid", type=Path, default=None,
                        help="elevation grid JSON (default: 30 m grid if present, else 90 m)")
    parser.add_argument("--out-dir", type=Path, default=STATIC_DATA)
    args = parser.parse_args(argv)

    grid_path = args.grid
    if grid_path is None:
        grid_path = next((p for p in DEFAULT_GRIDS if p.exists()), DEFAULT_GRIDS[-1])
    if not grid_path.exists():
        raise SystemExit(f"Elevation grid not found: {grid_path} (run scripts/fetch_elevation_grid.py first)")
    grid = load_grid(grid_path)
    for path in render_maps(grid, args.out_dir):
        print(f"wrote {path} ({path.stat().st_size / 1024:.0f} KB) from {grid_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
