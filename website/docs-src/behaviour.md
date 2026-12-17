# Behaviour & parameters

This page is the parameter register the thesis method chapter cites:
every number that influences a pedestrian's route choice, its source,
and its status.

**Weights are estimated, never tuned.** If a run "looks wrong" and the
fix is to nudge a weight until it looks right, the model has stopped
being evidence. The correct response is to record the disagreement and
go back to the data.

## The cost formula

From `src/kapan_abm/route_choice.py` — the only place behaviour enters
the model:

```
perceived_cost(segment, direction) = length_m * (1 + w_unlit * [unlit] + w_crowding * crowding
                                               + w_uphill * climb_share + w_downhill * descent_share)
                                   + step_penalty_m * [steps]
```

Lighting and crowding are multiplicative perceived-length terms; steps
use a fixed additive penalty in perceived metres, so step cost depends
on encountering a stair flight, not on the mapped length of that
segment. A gradient share is `clamp(|gradient| / 0.10, 0, 1)` in the
direction of travel (routing is on a directed graph), and is exactly
zero when no fine-DEM elevations exist. The planned route minimises
total perceived cost (Dijkstra).

## Current register

| Profile | `w_unlit` | `w_crowding` | `w_uphill` | `w_downhill` | `step_penalty_m` | Speed (m/min) | Status |
|---|---:|---:|---:|---:|---:|---:|---|
| `P0_male` | 0.20 | +0.10 | 0.40 | 0.00 | 20 | 72 | Author-defined prior; replace with survey estimates |
| `P1_female` | 1.10 | -0.35 | 1.00 | 0.00 | 30 | 72 | Author-defined prior; replace with survey estimates |
| `P2_child` | 0.15 | +0.30 | 0.50 | 0.00 | 25 | 60 | Author-defined prior; replace with survey estimates |
| `P3_elderly` | 0.25 | +0.15 | 2.50 | 0.50 | 220 | 52 | Author-defined prior; replace with survey estimates |
| `P4_pwd` | 0.30 | +0.35 | 3.00 | 0.80 | 300 | 45 | Author-defined prior; replace with survey estimates |
| `P5_sexual_minority` | 0.70 | -0.20 | 0.60 | 0.00 | 45 | 72 | Author-defined prior (no published estimate); replace with survey estimates |

All values are **author-defined demonstration priors** for six demographic
archetypes, not estimates and not calibrated coefficients. Their mechanisms
follow the literature — Filomena & Wozniak (2025) on night-time avoidance of
unlit, uncrowded streets and preference for busy, overlooked routes;
Cui et al. (2023) on lighting, enclosure and activity predicting
perceived safety, most strongly for women; Helbing (1995) on speed
falling with density — but no published point estimate for `w_unlit`
exists to borrow, so the magnitudes are explicit assumptions chosen so
the trade-offs are visible in a 400 m block. They are not transferable.
Every run using them is labelled `prior:*` in its output. The zero-weight
`baseline_shortest_path` profile remains the geometry control, so
prior-driven results can always be compared against pure distance.

A negative crowding weight is not a typo: by day a crowd is a nuisance
to route around (+0.35); after dark the same crowd is company and
deterrence (−0.15 to −0.35), so the sign flips — the single most
interesting behaviour this demonstration can show, and it comes from
the literature, not from tuning.

Speeds: the model default is 72 m/min (1.2 m/s); `P3_elderly` uses
52 m/min, `P2_child` 60 m/min and `P4_pwd` 45 m/min as demonstration
assumptions. The survey and field timing should replace these values if
they support a different local speed. On sloping ground (fine DEM only), speed also
carries a Tobler (1993) hiking prior — normalised to 1.0 on the flat,
clamped to [0.25, 1.20], applied as effective distance per segment.
Tobler's function comes from Swiss trail data, not urban lanes; it is
labelled a prior wherever it acts, and with no fine DEM every gradient
term (cost and speed) is exactly zero, reproducing the flat baseline
bit-for-bit.

## The six characters on the website

The website introduces the same six profiles as people (presentation
only — behaviour is still the profile weights above). Colours are the
colour-blind-safe Okabe–Ito palette.

| Key | Character | Behaviour in the model |
|---|---|---|
| P0 | **Male**, direct routes | Direct routes first; light, crowd and stairs rarely change the choice. |
| P1 | **Female**, strongest night detours | After dark, will walk twice the distance to stay lit; seeks busy, overlooked streets. |
| P2 | **Child**, with an adult · slower pace | Accompanied trips (60 m/min); mild crowd and stair sensitivity. |
| P3 | **Elderly**, avoids stairs and climbs | Slower (52 m/min); stepped passages are effectively impassable. |
| P4 | **PWD**, step-free, clear lanes | Slowest pace (45 m/min); stairs effectively impassable, climbs cost most. |
| P5 | **Sexual Minority**, safety-seeking at night | At night, detours to lit, busy, overlooked lanes; by day like the general population. |

Profiles are model constructs with estimated population shares, not
claims about particular women, older people or any other real group —
the full register records the day/night share assumptions separately,
and they too are assumptions to be replaced.

## Where the real values will come from

The planned route-choice vignette survey, analysed as a discrete-choice
model (conditional logit, or mixed logit if heterogeneity is a stated
aim). The analysis runs outside this repository — Stata, R
`mlogit`/`apollo`, or Python `statsmodels`/`biogeme` — and only the
fitted estimates enter the register, in a table of the form:

| Parameter | Estimate | Std. error | 95% CI | N | Model | Date |
|---|---|---|---|---|---|---|
| w_unlit | … | … | … | … | conditional logit | … |

## Heterogeneity — decide before the survey, not after

The proposal names several groups (women, elderly people, people with
disabilities, daily commuters, visitors), but roughly 120 vignette
responses cannot support a separate weight vector for each. Two
defensible options are recorded in the register: **(1)** one pooled
weight vector plus one interacted contrast (e.g. gender × `w_unlit`),
reported with its confidence interval; or **(2)** two or three discrete
profiles estimated as latent classes, with class shares reported as a
distribution rather than labels attached to people. Option 2 fits the
model's `RoutePreferences` structure best. Either way, the model must
never assign a behaviour to an individual because of a demographic
label.

The simulation side already has a documented per-walker variation layer
(`notes/impl_heterogeneity.md`): each profile gets three routing variants
(cautious / typical / bold, weights 0.25/0.5/0.25) whose weighted mean is the
profile prior, plus per-walker pace, following gap, lane factor and an
accompanied flag. These are labelled priors too - they must be replaced by the
survey's estimated distribution (option 1 or 2 above), not kept alongside it.
The deployed page runs a spread of 0.25; the thesis baseline runs 0 and is
bit-identical to the published numbers.

## Recorded during stage 1

- 2026-12-08 — register created (all weights zero); the toy-block test
  confirms the mechanism diverts traffic from the diagonal passage once
  the unlit weight is non-zero.
- 2026-12-08 — demonstration profiles added (`profiles.py`);
  multiplicative lighting/crowding terms and the additive step penalty
  recorded above. Priors are for mechanism and sensitivity tests only;
  no survey estimates or calibration claimed. Exact weights per run are
  stamped into each run folder's provenance.
- 2026-12-17 — per-walker variation layer implemented (`variation.py`):
  three variants per profile with the weighted mean preserved, plus
  micro-variation. Website spread 0.25, baseline 0; every spread is a
  labelled prior (see `notes/impl_heterogeneity.md`).

## Sources

- `notes/impl_route_choice.md` — canonical parameter register.
- `notes/impl_heterogeneity.md` — per-walker variation register and limits.
- `src/kapan_abm/profiles.py` — profile definitions and rationale text.
- `src/kapan_abm/route_choice.py` — the cost formula itself.
- `website/README.md` — persona presentation on the live page.
