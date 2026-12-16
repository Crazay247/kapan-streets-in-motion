# Implementation & reproducibility

How the code is organised, the contracts it relies on, the performance
work that made the ensembles affordable, and the rules that keep every
thesis number traceable to a run.

## Code map

| File | Responsibility | Key inputs → outputs |
|---|---|---|
| `src/kapan_abm/route_choice.py` | The cost model — the only place behaviour enters. `RoutePreferences` weights + perceived-cost formula. | preference weights → per-segment perceived cost |
| `src/kapan_abm/profiles.py` | The six named behavioural profiles (P0–P5), rationale text, and scenario population shares. | literature mechanisms → labelled prior profiles |
| `src/kapan_abm/network.py` | Graph construction (toy block + CSV loader), the edge-CSV contract, validation. | edge CSV → routable NetworkX graph; rejects disconnected / zero-length graphs |
| `src/kapan_abm/agents.py` | `Pedestrian`: least-perceived-cost routing, distance-budgeted continuous walking (segment position, keep-left lane, optional jitter/interaction), reroute-on-closure, stranded recording. | prefs + route → arrivals, travel times, distances |
| `src/kapan_abm/geometry.py` | `Polyline`: arclength parameterisation of a segment's drawn geometry (point, heading, projection, sub-line, junction-anchored construction). | edge geometry → position at any arclength |
| `src/kapan_abm/model.py` | `KapanModel`: clock, demand, scenario toggles, directional + undirected segment counts, `run_until_clear()`. | network + trips + scenario → trip/edge/time-series records |
| `src/kapan_abm/demand.py`, `scenarios.py` | Gravity trip generation from buildings/facilities; the seven scenario definitions and lighting/crowding priors. | OSM-derived tables → trip lists, scenario settings |
| `src/kapan_abm/ensemble.py` | Monte-Carlo replication over explicit seeds; opt-in parallel ensembles. | seed list + model kwargs → per-seed summaries, median + interval |
| `src/kapan_abm/__main__.py` | CLI and run-folder writer. | flags (trips, seed, replications, `--close`, `--csv`) → `summary.json`, `trips.csv`, `edges.csv`, `timeseries.csv` |
| `scripts/run_demo.py` | Real-network demonstration: seven scenarios, ensembles, sensitivity sweep, figures, animation. | processed network + seeds → `outputs/demo/full/` with `run.json` provenance |
| `scripts/build_terrain.py` | Samples a ≤5 m DEM along every segment into elevation/gradient columns + viewer heightmap; SRTM fallback is tagged and refused by the model. | DEM GeoTIFF → `kapan_block_terrain.csv` + `heightmap.json` |
| `scripts/calibrate.py` | Compares simulated segment shares with observed counts (train/hold-out split); refuses a "calibrated" label on non-real data. | counts CSV + edges CSV → report JSON/Markdown |
| `scripts/sensitivity.py` / `scripts/run_ensemble.py` | One-at-a-time weight sweeps with tornado output; ensemble runs with median/p10/p90 intervals. | network + seeds → CSV/SVG/JSON reports |
| `scripts/build_report.py` | Proposal-formatted DOCX report built from a run folder, so document numbers stay tied to their run. | run folder → DOCX (export to PDF via Word) |
| `website/server.py` | FastAPI app holding one live `KapanModel`; stateless step-sync for serverless hosting; serves `/` and `/docs`. | HTTP requests → agent-position snapshots |
| `website/build_3d_data.py` | QGIS/GDAL export of the 3D map layers from the cached OSM extract. | `kapan_area.osm` → `website/static/data/*.geojson` + meta JSONs |
| `scripts/build_docs.py` | This documentation: renders `website/docs-src/` and generates tables/galleries/references from the thesis vault. | vault + repo sources → `website/static/docs/` (git-ignored) |

## The network contract

One row per undirected segment, CSV, UTF-8, header:

```
u,v,length_m,u_x,u_y,v_x,v_y,width_m,lit,steps,crowding,passable,name,kind
```

- `u`, `v` are short stable junction ids — they appear in every output
  table, so digitise ids once and never renumber casually.
- Coordinates are **projected metres** (UTM 45N / EPSG:32645 for Kapan).
  Lat/lon exports fail silently: a degree there is ~96 km, so lengths
  come out absurd rather than erroring.
- `length_m` is plan length; leaving it 0 lets the loader derive it from
  coordinates — the one always-recoverable error.
- Booleans accept `true/false`, `yes/no`, `1/0`.

The three mistakes that bite, all documented in `impl_network.md`:
**disconnected graphs** (one junction digitised twice under different
ids — validation stops the run; fix the ids, never merge by hand in the
model), **doubled segments** (a street entered in both directions;
NetworkX silently keeps one parallel edge — deduplicate on
`(min(u,v), max(u,v))`), and **wrong CRS** (total length in the hundreds
says the layer is in degrees). Sanity targets before wiring a network
in: total length within ~10% of the measured street length, every
junction reachable, no segment under 2 m.

## Performance work (2026-12-14)

Profiling showed spawn — one Dijkstra search **per pedestrian** —
consuming 81% of a benchmark run. The optimisation pass
(`notes/impl_mesa_performance.md`) changed computation, never behaviour:

1. **Cached single-source routing trees.** Perceived cost is
   precomputed once per profile; one single-source Dijkstra per
   (profile, source junction) replaces one search per pedestrian —
   the predecessor tree is the same one target-terminated search
   follows.
2. **O(1) bookkeeping** — finished-id set for active counts, running
   arrival sum, set-backed stranding checks — replacing per-tick
   population scans.
3. **Cached live edge data**, so each step fetches a segment's data
   once while mid-run closures still take effect immediately.
4. **Opt-in parallel ensembles** (`--workers N`); serial stays default
   and explicit seeds keep streams identical either way. Mesa's
   `batch_run` was deliberately not used: its SeedSequence-drawn seeds
   would change the published demonstration's streams.

Verification was equivalence, not vibes: the benchmark summary stayed
bit-identical, 7,758 origin–destination–profile route comparisons
showed 0 differing routes, and `tests/test_mesa_performance.py` pins
routing equivalence, cache invalidation on close/reopen, and
parallel == serial. Rule of thumb recorded in the note: parallelism
only pays from roughly 40+ seeds.

## The website server

`website/server.py` is a small FastAPI app. The browser never
reimplements the model; the server owns one real `KapanModel` and
returns interpolated agent positions per tick (1 tick = 1 minute).

| Endpoint | Purpose |
|---|---|
| `GET /api/meta` | Personas, cases, scenarios, edge geometry/classes/widths the page draws |
| `POST /api/reset` | Rebuild the model for a scenario/seed/trip count |
| `POST /api/step` | Advance to a requested minute (stateless sync, below) |
| `POST /api/toggle` | Close/reopen one segment via the model's real closure logic |
| `GET /api/state` | Current snapshot (auto-creates a day run on first call) |
| `GET /`, `GET /docs…` | Simulation page; generated documentation or the not-built notice |

**Stateless step sync (Vercel).** Serverless instances are disposable,
so `/api/step` carries no session: the page sends its run identity
(scenario, seed, trips, minute, closure-event log) with every step,
and the server reuses its cached model or rebuilds and replays the
event log deterministically — verified to reproduce bit-identical
agent positions after a cold restart. Deployment is configured in
`pyproject.toml` (`[tool.vercel] entrypoint = "website.server:app"`)
and `vercel.json`; runtime dependencies are mirrored in
`requirements.txt`, and the documentation build (`markdown`, dev-only)
is intentionally not among them. Keyboard operation of the page
(camera, presets, play/pause) is documented in the Simulation guide.

## Reproducibility rules

1. **A single run is an anecdote.** Report ensembles: seed list
   recorded, median plus interval — `ensemble.py` exists for that.
2. **Behaviour comes from evidence, not tuning.** Demonstration
   profiles are labelled expert priors (`prior:*`); the zero-weight
   `baseline_shortest_path` remains the geometry reference.
3. **A number in the thesis must be traceable to a run folder.** Every
   run stamps its exact parameters and seed into `summary.json` /
   `run.json`; reports and figures are generated from those folders,
   never typed from memory.
4. **Tests derive expected values on paper first.** New numerical
   behaviour gets a test whose expected value is hand-multiplied from
   the stated inputs (see `tests/test_route_choice.py`); a test that
   asserts whatever the code currently prints is not a test.

## How to run

```powershell
uv sync --extra dev --extra web        # + --extra report / --extra gis as needed
uv run python -m pytest                # full test gate
uv run python -m kapan_abm --pedestrians 200 --seed 7   # toy-block run
uv run python scripts/run_demo.py --seeds 40 --trips 1200 --out outputs/demo/full
uv run python scripts/build_docs.py    # rebuild this documentation
uv run python website/server.py        # http://127.0.0.1:8017
```

## Sources

- `notes/impl_network.md` — edge-CSV contract and failure modes.
- `notes/impl_mesa_performance.md` — performance pass and its
  bit-identical verification.
- `website/README.md` — website behaviour and deployment notes.
- Module docstrings under `src/kapan_abm/` — code map responsibilities.
