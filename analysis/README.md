# analysis/ - R statistical pipeline

Reads one exported simulation dataset and writes publication figures, tables
and a report. **R never runs inside the deployed website**: the online
simulation stays Python-only (Vercel/Render), and this folder is a local
research tool.

## What you need

- R 4.6 (this machine: `D:\SOFTWARES\R-4.6.0\bin\Rscript.exe`, not on PATH).
- Packages: ggplot2, dplyr, tidyr, readr, sf, patchwork, scales, base64enc
  (`lme4` optional - the mixed model is skipped with a message when absent).
- A fresh export from the model:

```powershell
uv run python scripts/export_analysis.py --seeds 8 --trips 300 --scenarios midday,evening
& "D:\SOFTWARES\R-4.6.0\bin\Rscript.exe" analysis\run_all.R
```

`run_all.R` reads the newest folder under `outputs/analysis/` (or
`KAPAN_ANALYSIS_DIR`) and writes to `analysis/outputs/`.

## Dependency management

Packages come from the system R library. renv is intentionally not
bootstrapped: it would rebuild the heavy sf/geos stack into a project
library, and the pipeline is reproducible through the recorded
`outputs/reports/session_info.txt` (exact versions) plus the pinned package
list in `R/setup.R`. If you later want a frozen lockfile, run
`renv::init()` once in this folder and commit `renv.lock`.

## Layout

| File | Purpose |
|---|---|
| `R/setup.R` | packages, publication theme, Okabe-Ito palette, paths |
| `R/import_data.R` | read + validate the export, join centrality, factor levels |
| `R/movement_analysis.R` | travel time, speed, flow over time, concentration, variants, density, trajectories |
| `R/morphology_analysis.R` | width/centrality vs movement, typology, Spearman table |
| `R/behavioural_analysis.R` | profile comparisons, Kruskal-Wallis + Holm Wilcoxon |
| `R/scenario_comparison.R` | paired-by-seed differences with CI and signed-rank test |
| `R/uncertainty_analysis.R` | seed uncertainty (t + bootstrap), convergence band |
| `R/spatial_analysis.R` | sf lanes in EPSG:32645, CRS check, maps in 4326, GeoJSON for QGIS |
| `R/generate_report.R` | Markdown + self-contained HTML report |
| `run_all.R` | entry point |

## Honesty rules

Every figure caption says it is simulated output. The report separates what
was measured from what was assumed: this project has no Kapan field counts,
so nothing here is calibrated or validated against reality - associations are
descriptive, and the replication unit is an independent seed, never a
timestep.

## Data contract

The pipeline expects `outputs/analysis/<id>/` as written by
`scripts/export_analysis.py`:

```
raw/trips.csv  raw/timeseries.csv  raw/edges_by_seed.csv  raw/trajectories.csv (opt-in)
processed/experiment_summary.csv  processed/edges_mean.csv  processed/street_attributes.csv
manifest.json   (provenance, CRS, units, evidence classes)
```
