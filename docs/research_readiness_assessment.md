# Academic research readiness assessment

Stage 6 of the scientific pass, 2026-12-17 (commit `0c0623f` + this note).
Inputs: `notes/audit_2026-12-17_scientific.md`,
`docs/evidence_register.md`, `docs/gis_audit.md`,
`docs/field_observation_framework.md`,
`docs/calibration_and_validation.md`.

The five levels are the ones named in the thesis brief. The criteria for
each are this project's working definitions, stated so the verdict can be
argued with - not an external standard.

## The verdict

| Level | Reached? | Why |
|---|---|---|
| 1. Conceptual demonstration | **Yes** | A documented question, an ODD draft, a stated mechanism, explicit priors. |
| 2. Functioning agent-based simulation | **Yes** | Mesa agents on the real network; distance-budgeted movement; closures and rerouting; deterministic seeds; ensemble replication; 230 tests; a live viewer fed by the same engine. |
| 3. Theoretically grounded simulation | **Yes, at its weakest end** | The mechanisms come from published theory (perceived-distance route choice, speed-density, slope speed, gravity demand) and every parameter is registered with an evidence class. But the grounding is in the *mechanism shapes*, not in tested magnitudes, and no theoretical prediction has been confronted with Kapan data. |
| 4. Empirically calibrated simulation | **No** | 0 parameters fitted against Kapan data. No count, speed or lighting observation exists. The harness that would compare them is built and refuses the label "calibrated" without real data. |
| 5. Independently validated simulation | **No** | Nothing has been tested against independent observations. |

**Readiness statement: the model is a functioning, theoretically grounded
agent-based simulation (level 3), and it is neither calibrated nor
validated (levels 4-5).**

## Evidence per level

**Level 2 - what backs it.** The model is a real Mesa simulation
(`KapanModel`, `Pedestrian(CellAgent)`), not a diagram: 397 segments and
341 junctions, 1,200-trip runs, per-segment and per-profile counts,
travel times, closure diagnostics, ensembles over seeds with intervals,
and a bit-identical baseline whenever an optional mechanism is off. The
software is verified by the test suite (arithmetic against hand-derived
values, conservation, determinism, serial = parallel ensembles, terrain
gating, API contract, calibration tooling). Reproducibility is documented:
lockfile, recorded seeds, `experiment.json` with code and dataset
identity.

**Level 3 - what backs it and what limits it.** Every behavioural term has
a written mechanism and a register entry: route choice as perceived cost
over distance with multiplicative lighting/crowding and additive steps;
walking speed with Tobler's slope factor; demand as a doubly-constrained
gravity model; night behaviour motivated by the safety literature. The
limits are recorded in the evidence register: no parameter is measured in
Kapan; on the real network the step, gradient and static-crowding weights
are inert (no stepped segments, no fine DEM, no base crowding), so the
behavioural part currently reduces to lighting plus distance; walkers know
the whole network perfectly; interaction and congestion layers are off by
default and uncalibrated.

**Level 4 - what is missing.** At minimum: real field counts (the contract
and template exist), a pre-registered fitting procedure on a train split
with the hold-out kept untouched, fitted parameters reported with
uncertainty, and the comparison metrics documented in
`docs/calibration_and_validation.md`. Also needed to call it calibrated in
any meaningful sense: audited lighting, steps and widths - the attributes
the model actually reads.

**Level 5 - what is missing.** Independent observations not used in any
calibration step, and a reported agreement (or disagreement) on the
pre-declared metrics. Today the same data would unavoidably serve both
purposes, which the framework says must be declared, not hidden.

## Risks the thesis should state now

1. **Inert mechanisms.** Step and gradient effects are demonstrated on the
   toy network only; on the real network they are exactly zero until a
   steps audit and a ≤5 m DEM exist. Any claim that the model "captures
   stair avoidance in Kapan" would be false.
2. **Perfect-knowledge routing.** A strong assumption with no familiarity
   model; a method chapter must say so.
3. **Static demand.** All trips leave at t=0 in the baseline: a peak
   snapshot, not a day.
4. **Scope conflict.** The proposal promises earthquake/flood evacuation;
   the code implements a connectivity diagnostic. The author's decision
   (2026-12-17) is to keep it a diagnostic and align the proposal wording.
5. **Widths.** 83 % of segment widths are class fallbacks; `width_source`
   now records which.
6. **Profiles.** Demographic archetypes are model constructs; no claim
   about real groups follows from their weights.

## What would move it up, in order

1. Collect the minimum field campaign (`docs/field_observation_framework.md`,
   ~65 person-hours): counts, speeds, lighting transect, widths/steps.
2. Replace the lighting priors with the observed transect; re-run every
   night scenario and say the priors were superseded.
3. Fit one or two weights on the count train split (pre-registered), report
   the hold-out - that is the entry to level 4.
4. Hold back a second, independent set of counted segments - that is the
   entry to level 5.

Until then the defensible thesis claim is about **mechanism and
sensitivity under stated assumptions**, not about Kapan's measured
behaviour.
