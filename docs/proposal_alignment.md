# Proposal alignment — true repo numbers and hand-fixes for the author

This note gives the author exact, re-measurable numbers for the thesis proposal
and a checklist of proposal edits that only the author can make (this repo
cannot edit the proposal document). Proposal claims below were checked against
`Agentic Simulation Thessis Proposal.docx` (2026-12-08) by extracting its text;
repo numbers were measured from the processed data on 2026-12-15 at commit
`bde5c52` (see `notes/audit_2026-12-15.md` for method). Re-measure before the
final thesis cites them.

## 1. True repo numbers vs proposal claims

| Quantity | Proposal §8 says | Repo truth (measured) | Source |
|---|---|---|---|
| Study area | "roughly ten hectares" | **15.64 ha core**; 89.75 ha modelled network extent | `kapan_block.attributes.json` (`core_area_ha`, `network_area_ha`) |
| Street length in boundary | "about 450 metres" | **3.44 km in the core**; 20.82 km modelled network | sum of `length_m` in `kapan_block.csv` |
| Buildings | "on the order of 250" | **1,574 demand origins**; 1,581 viewer polygons | attributes `buildings`; `buildings.geojson` features |
| Junctions | (Figure 5 image, per author note: 297) | **341 modelled** (45 in core) | `kapan_nodes.csv` rows |
| Segments | — | **397 modelled** (54 in core) | `kapan_block.csv` rows |
| Elevation | not stated | SRTM 90 m grid spans **1,312–1,381 m** over the extent (diagrammatic only); fine-DEM lane elevations pending | `elevation_grid.json` |
| Stepped segments | "stepped pedestrian-only passages" described | **0** in the processed network | `steps` column / attributes `stepped_segments` |

Reading of the two building counts: 1,574 is the count used to generate
synthetic demand origins; 1,581 is every `building`-tagged multipolygon in the
cached extract used by the viewer. They measure slightly different sets
(snapping/filtering vs raw footprints) — quote one, name it, and do not mix
them. The proposal's "450 metres / 250 buildings" understates the core by
roughly an order of magnitude and describes neither the core nor the modelled
network; the §8 text should be rewritten from the right-hand column, stating
which extent (core vs modelled network) each number belongs to.

## 2. Model-to-proposal mapping

Every feature added since the proposal was written, and the section that
should mention it:

| Repo feature | Proposal section to update |
|---|---|
| DEM pipeline `scripts/build_terrain.py` (≤5 m target, SRTM refused as lane slope) | Table 1 (§7.2 data collection: add fine DEM as a dataset with source/resolution); §8 study area (topography paragraph — currently absent); §10 limitations (gradient only as good as the DEM) |
| Gradient weights `w_uphill`/`w_downhill` + saturating share | §7.3 (survey attributes: gradient joins lighting/steps); §7.4 + Figure 6 decision rule (add the gradient term to the printed cost equation); parameter register |
| Tobler speed prior (normalised, clamped) | §7.4 agent design (speed sub-model, cited as a hiking prior with urban limits stated); §10 limitations |
| Directed routing graph; `climb_m`/`descent_m`/`mean_gradient_pct` trip metrics; uphill/downhill edge counts | §7.4 (agent design/outputs); §7.8 analysis and outputs (new per-trip metrics) |
| Dynamic flags (staggered departures, dusk lighting switch, emergent crowding) — all default off | §7.6 scenarios (name them as implemented-but-unused options, or omit; do not claim them as results) |
| Observed-count contract + `scripts/calibrate.py` (train/hold-out split, share metrics, calibrated-label refusal) | §7.7 calibration and validation (pattern-oriented modelling: name the split and the share metrics); Table 1 (count dataset definition) |
| `scripts/sensitivity.py` one-at-a-time sweep + tornado figure | §7.7 (already names fear weight and debris assumption — add gradient and step penalty, and report the honest nulls: on the current network both effects are exactly zero, see §4 below) |
| `scripts/run_ensemble.py` interval reporting (median/p10/p90) | §7.8 (report ensemble intervals, never single runs) |
| 3D website (terrain viewer, labelled illustrative layers) | §7.5/§7.8 as communication only; §10 limitations (the 3D view is not part of the model's calculations) |
| **0 stepped segments / 0 base crowding in the real network** | §7.2/§8 must not imply mapped steps exist in the data yet; §10 limitations (stair mechanism demonstrated on the toy network only until field-audited) |

## 3. Known proposal defects to fix by hand

Verified against the 2026-12-08 document text:

1. **§8 numbers are stale** (item 1 above): ten hectares / 450 m / ~250
   buildings. Replace with the measured core figures, naming the extent.
2. **"Figure 4" is used twice**: §7.7 "Figure 4 Example of Calibration" and
   §8 "Figure 4 Site Area". Renumber the §8 figure (and downstream numbers).
3. **Wrong section pointer**: §2 says flood/fire are "treated here as future
   extensions rather than modelled scenarios, for reasons set out in
   Section 11" — Section 11 is References; the reasons belong in **Section 10
   (Limitations and Assumptions)**.
4. **Encoding error in References only**: the reference entry reads
   "Helbing, D., & Moln�r, P. (1995)" (mojibake); the body text (§7.1 area)
   spells "Molnár" correctly. Fix the reference entry to "Molnár".
5. **Figures 3 (§7.5) and 4 (§7.7) screenshot subjects** — author-flagged as
   screenshots of an unrelated COVID infection model. This cannot be verified
   from the text layer; check visually and replace with this model's own
   outputs (the demonstration figures in the thesis workspace
   `outputs/demo/full/` and website screenshots are available for this).

## 4. The scope conflict to take to the supervisor

The proposal commits to earthquake/flood evacuation modelling (literature
strand in §2, debris-blockage language in §7.7), while `PLAN.md` open
decision 3 records earthquake evacuation as **undecided** and the code
implements only a connectivity diagnostic (lane closure → stranded trips).
These cannot both stand. Put one question to the supervisor — *is evacuation
in scope for the thesis, with its own damage/egress/validation logic, or is
the closure diagnostic the honest claim?* — and align §2/§7.6/§7.7 wording to
the answer. Do not implement earthquake or flood dynamics before that
decision. Related honesty point for §7.7: the step-penalty and gradient
sweeps currently return exactly zero effect on the real network (no stepped
segments; no DEM elevations yet), so any sensitivity claim for those weights
must wait for audited steps and a fine DEM.

## 5. Suggested limitations text (repo-supported)

Paste-ready wording the repo can honestly support, for §10:

> The street network is derived from OpenStreetMap and has not been
> field-verified; widths are classified, lighting is represented by two
> stated priors rather than audited lamps, and no segment in the processed
> network is yet flagged with steps, so stair effects are demonstrated on a
> toy network only. Gradient enters the model per segment from a DEM of
> stated resolution (pipeline built; a ≤5 m DEM has yet to be supplied, and
> the 90 m SRTM grid is used only for diagrammatic contours, never as
> lane-level slope). Movement is network-based with distance-budgeted
> walking, so lane-scale interactions — overtaking, bottlenecks, kerb and
> crossing delays — are not represented. Behavioural weights are
> expert-elicited priors, not estimates: the model is a demonstration of
> mechanisms, calibrated against no field counts, and the 3D viewer is a
> communication aid whose elevations and illustrative layers play no part
> in the model's calculations.
