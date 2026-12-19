# Mechanism verification - 2026-12-19 (pre-survey, priors only)

> **Addendum, later the same day.** The blockage finding below ("tolerance
> above zero gates the reroute branch") was fixed: closure severity,
> reroute-first and attempt-or-give-up are now one deterministic rule. See
> "Blockage semantics (reversed 2026-12-19)" in `impl_route_choice.md` and
> `tests/test_blockage.py`. The other three items stand.

Why this note exists: an export review asked whether four mechanisms actually
do anything, or merely exist in the UI. Each item below is answered with a
number produced on the real Kapan network, not with a reading of the code.
Every value here describes the **simulation under hand-set priors**, never
real pedestrian behaviour.

## 1. Terrain and steps - `terrain:false` is CORRECT, not a bug

- `data/raw/dem/` does not exist, and `data/processed/kapan_block_terrain.csv`
  is absent, so the served network has **0 of 397 edges with elevations**.
- The model deliberately refuses DEMs coarser than
  `COARSE_DEM_MAX_RESOLUTION_M = 50 m` as lane slope (`model.py`); the only
  DEM ever available here was SRTM 30 m, which it refuses with a warning.
- Consequence: `terrain.enabled:false` and every `climb/descent/gradient`
  value 0 is the designed behaviour of an under-supplied model. The
  mechanism itself (directed arcs, Tobler speed, gradient weights) is
  implemented and tested with a synthetic fine DEM (`tests/test_terrain.py`).
- Steps: the network has **0 stepped edges** (kinds: 46 spine, 297 lane,
  54 passage), so `step_penalty_m` (20-300 perceived m by profile) can never
  bite. That is a data gap (OSM maps no steps in the block), not a wiring
  bug - a field audit of stepped passages is already listed in PLAN.md.

## 2. Quake / closure mechanism - wired per profile, but reroute never fires

Run: earthquake case, 1,200 trips, seed 0, both aftershocks applied at t+1
and t+8, exported at t+20 (`outputs/analysis_extras/quake_check/`).

- Both closures applied (summary `closure_events` has 2 entries, snapshot
  `closed` lists both lanes).
- **reroutes = 0, stranded = 0, arrived = 1,200.** 10 trips crossed a closed
  lane anyway (male 4, female 2, child 4).
- Root cause of the zeros: `agents.py` reroutes/strands at a closed segment
  only when `blockage_tolerance <= 0`, and every profile prior is > 0
  (0.05 PWD ... 0.30 male/female/minority). Tolerant walkers "attempt it
  anyway"; the tolerance instead re-adds closed lanes to the planning graph
  at a debris penalty of `1 + (1 - tolerance) * 999`: **700.3x** (tolerance
  0.30) versus **950.0x** (0.05). So blockage response *is* differentiated in
  planning, but the observable reroute/strand branch is unreachable under
  the current priors. Do not tune priors to make it fire; the author needs
  to decide the semantics (e.g. reroute first, tolerate only when no
  alternative exists).
- Related inconsistency: the 2026-12-18 decision says the earthquake/closure
  case reads the *panic-crowding* prior, but `_reset_model` sets
  `stress_mode` only for `"closure"` - the quake keeps everyday
  `w_crowding` (female -0.35, i.e. crowds as company, during an evacuation).

## 3. Lighting avoidance - load-bearing, but weak in aggregate

Night scenario, 250 OD pairs, canonical profile weights:

| profile | mean route m | mean unlit m | unlit share | route differs from male |
|---|---|---|---|---|
| P0_male | 276.6 | 203.5 | 0.7497 | - |
| P1_female | 279.5 | 197.6 | 0.7297 | 15 / 250 |
| P2_child | 279.2 | 205.1 | 0.7477 | 14 / 250 |
| P3_elderly | 276.6 | 203.5 | 0.7497 | 0 / 250 |
| P4_pwd | 276.6 | 203.5 | 0.7497 | 0 / 250 |
| P5_sexual_minority | 276.6 | 203.5 | 0.7497 | 0 / 250 |

- Direct sweep on one OD pair (female prefs, only `w_unlit` varied):
  w=0 / 0.2 / 0.7 -> 225.3 m with 172.3 m unlit; **w=1.1 -> 290.2 m with
  75.7 m unlit**. The term flips a route, so it is load-bearing.
- Why the aggregate effect is small: at night only the 46 spine edges stay
  lit, so ~75 % of every route is unlit and lit alternatives are rare at
  0.7 or below. Example diversion: male 520.5 m / 498.6 unlit vs female
  558.1 m / 339.1 unlit (+37.6 m walked, -159.5 m unlit).

## 4. Width and lane class - wired into cost, and live on this network

- `width_m` reaches the graph on all 397 edges (1.2-7.0 m, median 3.5;
  **56 lanes < 3 m**), and `RoutePreferences.multiplier` charges
  `w_width * max(0, (3 - width) / 3)` with per-profile `w_width` 0.1-1.2.
  The narrowest lane (1.2 m) costs P4 a 2.014x multiplier versus P0's 1.426x.
- `kind` also enters routing, not just metadata: route knowledge ranks
  spine 2, lanes >= 2.5 m 1, else 0, and every profile is knowledge level 1,
  so the **34 lanes narrower than 2.5 m are excluded from all routing**.
- Steps are read from the `steps` attribute in the cost, but no stepped edge
  exists (see item 1).

## Phase 2 additions (scripts/analysis_extras.py)

Four analyses the R pipeline does not cover, each labelled
"Simulated under demonstration priors - not observed pedestrian behaviour":
detour ratio per profile (ECDF + 1:1), unlit-exposure ECDF + zero share,
`travel_min ~ profile + travelled_m` decomposition with 95 % CIs, and the
variation panel (lane factor, leader gap, accompanied share). Night baseline,
600 trips: median detour ratio 1.0 (mean 1.0025), OLS slope 0.01789 min/m,
and profile effects at equal distance versus male: child +3.45 min
[2.78, 4.11], elderly +4.31 [3.89, 4.73], PWD +5.17 [4.62, 5.73], female
-0.01 [-0.29, 0.27], sexual minority -0.36 [-1.07, 0.35]. Run:

    uv run python scripts/analysis_extras.py --scenario night_spine
    uv run python scripts/analysis_extras.py --quake

## Addendum (same day): structural redundancy, and the width floor

**No evacuation redundancy in the mapped network.** In the 1,200-trip
evacuation every lane any walker used is a *bridge*: removing it disconnects
its endpoints (checked edge by edge on the full graph, not the route graph).
The network as a whole is not treelike - it has 57 independent cycles
(E - V + C = 397 - 341 + 1) - but none of them lies on an evacuation route.
This is a reportable conclusion-section finding: **under the mapped street
network, evacuation has no structural redundancy - any single lane cut on a
route forces either a debris crossing or giving up**. Caveat: it holds for
the digital twin. Whether the real alley fabric has informal connections OSM
misses is a field question; 222 inferred-alley candidates (3.3 km, 69
connected at both ends) are deliberately not merged into the model pending
QGIS review, and merging some could introduce cycles.

**Width's floor is profile-blind.** `_knowledge_rank` excludes lanes under
2.5 m by *knowledge* level, which is the same for all six profiles (all at
level 1), so lanes < 2.5 m never reach the width cost of any profile - the
width term can only act on the 22 lanes between 2.5 and 3.0 m. Plausibly a
PWD walker should have a wider *feasibility* floor than a male walker (a
wheelchair is limited by width regardless of knowing the lane), but that is
an accessibility constraint, not knowledge, and changing it is an author
decision - recorded here, not implemented.

**Correction (later the same day):** the sentence above was wrong about the
levels - `knowledge_level()` is `int(route_knowledge * 3)`, so only the child
(0.5) is level 1; male/female/elderly/PWD/minority (0.8-0.9) are level 2 and
unfiltered. The 2.5 m knowledge floor therefore applies to the child alone,
and the width cost does act on all 397 lanes for everyone else.

The author then decided on a PWD-specific floor: `min_lane_width_m = 3.0`
for PWD (0 = no extra floor for the other five), applied at every knowledge
level as a *feasibility* constraint. Source note: an accessible route needs
0.9 m clear (36 in, ADA Standards 2010 s403.5.1) and 1.5 m where chairs pass;
3.0 m is a usability prior for an informal Kapan lane with drains, parked
bikes and walls, not a code value. Measured effect (250 OD pairs, night):
1 route flip, **54 pairs now unreachable**, and in the day baseline 12 of
41 PWD trips strand at departure (they were 0 before). The floor is a much
stronger instrument than `w_width`: it excludes rather than reprices, so
whether a third of PWD trips being impossible is intended is an author
decision to make explicitly.

**Final decision (same day): soft by default, strict as a sensitivity.** The
default PWD behaviour is now the finite 4x penalty on lanes under 3.0 m
(`narrow_lane_penalty`), and the hard floor is behind `strict_accessibility`,
selectable per run. Final numbers, one code state, same demand: soft - 8/250
route flips, 0 unreachable, PWD 0/41 stranded by day, 6/41 in the quake cut;
strict - 20/250 flips, 35/250 unreachable (14 %), PWD 12/41 (29 %) by day,
10/41 in the quake cut. The strict column is a labelled upper bound, not the
model's PWD behaviour.
