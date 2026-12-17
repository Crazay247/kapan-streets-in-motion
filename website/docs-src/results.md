# Experiments & demonstration results

This page separates what has been run from what is still planned, and it
keeps the distinction the whole thesis depends on: the **demonstration**
shows that the mechanism works and how results move when assumptions
change; **validation** — against field counts and survey-estimated
weights — has not happened yet. Numbers on this page are generated at
documentation-build time from the demonstration run folder, so they
always match the run they came from.

## The experiment programme

| # | Name | Question | Metric | Status |
|---|---|---|---|---|
| D0 | Kapan demonstration | Does the real street graph support a working route-choice simulation, and how sensitive are night routes to the lighting prior? | Exposure to unlit segments, spine share, travel time, detour, completion under lane closure | Run complete; priors only, not calibrated |
| 01 | field validation | Does the baseline reproduce observed pedestrian counts at named segments and times? | Rank correlation and mean absolute percentage error against counted segments | Blocked on field counts |
| 02 | survey-weight sensitivity | How do route patterns change over the vignette-estimated confidence range for the weights? | Share changing route, exposure, segment-load change | Demonstration sweep exists (below); final analysis waits for survey estimates |
| 03 | survey coverage | Does the response count support the profile contrasts the intervention comparison needs? | Uncertainty in estimated weights and profile shares | Blocked on survey |
| 04 | intervention comparison | Does a specific, field-defined intervention improve exposure/access without harming another group? | Change in unlit exposure, completion and segment loads vs the validated baseline ensemble | After field validation and estimated weights |

**Reporting rule.** Report the ensemble, not a run: median plus the
10th–90th percentile range of per-seed means, with the number of seeds
stated. For any scenario that can strand agents, report completion and
stranding beside travel time — a faster mean among survivors is not
evidence of an improvement.

## Scenario results (generated from the demonstration run)

One row per scenario, median across seeds, generated from
`scenario_summary.csv` in the run folder: mean travel time, share of
walking on unlit segments, arrivals and strandings per run, and median
detour. Read the rows comparatively — reference against day, night
against its lighting priors — and read the closure row by its completion
columns first and its travel time second.

{{scenario_table}}

The closure scenario clears the passability of selected bazaar-lane
segments mid-run: walkers reroute, and those with no remaining path are
stranded. It demonstrates the model's connectivity behaviour — how much
access depends on a few segments — and nothing more. This is a
connectivity diagnostic, **not an earthquake** damage, evacuation or
refuge-choice model; seismic scope remains an open decision (Roadmap).

## Sensitivity to the darkness weight (generated)

The sweep varies `w_unlit` for the night population and records how the
night result moves (generated from `sweep_unlit.csv`). Structurally, as
the darkness weight rises, walkers trade distance for lit streets:
spine share and detour rise while unlit exposure falls — the mechanism
the vignette survey will eventually quantify with confidence intervals
(experiment 02).

{{sweep_table}}

## Demonstration figures

Every figure of the demonstration run, generated from the same run
folder:

{{gallery:demo-figures}}

## Visual atlas plates

The six-page visual atlas rendered from the same run — dark map plates
for the wider network, the core block, scenario shifts, lighting priors
and the closure diagnostic, with assumptions printed in the captions:

{{gallery:visual-atlas}}

## Demonstration report & animation (local copies)

The full demonstration report (proposal-formatted) and the day-scenario
animation, copied into this local build from the run folder:

{{report_links}}

## Priors warning and provenance

The behavioural weights behind every number above are
**expert-elicited priors, not estimates**, labelled `prior:*` in the run
metadata. Lighting is a prior too: OSM carries no `lit` tags in Kapan,
so two lighting priors are carried and night results are reported under
both. Nothing here is calibrated, and quoting a demonstration median as
a measured property of Kapan would be a category error the thesis is
designed to prevent.

Provenance: full demonstration generated 2026-12-17, seeds 0–39
(40 seeds), 1,200 trips per run (all trips originate inside the core
study block; destinations are gravity-weighted across the network),
seven scenarios plus the sensitivity sweep. Re-running the demonstration and rebuilding these pages refreshes
every table and figure above from the new run folder.

## Sources

- `experiments/README.md` — experiment programme and reporting rule.
- `outputs/demo/full/README.md` in the working workspace — run manifest
  this page is generated from (`scenario_summary.csv`, `sweep_unlit.csv`,
  `figures/`, `visual_report/`, report and animation).
