# Roadmap & open decisions

Status legend: **done** · **next** · **blocked** (waiting on something
outside the code) · **later** (deliberately deferred).

## Milestones (generated from PLAN.md)

{{milestone_table}}

## Open decisions

These need a human answer, not a code answer. Each states the current
default assumption the work proceeds on until the author decides
otherwise.

### 1. What is the unit of validation?

Per-segment counts, per-route counts, or travel times? Counts are the
only one obtainable without tracking people, so **the default
assumption is per-segment counts** at named segments and times —
confirm before the field survey is designed around them.

### 2. How much neighbourhood belongs in the model boundary?

The core rectangle alone produces disconnected fragments (see Study
area), so **the current default is the wider surrounding network with
the core flagged separately**. The model boundary extent should be
confirmed against the fieldwork area before validation.

### 3. Is earthquake evacuation in scope for this thesis?

The current closure is only a connectivity diagnostic. **Default
assumption: no seismic model in stage 1** — a seismic version needs its
own damage, evacuation and validation logic, and the closure result
must not be presented as one. Scope is decidable later without
invalidating stage 1.

### 4. Weight heterogeneity

Roughly 120 vignette responses cannot support separate weights for
every group named in the proposal. **Default assumption: the survey
design must choose** between one pooled weight vector plus one
interacted contrast (e.g. gender × `w_unlit`), or two/three latent
profiles estimated as classes — and drop whichever contrasts are not
estimable. See Behaviour & parameters for the recorded options.

## Next fieldwork

The next honest step is data, not agent complexity:

- **Pedestrian counts** at named segments and hours (minimum viable:
  6–10 segments, morning + evening windows, two weekday repeats;
  exact minutes counted, weather, timestamp and counter initials —
  format in the data register).
- **Dusk lighting, steps and width audit** — a walk-over correcting
  the lighting priors, fallback widths and unmapped steps.
- **Geometry verification** of the OSM-derived network (connectivity,
  widths, missing passages) in the same field pass.
- **Route-choice vignette survey** — instrument, ~120 responses, and a
  discrete-choice analysis run outside this repository; only fitted
  estimates with intervals enter the parameter register.

## Simulation improvements (curated, 2026-12-18)

_From the evidence register, the readiness assessment and the field framework
(web search was unavailable when this list was written, so the related
literature in References is unverified). Ordered by what would raise the
thesis's evidence level most per unit of effort._

1. **Field counts first** (`next`): 6-10 segments, two weekday windows, two
   repeats - the only gate between level 3 and level 4. Everything below is
   worth less until this exists.
2. **Calibrate then validate on held-out segments** (`next`): fit `w_unlit`
   and the speed prior on a train split with the pre-registered rules
   (`docs/calibration_and_validation.md`), report Spearman/RMSE/MAPE on the
   rest. Never tune on the validation set.
3. **Wake the inert mechanisms honestly** (`blocked`/`next`): a fine DEM
   (<=5 m) for gradient weights; a steps audit for `step_penalty_m`;
   emergent crowding (`emergent_crowding=True`) for the crowd case, since
   the network has no base crowding. Each must be reported as on/off, not
   silently enabled.
4. **Bounded-rational route choice** (`done, opt-in`): `choice_noise_m`
   (default 0 = perfect knowledge) makes each junction choice a softmax over
   the outgoing lanes' remaining perceived cost - see
   `notes/impl_bounded_choice.md`. The paper's stuck-turn-back rule is
   deliberately not ported (documented there: a graph walker only strands
   when no route exists at all).
5. **Crossing and junction delay** (`later`): crossings have no mechanism
    today - a signal/wait penalty at major junctions is a small, defensible
   addition once counts exist.
6. **Temporal demand** (`later`): departure windows already exist but sit
   off; an activity-based O-D (home/work/school) would replace the static
   gravity draw.
7. **Uncertainty beyond OAT** (`next`): the ensemble and LHS tooling exist;
   report intervals for every headline and add a global variance-based
   sensitivity once enough runs are affordable.

## Deliberate non-goals

- **No learning/LLM agents before validation and estimated weights**
  (milestones 4–5). The proposal frames adaptive agents as future work;
  building them first would invert the thesis.
- **No GIS dependency in the core install.** GeoPandas/OSMnx sit behind
  the optional `gis` extra; the model itself runs on NetworkX anywhere.
- The website is a companion viewer for demonstration and defence. The
  thesis evidence remains what it has always been: run folders, CSVs
  and figures that regenerated numbers trace back to.

## Sources

- `PLAN.md` — milestones table (generated above) and open decisions.
- `data/README.md` — counts format and fieldwork priorities.
- `notes/impl_route_choice.md` — heterogeneity options in full.
