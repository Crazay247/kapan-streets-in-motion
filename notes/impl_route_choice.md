# Route-choice weights — parameter register

This is the register the thesis method chapter will cite. It records every
number that influences a pedestrian's choice, its source, and its status.

## The rule

**Weights are estimated, never tuned.** If a run "looks wrong" and the fix is
to nudge a weight until it looks right, the model has stopped being evidence.
The correct response is to record the disagreement and go back to the data.

## Current register

Formula, from `src/kapan_abm/route_choice.py`:

```
perceived_cost(segment, direction) =
    length_m * (1 + w_unlit * [unlit] + w_crowding * crowding
              + w_uphill * climb_share + w_downhill * descent_share)
  + step_penalty_m * [steps]
```

where a *share* is `clamp(|gradient| / 0.10, 0, 1)` for the direction of
travel (a 10% grade costs the full share; steeper saturates). Lighting and
crowding are multiplicative perceived-length terms; steps use a fixed
additive penalty in perceived metres. This makes the step cost depend on
encountering a stair flight, not on the mapped length of that segment.
Gradient terms are directional (the routing graph is a `DiGraph`) and are
exactly zero when a network carries no fine-DEM elevations.

| Profile | `w_unlit` | `w_crowding` | `w_uphill` | `w_downhill` | `step_penalty_m` | Speed (m/min) | Status |
|---|---:|---:|---:|---:|---:|---:|---|
| `P0_male` | 0.20 | +0.10 | 0.40 | 0.00 | 20 | 72 | Author-defined prior; replace with survey estimates |
| `P1_female` | 1.10 | -0.35 | 1.00 | 0.00 | 30 | 72 | Author-defined prior; replace with survey estimates |
| `P2_child` | 0.15 | +0.30 | 0.50 | 0.00 | 25 | 60 | Author-defined prior; replace with survey estimates |
| `P3_elderly` | 0.25 | +0.15 | 2.50 | 0.50 | 220 | 52 | Author-defined prior; replace with survey estimates |
| `P4_pwd` | 0.30 | +0.35 | 3.00 | 0.80 | 300 | 45 | Author-defined prior; replace with survey estimates |
| `P5_sexual_minority` | 0.70 | -0.20 | 0.60 | 0.00 | 45 | 72 | Author-defined prior (no published estimate); replace with survey estimates |

Gradient speed (prior, `agents.py`): walking speed on a slope uses Tobler's
hiking function normalised to 1.0 on the flat — factor(S) =
exp(−3.5·|S+0.05|) / exp(−3.5·0.05), clamped to [0.25, 1.20] — applied as
effective distance consumed per segment (``length_m / factor``). Tobler
(1993, NCGIA Tech. Report 93-1) estimated the function from Imhof's Swiss
hiking data; it is a trail pace, not an urban-lane measurement, and enters
here only as a labelled demonstration prior. With no fine DEM (or with
SRTM/coarse elevations, which the model refuses) every factor is 1.0 and
results are bit-identical to the flat baseline — asserted in
`tests/test_terrain.py` and against the saved `baseline_no_terrain` ensemble.

Dynamic-realism flags (all default off, baseline unchanged):
`departure_window_min` (uniform staggered departures), `lighting_by_time`
with `dusk_minute` (lit flips from the class prior to the spine prior),
and `emergent_crowding` (crowding recomputed each tick from live occupancy,
saturating at five walkers per metre of width — a stated prior, not a
measured capacity).

All values are **author-defined demonstration priors** for six demographic
archetypes (male, female, child, elderly, PWD, sexual minority), not
estimates and not calibrated coefficients. Their mechanisms are informed by
the literature cited in `profiles.py`; the numerical magnitudes are explicit
assumptions to make a sensitivity demonstration possible. The zero-weight
`RoutePreferences()` baseline (labelled `baseline_shortest_path`) remains the
geometry control so prior-driven results can be compared with pure distance.
Note the superseded pre-2026-12-16 character profiles (courier/shopkeeper/
commuter/student/mobility-limited/egress) and their saved demo ensembles:
weights and shares changed with this redefinition, so old ensemble numbers
are not comparable without re-running.

The model default speed is 72 m/min (1.2 m/s). `P3_elderly` uses 52 m/min,
`P2_child` 60 m/min and `P4_pwd` 45 m/min as demonstration assumptions. The
survey and field timing should replace these values if they support a
different local speed.

## Where the real values will come from

Planned: the route-choice vignette survey, analysed as a discrete choice model
(a conditional logit on stated choices, or a mixed logit if preference
heterogeneity is a stated aim). The analysis runs **outside this repository** —
Stata, R `mlogit`/`apollo`, or Python `statsmodels`/`biogeme`. Only the
resulting point estimates enter here.

When that happens, replace this whole section with a table of the form:

| Parameter | Estimate | Std. error | 95% CI | N | Model | Date |
|---|---|---|---|---|---|---|
| w_unlit | … | … | … | … | conditional logit | … |

…and update the profile register, keeping the zero-weight
`baseline_shortest_path` available so earlier geometry-reference results
remain reproducible.

## Heterogeneity — decide before the survey, not after

The proposal names several groups (women, elderly, people with disabilities,
daily commuters, visitors). About 120 responses will not support a separate
weight vector for each. Two defensible options:

1. **One pooled weight vector + one interacted contrast** (e.g. gender ×
   `w_unlit`), reported with its confidence interval.
2. **Two or three discrete profiles** estimated as latent classes, with class
   shares reported as a distribution rather than as labels attached to people.

Option 2 fits `RoutePreferences` best: `KapanModel` already accepts a `prefs`
object, and `ensemble.py` can run one model per profile. What the model must
**not** do is assign a behaviour to an individual because of a demographic
label — profiles are model constructs with estimated shares, not claims about
particular women or particular older people.

## Recorded during stage 1

- 2026-12-08 — register created; all weights zero; toy-block test
  (`test_unlit_steps_penalty_empties_the_trade_off_segment`) confirms the
  mechanism diverts traffic from the diagonal passage at `w = 0.5`.
- 2026-12-08 — demonstration profiles added in `profiles.py`; multiplicative
  lighting/crowding terms and the additive step penalty are recorded above.
  These priors are for mechanism and sensitivity tests only; no survey estimates
  or calibration are claimed. See `outputs/demo/full/run.json` for the exact
  weights used by the full demonstration.

## Blockage semantics (reversed 2026-12-19)

The old rule was a zero/non-zero split: `blockage_tolerance <= 0` walkers
rerouted or stranded at a closed lane; every walker with a tolerance above
zero simply walked through it. Every profile prior is above zero (0.05-0.30),
so in practice no run could ever reroute or strand anyone from a closure, and
`blockage_tolerance` itself had no effect on the outcome - it only scaled a
planning penalty (`1 + (1 - tolerance) * 999` on re-added closed arcs). That
made the group-difference question about blockage untestable.

The rule now (`agents.py`, `Blockage semantics` comment; `model.close_edges`):

1. A closed lane carries a `blockage` severity on a 0-1 scale (1.0 = a full
   structural block, the default). Timed aftershock events in the earthquake
   case are debris closures with severity **0.25** (`AFTERSHOCK_BLOCKAGE` in
   `website/server.py` - an author-defined prior, no field measure).
2. At the junction every walker first tries to re-plan around the lane, after
   a wait derived from `reroute_speed`; a plan that starts back onto the same
   lane does not count as an alternative. Successful re-plans are counted as
   reroutes.
3. With no alternative, the walker crosses only if
   `blockage_tolerance >= blockage`, at speed factor
   `tolerance / (tolerance + blockage)`; otherwise it gives up and is
   stranded.

So tolerance is now a **capacity**, not a probability - deterministic and
reproducible. Toy-network tests: `tests/test_blockage.py`.

What it produces on the Kapan network (earthquake case, 1,200 trips, seed 0,
aftershocks at t+1/t+8): the case's own aftershock lanes change no profile's
outcome (those lanes are not on any walker's remaining path when they close).
A controlled closure on the busiest evacuation lane at t+2 does differentiate:
0 % stranded for male/female/sexual minority (tolerance 0.30 crosses the
0.25 debris), 11.3 % child, 13.8 % elderly, 14.6 % PWD stranded. Reroutes stay
0 in both runs because every used lane in the evacuation is a bridge (no
alternative path exists at all) - a topology fact, not a gating bug.

Sensitivity, stated plainly: the stranded split depends on the severity prior
(0.25). At severity 0.15 the elderly and child would cross too; at 1.0 nobody
crosses. Nothing here is calibrated; the range 0.1-0.5 belongs in the
sensitivity sweep.

## Usable-width floor (author decision 2026-12-19)

`RoutePreferences.min_lane_width_m` (default 0 = no extra floor) removes lanes
narrower than the walker's floor from planning at every knowledge level. Only
`P4_pwd` sets it (3.0 m): an accessible route needs 0.9 m clear (ADA Standards
2010 s403.5.1) and 1.5 m where chairs pass; 3.0 m is a usability prior for an
informal lane with drains, bikes and walls - not a code value. It is a
feasibility constraint (can this walker use the lane), separate from the
knowledge prior (would they know it).

Measured effect, 250 OD pairs at night, PWD with 3.0 m vs no floor: 1 route
flip, 54 pairs unreachable; day baseline PWD stranding 12 of 41 at departure;
the controlled quake cut strands PWD 10 of 41 (was 6). The floor excludes
rather than reprices, so it dominates `w_width` for PWD - the open author
question is whether a hard cut at 3.0 m (or re-drawing unreachable trips from
accessible origins) is the intended meaning.

**Follow-up, same day (author decision): the hard floor is no longer the
default.** A categorical exclusion stranded a third of PWD day trips at their
origin, so the default is now a steep but finite penalty: lanes below
`min_lane_width_m` cost `narrow_lane_penalty` extra perceived length
(PWD: 3.0 -> a 4x multiplier). 4x is an author prior - it dominates every
other weight in the model (the largest elsewhere is w_unlit 1.1) yet still
prefers a detour up to 4x the lane, so a lane is discouraged, never
forbidden. The hard-floor version is kept as the explicit sensitivity case
`strict_accessibility=True` ("strict wheelchair-accessibility assumption"),
selectable per run through /api/reset and recorded with the run identity.

Final numbers from one code state, same demand (1,200 trips, seed 0):

| check | default (soft) | strict (sensitivity, not the main claim) |
|---|---|---|
| 250 night OD pairs, PWD floor vs none | 8 route flips, 0 unreachable | 20 flips, 35 unreachable (14 %) |
| Day run, PWD | 0/41 stranded, mean 6.88 min | 12/41 stranded (29 %), mean 7.19 min |
| Quake controlled cut, PWD | 6/41 stranded | 10/41 stranded |

The strict column is an upper bound on what a wheelchair-accessibility
assumption could do to this network - report it as a sensitivity, not as the
model's PWD behaviour.
