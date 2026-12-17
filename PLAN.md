# PLAN — Kapan pedestrian ABM

Status legend: **done** · **next** · **blocked** (waiting on something outside
the code) · **later** (deliberately deferred)

*Last updated: 2026-12-14*

## Where we are

The toy model and the first real-Kapan demonstration are implemented. The
neighbourhood graph is derived from a cached OpenStreetMap extract; buildings
and facilities feed a synthetic one-way demand matrix (all trips originate
inside the core study block); the model runs
seven scenarios with explicit expert priors, ensemble seeds and a sensitivity
sweep. The full demonstration (40 seeds × 1,200 trips across seven scenarios)
and its proposal-formatted DOCX/PDF report were completed and checked on
2026-12-08. A separate six-page, image-led visual atlas was then generated
from the same run, with dark map plates for the wider network, core block,
scenario shifts, lighting priors and closure diagnostic. The run folder
retains the provenance, CSVs, 14 original figures, animation and both reports.
A Mesa performance pass (2026-12-14, `notes/impl_mesa_performance.md`) then
replaced per-pedestrian Dijkstra searches with cached single-source routing
trees, O(1) active/arrival bookkeeping, and opt-in parallel ensembles —
verified bit-identical results, ~2.7× faster under profiler — and a live
website (`website/`, FastAPI + Three.js) now runs the real model in the
browser for demonstration, rebuilt the same day as a focused 3D view of the
Kapan core: QGIS-exported OSM building footprints, green space and facilities
(illustrative street trees, since OSM maps none), roads drawn as asphalt
ribbons against distinct footpaths, the six walker profiles as named,
colour-coded characters in the Okabe–Ito palette, a damped/inertial orbit
camera, and six named simulation cases over the original scenarios plus a
website-only all-profiles showcase. These are **demonstration results, not measured
findings**: there are no
field counts, audited lighting data or vignette-estimated weights yet.

The next honest step is field data — count points, lighting and steps — not
further agent complexity. See [`experiments/README.md`](experiments/README.md)
for the demonstration-versus-validation distinction and
[`outputs/demo/full/README.md`](outputs/demo/full/README.md) for the run results.

## Milestones

| # | Milestone | Status | Blocked on |
|---|---|---|---|
| 1 | Toy network + walking agents + route choice + tests | **done** | — |
| 2 | First real-neighbourhood graph from cached OSM, exported to the CSV contract | **done (first pass)** | Field verification of geometry, widths and missing steps remains |
| 2b | Terrain: DEM → per-edge elevation/gradient (`scripts/build_terrain.py`), directed routing, Tobler speed prior | **done (demonstration level)** | A ≤5 m DEM in `data/raw/dem/`; field validation of elevations pending. Until then gradient weights are inert and baseline results are bit-identical |
| 3 | Observed pedestrian counts at named segments / times | **next** | Field survey; the counts format is in `data/README.md` |
| 4 | Validation of stage 1 against those counts | **later** | Milestones 2 + 3 |
| 5 | Route-choice weights estimated from the vignette survey | **blocked** | Survey instrument + ~120 responses + a discrete-choice model run outside this repo |
| 6 | Time-of-day demand profile instead of "everyone leaves at t=0" | **blocked** | Count data at more than one hour (milestone 3) |
| 7 | Connectivity stress test: lane closure and stranded trips | **done (diagnostic only; full demo 2026-12-08)** | Not an earthquake or evacuation model; see `experiments/README.md` |
| 8 | Specific intervention comparison (lighting, new exit, widened lane) | **later** | Milestones 3–5; demonstration lighting priors are not decision evidence |
| 9 | Learning / adaptive agents, LLM or otherwise | **later** | Milestones 4–5. The proposal itself frames this as future work; building it first inverts the thesis. |

## Open decisions (need a human answer, not a code answer)

1. **What is the unit of validation?** Per-segment counts, per-route counts, or
   travel times? Counts are the only one obtainable without tracking people,
   so the default assumption is counts — confirm before the field survey.
2. **How much of the neighbourhood belongs in the model boundary?** The core
   rectangle alone produces seven disconnected fragments; the demonstration
   therefore models the surrounding street network and reports the core flag
   separately. Fieldwork should confirm the appropriate extent.
3. **Is earthquake evacuation in scope for this thesis?** The current closure is
   only a connectivity diagnostic. A seismic model needs a separate damage,
   evacuation and validation logic; do not treat the closure result as one.
4. **Weight heterogeneity.** Roughly 120 vignette responses cannot support
   separate weights for every group named in the proposal. Decide which two or
   three contrasts are estimable and drop the rest, or state the pooling
   assumption explicitly.

## Verification gate for every change

```powershell
uv sync --extra web --extra dev
uv run python -m pytest
```

Any new numerical behaviour gets a test whose expected value is derived **on
paper** from the stated inputs (see the docstrings in `tests/test_route_choice.py`
for the pattern: segment lengths and weights multiplied out by hand). A test
that asserts "whatever the code currently prints" is not a test.

## Deliberate non-goals

- No LLM agents until milestones 4–5 are done. (The live website in `website/` is a
  demonstration viewer for the same model, not a product surface; see
  `website/README.md`.)
- No GIS dependency in the core install. `uv sync --extra gis` adds GeoPandas /
  OSMnx when the study-area export needs it; the model itself stays on
  NetworkX + Mesa so it runs anywhere. Rasterio lives only in the `terrain`
  extra (`scripts/build_terrain.py`).
