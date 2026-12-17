# Kapan Pedestrian ABM — simulation workspace

The working code base for the thesis *AI Agentic Simulation of Pedestrian
Movement in Kapan*. This folder holds the model, its tests, its data
register and its run outputs. The proposal, figures and reference PDFs live
one level up in the thesis folder; nothing here duplicates them.

## What this is right now

**A working Kapan demonstration model, with a clear boundary between data and
assumption.** The pedestrian network is built from a cached OpenStreetMap extract;
building origins inside the core study block and facility destinations create a
synthetic one-way demand set (every trip starts in the core; destinations may
lie outside it); six everyday walking profiles use explicitly labelled expert priors; and
seven scenarios produce an ensemble, CSV results, figures and an animation.

The model is not yet calibrated or validated: the vignette survey, lighting audit
and pedestrian counts remain fieldwork. The current results demonstrate mechanisms
and sensitivities, not measured behaviour in Kapan. Read [`PLAN.md`](PLAN.md) for
what is done, what is next and which extensions are deliberately deferred.

## Quick start

```powershell
uv sync --extra dev --extra report
uv run python -m pytest            # full test suite
uv run python -m kapan_abm         # one run on the toy block
```

`uv run` uses the local `.venv` (Python 3.12). If you prefer an activated shell:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest
python -m kapan_abm --pedestrians 200 --seed 7
```

Useful flags:

| Flag | Meaning |
|---|---|
| `--pedestrians N` | number of trips (default 40) |
| `--seed S` | RNG seed; every run records its seed |
| `--replications N` | run seeds S…S+N−1 and report the distribution |
| `--csv PATH` | run on a real network exported from QGIS (see `notes/impl_network.md`) |
| `--close U,V` | make segment U–V impassable (earthquake / lane closure), repeatable |
| `--out DIR` | where the run folder is written (default `outputs/runs/`) |

## Run the Kapan demonstration

The full demonstration runs the seven scenarios on the real Kapan network, then
writes the sensitivity sweep, 14 figures, an MP4 animation and run provenance.
The report is generated from the resulting folder, so the document's numbers and
figures stay tied to the run that produced them.

```powershell
uv run python scripts/run_demo.py --seeds 40 --trips 1200 --sweep-seeds 20 --out outputs/demo/full
uv run python scripts/build_report.py --run outputs/demo/full --out "outputs/demo/full/Kapan ABM Demonstration Report.docx"
```

Terrain, calibration and sensitivity tooling (Phase 1/3 of the master plan):

```powershell
uv sync --extra terrain
uv run python scripts/build_terrain.py --dem data/raw/dem/kapan_5m.tif   # needs a supplied fine DEM
uv run python scripts/run_ensemble.py --scenario day --seeds 40 --out-dir outputs/ensemble/day
uv run python scripts/sensitivity.py --scenario night_spine --profile P3_evening_avoidant --out-dir outputs/sensitivity/night
uv run python scripts/calibrate.py --observed <counts.csv> --simulated <edges.csv> --out-dir outputs/calibration/run1
```

With no DEM supplied, gradient weights are inert and results are
bit-identical to the flat baseline (`outputs/baseline_no_terrain/`); the
calibration harness refuses a "calibrated" label on anything but real
field counts (contract in `data/README.md`). See
[`docs/proposal_alignment.md`](docs/proposal_alignment.md) for the numbers
the proposal should quote.

The DOCX inherits the page size, double border, heading styles and pagination
conventions from the thesis proposal. Refresh its table of contents and export a
PDF with Microsoft Word. See [`outputs/demo/full/README.md`](outputs/demo/full/README.md)
for the run-specific manifest and result files.

For a short, picture-led companion, render the same run as a six-page visual
atlas. It uses dark, high-contrast maps drawn from the OSM network and simulated
edge loads; assumptions and non-validation limits remain visible in the captions.

```powershell
uv run python scripts/build_visual_report.py --run outputs/demo/full --out outputs/demo/full/visual_report
```

The atlas builder writes a DOCX and five map plates plus a cover image. Export the
DOCX to PDF with Microsoft Word. It does not replace the longer technical report.

## Run the live website

For watching the simulation itself, a small FastAPI server
(`website/server.py`) runs the real Mesa model in-process and a
dependency-free canvas page drives it: play/pause/step/reset, all seven
scenarios, a `w_unlit` override, road-class/lighting/heat colouring, and
click-a-lane-to-close-it rerouting. This is a companion viewer, not a
reimplementation — the numbers it shows are the model's.

```powershell
uv sync --extra web
uv run python website/server.py   # http://127.0.0.1:8017
```

### Research documentation website (`/docs`)

The same server serves a documentation section at `/docs` — proposal,
study area, ODD model description, data register, parameter register,
experiments and generated demonstration results, implementation,
simulation guide, references and roadmap. Narrative sources are curated
Markdown in `website/docs-src/`; `scripts/build_docs.py` renders them
and generates the results tables, figure galleries and references from
the canonical thesis vault (sibling `Agentic Simulation Thesis\` demo
outputs plus `figures\` / `Kapan Thesis References\` in `Masters
Thesis\`; override with `--vault` / `--workspace` or the
`KAPAN_THESIS_VAULT` / `KAPAN_WORKSPACE` env vars).

```powershell
uv run python scripts/build_docs.py   # then open http://127.0.0.1:8017/docs
```

Generated pages under `website/static/docs/` are git-ignored:
documentation is local-first and private, and vault copies are never
committed. Where the pages were not built (e.g. the public Vercel
deployment), `/docs` shows a not-built notice and the simulation is
unaffected. Design: `docs/superpowers/specs/2026-12-15-kapan-research-docs-design.md`.

Ensembles behind the demonstration can also fan out across processes
(results identical to serial; see `notes/impl_mesa_performance.md`):

```powershell
uv run python scripts/run_demo.py --workers 4
```

The toy-model CLI writes a separate self-contained run folder:

```text
outputs/runs/<timestamp>_<network>_seed<seed>/
    summary.json     headline numbers + the exact parameters used
    trips.csv        one row per pedestrian: route, times, distance
    edges.csv        per-segment traversal counts (the calibration target)
    timeseries.csv   active / arrived / mean travel time per minute
```

## Layout

| Path | Holds |
|---|---|
| `src/kapan_abm/route_choice.py` | **The only place behaviour enters.** Weights + cost formula. |
| `src/kapan_abm/network.py` | Graph construction, the edge-CSV contract, validation |
| `src/kapan_abm/agents.py` | `Pedestrian`: routing, distance-budgeted walking |
| `src/kapan_abm/model.py` | `KapanModel`: clock, demand, scenario toggles, recording |
| `src/kapan_abm/ensemble.py` | Monte-Carlo replication over seeds |
| `src/kapan_abm/__main__.py` | CLI and run-folder writer |
| `scripts/run_demo.py` | Real-network scenarios, ensembles, sweep, figures and animation |
| `scripts/build_report.py` | Proposal-formatted report built from run outputs |
| `tests/` | The test suite: arithmetic, conservation, determinism, barriers, timing, movement geometry, heterogeneity, terrain, calibration, and the website API |
| `data/raw/`, `data/processed/` | Field data and GIS exports — git-ignored, registered in `data/README.md` |
| `notes/` | Implementation decisions and the parameter register |
| `docs/model_description.md` | ODD protocol draft for the thesis method chapter |
| `docs/evidence_register.md` | Every parameter's value, source, evidence class and confidence |
| `docs/gis_audit.md` | Spatial data quality: connectivity, widths, missing attributes |
| `docs/calibration_and_validation.md` | What the harness can claim, the metric rules and the experiment provenance format |
| `docs/research_readiness_assessment.md` | The honest level of the model (grounded ABM, not calibrated or validated) and what would raise it |
| `experiments/` | One folder per planned experiment, with its question and metric |
| `outputs/demo/` | Generated demonstration runs — regenerable from seed + config |
| `outputs/runs/` | Generated toy runs — regenerable from seed + config, never edited by hand |

## Three rules this code follows

1. **A single run is an anecdote.** Report ensembles: `--replications`, median
   plus interval, seed list recorded. `ensemble.py` exists for that reason.
2. **Behaviour comes from evidence, not tuning.** Demonstration profiles use
   expert-elicited priors, labelled `prior:*` in the run metadata. They are not
   estimates; the vignette survey replaces them. The zero-weight
   `baseline_shortest_path` remains the reference case.
3. **A number in the thesis must be traceable to a run folder.** Every run
   stamps its parameters and seed into `summary.json`.

## Before you write a line of model code

Read, in this order: `PLAN.md` (what stage we are on), `notes/impl_route_choice.md`
(what the weights mean and where they come from), `docs/model_description.md`
(the ODD skeleton the method chapter will follow). If you are coming back to
this folder after a break, those three files are faster than reading the code.
