# Experiments

One folder per experiment the thesis will report. A folder is created **before**
the run, not after — the question and the metric come first, the numbers second.

## Convention

```
experiments/
  01_baseline_validation/
      README.md        question, design, metric, acceptance criterion
      config.json      exact parameters (network file, n_pedestrians, profile, seeds)
      runs.txt         seed list, or the run-folder names used
```

The run outputs themselves stay in `../outputs/runs/` — this folder holds the
*decision*, the run folder holds the *numbers*. A figure in the thesis cites
both: "experiment 01_baseline_validation, run `…_seed7`, seeds 1–50".

## Demonstration and planned experiments

| # | Name | Question | Metric | Status |
|---|---|---|---|---|
| D0 | Kapan demonstration | Does the real street graph support a working route-choice simulation, and how sensitive are night routes to the lighting prior? | exposure to unlit segments, spine share, travel time, detour, completion under lane closure | Run in `outputs/demo/full/`; priors only, not calibrated |
| 01 | field validation | Does the baseline reproduce observed pedestrian counts at named segments and times? | rank correlation and mean absolute percentage error against counted segments | Blocked on field counts |
| 02 | survey-weight sensitivity | How do route patterns change over the vignette-estimated confidence range for `w_unlit` and the other weights? | share changing route, exposure, and segment-load change | Demonstration sweep exists; final analysis waits for survey estimates |
| 03 | survey coverage | Does the response count support the profile contrasts the intervention comparison needs? | uncertainty in estimated weights and profile shares | Blocked on survey |
| 04 | intervention comparison | Does a specific, field-defined intervention improve exposure/access without harming another group? | change in unlit exposure, completion and segment loads vs validated baseline ensemble | After field validation and estimated weights |

## Reporting rule

Report the ensemble, not a run: median plus the 10th–90th percentile range of
per-seed means, and state the number of seeds. For any scenario that can strand
agents, report completion and stranding beside travel time; a faster mean among
survivors is not evidence of an improvement.

The demonstration closure is a **network-connectivity diagnostic**, not an
earthquake evacuation model. Seismic damage, refuge choice and evacuation
behaviour remain outside the current thesis simulation until their scope and
validation are decided.
