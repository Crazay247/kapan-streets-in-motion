# Model description (ODD protocol) — working draft

Draft following **Grimm et al. 2020, "The ODD protocol for describing agent-based
and other simulation models: a second update"** — the paper is in
`..\Kapan Thesis References\Grimm-2020-The-ODD-protocol-for-describing-agent-.pdf`.
O11–O15 in the checklist are the ones reviewers check first; fill them before
the method chapter is written, not after.

This draft now describes the real-network demonstration as well as the toy
baseline. Behavioural weights and lighting remain priors; field counts,
survey estimates and validation are still **TBD**. The complete parameter
register and output provenance are in `notes/impl_route_choice.md` and
`outputs/demo/full/run.json`.

---

## 1. Purpose

**What question does the model answer?** How do pedestrians choose routes
through a dense, mixed-use Kathmandu block (Kapan), and how does that movement
change when the street environment changes — specifically when lighting,
stairs, crowding and, in the hazard scenario, passability change?

**What is it for?** Comparing interventions on a specific study block. Not
forecasting a city, not predicting individuals.

**Current demonstration.** Given a real street graph, synthetic local
origin–destination demand and stated behavioural priors, which segments carry
pedestrians, how does night lighting alter exposure and route choice, and what
access is lost when selected lanes are closed?

**TBD:** the exact comparison the thesis will claim (lighting upgrade? new
exit? widened gully?) and the decision it informs.

## 2. Entities, state variables and scales

**Levels.** One level: the individual pedestrian. The street segment carries
aggregate state (counts), not its own behaviour.

**Current pedestrian state variables**

| Variable | Type | Meaning |
|---|---|---|
| `origin`, `destination` | junction id | the trip |
| `prefs` | weight vector | this pedestrian's route preferences |
| `speed_m_per_min` | float | walking speed (default 72 m/min ≈ 1.2 m/s) |
| `path` | ordered junction ids | planned least-perceived-cost route |
| `path_index`, `budget_m` | int, float | position along the route; walked-distance credit |
| `departure_min`, `arrival_min` | float | continuous clock times; arrival is interpolated within the final tick |
| `travelled_m`, `n_segments` | float, int | realised distance and segment count |
| `arrived`, `stranded`, `reroutes` | bool, bool, int | outcome and adaptation events |

**Segment state variables:** `length_m`, `width_m`, `lit`, `lit_class`,
`lit_spine`, `steps`, `crowding` (0–1), `passable`, `name`, `kind`, `core`, and
optionally terrain (`elev_u`, `elev_v`, `slope_pct`, `ascent_m`, `descent_m`,
`elev_source`, `dem_resolution_m`) sampled from a fine DEM by
`scripts/build_terrain.py`. Lighting priors are scenario inputs, not observed
OSM data. Terrain is absent from the current demonstration network, so every
gradient term is inert there (see §7.1).

**Scales.** Spatial: the model runs on the surrounding 89.7-ha neighbourhood
network because the 15.6-ha core alone is disconnected when clipped. The graph
has 341 junctions and 397 segments; the core flag marks 66 segments (51
junctions lie inside the block). Temporal:
one tick = 60 s. All agents depart at t=0, so the runs are peak snapshots, not
a simulated full day.

**TBD:** field verification of the network, time-varying demand and the
appropriate model extent after ground-truth mapping.

## 3. Process overview and scheduling

Per tick, in order: every active pedestrian accumulates
`speed × 60 s` of walking credit and consumes it along its planned route,
segment by segment; on finishing a segment it is counted and moved; on reaching
its destination it records a trip and leaves the model. The recorded arrival
time subtracts unused walking budget from the end-of-tick clock. Order within a
tick does not affect the outcome because pedestrians do not interact (see §5).

**TBD:** interaction. Crowding is currently a static attribute read from the
map, not produced by the agents themselves. Making crowding endogenous — agents
slowing each other — changes the scheduling question (simultaneous update, or
queued one-at-a-time) and must be decided explicitly if it is added.

## 4. Design concepts

| Concept | Current status |
|---|---|
| **Basic principles** | Utility-style route choice: a pedestrian trades off distance against perceived discomfort. Standard in pedestrian ABM (see Helbing 1995 social-force tradition for movement, and discrete-choice models for route choice). |
| **Emergence** | Segment loads emerge from many independent route decisions. Nothing about the pattern is imposed. |
| **Adaptation** | **[stage 1]** rerouting when a segment becomes impassable. No learning. |
| **Objectives** | Minimise perceived cost, not distance. |
| **Learning / prediction** | None. Deliberately out of scope for this thesis stage; named as future work in the proposal. |
| **Sensing** | A pedestrian knows the network and its attributes. This is a strong assumption — real visitors do not. **TBD:** whether to model familiarity (locals vs visitors) and how to evidence it. |
| **Interaction** | Indirect only, through segment attributes. |
| **Stochasticity** | Two sources: trip origins and destinations (drawn from the RNG), and — in ensembles — the seed itself. Route choice is deterministic given prefs. |
| **Collectives** | None. |
| **Observation** | Per-segment traversal counts (directional and undirected), per-trip travel time and distance, active/arrived time series. |

## 5. Initialisation

At t = 0, a synthetic one-way OD set is generated from building origins
inside the core study block (every trip starts in the core; destinations are
not restricted to it) and weighted facility destinations, with an exponential
distance decay of 350 m. Every agent plans its route at departure. No warm-up
period; the network is empty at t = 0.

**TBD:** observed OD flows, destination shares and staggered departure times.

## 6. Input data

| Input | Status |
|---|---|
| Street graph (junctions, segments, attributes) | First-pass OSM extract; cached in `data/raw/osm/` and processed under `data/processed/`; field verification remains (`notes/impl_network.md`) |
| Buildings and facilities | OSM; building origins and weighted POI destinations create synthetic demand |
| Lighting | Not mapped in the extract; two explicit priors (`lit_class`, `lit_spine`) |
| Trip demand (OD matrix or observed inflows) | Synthetic distance-decayed gravity set; observed flows missing |
| Behavioural weights | Expert priors for demonstration; vignette estimates missing |
| Observed segment counts (validation) | Missing — field counts required |
| Slope, crossings, surface effects | DEM pipeline built (`scripts/build_terrain.py`, ≤5 m target, SRTM refused as lane slope); **no fine DEM supplied yet**, so all gradient weights are inert until one arrives. Crossings/surfaces: not represented; require field data and defensible parameters |

## 7. Submodels

**7.1 Route choice.** `cost(segment, direction) = length_m × (1 +
w_unlit·[unlit] + w_crowding·crowding + w_uphill·climb_share +
w_downhill·descent_share) + step_penalty_m·[steps]`, where a share is
`clamp(|gradient|/0.10, 0, 1)` for the direction of travel. Routing runs on a
directed graph of per-arc costs with cached single-source trees; the
undirected graph remains the record for counts. Lighting and crowding are
multiplicative perceived-length terms; steps use a fixed additive penalty;
gradient terms are inert (exactly zero) when no fine-DEM elevations are
present or when only coarse (SRTM ≥50 m) elevations exist, which the model
refuses with a warning. Demonstration weights are expert priors, not
estimates; see `notes/impl_route_choice.md`.

**7.2 Movement.** Distance-budgeted walking at each profile's base speed,
with a Tobler gradient prior (normalised to 1.0 on the flat, clamped
[0.25, 1.20]) applied as effective distance consumed per segment when fine
terrain is enabled. The residual budget carries into the next tick and
arrival is interpolated so travel time equals effective distance ÷ speed.
Each trip records `climb_m`, `descent_m` and `mean_gradient_pct`; edges
record uphill/downhill traversal counts.

**7.3 Scenario switching.** Scenario setup selects a lighting prior and
assigns class-level crowding assumptions. A segment's `passable` flag can be
cleared for a closure; agents replan from their current junction, and agents
with no remaining path are recorded as *stranded*. This is a connectivity
stress test, not an earthquake-damage or evacuation submodel.

---

## Checklist before the method chapter is final

- [ ] §1 states the decision the model informs, not just the topic
- [ ] §2 gives junction count, block area, tick length, run length
- [ ] §3 states update order and justifies simultaneity (or its absence)
- [ ] §4 marks sensing and learning honestly as assumptions
- [ ] §6 lists every input with a source, and lists what is still missing
- [ ] §7 weights cite `notes/impl_route_choice.md` estimates with CIs
- [ ] The model description version matches a tagged commit, and the thesis
      states that tag (see `experiments/README.md` for the run convention)
