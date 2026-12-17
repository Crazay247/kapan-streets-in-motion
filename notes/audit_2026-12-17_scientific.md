# Scientific audit — Kapan pedestrian ABM

Read-only audit requested before any model change. Commit `aad6aa8` (shared
tree; no model file touched). Every source in `src/kapan_abm/`, every test
file, `scripts/{run_demo,run_ensemble,sensitivity,calibrate,build_study_network}.py`,
and the project registers (`PLAN.md`, `README.md`, `data/README.md`,
`notes/impl_route_choice.md`, `docs/model_description.md`,
`docs/proposal_alignment.md`, `experiments/README.md`, `notes/impl_*`) was
read; the processed network was measured directly for the counts below.

**Verdict in one paragraph.** This is a working, well-documented demonstration
model, not yet an empirically calibrated or validated one. Its strongest
scientific asset is that it refuses to overclaim: zero-weight baselines,
`prior:*` labels, a calibration harness that refuses the word "calibrated" on
anything but real field counts, a DEM gate that rejects SRTM as lane slope,
and a data register that separates measured from inferred layers. Its weakest
point is the one the author already names: there are **no Kapan field
observations** (counts, speeds, lighting, steps, widths), so nothing in the
model has been validated against reality, and on the real network the only
behavioural term that currently changes a route is lighting.

---

## A. Agent architecture

**Representation.** `Pedestrian(mesa.discrete_space.CellAgent)` (`agents.py`).
Each walker holds the trip (`origin`, `destination`), a frozen
`RoutePreferences` profile, speed, a planned path, walked distance, arrival
time, cumulative unlit/stepped metres, climb/descent, reroute count, and
continuous state (segment, metres along it, lane offset, heading) added by the
movement core. It walks by distance budget (`speed × dt`), segment by segment,
so travel time is in real metres-per-minute; arrival is interpolated within
the tick instead of rounded up.

**Profiles.** Six demographic archetypes (`profiles.py`): male, female, child,
elderly, PWD, sexual minority. Each carries a weight vector, a rationale
naming its mechanism, and a population share per scenario. All weights are
labelled author-defined priors. Per-walker variation (`variation.py`: three
routing variants per profile plus micro-variation) exists but is **off by
default** and on at 0.25 in the website only.

**Initialisation.** All trips depart at t = 0 in the baseline (an optional
`departure_window_min` staggers them; the website scenarios do). Origin and
destination come from `demand.py` (gravity, contained-home, or evacuation
trips). Route is planned at departure through cached single-source Dijkstra
trees per (profile, origin).

**Movement and interaction.** Continuous along the drawn polyline, keep-left
lane offset, optional sub-steps, optional density slowdown and one-leader
lookahead, optional emergent crowding, optional speed jitter. In the published
baseline and in the real-network demonstration runs, **interaction is off**:
walkers do not slow each other, overtake or queue. There is no collision
avoidance, no crossing behaviour and no two-way conflict model beyond the
lane offset. The code says this plainly (`docs/model_description.md` §3–5);
no claim of realistic pedestrian interaction should be made from it.

**Assessment.** The architecture is clean (Mesa space, cached routing trees,
O(1) bookkeeping) and the interaction layers are implemented and tested, but
they are priors switched on for the website view, not a validated micro-model.
The honest description today is *network-level route-choice ABM with a
diagrammatic movement layer*.

## B. Environmental representation

**Network.** `StreetNetwork` (NetworkX) built from the OSM extract by
`scripts/build_study_network.py`, loaded via the documented edge-CSV contract
(`network.py`). Measured on `data/processed/`:

| Quantity | Value |
|---|---|
| Junctions / segments | 341 / 397 |
| Total length | 20.82 km |
| Modelled extent | 89.75 ha |
| Core block | 15.64 ha, 66 segments, 3,593 m, 51 junctions |
| Segment widths | 1.2–7.0 m, median 3.5 m |
| Segments flagged steps | **0** |
| Segments lit under the class prior | 343 / 397 |

**Intersections** are graph junctions; connectivity is NetworkX adjacency,
validated (self-loops, zero-length rows, disconnected components are errors).
**Barriers** are `passable` flags (closure scenario, click-to-close in the
viewer) and the navigation bound.

**Widths** come from OSM `width` where present, otherwise a per-class fallback
(`WIDTH_BY_CLASS` in the builder). The split between real and fallback is
**not recorded per edge**, so a reader cannot tell which lanes are measured.
That is a fixable data-quality gap (a `width_source` column).

**Missing pedestrian infrastructure.** OSM in this extract has no mapped
steps inside the core, no `lit` tags, and only 39 of 341 junctions touch a
named road. 222 inferred alley candidates (medial axis between footprints)
were generated but are deliberately **not** loaded by the model. ML building
footprints are viewer-only. The GIS data-quality position is therefore:
geometry is OSM first-pass (not field-verified), widths partially tagged,
lighting is two priors, steps are effectively absent.

## C. Behavioural modelling

**Destinations.** Gravity demand (`demand.py`): origins ∝ buildings snapped to
junctions, attractions ∝ a stated POI weight table, distance decay
`exp(-d/350 m)`. Contained-home demand (website) instead ends every trip at a
houses-weighted home junction inside the boundary. Neither is calibrated;
`decay_m = 350` and the POI weights are assumptions.

**Route choice.** `route_choice.py` is the single behavioural channel:
`cost = length × (1 + w_unlit·[unlit] + w_crowding·crowding + w_uphill·climb_share
+ w_downhill·descent_share) + step_penalty_m·[steps]`, minimised by Dijkstra on
a per-arc directed graph. No learning, no familiarity, no bounded rationality;
a walker knows the whole network and its attributes perfectly (stated in the
ODD draft).

**Speed.** Base speed per profile (72 / 60 / 52 / 45 m/min; the 72 default is
a design value, not a Kapan measurement), Tobler's hiking factor on gradient
(only with a fine DEM), a step multiplier, optional jitter/crowd/leader terms.

**Congestion.** In the baseline, crowding is a static scenario input by road
class, not produced by agents. Emergent crowding exists as an optional flag.
There is no queueing or capacity model.

**Environmental response.** Static attributes; rerouting only when a segment
is closed; optional dusk lighting switch. No response to the other agents.

**Inert mechanisms on the real network (important).** With 0 stepped segments,
0 base crowding and no fine DEM, `step_penalty_m`, `w_crowding` (against the
static field) and the gradient weights have **exactly zero** effect on route
choice in the demonstration; only `w_unlit` (under the two lighting priors)
and distance separate routes. Profile speed changes travel time but not
routes. Any sensitivity claim for the inert weights is currently empty by
construction (`docs/proposal_alignment.md` §4 already says this).

## D. Scientific methodology

**Empirically supported by Kapan data:** essentially none. No counts,
speeds, lighting, steps or widths have been observed in the field. OSM
geometry is community-mapped data, not a field survey of this block.

**Published research used:** the cost-function shape and the perceived-
distance convention (pedestrian route-choice literature cited in
`profiles.py` and `route_choice.py`); Filomena & Wozniak (2025) for the night
mechanism; Cui et al. (2023) for the safety-lighting mechanism; Helbing
(1995) for speed–density; Tobler (1993) for slope speed; Grimm et al. (2020)
for the ODD skeleton. These justify *mechanisms*, not magnitudes.

**Expert-derived:** the service/attraction weights, the profile shares, the
crowding-by-class values, the lane-offset rule.

**Synthetic:** every profile weight magnitude, all shares, `decay_m = 350`,
the step/crowd/leader thresholds, the heterogeneity spreads.

**Reproducibility.** Strong: `uv.lock`, seeded RNG recorded per run,
deterministic tests, serial/parallel ensembles asserted identical, run folders
with `summary.json` provenance, bit-identical baseline asserted in tests. This
part meets a high standard.

**Validation.** None against field data. The calibration harness
(`scripts/calibrate.py`) is a *comparison* tool: share-space RMSE/MAE/Pearson/
Spearman, a recorded train/hold-out split, and a hard refusal to say
"calibrated" unless every observed row is `data_kind=real`. It tunes nothing.
Software verification (201 tests passing) is not scientific validation, and
the docs say so.

---

## E. Prioritised weaknesses

| # | Priority | Weakness | Where | Why it matters |
|---|---|---|---|---|
| 1 | **P0** | No field observations of any kind (counts, speeds, lighting, steps, widths) | data/ | Without them nothing can be calibrated or validated; every behavioural claim stays a prior |
| 2 | **P0** | Step, crowding (static) and gradient weights are inert on the real network | network data | The "behavioural" model reduces to lighting + distance; sensitivity of those weights is exactly zero |
| 3 | **P0** | Width provenance not recorded per edge (OSM vs class fallback) | `kapan_block.csv` | A reader cannot separate measured from assumed widths |
| 4 | **P1** | Interaction/congestion layers off by default and uncalibrated | `agents.py`, `model.py` | The model cannot support a congestion or bottleneck claim |
| 5 | **P1** | Perfect-knowledge routing (no familiarity, no learning) | `route_choice.py` | Known strong assumption; must be stated as one in the method chapter |
| 6 | **P1** | All trips at t=0 in the baseline; snapshot, not a day | `model.py` | Peak-hour or daily claims are unsupported |
| 7 | **P1** | No consolidated evidence register with evidence class, confidence, uncertainty per parameter | notes/ | The master prompt's section 3 deliverable; registers exist but are fragmented and lack uncertainty ranges |
| 8 | **P1** | Sensitivity is one-at-a-time only; no variance decomposition, no convergence criterion for the number of seeds | `scripts/sensitivity.py` | Cannot rank joint uncertainty or justify run counts |
| 9 | **P1** | No observation protocol for speeds, density, route choice, crossings | docs/ | Field counts alone validate only one output |
| 10 | **P2** | Documentation drift: `README.md` says "five profiles" and "26 tests"; the ODD draft says "54 core segments" | README, model_description | Stale numbers in a thesis-facing doc are a credibility risk |
| 11 | **P2** | Inferred alleys (222) not field-checked; network not field-verified | data/ | Connectivity errors propagate into every route |
| 12 | **P2** | Calibration harness fits nothing; no optimisation/ABC layer | calibrate.py | Fine until real counts exist; then a fitting procedure is needed and must be separated from validation |

## F. What already exists vs what the master prompt asks

| Prompt section | Current state |
|---|---|
| 2 audit | **This document** |
| 3 evidence register | Fragmented: `notes/impl_route_choice.md` (weights), `data/README.md` (datasets), ODD §6. No single register with evidence class A–D, confidence, uncertainty, calibration status |
| 4 agent behaviour | Six profiles + optional variation/interaction; no field evidence for any magnitude |
| 5 street network | OSM-derived, validated graph; no field verification; width provenance gap; 0 steps |
| 6 data collection | Counts contract + CSV template + minimum survey design exist; no full observation protocol (speeds, density, crossings, route choice, typology sampling) |
| 7 calibration | Comparison harness with train/hold-out and label refusal; no parameter fitting |
| 8 validation | Metrics implemented (share RMSE/MAE, Pearson, Spearman); no observed data, so not validated |
| 9 sensitivity/UQ | OAT sweep + tornado; Monte-Carlo ensemble with median/p10/p90; no multi-parameter or convergence analysis |
| 10 reproducibility | Strong (lockfile, seeds, deterministic tests, run provenance) — the rest of section 10 was cut off in the request |

## G. Honest limits of this audit

- It is a code-and-document audit, not a field audit: widths, connectivity and
  lighting on the ground could not be checked.
- Test coverage was read at the file level; a per-branch coverage number was
  not measured.
- The literature cited is the repo's existing base; a verified literature
  expansion (social-force, speed–density, discrete choice, walkability) has
  not been done yet and is a separate deliverable.

## H. Questions for the author before any change

1. The master prompt is cut off at section 10 ("Reproducibility and research
   integr…") — the remaining sections are needed.
2. Which deliverable comes first: the consolidated evidence register, the
   field-observation protocol, or the calibration/validation machinery?
3. Should the inert mechanisms (steps, gradient, crowding) be left as honest
   zeros until field data exists, or exercised on the toy network as a
   documented mechanism demonstration?
4. Is earthquake/flood evacuation in scope (the proposal says yes; `PLAN.md`
   says undecided; the code implements only a connectivity diagnostic)?

## Follow-ups after the audit (2026-12-17, same day)

Author decisions: start with the evidence register + GIS audit; keep the inert
mechanisms (steps, gradient, static crowding) as honest zeros until field data
exists; evacuation stays a connectivity diagnostic.

- **Stage 2A done:** `docs/evidence_register.md` - every parameter grouped by
  module with value, evidence class (A-D, plus M for open mapped data), source,
  confidence and uncertainty. Result: 0 parameters measured in Kapan, 0
  calibrated.
- **Stage 2B done:** `width_source` now travels with every edge
  (`build_study_network.py`; measured 67 OSM-tagged widths vs 330 class
  fallbacks), and `docs/gis_audit.md` records connectivity (1 component, 116
  dead ends), geometry (106 segments overlapping footprints, mostly ML-inferred
  buildings), attribute completeness and recommended corrections. Re-running
  the builder reproduced the previous network exactly (397 rows identical apart
  from the new column; 341 junctions identical).
- Documentation drift corrected: `README.md` ("five profiles", "26 tests"),
  the ODD draft ("54 core segments"), and `data/README.md` (only field data is
  git-ignored; OSM derivatives are committed).

Still open: the field-observation framework (2C) and the calibration/UQ
machinery (Stage 4), pending the author's go-ahead.

Also found while smoke-running the CLI on the regenerated network (not fixed in
this stage): `python -m kapan_abm --csv ...` crashes while *printing* the
top-segments table on a Windows console - Devanagari street names cannot be
encoded to cp1252 (`UnicodeEncodeError`). The run itself completes and writes
its files; only the console report dies. A one-line console-encoding guard in
`__main__.py` fixes it.
