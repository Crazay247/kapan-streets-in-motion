# Model description (ODD protocol)

This page is the working model description for the thesis method chapter,
following **Grimm et al. (2020), "The ODD protocol for describing
agent-based and other simulation models: a second update"**. It describes
both the toy baseline network and the real-Kapan demonstration. Behavioural
weights and lighting remain stated priors; field counts, survey estimates
and validation are still outstanding, and are marked as such below rather
than smoothed over. The complete parameter register is on the Behaviour &
parameters page; run provenance lives with each demonstration run folder.

{{figure:fig4_model_structure|Model structure}}

The diagram is the proposal-stage structure (environment, agents, hazard,
decision rule, outputs). In the implemented stage-1 model there is no
hazard submodel yet: the "hazard" input is realised only as a lane-closure
connectivity diagnostic, and the decision rule is the perceived-cost
minimisation in §7.1 below.

## 1. Purpose

**What question does the model answer?** How do pedestrians choose routes
through a dense, mixed-use Kathmandu block (Kapan), and how does that
movement change when the street environment changes — specifically when
lighting, stairs, crowding and, in the closure scenario, passability
change?

**What is it for?** Comparing interventions on a specific study block.
Not forecasting a city, and not predicting individuals.

**Current demonstration.** Given a real street graph, synthetic local
origin–destination demand and stated behavioural priors: which segments
carry pedestrians, how does night lighting alter exposure and route
choice, and what access is lost when selected lanes are closed?

**Not yet fixed.** The exact intervention comparison the thesis will
claim (lighting upgrade? new exit? widened lane?) and the decision it
informs remain to be stated — see Roadmap, open decision 1.

## 2. Entities, state variables and scales

**Levels.** One level: the individual pedestrian. Street segments carry
aggregate state (traversal counts), not behaviour of their own.

**Pedestrian state variables**

| Variable | Type | Meaning |
|---|---|---|
| `origin`, `destination` | junction id | the trip |
| `prefs` | weight vector | this pedestrian's route preferences |
| `speed_m_per_min` | float | walking speed (default 72 m/min ≈ 1.2 m/s) |
| `path` | ordered junction ids | planned least-perceived-cost route |
| `path_index`, `budget_m` | int, float | position along the route; walked-distance credit |
| `seg`, `s_m`, `x`, `y`, `heading` | segment, float, floats | continuous position: segment being walked, metres along it, display point (keep-left lane offset applied) and travel direction |
| `speed_factor` | float | seeded personal speed multiplier (1.0 unless `speed_jitter` is set) |
| `departure_min`, `arrival_min` | float | continuous clock times; arrival interpolated within the final tick |
| `travelled_m`, `n_segments` | float, int | realised distance and segment count |
| `arrived`, `stranded`, `reroutes` | bool, bool, int | outcome and adaptation events |

**Segment state variables:** `length_m`, `width_m`, `lit`, `lit_class`,
`lit_spine`, `steps`, `crowding` (0–1), `passable`, `name`, `kind`,
`core`. The lighting fields are scenario priors, not observed OSM data.

**Scales.** Spatial: the surrounding 89.7 ha neighbourhood network —
341 junctions and 397 segments — with a core flag marking 54 segments
(see Study area for why the core alone cannot be clipped). Temporal:
one tick = 60 s; all agents depart at t = 0, so runs are peak snapshots,
not a simulated full day.

## 3. Process overview and scheduling

Per tick, in order: the model refreshes the interaction environment (who is
on which segment, sorted by position along it) if interaction is enabled,
then every active pedestrian accumulates `speed × 60 s` of walking credit
and consumes it along its planned route, segment by segment; on finishing a
segment it is counted and moved; on reaching its destination it records a
trip and leaves the model. The recorded arrival time subtracts unused
walking budget from the end-of-tick clock. A tick may be integrated in
several sub-steps (`substeps`, default 1) with the environment refreshed
between them, so interaction is resolved at sub-tick resolution while the
reported clock stays at one tick.

Order within a sub-step does not affect the outcome: agents move against a
frozen environment snapshot (synchronous update). The stage-1 model had no
interaction at all; the current one offers it as an explicit, off-by-default
prior (density slowdown and one-leader lookahead, §7.2), because a
crowd-sensitive walker is a different scheduling question that must be
decided rather than assumed.

**Limitation.** Crowding in the route-choice cost is still a static
attribute read from the map, not produced by the agents themselves. The
interaction term slows walkers on a segment but does not replan them
mid-walk (routes are fixed at departure), so endogenous route choice
remains a later milestone.

## 4. Design concepts

| Concept | Current status |
|---|---|
| **Basic principles** | Utility-style route choice: a pedestrian trades off distance against perceived discomfort (discrete-choice tradition for route choice; the Helbing & Molnár social-force tradition informs movement modelling more broadly). |
| **Emergence** | Segment loads emerge from many independent route decisions; nothing about the pattern is imposed. |
| **Adaptation** | Stage 1: rerouting when a segment becomes impassable. No learning. |
| **Objectives** | Minimise perceived cost, not distance. |
| **Learning / prediction** | None. Deliberately out of scope for this thesis stage; named as future work in the proposal. |
| **Sensing** | A pedestrian knows the network and its attributes — a strong assumption real visitors do not share. Whether to model familiarity (locals vs visitors) is undecided and would need evidence. |
| **Interaction** | Indirect only, through segment attributes. |
| **Stochasticity** | Trip origins/destinations (RNG-drawn) and, in ensembles, the seed. Route choice is deterministic given preferences. |
| **Collectives** | None. |
| **Observation** | Per-segment traversal counts (directional and undirected), per-trip travel time and distance, active/arrived time series. |

## 5. Initialisation

At t = 0 a synthetic one-way origin–destination set is generated:
every trip starts at a building origin inside the core study block and
heads to a weighted facility destination, which may lie outside the
core, with an exponential distance decay of 350 m. Every agent
plans its route at departure. There is no warm-up period; the network
starts empty. Observed OD flows, destination shares and staggered
departure times remain outstanding fieldwork.

## 6. Input data

| Input | Status |
|---|---|
| Street graph (junctions, segments, attributes) | First-pass OSM extract, cached and processed; field verification remains |
| Buildings and facilities | OSM; building origins and weighted POI destinations create synthetic demand |
| Lighting | Not mapped in the extract; two explicit priors (`lit_class`, `lit_spine`) |
| Trip demand | Synthetic distance-decayed gravity set; observed flows missing |
| Behavioural weights | Expert priors for demonstration; vignette estimates missing |
| Observed segment counts (validation) | Contract + harness built (`data/README.md`, `scripts/calibrate.py`); field counts missing |
| Slope, crossings, surface effects | Slope: DEM pipeline + directed gradient cost/Tobler speed built, awaiting a ≤5 m DEM (SRTM refused as lane slope). Crossings/surfaces: not represented; require field data and defensible parameters |

## 7. Submodels

**7.1 Route choice.** The planned route minimises total perceived cost
(Dijkstra, per-arc on a directed graph), where per segment:

```
cost(segment, direction) = length_m × (1 + w_unlit·[unlit] + w_crowding·crowding
                                     + w_uphill·climb_share + w_downhill·descent_share)
                           + step_penalty_m·[steps]
```

Lighting and crowding are multiplicative perceived-length terms; steps
use a fixed additive penalty in perceived metres; gradient shares
saturate at a 10% grade and are exactly zero without fine-DEM elevations.
Demonstration weights are expert priors, not estimates — see Behaviour
& parameters.

**7.2 Movement.** Distance-budgeted walking at each profile's base
speed, with a Tobler gradient prior (1.0 on the flat) applied as
effective distance when fine terrain is enabled; the residual budget
carries into the next tick and arrival is interpolated, so travel time
equals effective distance ÷ speed. Trips record climb/descent and mean
gradient; edges record uphill/downhill traversals. Walkers hold their
exact position in the model throughout (segment, arclength on the drawn
geometry, heading), keep left on the lane, and can carry seeded speed
heterogeneity and an interaction term (density slowdown plus one-leader
lookahead) - all labelled priors, all off by default so the baseline is
exactly reproducible. Lanes are a diagrammatic keep-left convention, not
a measured lane split. Stepped segments are walked slower when the
step-speed prior is enabled, and a run may start at a time of day: the
dusk case starts at 17:50 and, when the clock reaches 18:00, switches
the lighting prior from the optimistic class prior to the spine-only one
and invalidates the routing cache, so walkers re-plan at their next
junction while the page's day/night grade follows the same threshold.

**7.3 Scenario switching.** Scenario setup selects a lighting prior and
class-level crowding assumptions. Clearing a segment's `passable` flag
closes it: agents at a junction replan from it, and agents with no
remaining path are recorded as *stranded*. A walker already on a closed
segment finishes it before replanning at the far end - it never vanishes
mid-street or jumps backwards. This is a connectivity stress test, not an
earthquake-damage or evacuation submodel.

## Status against the ODD checklist

The ODD draft's pre-finalisation checklist, in its current state: the
decision the model informs is not yet stated (§1); network scale is
documented here (341 junctions, 397 segments, 60 s ticks); update order
and the interaction decision are stated in §3; sensing and
learning are marked honestly as assumptions in §4; every input is listed
with its status in §6, including what is missing; §7 weights cite the
parameter register and will carry survey estimates with confidence
intervals when they exist; and the model-description version is tied to
tagged run provenance (each run folder stamps its parameters and seeds)
rather than to a thesis draft date.

## Sources

- `docs/model_description.md` — ODD working draft this page presents.
- `figures/fig4_model_structure.png` (thesis vault) — model structure
  diagram (proposal-stage hazard element noted above).
- Grimm et al. (2020) — ODD protocol, second update (see References).
