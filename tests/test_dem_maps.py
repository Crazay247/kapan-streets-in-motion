"""DEM map rendering tests - hillshade values derived by hand.

Light: azimuth 315 deg (from north, clockwise), altitude 45 deg, so the
sun vector is (-0.5, +0.5, 0.7071) in (east, north, up) components.
Flat ground (normal (0,0,1)) shades cos(45) = 0.7071. A plane rising to
the east at 45 deg has normal (-1,0,1)/sqrt(2) and shades
0.354 + 0.500 = 0.854. A plane rising to the north shades 0.146.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "kapan_build_dem_maps_test", REPO_ROOT / "scripts" / "build_dem_maps.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_hillshade_flat_ground():
    bm = _load_module()
    shade = bm.hillshade(np.full((5, 5), 100.0), spacing_m=30.0)
    assert shade.shape == (5, 5)
    assert shade[2, 2] == pytest.approx(0.7071, abs=1e-3)


def test_hillshade_east_and_north_ramps():
    bm = _load_module()
    east = np.tile(np.arange(5, dtype=float) * 30.0, (5, 1))  # dz/dx = 1
    assert bm.hillshade(east, spacing_m=30.0)[2, 2] == pytest.approx(0.8536, abs=1e-3)
    north = np.tile((np.arange(5, dtype=float) * 30.0)[:, None], (1, 5))  # dz/dy = 1
    assert bm.hillshade(north, spacing_m=30.0)[2, 2] == pytest.approx(0.1464, abs=1e-3)


def test_grid_loading_shape_and_range(tmp_path):
    bm = _load_module()
    arrays = bm.load_grid(REPO_ROOT / "website" / "static" / "data" / "elevation_grid.json")
    arr = arrays["values"]
    assert arr.shape == (arrays["ny"], arrays["nx"])
    assert arrays["spacing_m"] == 90
    assert float(arr.min()) >= 1300.0 and float(arr.max()) <= 1400.0
