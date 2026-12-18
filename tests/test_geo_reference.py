"""The shared coordinate reference: hand-worked conversions and file hygiene.

Expected values below are worked by hand from the audit numbers (origin at
E 338060.049, N 3069000.161; Claude's estimate at E 338066.0, N 3068998.2,
which is +5.951 E and -1.961 N of the origin), not copied from the helper.
"""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from kapan_abm import geo

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_reference_point_is_local_origin():
    e, n = geo.reference_utm()
    assert (e, n) == pytest.approx((338060.049, 3069000.161), abs=0.01)
    assert geo.utm_to_local(e, n) == pytest.approx((0.0, 0.0), abs=1e-9)
    lon, lat = geo.reference_lonlat()
    assert (lon, lat) == pytest.approx((85.357093, 27.735649), abs=1e-6)


def test_local_frame_arithmetic_by_hand():
    # +100 m east, -50 m north of the origin, and straight back.
    e, n = geo.local_to_utm(100.0, -50.0)
    assert (e, n) == pytest.approx((338160.049, 3068950.161), abs=0.01)
    assert geo.utm_to_local(e, n) == pytest.approx((100.0, -50.0), abs=1e-9)
    # Claude's estimate sits +5.951 E, -1.961 N of the adopted origin.
    assert geo.utm_to_local(338066.0, 3068998.2) == pytest.approx((5.951, -1.961), abs=0.01)


def test_round_trips_within_a_centimetre():
    for lon, lat in [(85.357093, 27.735649), (85.36, 27.735), (85.3527, 27.7339)]:
        e, n = geo.lonlat_to_utm(lon, lat)
        lon2, lat2 = geo.utm_to_lonlat(e, n)
        e2, n2 = geo.lonlat_to_utm(lon2, lat2)
        assert math.hypot(e2 - e, n2 - n) < 0.01
        dx, dy = geo.utm_to_local(e, n)
        e3, n3 = geo.local_to_utm(dx, dy)
        assert math.hypot(e3 - e, n3 - n) < 1e-9


def test_stored_reference_recomputes_from_the_osm_polygon():
    """The stored origin is the area centroid of way 395237964, recomputed."""
    nodes: dict[str, tuple[float, float]] = {}
    refs = []
    for _ev, el in ET.iterparse(REPO_ROOT / "data/raw/osm/kapan_area.osm", events=("end",)):
        if el.tag == "node":
            nodes[el.get("id")] = (float(el.get("lon")), float(el.get("lat")))
            el.clear()
        elif el.tag == "way" and el.get("id") == "395237964":
            refs = [nd.get("ref") for nd in el.findall("nd")]
            el.clear()
    assert refs[0] == refs[-1]
    pts = [geo.lonlat_to_utm(*nodes[r]) for r in refs[:-1]]  # closing vertex once
    cross = cx = cy = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        c = x1 * y2 - x2 * y1
        cross += c
        cx += (x1 + x2) * c
        cy += (y1 + y2) * c
    area = cross / 2
    e, n = cx / (6 * area), cy / (6 * area)
    assert (e, n) == pytest.approx(geo.reference_utm(), abs=0.01)


def _first_coordinate(geometry):
    coords = geometry["coordinates"]
    while isinstance(coords, list) and coords and isinstance(coords[0], list):
        coords = coords[0]
    return coords


@pytest.mark.parametrize("rel,expected", [
    ("data/processed/kapan_block.geojson", 397),
    ("data/processed/kapan_alleys_inferred.geojson", 222),
])
def test_declared_4326_geojson_is_lon_lat(rel, expected):
    doc = json.loads((REPO_ROOT / rel).read_text(encoding="utf-8"))
    assert doc["crs"] == "EPSG:4326"
    assert len(doc["features"]) == expected
    for feature in doc["features"]:
        lon, lat = _first_coordinate(feature["geometry"])
        assert 85.0 < lon < 86.0 and 27.0 < lat < 28.0, (rel, lon, lat)


def test_buildings_still_2557_in_absolute_utm():
    doc = json.loads((REPO_ROOT / "website/static/data/buildings.geojson").read_text(encoding="utf-8"))
    assert len(doc["features"]) == 2557
    x, y = _first_coordinate(doc["features"][0]["geometry"])
    assert 300000 < x < 400000 and 3000000 < y < 3100000  # UTM metres, not degrees


def test_meta_files_carry_the_reference_block():
    e, n = geo.reference_utm()
    for rel in ("website/static/data/buildings.meta.json",
                "website/static/data/layers.meta.json"):
        meta = json.loads((REPO_ROOT / rel).read_text(encoding="utf-8"))
        ref = meta["reference"]
        assert ref["osm_way"] == 395237964
        assert (ref["utm45n"]["e"], ref["utm45n"]["n"]) == pytest.approx((e, n), abs=0.01)
        assert ref["elevation_m"] is None


def test_core_box_has_one_definition():
    # The rectangle now lives in data/geo_reference.json via kapan_abm.geo;
    # the three former copies must not reappear as literals.
    for rel in ("website/server.py", "scripts/build_study_network.py",
                "scripts/build_visual_report.py"):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "85.355027" not in text, rel
        assert "CORE_BOX_WGS84" in text or "CORE_BOX" in text, rel
