# GIS data-quality audit

Measured on the processed data at commit `aad6aa8`+ (2026-12-17), as part of the
Stage 2 audit (`notes/audit_2026-12-17_scientific.md`). Read-only except for the
new per-edge `width_source` provenance column (see §5). Counts below were
computed from the files themselves, not quoted from earlier notes.

## 1. Sources and provenance

| Layer | Origin | Status |
|---|---|---|
| Street network | `data/raw/osm/kapan_area.osm`, cached 2026-12-08, OpenStreetMap contributors (ODbL) | Community-mapped, **not field-verified** |
| Junction table | Derived by `scripts/build_study_network.py` | Same |
| Buildings (model demand) | OSM footprints snapped to junctions | Mapped |
| Buildings (viewer) | 1,581 OSM + 976 ML-inferred (Microsoft, CDLA-Permissive-2.0) | Mixed; ML ones are inferred from imagery |
| Facilities | 28 OSM points | Mapped |
| Green space | 6 OSM polygons | Mapped |
| Trees | 535 illustrative placements | **Not observed** |
| River / bridges / contours | OSM centrelines; SRTM-derived contours | Contours diagrammatic |
| Elevation grids | SRTM 90 m and 30 m postings | **Diagrammatic only**; refused as lane slope |

Coordinate systems: source WGS84 (EPSG:4326); all distances are computed in
EPSG:32645 (UTM 45N) via pyproj. Nothing is measured in degrees.

## 2. Network inventory (measured)

| Quantity | Value |
|---|---|
| Junctions / segments | 341 / 397 |
| Total length | 20,822.9 m |
| Modelled extent | 89.75 ha |
| Core block | 15.64 ha; 66 segments; 3,592.7 m |
| Junctions inside the core | 51 (193 buildings snapped to them) |
| Junctions touched by core-flagged segments | 62 |
| Connected components | **1** (the model refuses anything else) |
| Dead ends (degree 1) | 116 |
| Degree distribution | 1: 116 · 2: 12 · 3: 198 · 4: 15 |
| Boundary gates | 66 |
| Named segments | 36 / 397 (`Sar Raj Bahadur Road` 22, `Siddheshwar Marg` 11, Suryodaya 3) |
| Named junctions | **0** (OSM has no names for these points) |

## 3. Connectivity and topology

- The modelled network is a single connected component - the core block alone
  would split into seven fragments, which is why the whole neighbourhood is
  modelled (`build_study_network.py` header).
- The graph is sparse and tree-like: 116 dead ends out of 341 junctions. That
  is realistic for a lane network but means a single closure can strand
  walkers - the closure diagnostic is meaningful here.
- No self-loops and no zero-length segments survive validation
  (`network.validate_network`).
- 222 inferred alley candidates (3.3 km) are **not** part of the graph; if any
  are real, connectivity is under-represented, not over-represented.

## 4. Geometry quality

- **Segments overlapping building footprints:** 106 of 397 segments touch a
  footprint for more than 0.5 m, totalling 1,311 m of 21,672 m drawn length
  (6.0 %). Split by footprint source: **1,177 m against ML-inferred
  buildings**, 91 m + 42 m against OSM-derived ones. So the strong signal is
  small - about 133 m where a mapped OSM building sits on a mapped lane - and
  most of the apparent conflict is the ML gap-fill being approximate (it is
  viewer-only and never used by the model). Still worth a field check where
  lanes pass through buildings.
- Segment geometry is stored only when a segment has more than two points;
  otherwise the straight line between junction coordinates is used (exact for
  a straight lane).
- The contraction step asserts that merging degree-2 chains loses no street
  length (< 5 % loss aborts the build).

## 5. Attribute completeness

| Attribute | Coverage | Notes |
|---|---|---|
| `width_m` | 397 / 397 | **67 from OSM tags, 330 from class fallback** (`width_source`, new). Range 1.2-7.0 m, median 3.5 m |
| `steps` | 0 flagged | OSM maps almost no stepped passages in Kapan |
| `lit` | 0 tagged | Two priors by road class instead |
| `name` | 36 / 397 | Devanagari names from OSM; a transliteration table covers 3 streets |
| `highway` | 397 / 397 | residential 295, tertiary 42, footway 28, service 22, path 4, secondary 4 |
| Elevation | 0 / 397 | No fine DEM supplied |

## 6. Layers deliberately not used by the model

ML building footprints, illustrative trees, contour lines and SRTM grids,
river/bridge ribbons, and the 222 inferred alleys are viewer or context layers
only. The 3D website draws them and labels their status; the simulation never
reads them (`data/README.md`).

## 7. Recommended corrections, in priority order

1. **Field verification** of connectivity, widths and missing paths/stairs on
   the core block, then on the wider network.
2. **Width audit**: now that `width_source` exists, tape-measure the 330
   fallback segments (or a stratified sample) and tag real widths in OSM or the
   processed table.
3. **Lighting audit** (dusk walk-over with a photo log) to replace both
   lighting priors with observed lit/unlit.
4. **Steps audit**: find the stepped passages OSM misses and record them.
5. **Review the 222 inferred alleys** in QGIS; load an approved subset only
   after review.
6. **Resolve building-overlapping segments** (106) in the field; most involve
   ML-inferred footprints, but mapped lanes through mapped buildings need
   checking.
7. **Street names**: only 36 segments are named; junction names have to be
   derived (the viewer does this) or surveyed.

## 8. Data-quality verdict

| Category | Examples | Can the thesis treat it as measured? |
|---|---|---|
| Mapped (external) | network geometry, OSM buildings, facilities, green space | Yes, as *open mapped data*, with stated limits - not as a field survey |
| Assumed | widths (83 %), lighting priors, crowding, POI weights | No - labelled assumptions |
| Inferred | ML buildings, inferred alleys, trees | No - labelled inferred/illustrative |
| Diagrammatic | contours, SRTM grids | No - never lane-level slope |
| Measured in Kapan | **nothing yet** | - |

The network is a defensible first-pass digital base; it is not yet a measured
digital twin of Kapan.
