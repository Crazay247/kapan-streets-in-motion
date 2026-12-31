"""A3 GIS feature tests. All fixture values are SYNTHETIC.

Hand checks use known degree lengths near Kathmandu (lat 27.73):
1 degree latitude ~ 110,540 m, 1 degree longitude ~ 98,000 m at this
latitude (pyproj EPSG:32645 conversion gives the same scale).
A 0.001 x 0.001 degree plot is therefore about 98 m by 111 m.
"""

from __future__ import annotations

import csv
import json
from datetime import date

import pytest

from khusibu_abm.features import build_features
from khusibu_abm.loader import load_inputs
from khusibu_abm.sunlight import compute_sun_hours, supplied_sun_hours, sun_position


def _write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def _rect_ring(lon0, lat0, lon1, lat1):
    return [[lon0, lat0], [lon1, lat0], [lon1, lat1], [lon0, lat1], [lon0, lat0]]


def _feature(geometry, properties):
    return {"type": "Feature", "properties": properties, "geometry": geometry}


@pytest.fixture()
def feature_dataset(tmp_path):
    d = tmp_path / "features_fixture"
    d.mkdir()
    tx_header = [
        "plot_id", "sale_date", "area", "area_unit", "road_width_m", "price_npr",
        "price_type", "source_code", "corner", "dist_centre_m", "dist_river_m",
    ]
    _write_csv(d / "transactions.csv", tx_header, [
        ["KH1", "2024-01-01", "100", "m2", "6", "1000000", "recorded_sale", "malpot", "no", "100", "100"],
        ["KH2", "2024-01-01", "100", "m2", "6", "1000000", "recorded_sale", "malpot", "no", "100", "100"],
    ])
    _write_csv(d / "assessed_rates.csv",
               ["plot_id", "assessed_rate", "rate_unit", "rate_year"],
               [["KH1", "5000", "m2", "2024"], ["KH2", "5000", "m2", "2024"]])
    _write_csv(d / "price_index.csv", ["year", "index", "source"], [["2024", "100", "test"]])
    plots = {"type": "FeatureCollection", "features": [
        _feature({"type": "Polygon", "coordinates": [_rect_ring(85.310, 27.730, 85.311, 27.731)]},
                 {"plot_id": "KH1", "khusibu": "yes", "area_group": "khusibu",
                  "block_id": "B1", "sun_hours": 5.5}),
        _feature({"type": "Polygon", "coordinates": [_rect_ring(85.312, 27.730, 85.313, 27.731)]},
                 {"plot_id": "KH2", "khusibu": "yes", "area_group": "khusibu",
                  "block_id": "B1"}),
    ]}
    (d / "plots.geojson").write_text(json.dumps(plots), encoding="utf-8")
    roads = {"type": "FeatureCollection", "features": [
        _feature({"type": "LineString", "coordinates": [[85.310, 27.730], [85.313, 27.730]]},
                 {"name": "South Road", "road_width_m": 6.0}),
        _feature({"type": "LineString", "coordinates": [[85.3095, 27.729], [85.3095, 27.732]]},
                 {"name": "River Road", "road_width_m": 8.0}),
    ]}
    (d / "roads.geojson").write_text(json.dumps(roads), encoding="utf-8")
    amenities = {"type": "FeatureCollection", "features": [
        _feature({"type": "Point", "coordinates": [85.3105, 27.732]},
                 {"name": "School", "category": "school"}),
        _feature({"type": "LineString", "coordinates": [[85.309, 27.729], [85.309, 27.732]]},
                 {"name": "Bishnumati", "category": "river"}),
        _feature({"type": "Point", "coordinates": [85.3135, 27.7305]},
                 {"name": "Park", "category": "open_space"}),
    ]}
    (d / "amenities.geojson").write_text(json.dumps(amenities), encoding="utf-8")
    return load_inputs(d)


def test_projected_area_and_shape_hand_checked(feature_dataset):
    feats = build_features(feature_dataset).set_index("plot_id")
    kh1 = feats.loc["KH1"]
    # Expected from degree lengths: about 98 x 111 m.
    assert kh1["area_m2"] == pytest.approx(98 * 111, rel=0.06)
    # Rectangle compactness 4*pi*A/P^2 for 98x111 is about 0.78.
    assert kh1["compactness"] == pytest.approx(0.78, rel=0.08)
    assert kh1["area_group"] == "khusibu"
    assert kh1["block_id"] == "B1"


def test_road_and_distance_features_with_sources(feature_dataset):
    feats = build_features(feature_dataset).set_index("plot_id")
    kh1 = feats.loc["KH1"]
    # South road runs along the plot's south edge: distance about 0.
    assert kh1["road_distance_m"] == pytest.approx(0, abs=2.0)
    assert kh1["road_width_m"] in (6.0, 8.0)
    assert "road" in kh1["road_width_source"].lower()
    # River line is 0.001 degrees west of the plot west edge: about 98 m.
    assert kh1["dist_river_m"] == pytest.approx(98, rel=0.15)
    assert kh1["dist_river_source"]
    # School point is 0.001 degrees north of the plot north edge: about 111 m
    # from the edge (a little less measured from the nearest corner region).
    assert 80 < kh1["dist_services_m"] < 140
    assert kh1["dist_open_space_m"] > 100
    for col in ("road_width_source", "dist_river_source",
                "dist_services_source", "dist_open_space_source", "corner_source"):
        assert kh1[col]


def test_sun_position_solar_noon_winter():
    # Mid-January at lat 27.735: sun culminates in the south (azimuth ~180),
    # elevation roughly 90 - 27.7 - 21 = 41 degrees.
    az, el = sun_position(date(2024, 1, 15), 12.0, 27.735)
    assert el == pytest.approx(41, abs=3)
    assert az == pytest.approx(180, abs=10)


def test_supplied_and_computed_sun_hours(feature_dataset):
    supplied = supplied_sun_hours(feature_dataset)
    assert supplied["KH1"] == pytest.approx(5.5)
    assert supplied["KH2"] is None

    # A 12 m building immediately south of KH1. Without heights the result
    # must stay missing rather than guessed.
    building = _feature(
        {"type": "Polygon", "coordinates": [_rect_ring(85.310, 27.7290, 85.311, 27.7298)]},
        {"height_m": 12.0},
    )
    computed = compute_sun_hours(
        feature_dataset, [building], date(2024, 1, 15), sample_spacing_m=10.0)
    assert computed["KH1"] is not None
    assert 0 <= computed["KH1"] <= 11
    # The same building about 1 km south must not shade KH1 at all, so the
    # near building can only reduce KH1 sun hours against that baseline.
    # (A 12 m building at 2-3 degrees sun elevation throws a shadow over
    # 200 m, so an east-west comparison plot is not a clean control.)
    distant = _feature(
        {"type": "Polygon", "coordinates": [_rect_ring(85.310, 27.720, 85.311, 27.721)]},
        {"height_m": 12.0},
    )
    baseline = compute_sun_hours(
        feature_dataset, [distant], date(2024, 1, 15), sample_spacing_m=10.0)
    assert computed["KH1"] < baseline["KH1"]
    assert computed["KH2"] <= baseline["KH2"]

    no_heights = compute_sun_hours(
        feature_dataset,
        [_feature(building["geometry"], {})],
        date(2024, 1, 15),
    )
    assert no_heights == {"KH1": None, "KH2": None}
