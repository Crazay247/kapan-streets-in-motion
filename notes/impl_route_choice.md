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
