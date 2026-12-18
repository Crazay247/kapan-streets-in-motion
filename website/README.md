# Kapan Agents Based Modelling Simulation (live 3D Mesa website)

A pure-simulation website for the thesis: no literature, no long report — the
actual Mesa model (`src/kapan_abm`) runs server-side and this page drives it
tick by tick in the browser, on a 3D model of the real Kapan neighbourhood
built from OpenStreetMap via QGIS.

## Run it

From the project root (`kapan-streets-in-motion\`):

```powershell
uv sync --extra web
uv run python website/build_3d_data.py   # QGIS/GDAL export of the map layers (once)
uv run python website/server.py
```

Then open <http://127.0.0.1:8017>. Port/host can be changed with `PORT` /
`HOST` environment variables.

## Offline use (PWA)

The page is installable (manifest + icons) and reopens without a network: `/sw.js`
caches the shell, the map data and visited pages (network first, cache fallback)
and **never** caches `/api/*`. The last state the server sent is kept in
`localStorage` (`kapanOfflineState`), so when the simulation server is
unreachable the app still opens the map at that state, read-only - the Mesa model
runs on the server, so nothing can be stepped offline. A notice explains this and
offers a retry. Service workers need HTTPS (or `localhost`).

## What you can do on the page

- **Six named walker characters** — the model's six behavioural profiles,
  introduced as people rather than parameter rows. Colours are the
  Okabe–Ito colour-blind-safe palette, chosen to read against the white city.
  Attributes are presentation only; the behaviour is still the profile's
  stated weights.

  | Key | Character | Behaviour in the model |
  |---|---|---|
  | P0 | **Male**, direct routes | Direct routes first; light, crowd and stairs rarely change the choice. |
  | P1 | **Female**, strongest night detours | After dark, will walk twice the distance to stay lit; seeks busy, overlooked streets. |
  | P2 | **Child**, with an adult · slower pace | Accompanied trips (60 m/min); mild crowd and stair sensitivity. |
  | P3 | **Elderly**, avoids stairs and climbs | Slower (52 m/min); stepped passages are effectively impassable. |
  | P4 | **PWD**, step-free, clear lanes | Slowest pace (45 m/min); stairs effectively impassable, climbs cost most. |
  | P5 | **Sexual Minority**, safety-seeking at night | At night, detours to lit, busy, overlooked lanes; by day like the general population. |

  Walkers are flat, saturated board-game pawns on a coloured base disc, drawn
  in persona colour against the monochrome city; their size follows the
  camera just enough to stay readable (log-radius stops in
  `AGENT_SCALE_STOPS`: 0.65× at street zoom rising to 4.2× in plan).
  Male carries a backpack, Female a wide hat,
  Child a schoolbag, Elderly a walking cane, PWD a cap (seated profile), and Sexual Minority a briefcase. They bob
  as they move and turn to face their heading; arrived walkers fade,
  stranded ones turn near-black. **Hover any character** to meet them — name,
  archetype, behaviour line and state. The left panel keeps a minimal live
  ledger: one line per character with walking now, arrived and mean walk.

- **Individual walkers** — no two walkers of a character are identical: each
  draws one of three documented behaviour variants (cautious / typical /
  bold around the profile's prior), plus their own pace, following gap,
  lane position and an accompanied flag. The weighted mean stays at the
  profile prior; every spread is a labelled expert prior, not a measured
  distribution (`notes/impl_heterogeneity.md`). The thesis baseline runs
  with the spread at 0 and is bit-identical to the published numbers.

- **Seven simulation cases**, each mapped to real model levers — a scenario, a
  trip count and a seed, not invented physics:

  | No. | Case | Scenario | Trips |
  |---|---|---|---|
  | 01 | Normal day | `day` | 1,200 |
  | 02 | Dark lanes | `night_spine` | 1,200 |
  | 03 | All lanes lit | `night_spine_lighted` | 1,200 |
  | 04 | Lanes closed | `closure` | 1,200 |
  | 05 | Night crowd | `night_spine` | 2,000 |
  | 06 | All six together | `all_profiles` (website-only showcase) | 1,200 |
  | 07 | Dusk at 18:00 | `dusk` | 1,200 |

  The page opens on case 06, plays automatically, and shows the active case's
  brief as one quiet line under the case buttons (the watch-for sentence is
  the case button's hover title). Case 04 closes the three diagnostic
  dead-end lanes from the full run: `server.py` reads them from
  `outputs/demo/full/run.json` when present and otherwise falls back to the
  same three segment pairs bundled in the module, so the case works on a
  fresh clone and on the hosted deployment (where `outputs/` is not shipped).

- **Play / pause / step / reset** the live model (1 Mesa tick = 1 minute).
  Each case run takes ~30 model-minutes; stepping is one minute at a time.
  While playing, a finished run restarts automatically after a few seconds,
  so the streets are never left empty.

- **Real-world layers** (all from the cached OSM extract):
  - **Buildings** — 1,581 QGIS-exported footprints, extruded by their derived
    heights (see `static/data/buildings.meta.json`).
  - **Roads vs footpaths** — roads render as asphalt ribbons with sidewalk
    bands and kerbs; OSM `footway`/`path`/`cycleway` segments render as
    narrower, warmer-toned footpaths. Hover any segment for its name, class,
    width, length, lighting priors and walker count.
  - **Green space** — 6 mapped areas (park, playground, pitch, wood, meadow).
  - **Facilities** — 28 mapped places in six categories: civic (9), worship
    (7), education (6), health (3), food (2), safety (1). Hover a marker for
    its name and category.
  - **Trees** — 535 mapped-style canopies. OSM has **no** tree nodes in this
    extract, so all 535 are illustrative planting (street verges and park
    interiors) and labelled as such in `static/data/layers.meta.json`.
  - **River, bridges, contours** — the Dhobi Khola and Rudramati Khola
    centrelines (OSM `waterway`), bridge-tagged ways drawn as raised decks,
    and contour lines derived from the SRTM 90 m grid (diagrammatic: plan
    positions only, draped flat). Day/Night pills rerun the midday or
    spine-lit night case, and clicking an agent in the left panel isolates
    that cohort (routes saturated, others dimmed, its lanes glowing by its
    load; click again or close its traits panel to show everyone).

- **Focus block** — the core demand block is drawn darker, with a dashed
  boundary and an opening camera on it; the wider network stays walkable.

- **Smooth camera** — frame-rate-independent damped orbit with drag inertia,
  eased wheel/pinch zoom and right-drag pan; Orbit / Plan / Block presets.
  Colours, fonts and layout stay monochrome so the six agent colours and the
  map layers carry all the meaning.

- **Contained, home-based walkers** - every trip starts and ends inside the
  study boundary: each walker is given a *home* junction weighted by the
  houses snapped around it, routes only on the block's own streets, and
  arrived walkers stay at their homes (nothing auto-restarts; Replay starts
  another run). Origins, homes and the routing restriction are documented
  priors (`notes/impl_contained_demand.md`); the thesis baseline keeps the
  gravity demand.

- **Path heat** - the 2D map tints each lane by how many walkers have used it
  (warm ramp, legend included), and the Charts pane draws a grid heat map of
  the boundary area with the clumping readout: the share of all walking
  carried by the busiest 10 % of lanes and a Gini coefficient. These show
  where paths concentrate over the run, not who is on a lane right now.

- **3D / 2D switch** above the map. 2D draws the same live simulation
  north-up on a flat light map: thin grey streets (darker and wider inside
  the study boundary, which is outlined brick red), profile-coloured walker
  dots, dashed red closed lanes, a compact legend and the scale bar. Drag to
  pan, wheel or pinch to zoom, double-click to refit; arrow keys pan and
  `+`/`−` zoom. The case, clock, speed and play state carry across the
  switch, the 3D scene is kept (rendering pauses, nothing is rebuilt), and
  the chosen view is remembered in `localStorage["kapanViewMode"]`.

- **Click any lane to close it** (click again to reopen; closed lanes get
  black blocks). Walkers reroute on their next tick; if the lane was their
  only way out they are stranded — the model's real behaviour.

- **The map key** in the stage corner explains the place categories and the
  ground colours; toggles hide trees or facilities. The dock shows clock-end
  totals — walking, arrived, stranded, mean walk of arrivals — while the left
  ledger breaks the run down per character (now / arrived / avg min) and
  ends with the share of distance walked on unlit streets and the reroute
  count. The Charts headline strip mirrors those live counts and the
  mean walk, and the full minute-by-minute run history rides in the
  Download ZIP (`timeseries.csv`).
  A quiet download button beside Reset exports the current run as a
  ZIP (`summary.json`, `trips.csv`, `edges.csv`, `edges_by_profile.csv`,
  `timeseries.csv`) with the same shape as a CLI run folder.

- **The parameter lab** is a hidden sandbox for the six behavioural
  priors, opened with `#lab` in the URL or the **L** key (Esc hides it; L
  again reopens it). The **Agents** button in the top toolbar opens the
  same controls as a large pop-up: character list on the left, sliders
  (night lighting, crowd preference, climbs, descents, stairs, speed) for
  the selected character on the right. It has one row per character with `w_unlit`,
  `w_crowding`, `step_penalty_m` and `speed_m_per_min`, plus the
  population shares of the running case, normalised to 100 %. **Apply**
  rebuilds the same case at t + 0 with those values; **Priors**
  discards them. Weights are read when a route is planned, so nothing
  changes mid-tick. Any modified run is labelled: a `modified priors`
  badge in the header, `params.overridden` in every snapshot, a `lab`
  block in the exported `summary.json`, and `-lab` in the ZIP filename.
  Enabled by default (including on the public Vercel deployment) — overrides
  travel with each request and restart only that visitor's replayed run, so
  the published priors are never rewritten; \`KAPAN_LAB=0\` disables the
  endpoint entirely. Out-of-range values are
  refused, never clamped.

## How it works

`website/server.py` is a small FastAPI app holding **one** `KapanModel` in
memory. `POST /api/step` advances it and returns a compact snapshot (wire
format v2: agents as `[id, x, y, profileIndex, status, nextNodeIndex]` rows
with the profile labels listed once, positions interpolated along the current
segment from the distance budget) plus a server-computed summary — overall and per
character (active / arrived / stranded / mean walk / share unlit) — so the
browser never recounts agents. The snapshot also carries that run's
`series` (simulated minutes, walking, arrived, stranded, mean walk) read
from `model.timeseries()`, which is what the two sidebar charts plot; a
reset starts a fresh series. `POST /api/reset` rebuilds it from a fresh
OSM-derived network with the chosen scenario applied; `POST /api/toggle`
calls the model's real `close_edges`/`reopen_edges`. `POST /api/export`
accepts the same run identity the page sends with every step and returns the
run artefacts as a ZIP. Demand reuses the demonstration's fixed gravity
trips (OD seed 20261208, all trips originating in the core study block), so the website and the reports
describe the same people. `/api/meta` carries the personas, cases and edge
widths/classes the page draws.

The 3D fabric comes from QGIS: `website/build_3d_data.py` runs QGIS 3.38.1's
bundled `ogr2ogr` (GDAL 3.9.1) on `data/raw/osm/kapan_area.osm`, reprojects
to UTM 45N, and writes the GeoJSON layers plus `layers.meta.json`:

| File | Contents |
|---|---|
| `static/data/buildings.geojson` | 1,581 building footprints with derived heights |
| `static/data/green.geojson` | 6 green polygons with kind + name |
| `static/data/facilities.geojson` | 28 facility points with name, kind, category |
| `static/data/trees.geojson` | 535 tree points (all illustrative) |
| `static/data/river.geojson` | 2 waterway centrelines (Dhobi Khola + Rudramati Khola) |
| `static/data/bridges.geojson` | 4 bridge-tagged ways |
| `static/data/contours.geojson` | 27 SRTM-derived contour lines (diagrammatic, draped flat) |
| `static/data/elevation_grid.json` | SRTM 90 m grid the contours derive from |

Building heights: 259 from OSM `building:levels` × 3.1 m, 2 amenity fallback
(9 m), 1,320 default 2-storey (6 m) — per-feature source codes in
`buildings.geojson` and summarised in `buildings.meta.json`. The page
renders with a locally vendored Three.js (`static/vendor/`, no CDN) as
merged building prisms, ribbon roads, triangulated green areas and
instanced people, trees and markers.

## Terrain, calibration and sensitivity (model tooling)

- **Terrain pipeline** — `scripts/build_terrain.py` (extra: `terrain`)
  samples a fine DEM along every segment into
  `data/processed/kapan_block_terrain.csv` plus a viewer heightmap. No DEM
  is supplied yet, so gradient weights are inert and the flat baseline is
  bit-identical; `--srtm-fallback` writes SRTM-tagged values the model
  refuses as lane-level slope.
- **Calibration harness** — `scripts/calibrate.py` compares simulated
  segment shares with observed counts under the contract in
  `data/README.md` (template: `data/observed_counts_template.csv`), with a
  recorded train/hold-out split. It labels a run calibrated only on purely
  real field data.
- **Sensitivity + ensembles** — `scripts/sensitivity.py` (one-at-a-time
  tornado CSV/SVG) and `scripts/run_ensemble.py` (median/p10/p90
  intervals). On the current network the step-penalty and gradient sweeps
  return exactly zero effect — there are no mapped steps and no DEM yet.

## Local 2D research dashboard (optional)

`app_2d.py` is a local Solara dashboard over the *same* model: flat street
network, coloured walkers and live Altair charts, with the seven
demonstration scenarios, a trip count and a route seed. It is a research
view only — `solara` and `altair` live in the `research` extra of
`pyproject.toml`, never in `requirements.txt` or the Vercel build:

```powershell
uv sync --extra research
uv run --extra research solara run app_2d.py
```

## Data you still need to supply

| Data | Where it goes | Then run |
|---|---|---|
| Fine DEM ≤5 m (drone DSM/DTM or rasterised survey contours), EPSG:32645 GeoTIFF | `data/raw/dem/` (git-ignored) | `uv sync --extra terrain` → `uv run python scripts/build_terrain.py` → `uv run python website/build_3d_data.py` |
| Field-audited lamps, steps, surfaces, footpaths, obstructions | New columns on the network CSV per `notes/impl_network.md` (only behind a weight) | Rebuild network; register sources in `data/README.md` |
| Pedestrian counts at named segments/times | CSV under the contract in `data/README.md` (template provided) | `uv run python scripts/calibrate.py --observed … --simulated …` |

To regenerate the demonstration *with* terrain once a DEM exists, run
`scripts/run_ensemble.py --network data/processed/kapan_block_terrain.csv`;
the no-terrain run stays the labelled baseline (`outputs/baseline_no_terrain/`).

## Documentation pages (`/docs`)

The same app serves a research documentation section at `/docs`
(overview, thesis & proposal, study area, ODD model, data register,
behaviour & parameters, experiments & results, implementation,
simulation guide, references, roadmap) alongside the simulation at `/`.
Swagger UI is disabled (`docs_url=None`) so `/docs` belongs to the
documentation, not FastAPI's explorer.

```powershell
uv run python scripts/build_docs.py   # renders website/docs-src/ + vault data
uv run python website/server.py       # then open /docs
```

`scripts/build_docs.py` reads the curated Markdown in `website/docs-src/`
plus the canonical thesis vault next to this repo (`../Agentic Simulation
Thesis/outputs/demo/full/` for results CSVs, figures, report and
animation; `../figures/` and `../Kapan Thesis References/` for proposal
figures and the bibliography) — defaults assume that layout; use
`--vault`/`--workspace` or `KAPAN_THESIS_VAULT`/`KAPAN_WORKSPACE` env
vars otherwise. Missing inputs fail the build loudly, naming every
missing path, and nothing is written. Results tables, galleries,
references and the milestone table are generated from those data files
at build time, so re-running the demonstration and rebuilding refreshes
this site automatically.

Generated output lands in `website/static/docs/` and is **git-ignored**:
the documentation mirrors the vault locally and stays private. Where it
was not built (the public Vercel deployment), `GET /docs` and
`GET /docs/<page>` return a short not-built notice instead of an error,
and the simulation routes are untouched. Design and rationale:
`docs/superpowers/specs/2026-12-15-kapan-research-docs-design.md`.

## Putting it online

Two kinds of host, and the app supports both from one codebase:

**Render** (stateful, the authoritative Mesa backend): `render.yaml` describes
the service; `uvicorn website.server:app --host 0.0.0.0 --port $PORT` with
dependencies from `requirements.txt`. The process keeps one Mesa model per
visitor session (`X-Kapan-Session`, an id the page stores in localStorage)
in a small LRU, so different people never control the same run and a reload
resumes it. `GET /health` answers without building a model (Render's health
check and cold-start probes). The free plan sleeps after 15 minutes idle
(the page shows a "waking" hint and retries) and does not survive a restart:
in-memory runs are temporary by design.

**Vercel** (serverless): the repo is configured for it — `[tool.vercel]
entrypoint = "website.server:app"` in `pyproject.toml`, runtime dependencies
in `requirements.txt`, and `vercel.json` sets a 60s function duration for
`website/server.py`. Import the GitHub repo in Vercel and deploy. Because
serverless instances are disposable, `/api/step` is stateless there: the page
sends its run identity (scenario, seed, trips, minute, closure-event log)
with every step and the server replays deterministically on whichever
instance answers (verified bit-identical after a cold restart).

**Split deployment (Vercel page → Render API)**: the frontend is plain
JavaScript with no build step, so an environment variable cannot reach the
browser by itself. Set `KAPAN_API_BASE` (or `VITE_API_BASE_URL`, the name the
Vercel project already uses) on the Vercel project to the Render URL; the
server injects it into the page (`window.KAPAN_API_BASE`) and only `/api`
requests move cross-origin (the page and its static data stay on Vercel).
The Render service allows the Vercel origin via CORS
(`KAPAN_ALLOWED_ORIGINS`, default `https://ai-ioe.vercel.app` plus localhost,
preview URLs by pattern). With no variable set the app is same-origin, which
is how Render and local development run. Optional tuning:
`KAPAN_MAX_SESSIONS` (default 4) and `KAPAN_SESSION_IDLE_S` (default 1800).

Honest limits: no accounts or persistence (a restart drops runs), sessions
are capped by memory, and OSM's green and tree coverage here is sparse, so
the trees are explicitly illustrative and the green polygons are the only
mapped ones; behavioural weights, lighting priors and demand remain the
demonstration's stated assumptions, nothing here is calibrated against field
counts.
