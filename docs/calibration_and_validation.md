# Calibration, validation and uncertainty framework

Status 2026-12-17: the machinery exists and is tested; **no field data has
been collected**, so the model is neither calibrated nor validated. This
page states what the tooling can and cannot claim, and the rules any
future calibration must follow. Parameter evidence lives in
`docs/evidence_register.md`; field formats in
`docs/field_observation_framework.md`.

## 1. Calibration is not validation

| Term | Meaning here | Evidence it needs |
|---|---|---|
| **Comparison** | Observed counts vs simulated counts, no value changed | Any observed data |
| **Calibration** | Choosing parameter values so the model reproduces observations | Real field counts, a pre-registered fitting procedure, a held-out subset |
| **Validation** | Testing an already-fixed model against *independent* observations | Data not used in any fitting step |

The harness (`scripts/calibrate.py`) is a comparison tool today: it tunes
nothing. Even on real data its status label is
`calibrated_on_real_data` only because the counts are real - the note in
its report says explicitly that no weight was fitted. A genuine fitted
calibration is a **new, pre-registered procedure** (see §5), not a quiet
change to this script.

## 2. Data contract and targets

Primary target: pedestrian counts per street segment, from
`data/observed_counts_template.csv` (aggregate counts only; `data_kind`
must be `real`). Secondary, only when collected: walking speeds (aggregate),
density snapshots, junction turns. The model output to compare is
`edges.csv` (`count`) or an ensemble's `edges.csv` (`mean_count`) - never a
per-profile table.

The harness refuses to compare when an observed segment is absent from the
simulated network (junction ids must match `kapan_block.csv`), and it sums
repeated rows per segment.

## 3. Metrics, and what each can say

Two readings, both reported per subset (overall / train / hold-out):

**Share agreement** - each side divided by its own matched total:
RMSE, MAE, Pearson, Spearman. This asks *where* walking goes, independent
of volume. Spearman is the honest primary metric for 6-10 counted segments;
Pearson and RMSE are dominated by a handful of busy segments.

**Volume error** - in counted pedestrians: MAE and RMSE raw, plus the same
after multiplying simulated counts by `sum(observed)/sum(simulated)`
(the printed scale). The scaled reading isolates the spatial pattern from
the volume, and the scale factor is a normalisation, not a fitted
parameter. MAPE is reported only over segments with a positive observed
count, with the number of segments it used - it is undefined at zero and
unstable at small counts.

Per-segment detail is written to `segments.csv` (u, v, observed, simulated,
shares, residual, train/hold-out), joinable onto `kapan_block.geojson` in
QGIS.

**What no metric here can say:** that the model is right. With 6-10 counted
segments, a Spearman correlation has a very wide confidence interval, and
agreement on shares does not validate travel times, profiles or the
interaction layers (which have no observations at all).

## 4. Splitting

Train/hold-out is a recorded random split (seed and fraction written in the
report). Any judgement made while looking at the train set contaminates the
hold-out; the report prints both so a reader can see the gap. When only a
few segments are counted, a split is weak evidence - the honest statement
is that the same data serve exploration and testing, which is a limitation
to declare, not to hide.

## 5. Rules for a future fitted calibration

1. Pre-register the parameters to fit, their ranges (from
   `docs/evidence_register.md`), the target metric and the acceptance
   criterion before running.
2. Fit on the train split only; report the hold-out untouched.
3. Report the fitted values with an uncertainty interval (profile
   likelihood, bootstrap over segments, or a posterior) - never a point
   value alone.
4. Keep the zero-weight `baseline_shortest_path` as a control.
5. Never fit on synthetic data and call it calibration; the harness refuses
   the label, and the thesis must too.
6. Record the fit as an experiment with its `experiment.json` (§7).

## 6. Replication, sensitivity and uncertainty

- **Ensembles** (`ensemble.py`, `scripts/run_ensemble.py`): one run is an
  anecdote. Per-seed results are pooled as median with p10-p90 and min-max.
  Serial and parallel runs are asserted identical.
- **How many seeds** (`scripts/seed_convergence.py`): running mean/median/
  p10/p90 and the 95 % CI half-width after each added seed, plus the first
  n after which the relative half-width stays within a tolerance. That is a
  stopping heuristic under the normal approximation - not a convergence
  proof - and the p10-p90 range is reported beside it.
- **One-at-a-time sensitivity** (`scripts/sensitivity.py`): each weight
  swept over a documented range on paired trips and seeds; tornado summary
  of the median range.
- **Joint sensitivity** (`--design lhs`): Latin-hypercube samples over the
  registered ranges; effects as Spearman rank correlations and standardised
  rank-linear coefficients, with R² refused when samples barely exceed
  parameters. Monotone association only - no interaction/variance
  decomposition (that needs a Sobol design and many more runs).
- **What is not covered:** parameter uncertainty propagated from the
  vignette survey (does not exist yet), scenario uncertainty beyond the
  seven cases, and stochastic convergence of the seed mean for heavy-tailed
  travel times (the interval is reported, not proven).

## 7. Provenance of every experiment

Each run folder now carries `experiment.json` (`kapan_abm/provenance.py`):

| Field | Content |
|---|---|
| `experiment_id` | the run-folder name (timestamp + network + seed/ensemble) |
| `timestamp_utc` | when the record was written |
| `model` | package version, git commit + dirty flag (or explicit unknown), Python, platform |
| `dataset` | combined digest + per-file sha256 (short) of the input tables |
| `scenario`, `seed`, `seeds` | scenario key and seed or seed list |
| `parameters` | exact configuration passed to the model |
| `simulation` | agents, max steps, ticks used |
| `metrics` | the numbers written beside it (summary or intervals) |
| `outputs` | the files it describes |

A dirty git tree is recorded as dirty; nothing is assumed clean. Outside a
checkout the commit is `"unknown"` unless `KAPAN_GIT_COMMIT` is set.

## 8. Current honest status

- Calibrated parameters: **0**.
- Validated outputs: **0**.
- Verified software: the full test suite (arithmetic, conservation,
  determinism, geometry, terrain gating, API, calibration tooling).
- The evidence register records the same status per parameter.
