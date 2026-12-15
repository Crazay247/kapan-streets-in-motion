"""Unit tests for the pure builders in website/build_3d_data.py.

The ogr2ogr/QGIS export steps are exercised by running the script itself;
these tests pin the GeoJSON-shaping logic (river simplification/filtering,
contour extraction from an elevation grid) without QGIS or network.
"""

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_build_3d_data():
    spec = importlib.util.spec_from_file_location(
        "kapan_build_3d_data", REPO_ROOT / "website" / "build_3d_data.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_build_river_simplifies_and_filters():
    module = load_build_3d_data()
    source = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"waterway": "river", "name": "Dhobi Khola"},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[0, 0], [10, 0], [20, 0], [30, 0], [30, 10]],
                },
            },
            {
                "type": "Feature",
                "properties": {"waterway": "stream", "name": "Tiny"},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[0, 20], [5, 20]],
                },
            },
        ],
    }
    features = module.build_river(source)
    assert len(features) == 1
    props = features[0]["properties"]
    assert props["kind"] == "river"
    assert props["name"] == "Dhobi Khola"
    assert props["length_m"] == 40
    assert features[0]["geometry"]["coordinates"] == [[0.0, 0.0], [30.0, 0.0], [30.0, 10.0]]


def test_build_bridges_filters_tagged_ways():
    module = load_build_3d_data()
    source = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"bridge": "yes", "highway": "footway", "name": ""},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[0, 0], [20, 0]],
                },
            },
            {
                "type": "Feature",
                "properties": {"bridge": "", "highway": "residential"},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[0, 5], [20, 5]],
                },
            },
        ],
    }
    features = module.build_bridges(source)
    assert len(features) == 1
    assert features[0]["geometry"]["coordinates"] == [[0.0, 0.0], [20.0, 0.0]]


def test_chaikin_smooths_open_and_closed_lines():
    module = load_build_3d_data()
    open_line = module.chaikin([[0.0, 0.0], [10.0, 0.0], [10.0, 10.0]])
    assert open_line[0] == [0.0, 0.0]
    assert open_line[-1] == [10.0, 10.0]
    assert len(open_line) == 12  # 2 passes: 3 -> 6 -> 12 points
    closed = module.chaikin(
        [[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0], [0.0, 0.0]]
    )
    assert closed[0] == closed[-1]
    assert len(closed) == 17  # 4 corners -> 8 -> 16 cuts + closing point


def test_build_contours_from_grid():
    module = load_build_3d_data()
    values = [1350.0] * 25
    values[12] = 1410.0  # centre peak
    for idx in (7, 11, 13, 17):
        values[idx] = 1380.0
    grid = {
        "spacing_m": 90,
        "origin_x": 0.0,
        "origin_y": 0.0,
        "nx": 5,
        "ny": 5,
        "values": values,
    }
    features = module.build_contours(grid)
    eles = {f["properties"]["ele"] for f in features}
    assert 1390.0 in eles
    assert 1360.0 in eles
    closed = [
        f for f in features
        if f["geometry"]["coordinates"][0] == f["geometry"]["coordinates"][-1]
    ]
    assert closed, "peak should produce closed contour rings"
    for f in features:
        for x, y in f["geometry"]["coordinates"]:
            assert -1 <= x <= 361 and -1 <= y <= 361
