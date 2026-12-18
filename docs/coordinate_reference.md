# Coordinate reference — the one shared origin

Handoff for aligning the QGIS project and the Rhino model with the website
and the simulation. The single source of truth is
[`data/geo_reference.json`](../data/geo_reference.json); the Python helper
[`src/kapan_abm/geo.py`](../src/kapan_abm/geo.py) reads it. Nothing in this
document is hand-typed where a file can be read instead.

## Reference point

| | Value | Kind |
|---|---|---|
| Feature | Kapan Handball Ground — OSM way **395237964** (`leisure=playground`, name tag) | measured (OSM tags) |
| WGS84 | lon **85.357092655**, lat **27.735649246** | derived* |
| UTM 45N (EPSG:32645) | **E 338060.049, N 3069000.161** metres | derived* |
| Polygon area | 2526.2 m², 6 distinct vertices | derived |
| Elevation | **null — unknown.** The way and its nodes carry no `ele` tag; do not substitute SRTM. | — |

\* Derived as the polygon **area centroid**: vertices transformed with
pyproj `always_xy=True` (lon/lat in, E/N out), closing vertex excluded once,
shoelace centroid in UTM metres, then inverted to WGS84. Source:
`data/raw/osm/kapan_area.osm`. Computed 2026-12-18 (see `computed_utc` in
the JSON). The unnamed `leisure=pitch` way 287430030 is 109.2 m away and is
**not** the reference.

### Discrepancy with Claude's estimate (read before aligning)

Claude's vertex-average estimate — UTM (338066.0, 3068998.2) — differs from
the adopted area centroid by **6.27 m** (the centroid is 5.951 m west and
1.961 m north of the estimate). The area centroid was adopted by user
decision on 2026-12-18. If your QGIS/Rhino scenes already use the estimate
as origin, shift local coordinates by **(+5.951 E, −1.961 N)** to convert:
`local_new = local_old + (estimate_utm − adopted_utm)`.

## Formula

```
local = UTM − origin_UTM        (metres east / north of the reference point)
UTM   = local + origin_UTM
```

Python (the helper every consumer now uses):

```python
from kapan_abm.geo import reference_utm, lonlat_to_utm, utm_to_local, local_to_utm

e0, n0 = reference_utm()            # (338060.049, 3069000.161)
local = utm_to_local(easting, northing)
utm   = local_to_utm(dx, dy)
```

QGIS: project layers to EPSG:32645 (axis order lon/lat ≡ E/N under
`always_xy`), then subtract (338060.049, 3069000.161) for Rhino-local
metres. Rhino: place the model with that origin at (0, 0); a point already
in local metres converts back by adding the origin.

## Which file is in which CRS

| File / place | CRS and axis order |
|---|---|
| `data/raw/osm/*.osm` | WGS84 node `lat`/`lon` attributes (OSM standard) |
| `data/processed/kapan_block.csv`, `kapan_nodes.csv` | EPSG:32645 UTM metres (`x`, `y`; geometry as `x y; x y`) |
| `data/processed/kapan_block.geojson` | EPSG:4326, **[lon, lat]** (fixed 2026-12-18; was swapped) |
| `data/processed/kapan_alleys_inferred.geojson` | EPSG:4326, [lon, lat] (was already correct) |
| `data/raw/ml_buildings/ms_footprints_kapan.json` | Bare rings already in UTM metres (no CRS metadata in file) |
| `website/static/data/*.geojson` | **Absolute EPSG:32645 metres** despite the extension (buildings 2557, green 6, facilities 28, river 2, bridges 4, contours 27, trees 535); metas state the CRS and now carry this reference block |
| `website/static/data/elevation_grid*.json` | EPSG:32645, UTM origin + spacing |
| `server.py` `/api/meta` | Absolute UTM (`bounds`, `core_bounds`, `nodes`) plus `reference` (this origin) |
| Viewer (`sim.js`) | Display-local = UTM − bounds centre; home centre = this reference point via `/api/meta` (fallback: handball label) |
| `analysis/` (R) | Expects EPSG:32645 WKT/UTM tables; transforms to 4326 only for maps/GeoJSON export |

Study block: `core_box_wgs84` in `data/geo_reference.json` is now the single
definition (server, study-network builder and visual report all read it via
`kapan_abm.geo`). Its centre (UTM 338058.54, 3068999.05) sits **1.88 m** from
the reference point — the box was centred on the ground's bounding box; the
box itself is unchanged.

**Do not use** `data/raw/osm/kapan_block.meta.json`: its centre is the old
pre-move block (160.9 m south of the reference point, downloaded 2026-12-08).
It is kept as a historical download record only.

## Ten buildings across the extent

From `website/static/data/buildings.geojson` at commit `9b107fa` (unchanged
by the coordinate sync). Coordinates are metres; the first vertex is quoted
exactly as stored, the centroid is the derived vertex average of the ring
(closing vertex excluded). `src`: `d`/`l` = OSM-derived heights/imagery
classes as stored, `m` = ML-inferred footprint. Local = UTM − origin.

| # in file | src | first stored vertex UTM (exact) | that vertex local (m E, N) | centroid UTM (derived) | centroid local (m E, N) |
|---|---|---|---|---|---|
| 761 | d | 337705.4, 3068496.7 | -354.65, -503.46 | 337706.65, 3068487.27 | -353.40, -512.89 |
| 1879 | m | 338050.5, 3068474.7 | -9.55, -525.46 | 338057.32, 3068487.38 | -2.73, -512.78 |
| 1236 | d | 338388.2, 3068497.0 | +328.15, -503.16 | 338389.20, 3068490.85 | +329.15, -509.31 |
| 1521 | d | 337710.6, 3068795.3 | -349.45, -204.86 | 337718.44, 3068801.16 | -341.61, -199.00 |
| 1799 | m | 338048.0, 3068782.6 | -12.05, -217.56 | 338052.99, 3068793.14 | -7.06, -207.02 |
| 948 | d | 338404.7, 3068811.3 | +344.65, -188.86 | 338397.02, 3068804.70 | +336.97, -195.46 |
| 191 | l | 337676.7, 3069127.8 | -383.35, +127.64 | 337679.72, 3069117.92 | -380.32, +117.76 |
| 244 | d | 338044.9, 3069119.6 | -15.15, +119.44 | 338047.60, 3069124.93 | -12.45, +124.76 |
| 2048 | m | 338386.3, 3069112.7 | +326.25, +112.54 | 338382.30, 3069118.80 | +322.25, +118.64 |
| 2452 | m | 338066.0, 3069018.2 | +5.95, +18.04 | 338063.28, 3069021.05 | +3.23, +20.89 |

## Verification performed (2026-12-18, commits `9b107fa` + `13438cc`)

- Handball centroid → local **(0, 0)** via the helper; the viewer's home
  centre measured **0.000 m** from the reference point in a browser probe.
- Round trip lon/lat → UTM → local → UTM → lon/lat: < 0.01 m (`tests/test_geo_reference.py`).
- Every coordinate in both files declared EPSG:4326 lies in the Kapan box
  (block: 1832 coords, alleys: 989 coords, 0 out of range).
- Counts unchanged: **2557 buildings**, **397 segments**; the study-network
  CSVs regenerated bit-identical (only the geojson axis order changed).
- Full test suite: **269 passed**, including the bit-identical baseline tests.
