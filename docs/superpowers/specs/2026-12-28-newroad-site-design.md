# New Road second study site + Kapan ↔ New Road swap

Date: 2026-12-28 · Status: approved design, awaiting spec review
Scope: `scripts/` network/layer builders, `data/` New Road inputs and outputs,
`src/kapan_abm/geo.py`, `website/server.py`, `website/static/{index.html,js/sim.js,sw.js}`,
site data under `website/static/data/newroad/`, tests and docs.

## Intent

Add **New Road (सुक्र पथ / Sukra Path, Juddha Salik → Indrachowk)** as a second
study site in the existing Kapan simulation app, with an in-place
**Kapan | New Road** switch. The model, six profiles, four case types, charts,
analysis and viewer are shared; each site brings its own street network,
layers, cases, boundaries, labels and data note. Switching starts the other
site's fresh **Normal day** at t=0 without a page reload and without copying
any Kapan lanes or events into New Road.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | **Site registry inside `website/server.py`.** A `SiteRuntime` container per site; requests carry `site`; `_State` remembers its site. Kapan's module-level globals remain as aliases so existing seams, tests and Kapan behaviour are untouched. | Smallest change, one model and one API. Cost: thread `site` through helpers that read globals today. |
| B | Separate site modules (`website/sites/kapan.py`, `newroad.py`) behind a generic server layer. | Cleaner long-term boundaries, but a large refactor that breaks `server.STATE` / `server.EDGES` test seams for no visible gain now. |
| C | Separate mini-app/route per site (`/newroad` with its own page). | Lowest risk to Kapan, but fails the in-place swap requirement and duplicates the viewer and server state. Rejected. |

## 1. New Road geometry, network and priors

### Extent and boxes

- **Network box (candidate):** `(85.3050, 27.7004, 85.3147, 27.7088)` ≈ 90 ha.
- **Core box (candidate):** `(85.3070, 27.7031, 85.3116, 27.7064)` ≈ 16.7 ha.
- Probe figures (pre-contraction, cached extract): ~650 junctions / 773 segments /
  24.6 km / 5,103 buildings; core ~148 segments / 4.9 km / 926 buildings.
  These are **not** final counts — degree-2 contraction and box validation
  happen at build time.
- **Acceptance:** the contracted network is connected and its core flag
  encloses the full Sukra Path (Juddha Salik → Indrachowk), Bhugol Park and
  the west New Road stretch as one contiguous main core block (the probe's
  stray 2-node secondary core piece is either dropped or the box adjusted);
  the largest core-connected component drives containment. Area targets:
  core 15–17 ha, network 85–95 ha; if the candidate boxes miss, adjust the
  box in `scripts/site_defs.py` and record the final boxes in the spec's
  companion plan and `data/README.md`.
- **OSM extract:** fetched once and cached at `data/raw/osm/newroad_area.osm`,
  bbox = network box + ~100 m buffer (≈ `85.3040, 27.6994, 85.3157, 27.7098`),
  ODbL attribution recorded in `data/README.md`. Fetch tooling gains a New
  Road configuration; no live fetch at runtime or build time.

### Network rules (same as Kapan)

- Same `build_study_network.py` pipeline and tables: class → `kind`
  (`spine` / `lane` / `passage`), width, class-lighting prior; real `width`
  and `lit` tags override the prior (both directions); `highway=path` gallis
  stay walkable as `passage`; steps stay steps.
- Class-lighting prior is the optimistic reading (bazaar spine and vehicle
  lanes lit; footways/paths/service passages dark). New Road OSM carries
  almost no `lit` tags, so the prior applies; this is stated in the data
  note and `data/README.md`.
- 40 m boundary gates, POI attractors, core flag by segment midpoint, UTM
  45N (EPSG:32645) — identical semantics to Kapan.
- Outputs: `data/processed/newroad_block.csv`, `data/processed/newroad_nodes.csv`,
  `data/processed/newroad_block.geojson`,
  `data/processed/newroad_block.attributes.json` (names mirror Kapan's).

### Reference frame

- Origin = **Bhugol Park polygon area centroid** (closing vertex excluded once,
  same method as Kapan's Handball Ground centroid), stored in
  `data/newroad_geo_reference.json` with the same fields as
  `data/geo_reference.json` (`feature`, `osm_way`, `wgs84`, `utm45n`,
  `crs_model`, `local_frame`, `elevation_m`, `elevation_note`,
  `computed_by`, `computed_utc`, `source`, `polygon_area_m2`,
  `vertex_count`, `core_box_wgs84`, plus `network_box_wgs84`).
- `src/kapan_abm/geo.py` keeps its current Kapan-default functions and gains
  site-aware accessors (reference payload, core box, transforms) so Kapan
  callers/tests are unchanged and New Road uses its own origin. Round-trip
  checked against pyproj (< 0.01 m).

### Demand prior

- No New Road household-size census figure exists. Reuse Kapan's 2011 census
  average **3.932 persons/household** as an explicit, labelled prior for
  `home_capacity`/`home_trips`; document it as borrowed, not measured for
  New Road. It only caps walkers per home junction.

## 2. New Road viewer layers (OSM only, honest limits)

Written under **`website/static/data/newroad/`** so Kapan's existing URLs,
tests and service-worker precache stay valid. Selected through
`meta.data_base`.

- `buildings.geojson` + `buildings.meta.json`: OSM footprints only (no ML
  infill). Height = `building:levels × 3.1 m`, else **6 m fallback**; meta
  records the fallback count vs tagged count. No `buildings.geojson.bak`
  analogue is required.
- `green.geojson` (Bhugol Park, Yetkha Bahal, Khula Manch, unnamed parks,
  grass, wood — same tags as Kapan's green builder), `facilities.geojson`
  (same POI tag map, attractors), `trees.geojson` (deterministic,
  **illustrative**, same generator/seeds approach as Kapan).
- `river.geojson`, `bridges.geojson`, `contours.geojson` are valid **empty
  FeatureCollections** so shared fetches never 404; New Road has no river,
  bridges, contours or DEM → **flat ground**, `terrain.enabled = false`,
  no `elevation_grid.json`, no `building_use.json`, no slope control.
- `tree_variants.json` stays shared at `/static/data/tree_variants.json`.
- Build scripts are **parameterised, not forked**: `scripts/site_defs.py`
  holds both sites' paths/boxes/reference/output prefix; `build_study_network.py`
  and `website/build_3d_data.py` accept `--site` (default `kapan`). Default
  `--site kapan` must reproduce today's Kapan outputs (rebuild + diff check).

## 3. Server: site registry, API, sessions

### Site runtime

`SITES = ("kapan", "newroad")`; Kapan loads eagerly and keeps today's module
aliases (`EDGES`, `NODES_TABLE`, `NODE_INDEX`, `NODE_COORDS`, `BOUNDS`,
`CORE_BOUNDS`, `CLOSURE_SEGMENTS`, `TERRAIN_INFO`, `_BASE_NETWORK`, `CASES`,
…) pointing at its runtime. New Road loads lazily on first use behind a lock.
Each `SiteRuntime` carries: id, label, title/short label, network and edge
list, node table/index/coords, bounds and core bounds, reference payload,
terrain info, data base, data note, layer availability flags, cases, closure
segments / derived events, open-space refuges, contained-demand setup,
household prior, centrality cache.

Helpers that currently read Kapan globals become site-aware:
`_apply_surveillance`, `_contained_setup`, `_open_space_nodes`,
`_terrain_info`, `_closure_segments`, `_edge_centrality`, `_core_bounds`.
Centrality is cached **per site** (not one module dict).

### State, sessions, replay

- Add optional `site` to reset / step / export / toggle request bodies and to
  `_sync_model`'s replay identity; unknown site → HTTP 400. Default `kapan`.
- `_State.site` remembers the session's site. Resetting with a different
  `site` replaces the model and clears per-run state: containment/trips
  caches, sent paths, previous run, model; session count and idle policy
  unchanged (max 4 sessions, one run per visitor).
- `/api/state`, `/api/analysis`, `/api/toggle` act on the session's current
  site. `/api/lab` stays shared (profiles/priors); `/api/rhino-geometry`
  stays Kapan-only and its layer is hidden on New Road.
- **Kapan regression gate:** `/api/meta` without a param and a fixed
  reset + step sequence produce identical output before/after the refactor.

### API additions

- `GET /api/meta?site=` (default `kapan`): existing keys unchanged, plus
  `site`, `site_label`, `title`, `short_label`, `data_base`, `data_note`,
  `layers` (availability map), and New Road's flat `terrain` block
  (`enabled: false`). Bounds/core bounds/reference/cases/POIs come from the
  requested site.
- `POST /api/reset`, `/api/step`, `/api/toggle`, `/api/export` accept `site`
  (absent = session's current site); responses echo `site`.
- `/api/analysis` and `/api/state` report the session's site; comparison
  never mixes sites (switching clears `previous_run`).
- Export ZIP name keeps `kapan-<scenario>-…` for Kapan and uses
  `newroad-<scenario>-…` for New Road; `summary.json` records `site`.
- New Road static data and runtime are loaded once server-wide; per-session
  models stay bounded by the existing session cap (check memory on Render's
  512 MB instance during verification).

## 4. New Road cases and derived events

Four cases, same keys so existing Day/Night quick buttons and case logic
work:

| Key | Label | Type | Definition |
|---|---|---|---|
| `midday` | Normal day | day | 1,200 trips, seed 0, optimistic class lighting |
| `evening` | Night | night_spine | pessimistic spine-only lighting |
| `earthquake` | Earthquake | earthquake | evacuation to New Road refuges; two New Road diagnostic lanes closed at t+1 and t+8 |
| `quake_core` | Core lane cut | earthquake | same evacuation; busiest New Road evacuation lane closed at t+2, existing 25 % blockage prior |

- **Refuges:** New Road green polygons sampled along their boundary every
  ~15 m and snapped to junctions **reachable in the contained core network**;
  out-of-core open spaces (e.g. Dharahara park) remain map layers only.
  Boundary gates are the fallback when no mapped/reachable refuges exist.
- **Derived events, not copied:** `scripts/derive_newroad_events.py` runs the
  New Road evacuation (1,200 walkers, seed 0, website movement flags) and
  writes `data/processed/newroad_events.json`: the busiest lane (maximum
  evacuating walkers → `quake_core`) and two diagnostic dead-end lanes
  ranked by walkers stranded when closed (distinct from the busiest and from
  each other), with counts, seed, method and timestamp. Case briefs quote the
  measured New Road numbers.
- Invariant: every lane id in every New Road case event exists in the New
  Road edge list and **none** is a Kapan lane, and no event is copied from
  Kapan's `CLOSURE_SEGMENTS`.

## 5. Viewer: site state and in-place swap

- Single `SITE` state; boot priority **URL `?site=` → localStorage
  `kapanSite` → `kapan`**; invalid values fall back to Kapan. Layer URLs come
  from `meta.data_base`; layer toggles availability from `meta.layers`;
  `tree_variants.json` stays shared.
- `switchSite(id)` (no reload): pause current run, bump a site epoch so late
  responses from the old site are dropped, fetch the new meta, rebuild 3D
  scene (buildings/green/facilities/trees, flat ground or contours), 2D
  fabric, labels, core boundary, home camera fit and case list; hide layer
  controls with no data (river, bridges, contours, slope, building use,
  Rhino on New Road); update title, header wordmark, `#flat2d` aria-label,
  data note and analysis kicker; then `POST /api/reset` with `site` and fresh
  **Normal day at t=0**; resume playback only if the previous run was playing.
- Every reset/step/toggle/export carries the active `site`.
- **URL:** New Road writes `?site=newroad` via `history.pushState` (Kapan
  drops the param, preserving unrelated query parameters); `popstate`
  switches sites without pushing; `kapanSite` stores the last choice.
- **Control placement:** compact two-button segmented control
  (`Kapan | New Road`, `aria-pressed`, ≥44 px tap targets) at the **top of
  the sidebar above "Scenarios"** — always visible on desktop, inside the
  sheet on phones. The header wordmark and document title name the active
  site: `Kapan Agents Based Modelling` / `New Road Agents Based Modelling`
  and short `Kapan ABM` / `New Road ABM`. Kapan's markup stays as today so
  existing tests pass unchanged.
- **Satellite/Cesium/mini-map** keep following `meta.reference` in UTM 45N;
  verified on both sites after a swap.
- **Offline/PWA:** per-site offline snapshot keys (`kapanOfflineState`
  unchanged for Kapan, `kapanOfflineState:newroad`), restored only when it
  matches the requested site. `sw.js` cache version bumped (`kapan-shell-v4`);
  New Road layers are runtime-cached on first visit, not precached. Asset
  query versions (`sim.css?v=`, `sim.js?v=`) bumped in `index.html`.

## 6. Docs

- `data/README.md`: New Road extract provenance/bbox, network and layer
  outputs, priors (class lighting, borrowed household size, fallback
  building heights), no-DEM note, derived-events method.
- `website/README.md`: site registry, `site` API field, static layout
  (`static/data/newroad/`), `--site` build commands.
- `docs-src/simulation-guide.md`: short "Two study sites" section (swap,
  cases, data limits) + rebuilt docs page. Kapan's thesis docs otherwise
  unchanged.

## Non-goals

- No new model mechanisms, no parameter fitting, no change to Kapan's
  network, numbers, cases or default URLs.
- No ML building infill, terrain/DEM, river or bridge data for New Road.
- No more than two sites (registry stays extensible, not generalised UI).
- No new runtime dependencies, bundler or page reload flow.

## Testing and verification

- **New tests:** New Road network area/connectivity/core containment; reference
  round-trip; layer build (height sources, fallback counts, empty stubs, no
  Kapan lane reuse); derived events deterministic, valid and on New Road
  lanes; API (`meta?site=newroad`, flat terrain, unknown site 400, switch on
  one session clears previous run, stateless step replay on New Road, export
  filename/summary); Kapan golden invariance.
- **Existing suite** stays green (`test_website_api`, `test_mobile_playwright`,
  `test_build_docs`, `test_build_study_network`, `test_geo_reference`,
  `test_contained_demand`, …).
- **Browser probes** at 1440×900 and 390×844: switch control, in-place swap
  to fresh Normal day, cases/layers/charts/analysis/export follow site,
  `?site=newroad` deep link + reload + Back, localStorage memory, satellite
  sync, 0 console errors, no horizontal overflow, ≥44 px targets on phones,
  header row/stage share and existing sheet geometry intact.
- **Deploy check:** Render `/health` commit equals pushed SHA; Vercel
  `/api/meta?site=newroad` and `/static/data/newroad/buildings.geojson`
  return 200.

## Risks and mitigations

- **Server refactor touches every Kapan path** → Kapan aliases + golden
  invariance test before any New Road feature work.
- **New Road OSM is larger (~18× Kapan raw)** → tighter box validation,
  contraction, compact GeoJSON; measure served bytes and Render memory.
- **Core box split piece / refuges outside containment** → drop or fix at
  build with explicit connectivity assertions; restrict refuges to reachable
  core junctions.
- **Borrowed priors could read as measurements** → labelled as priors in
  data note, UI and `data/README.md`.
- **Browser probes under CSP** → Playwright polling via `page.evaluate`, not
  `wait_for_function` strings.

## Confirmed defaults

1. Candidate boxes as above (network ~90 ha, core ~16.7 ha), adjusted at build
   if acceptance targets miss.
2. Origin = Bhugol Park centroid.
3. Household prior = borrowed Kapan 3.932, labelled as a prior.
4. Switch placement = top of sidebar / phone sheet.
5. Diagnostic lanes = derived from the New Road evacuation run and committed
   as `data/processed/newroad_events.json`.
