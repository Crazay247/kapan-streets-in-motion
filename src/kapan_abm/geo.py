"""The shared coordinate reference: one origin, converted in one place.

The contract every system (simulation, website, QGIS, Rhino) aligns to is
``data/geo_reference.json``: the Kapan Handball Ground (OSM way 395237964)
polygon area centroid, in WGS84 and in EPSG:32645 (UTM 45N, metres). The
local frame used by Rhino is metres east/north of that point::

    local = UTM - origin_UTM

All conversions here use pyproj with ``always_xy=True`` (x = longitude /
easting first). Nothing else in the repository should hard-code the origin:
the study-block rectangle lives in the same file (``core_box_wgs84``) so the
three places that used to copy it share one value.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pyproj import Transformer

REFERENCE_PATH = Path(__file__).resolve().parents[2] / "data" / "geo_reference.json"


@lru_cache(maxsize=1)
def _reference() -> dict[str, Any]:
    data = json.loads(REFERENCE_PATH.read_text(encoding="utf-8"))
    for key in ("utm45n", "wgs84", "core_box_wgs84"):
        if key not in data:
            raise ValueError(f"{REFERENCE_PATH} is missing {key!r}")
    return data


@lru_cache(maxsize=1)
def _to_utm() -> Transformer:
    return Transformer.from_crs("EPSG:4326", "EPSG:32645", always_xy=True)


@lru_cache(maxsize=1)
def _to_lonlat() -> Transformer:
    return Transformer.from_crs("EPSG:32645", "EPSG:4326", always_xy=True)


def load_reference() -> dict[str, Any]:
    """The full geo_reference.json record."""
    return _reference()


def reference_utm() -> tuple[float, float]:
    """Origin in UTM metres as ``(easting, northing)``."""
    utm = _reference()["utm45n"]
    return float(utm["e"]), float(utm["n"])


def reference_lonlat() -> tuple[float, float]:
    """Origin in WGS84 as ``(longitude, latitude)`` (always_xy order)."""
    wgs = _reference()["wgs84"]
    return float(wgs["lon"]), float(wgs["lat"])


def reference_block() -> dict[str, Any]:
    """The reference as nested blocks, for dataset meta files."""
    ref = _reference()
    return {
        "feature": ref["feature"],
        "osm_way": ref["osm_way"],
        "wgs84": {"lat": float(ref["wgs84"]["lat"]), "lon": float(ref["wgs84"]["lon"])},
        "utm45n": {"e": float(ref["utm45n"]["e"]), "n": float(ref["utm45n"]["n"])},
        "crs_model": ref.get("crs_model", "EPSG:32645"),
        "local_frame": ref.get("local_frame", "metres east/north of the reference point"),
        "elevation_m": ref.get("elevation_m"),
    }


def reference_payload() -> dict[str, Any]:
    """The origin as served by the API and stamped into dataset metas."""
    ref = _reference()
    e, n = reference_utm()
    lon, lat = reference_lonlat()
    return {
        "feature": ref["feature"],
        "osm_way": ref["osm_way"],
        "e": e, "n": n, "lon": lon, "lat": lat,
        "crs_model": ref.get("crs_model", "EPSG:32645"),
        "local_frame": ref.get("local_frame", "metres east/north of the reference point"),
        "elevation_m": ref.get("elevation_m"),
    }


#: Study-block rectangle (west, south, east, north) in WGS84 - the single
#: definition the server, study-network builder and visual report share.
_box = _reference()["core_box_wgs84"]
CORE_BOX_WGS84: tuple[float, float, float, float] = (
    float(_box["west"]), float(_box["south"]), float(_box["east"]), float(_box["north"]),
)


def lonlat_to_utm(lon: float, lat: float) -> tuple[float, float]:
    """WGS84 degrees to UTM 45N metres (always_xy: lon first)."""
    e, n = _to_utm().transform(lon, lat)
    return float(e), float(n)


def utm_to_lonlat(easting: float, northing: float) -> tuple[float, float]:
    """UTM 45N metres to WGS84 ``(longitude, latitude)`` (always_xy order)."""
    lon, lat = _to_lonlat().transform(easting, northing)
    return float(lon), float(lat)


def utm_to_local(easting: float, northing: float) -> tuple[float, float]:
    """Absolute UTM metres to local metres east/north of the reference point."""
    e0, n0 = reference_utm()
    return float(easting) - e0, float(northing) - n0


def local_to_utm(dx: float, dy: float) -> tuple[float, float]:
    """Local metres east/north of the reference point back to absolute UTM."""
    e0, n0 = reference_utm()
    return float(dx) + e0, float(dy) + n0


def lonlat_to_local(lon: float, lat: float) -> tuple[float, float]:
    """WGS84 degrees straight to local metres east/north of the reference."""
    return utm_to_local(*lonlat_to_utm(lon, lat))
