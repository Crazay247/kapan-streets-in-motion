# Overview

This documentation accompanies the masters thesis *AI Agentic Simulation of
Pedestrian Movement in Kapan* (M.Sc. Urban Planning, Institute of Engineering,
Pulchowk Campus, Tribhuvan University). The live simulation is the front page
of this site — [Open the simulation](/) — and these pages document everything
behind it: the proposal, the study area, the model, the data, the behavioural
parameters, the experiments and results so far, the implementation, and the
roadmap.

> **Demonstration, not validation.** Everything on this site is a working
> demonstration model running on stated assumptions. The pedestrian network
> comes from OpenStreetMap, trip demand is synthetic, lighting is represented
> by explicit priors (OSM has no `lit` tags for Kapan), and the behavioural
> weights are expert-elicited priors, not estimates. There are no field
> counts, no audited lighting data and no vignette-survey estimates yet, so
> no result here is a measured finding about Kapan. The pages distinguish
> demonstration results from the validation work that remains throughout.

## Where we are

- The toy-block model and the first real-Kapan demonstration are implemented:
  a 341-junction / 397-segment street graph derived from a cached OSM
  extract, synthetic one-way demand from buildings and facilities (all trips
  originate in the core study block), five
  everyday walking profiles plus a shortest-path control, and seven scenarios
  run as seed ensembles (full demonstration: 40 seeds × 1,200 trips,
  completed 2026-12-08).
- A performance pass replaced per-pedestrian routing searches with cached
  routing trees (verified bit-identical results), and this website now runs
  the real Mesa model in the browser with six named walker characters and
  six named cases.
- The next honest step is field data — pedestrian counts at named segments
  and times, a dusk lighting/steps audit, and the route-choice vignette
  survey — not further agent complexity. The roadmap page tracks all nine
  milestones, including the four decisions that need a human answer.

## Reading guide

- **Thesis & proposal** — the research problem, questions, objectives and
  seven-stage design, summarised from the submitted proposal.
- **Study area: Kapan** — where the model is, why this block, and what the
  modelled extent actually is.
- **Model description (ODD)** — the agent-based model documented to the ODD
  protocol: entities, scales, processes, design concepts, inputs, submodels.
- **Data register & layers** — every dataset the model reads, its source and
  its limits, plus the website's QGIS map layers.
- **Behaviour & parameters** — the route-choice cost formula and the P0–P5
  parameter register, including what is prior and what will be estimated.
- **Experiments & results** — the demonstration experiment, the planned
  validation experiments, and the generated results tables and figures.
- **Implementation** — code map, network contract, performance work,
  website architecture, and reproducibility rules.
- **Simulation guide** — how to drive the live simulation: cases, controls,
  keyboard, layers, and its honest limits.
- **References** — the thesis bibliography with source links.
- **Roadmap & decisions** — milestone status and the open human decisions.

## Running it locally

```powershell
uv sync --extra dev --extra web
uv run python -m pytest            # model + docs-build tests
uv run python scripts/build_docs.py  # rebuild these pages from the thesis vault
uv run python website/server.py    # http://127.0.0.1:8017 (simulation + /docs)
```

The documentation build reads the canonical thesis material in the vault
outside this repository (`Agentic Simulation Thesis\` demo outputs,
`figures\`, `Kapan Thesis References\`) and writes generated pages to
`website/static/docs/`, which is git-ignored: the vault copies stay local
and private. On any deployment where the pages were not built, `/docs`
shows a short notice instead of an error.

## Sources

- `PLAN.md` — status, milestones and open decisions.
- `README.md` — what the workspace is and how runs are produced.
- `docs/model_description.md` — ODD protocol working draft.
- `Agentic Simulation Thessis Proposal.docx` (thesis vault) — proposal summary
  on the next page.
