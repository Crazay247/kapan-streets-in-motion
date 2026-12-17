# Contained walkers and the pathway heat map

Status: implemented (website demand mode + viewer readout). Origins, homes and
routing are all author-defined assumptions, like the profile weights; the heat
metrics are exact arithmetic over the run, not an estimate.

Code: `src/kapan_abm/demand.py` (`home_trips`), `src/kapan_abm/model.py`
(`allowed_edges`), `website/server.py` (`_contained_setup`, `STATE.trips`),
`website/static/js/sim.js` (`drawFlatHeat`, `renderHeat`, `clumpStats`).

## What it does

- **Every walker lives inside the marked block.** Origins and destinations are
  junctions flagged `core` in `data/processed/kapan_nodes.csv`, restricted to
  the block's main connected piece (the core subgraph is 46 + 2 + 1 + 1 + 1
  junctions; drawing from the small pieces would strand walkers).
- **Every destination is a home.** Homes are core junctions weighted by
  `core_buildings` - the houses snapped to that junction. The origin is
  another allowed junction, never the home itself. The trip RNG is the fixed
  `OD_SEED`, so walker *k* keeps the same home across resets and seeds of the
  route draw do not reshuffle homes.
- **Routing is confined to the block.** `KapanModel(allowed_edges=...)`
  removes every other segment from the routing graph (the full network stays
  for display and reports). Walkers therefore never leave the red boundary,
  not even briefly.
- **They stay put.** Arrived walkers remain at their homes; the run is not
  auto-restarted (Replay is explicit).

## Parameter register

| Parameter | Value | Source | Status |
|---|---|---|---|
| Endpoint set | core junctions, main component (46) | author | prior |
| Home weight | `core_buildings` per junction | OSM building counts | derived |
| Origin weight | `core_buildings` per junction | author | prior |
| Origin = home | never | author | rule |
| Trip RNG | fixed `OD_SEED` (20261208) | author | reproducible |
| Routing restriction | block edges only (66 segments) | author | rule |

## Heat map and clumping

The 2D map tints each lane by its cumulative walker count (warm ramp, square-root
scaled, drawn under the walkers) with a gradient legend. The charts pane draws a
26 x 26 grid heat map of the boundary area and reports two numbers over the
block's lanes:

- **Top-10 % share** - the fraction of all lane-walks carried by the busiest
  tenth of the lanes. Higher means more clumped.
- **Gini coefficient** - inequality of lane use across all lanes (0 = every
  lane equally used, 1 = all walking on one lane).

Both are computed exactly from the snapshot's cumulative per-lane loads
(`clumpStats`), and the live values are exposed as `window.__heatDebug` for
probes. A warm lane on the map means many walkers have used it, not that it is
crowded at this instant.

## Honest limits

- Homes are junctions, not buildings: the model walks on the street network and
  cannot enter a house. "Going home" means arriving at the junction the house
  is snapped to.
- The demand is still a structured placeholder: house-weighted choices are not
  a travel survey.
- The heat map is cumulative over the run (walkers so far), so it does not show
  the current crowd - the live lane overlay and the crowd factor do that.

## Verification

- `tests/test_contained_demand.py`: every trip starts and ends inside the core,
  reproducible by seed, homes follow houses, the node mask is respected, and a
  model with `allowed_edges` never walks an excluded segment while still
  arriving.
- `tests/test_website_api.py::test_contained_walkers_never_leave_the_boundary`:
  15 live ticks with every agent inside the core bounding box.
- Browser probe (Edge/CDP, 1440): heat debug populated, chart painted, 2D
  overlay warm pixels, 0 console errors.

## 2026-12-17 - household capacity (the user's "one house gets hundreds")

The house-weighted draw had no capacity: with 1,200 walkers the busiest home
junction took **83** walkers (median 26.5; the top five homes carried 27 % of
the population), and 40 of 42 used homes were above what their households
could hold. Measured against the Kapan-area census average this is
impossible, so `home_trips` gained an optional `household_size`:

- **Average household size = 3.932** - 48,463 people in 12,324 households
  (2011 census, CBS 2012), the figure the study-area page already cites.
  `KAPAN_AVG_HOUSEHOLD_SIZE` in `demand.py`. An average, not a maximum; a
  newer local household survey replaces it.
- **Capacity per junction = `core_buildings` x household size** (author
  decision: the same column the weights use). Free capacity is the draw
  weight, so homes fill up instead of one taking hundreds.
- **When the walkers exceed the block's capacity, every capacity is scaled
  uniformly** by `n / total` (author decision): 1,200 walkers against ~637
  resident capacity in the core-masked block runs at **1.88x**, and the
  scale is stated in the code and here rather than hidden. The alternative
  (shrinking the cases to the capacity) was rejected because every case
  would collapse to the same size.
- Result: max 73 (down from 83), median 29, and no home above ceil(capacity).
  The remaining "over" cases are the documented fractional-average rounding
  (a capacity of 51.85 admits 52).
- `household_size=None` keeps the published draw bit-identical (pinned by a
  golden test); the website passes the census average.
- Honest limit: 73 walkers at one junction is still far more than 4 per
  household - the scaling says the case's walker count is ~1.9x what the
  block houses. Reducing the case size or reclassifying the surplus as
  visitors are the remaining options if that is too much.
