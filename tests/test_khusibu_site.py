"""Site builder tests: buildings-as-plots features on a tiny hand-made fixture.

Expected values are hand arithmetic from the fixture geometry/config
stated inline (square plots 20 m x 20 m, known road/river distances),
not values copied from the builder's own output.
"""

from __future__ import annotations

import json
import math

import pytest

from khusibu_abm.site import build_site
from khusibu_abm.spatial import local_to_lonlat, rectangle_lonlat

ORIGIN = (85.303, 27.718)


def _rect(x0, y0, x1, y1):
    return {"type": "Polygon", "coordinates": [rectangle_lonlat(x0, y0, x1, y1, *ORIGIN)]}


def _line(points_xy):
    return {
        "type": "LineString",
        "coordinates": [[round(lon, 9), round(lat, 9)] for lon, lat in
                        (local_to_lonlat(x, y, *ORIGIN) for x, y in points_xy)],
    }


def _fc(features):
    return {"type": "FeatureCollection", "features": features}


def _feat(geometry, **props):
    return {"type": "Feature", "properties": props, "geometry": geometry}


@pytest.fixture()
def built(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    # Pooling boundary 200x200 m; study boundary is its west half.
    (src / "pooling_boundary.geojson").write_text(json.dumps(_fc([
        _feat(_rect(-100, -100, 100, 100), name="pooling")])), encoding="utf-8")
    (src / "study_boundary.geojson").write_text(json.dumps(_fc([
        _feat(_rect(-100, -100, 0, 100), name="khusibu")])), encoding="utf-8")
    # Plot A: 20x20 m square, centroid (-50, 0) (Khusibu side).
    # Plot B: 20x20 m square, centroid (50, 40) (outside study boundary),
    # 1 m from a horizontal and a vertical local road (corner).
    (src / "buildings.geojson").write_text(json.dumps(_fc([
        _feat(_rect(-60, -10, -40, 10), name="A"),
        _feat(_rect(40, 30, 60, 50), name="B"),
    ])), encoding="utf-8")
    # Major road 5 m south of A; local roads 1 m from B's south/west edges.
    (src / "major_roads.geojson").write_text(json.dumps(_fc([
        _feat(_line([(-90, -15), (-10, -15)]), name="major"),
    ])), encoding="utf-8")
    (src / "local_roads.geojson").write_text(json.dumps(_fc([
        _feat(_line([(30, 29), (70, 29)]), name="south of B"),
        _feat(_line([(39, 20), (39, 60)]), name="west of B"),
        _feat(_line([(-90, 60), (-10, 60)]), name="far north local"),
    ])), encoding="utf-8")
    # River: vertical line x = -80, so A's centroid distance is 30 m.
    (src / "river.geojson").write_text(json.dumps(_fc([
        _feat(_line([(-80, -90), (-80, 90)]), name="river"),
    ])), encoding="utf-8")
    # Surroundings: one building just outside the pooling boundary (inside the
    # 400 m buffer) and one 5 km away (outside it, must be excluded).
    (src / "context_buildings.geojson").write_text(json.dumps(_fc([
        _feat(_rect(120, -10, 140, 10), name="near"),
        _feat(_rect(4980, 4980, 5020, 5020), name="far"),
    ])), encoding="utf-8")
    (src / "context_local_roads.geojson").write_text(json.dumps(_fc([
        _feat(_line([(150, -50), (170, 50)]), name="near road"),
    ])), encoding="utf-8")
    (src / "context_major_roads.geojson").write_text(json.dumps(_fc([])), encoding="utf-8")

    service_lon, service_lat = local_to_lonlat(0.0, 0.0, *ORIGIN)
    config = {
        "road_width_assumptions": {"major_m": 7.0, "local_m": 3.0},
        "hedonic_coefficients": {
            "const": {"coef": 10.0},
            "road_width_m": {"coef": 0.01},
            "corner": {"coef": 0.1},
            "log_area_m2": {"coef": 0.0},
            "compactness": {"coef": 0.0},
            "dist_river_m": {"coef": 0.001},
        },
        "block_size_m": 50,
        "corner_tolerance_m": 2.0,
        "service_point": {"lon": service_lon, "lat": service_lat, "source": "fixture"},
    }
    return build_site(src, config), config


def test_site_plots_ids_flags_and_geometry(built):
    result, _config = built
    df = result["features"]
    assert list(df["plot_id"]) == ["SITE-0001", "SITE-0002"]  # sorted by centroid y, then x
    a, b = df.iloc[0], df.iloc[1]
    assert a["khusibu"] == "yes" and b["khusibu"] == "no"
    # Hand geometry: 20 m x 20 m squares -> area 400 m2, compactness 4*pi*400/80^2.
    # Tolerance 2 m2 covers the fixture's equirectangular construction vs the
    # builder's UTM measurement (about 0.3% scale difference at this latitude).
    assert a["area_m2"] == pytest.approx(400.0, abs=2.0)
    assert b["area_m2"] == pytest.approx(400.0, abs=2.0)
    assert a["compactness"] == pytest.approx(4 * math.pi * 400 / 80**2, abs=1e-3)
    # 50 m blocks from the minimum centroid: A (0,0), B (2,0).
    assert a["block_id"] == "B0_0"
    assert b["block_id"] == "B2_0"


def test_site_roads_corner_and_distances(built):
    result, _config = built
    a, b = result["features"].iloc[0], result["features"].iloc[1]
    # A fronts the major road (7 m assumption); B fronts local roads (3 m).
    assert a["road_class"] == "major" and a["road_width_m"] == 7.0
    assert b["road_class"] == "local" and b["road_width_m"] == 3.0
    # B is 1 m from two distinct local roads -> corner; A is not.
    assert a["corner"] == "no" and b["corner"] == "yes"
    # River is x=-80: A centroid x=-50 -> 30 m; B centroid x=50 -> 130 m.
    assert a["dist_river_m"] == pytest.approx(30.0, abs=1.0)
    assert b["dist_river_m"] == pytest.approx(130.0, abs=1.0)
    assert math.isnan(a["sun_hours"])  # never guessed without heights


def test_site_reference_prices_hand_calculated(built):
    result, _config = built
    a, b = result["features"].iloc[0], result["features"].iloc[1]
    # By hand from the fixture config: exp(10 + .01*width + .1*corner + .001*dist_river).
    assert a["ref_price_npr_m2"] == pytest.approx(math.exp(10.0 + 0.01 * 7 + 0.001 * 30), rel=1e-3)
    assert b["ref_price_npr_m2"] == pytest.approx(
        math.exp(10.0 + 0.01 * 3 + 0.1 + 0.001 * 130), rel=1e-3)


def test_site_manifest_counts_and_site_point(built):
    result, _config = built
    manifest = result["manifest"]
    assert manifest["label"] == "SYNTHETIC"
    assert manifest["counts"] == {
        "buildings_in_source": 2,
        "plots_kept": 2,
        "plots_skipped_zero_area": 0,
        "khusibu_plots": 1,
        "context_buildings_included": 1,
        "context_roads_included": 1,
        "context_buffer_m": 400.0,
    }
    layers = [f["properties"]["layer"] for f in result["context_geojson"]["features"]]
    assert layers.count("surroundings") == 1
    assert layers.count("surrounding_roads") == 1
    # Study-boundary centroid by hand: rectangle (-100,-100)-(0,100) -> (-50, 0) local.
    lon, lat = local_to_lonlat(-50.0, 0.0, *ORIGIN)
    site_lon, site_lat = manifest["site_points"]["open_space_site_lonlat"]
    assert site_lon == pytest.approx(lon, abs=1e-4)
    assert site_lat == pytest.approx(lat, abs=1e-4)
    assert len(result["plots_geojson"]["features"]) == 2
    assert len(result["context_geojson"]["features"]) > 0


def test_site_build_is_deterministic(built, tmp_path):
    result, config = built
    # Rebuild from the same fixture files written by the fixture via a second call
    # on the same tmp src is covered by rebuilding through build_site on a copy:
    src = tmp_path / "src"
    again = build_site(src, config)
    import pandas.testing as pdt
    pdt.assert_frame_equal(result["features"], again["features"])
    assert result["manifest"]["counts"] == again["manifest"]["counts"]
