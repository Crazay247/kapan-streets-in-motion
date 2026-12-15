# Kapan — Streets in Motion (live 3D Mesa website)

A pure-simulation website for the thesis: no literature, no long report — the
actual Mesa model (`src/kapan_abm`) runs server-side and this page drives it
tick by tick in the browser, on a 3D model of the real Kapan neighbourhood
built from OpenStreetMap via QGIS.

## Run it

From the project root (`Agentic Simulation Thesis\`):

```powershell
uv sync --extra web
uv run python website/build_3d_data.py   # QGIS/GDAL export of the map layers (once)
uv run python website/server.py
```

Then open <http://127.0.0.1:8017>. Port/host can be changed with `PORT` /
`HOST` environment variables.

## What you can do on the page

- **Six named walker characters** — the model's six behavioural profiles,
  introduced as people rather than parameter rows. Colours are the
  Okabe–Ito colour-blind-safe palette, chosen to read against the white city.
  Attributes are presentation only; the behaviour is still the profile's
  stated weights.

  | Key | Character | Behaviour in the model |
  |---|---|---|
  | P0 | **Dawa**, the Courier | Pure shortest path; ignores light, crowd and steps. The control case. |
  | P1 | **Sita**, the Shopkeeper | Daytime errands; mildly avoids crowds, small stair penalty. |
  | P2 | **Ramesh**, the Commuter | After dark, walks half again as far to stay lit; crowd is reassurance. |
  | P3 | **Anita**, the Late Student | After dark, will walk twice the distance to stay lit; the geography-of-fear profile. |
  | P4 | **Budi**, walking with a child | Slower (52 m/min); stepped passages are effectively impassable. |
  | P5 | **Kiran**, emergency egress | Shortest known route; lighting and comfort stop mattering. |

  Walkers are board-game pawns, deliberately oversized (~3.6× life-size) and
  drawn in flat, saturated persona colour on a coloured base disc, so they
  read at block scale against the monochrome city: Dawa carries a courier
  backpack, Sita wears a wide shopkeeper hat, Ramesh carries a briefcase,
  Anita a student backpack, Budi walks with a small child beside her, and
  Kiran wears a white emergency helmet. They bob as they move and turn to
  face their heading; arrived walkers fade, stranded ones turn near-black.
  **Hover any character** to meet them — name, archetype, behaviour line and
  state. The six are also introduced in colour cards at the top of the panel
  ("Meet the six agents"), above the run controls.

- **Six simulation cases**, each mapped to real model levers — a scenario, a
  trip count and a seed, not invented physics:

  | No. | Case | Scenario | Trips |
  |---|---|---|---|
  | 01 | Midday errands | `day` | 1,200 |
  | 02 | Evening, spine lit | `night_spine` | 1,200 |
  | 03 | Light every lane | `night_spine_lighted` | 1,200 |
  | 04 | Close the bazaar lane | `closure` | 1,200 |
  | 05 | Night crowd | `night_spine` | 2,000 |
  | 06 | All six, one street | `all_profiles` (website-only showcase) | 1,200 |

  The page opens on case 06, plays automatically, and lists what to watch
  for under each brief.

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

- **Focus block** — the core demand block is drawn darker, with a dashed
  boundary and an opening camera on it; the wider network stays walkable.

- **Smooth camera** — frame-rate-independent damped orbit with drag inertia,
  eased wheel/pinch zoom and right-drag pan; Orbit / Plan / Block presets.
  Colours, fonts and layout stay monochrome so the six agent colours and the
  map layers carry all the meaning.

- **Click any lane to close it** (click again to reopen; closed lanes get
  black blocks). Walkers reroute on their next tick; if the lane was their
  only way out they are stranded — the model's real behaviour.

- **The map key** in the stage corner explains the place categories and the
  ground colours; toggles hide trees or facilities. Live stats show clock,
  walking/arrived/stranded, mean walk of arrivals and per-character counts.

## How it works

`website/server.py` is a small FastAPI app holding **one** `KapanModel` in
memory. `POST /api/step` advances it and returns agent positions
(interpolated along their current segment from the distance budget);
`POST /api/reset` rebuilds it from a fresh OSM-derived network with the
chosen scenario applied; `POST /api/toggle` calls the model's real
`close_edges`/`reopen_edges`. Demand reuses the demonstration's fixed gravity
trips (OD seed 20261208, out-and-back), so the website and the reports
describe the same people. `/api/meta` carries the personas, cases and edge
widths/classes the page draws.

The 3D fabric comes from QGIS: `website/build_3d_data.py` runs QGIS 3.38.1's
bundled `ogr2ogr` (GDAL 3.9.1) on `data/raw/osm/kapan_area.osm`, reprojects
to UTM 45N, and writes four compact GeoJSON layers plus `layers.meta.json`:

| File | Contents |
|---|---|
| `static/data/buildings.geojson` | 1,581 building footprints with derived heights |
| `static/data/green.geojson` | 6 green polygons with kind + name |
| `static/data/facilities.geojson` | 28 facility points with name, kind, category |
| `static/data/trees.geojson` | 535 tree points (all illustrative) |

Building heights: 259 from OSM `building:levels` × 3.1 m, 2 amenity fallback
(9 m), 1,320 default 2-storey (6 m) — per-feature source codes in
`buildings.geojson` and summarised in `buildings.meta.json`. The page
(`website/static/index.html`) renders with a locally vendored Three.js
(`static/vendor/`, no CDN) as merged building prisms, ribbon roads,
triangulated green areas and instanced people, trees and markers, so it stays
a single drop-in static file served by the app.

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

**Vercel** (serverless): the repo is configured for it — `[tool.vercel]
entrypoint = "website.server:app"` in `pyproject.toml`, runtime dependencies
in `requirements.txt`, and `vercel.json` sets a 60s function duration for
`website/server.py`. Import the GitHub repo in Vercel and deploy; no build
command or environment variables are needed. Because serverless instances
are disposable, `/api/step` is stateless: the page sends its run identity
(scenario, seed, trips, minute, closure-event log) with every step and the
server replays deterministically on whichever instance answers (verified
bit-identical after a cold restart). Expect the first step on a cold
instance to take a moment while it rebuilds and replays.

Any host that runs a Python process works too, e.g. Render/Fly/Railway/a VPS:

```powershell
uv sync --extra web
uvicorn website.server:app --host 0.0.0.0 --port $PORT
```

Honest limits: one shared simulation for all visitors (no sessions, no
accounts, no persistence) — right for a defence demo or classroom, not a
public multi-user service. OSM's green and tree coverage here is sparse, so
the trees are explicitly illustrative and the green polygons are the only
mapped ones; behavioural weights, lighting priors and demand remain the
demonstration's stated assumptions, nothing here is calibrated against field
counts.
