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
perceived_cost(segment) = length_m * (1 + w_unlit * [unlit] + w_crowding * crowding)
                        + step_penalty_m * [steps]
```

Lighting and crowding are multiplicative perceived-length terms; steps use a
fixed additive penalty in perceived metres. This makes the step cost depend on
encountering a stair flight, not on the mapped length of that segment.

| Profile | `w_unlit` | `w_crowding` | `step_penalty_m` | Speed (m/min) | Status |
|---|---:|---:|---:|---:|---|
| `P0_shortest_path` | 0.00 | 0.00 | 0 | 72 | Geometry reference; no behaviour |
| `P1_day_ambient` | 0.15 | +0.35 | 45 | 72 | Expert prior; replace with survey estimates |
| `P2_evening_cautious` | 0.55 | -0.15 | 45 | 72 | Expert prior; replace with survey estimates |
| `P3_evening_avoidant` | 1.10 | -0.35 | 30 | 72 | Expert prior; replace with survey estimates |
| `P4_mobility_limited` | 0.25 | +0.15 | 220 | 52 | Expert prior; replace with survey estimates |
| `P5_evacuation` | 0.00 | 0.00 | 10 | 72 | Registered for later; not used in the current seven scenarios |

All non-reference values are **expert-elicited demonstration priors**, not
estimates and not calibrated coefficients. Their mechanisms are informed by the
literature cited in `profiles.py`; the numerical magnitudes are explicit
assumptions to make a sensitivity demonstration possible. `P0` has zero weights
and walks the geometric shortest path; it remains the control so prior-driven
results can be compared with pure distance.

The model default speed is 72 m/min (1.2 m/s). `P4` uses 52 m/min as a
demonstration assumption for a mobility-limited walker. The survey and field
timing should replace these values if they support a different local speed.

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

…and update the profile register, keeping `P0_shortest_path` available so
earlier geometry-reference results remain reproducible.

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
