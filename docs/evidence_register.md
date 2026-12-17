# Evidence register

Every number that influences the model, with its source and how much it can be
trusted. Created 2026-12-17 (audit `notes/audit_2026-12-17_scientific.md`).
This register complements, and does not replace, the data register
(`data/README.md`) and the parameter register (`notes/impl_route_choice.md`).

## Evidence classes

| Code | Meaning |
|---|---|
| **A** | Empirically measured in Kapan by this project (field counts, timings, survey estimates). **None yet.** |
| **B** | Published research or established modelling methodology (a mechanism's *shape*, never its magnitude). |
| **C** | Expert-derived: documented author/planner judgement. |
| **D** | Synthetic: an assumption introduced for demonstration or testing, with no empirical validation. |
| **M** | Open mapped data (OpenStreetMap, community-mapped). Added because the A–D set has no honest slot for it: it is not this project's measurement, not research literature, and not synthetic. It is also not field-verified here. |

Confidence: **high** = value is measured or externally established; **medium** =
mapped/derived data with known limits; **low** = assumption with no supporting
data. Calibration status is **not calibrated** for every parameter below -
there are no field observations to calibrate against - and is stated once here
rather than repeated in every row.

Context note: the six profiles are model constructs (archetypes), not claims
about real women, older people, or any group. Shares and weights are
assumptions; the thesis treats them as such.

## 1. Street network and environment

Data: `data/processed/kapan_block.{csv,geojson,attributes.json}`,
`kapan_nodes.csv`, built by `scripts/build_study_network.py` from
`data/raw/osm/kapan_area.osm`.

| ID | Parameter (description) | Value | Ev. | Source & justification | Conf. | Uncertainty |
|---|---|---|---|---|---|---|
| NET-01 | Street graph - junction and segment geometry, lengths | 341 junctions, 397 segments, 20,822.9 m; 89.75 ha extent | M | OSM extract, projected to EPSG:32645; lengths from projected geometry. Community-mapped, not field-verified | medium | Not quantified; 106 segments (1,311 m, 6.0 %) overlap building footprints (see `docs/gis_audit.md`) |
| NET-02 | Core study block extent | 15.64 ha; 66 core segments; 3,592.7 m; 51 junctions inside; 193 buildings snapped to them | C | `CORE_BOX` chosen by the author around the Kapan Handball Ground; midpoint rule for segments | medium | Extent is a design decision; boundary is not surveyed |
| NET-03 | Segment width | 1.2-7.0 m, median 3.5 m; **67 segments from OSM tags, 330 from class fallback** | M/D | `width_m` + `width_source` columns; OSM `width` where present | low-medium | Observed range only; no width survey |
| NET-04 | Width fallback by road class | primary 10, secondary 8, tertiary 7, residential 3.5, service 2.5, footway 1.5, path 1.2, ... | D | `WIDTH_BY_CLASS`, author assumption | low | Not estimated |
| NET-05 | Lighting prior - optimistic (`lit_class`) | 343 lit / 54 unlit segments; 2,132 m unlit | D | No `lit` tag exists in the extract; prior by road class | low | Bounded by the pessimistic prior below |
| NET-06 | Lighting prior - pessimistic (`lit_spine`) | 351 unlit segments; 18,328 m unlit | D | Only the vehicle spine lit | low | Both priors are reported for every night result |
| NET-07 | Steps flag | Only `highway=steps`; **0 segments** in the network | M | OSM; Kapan's stepped passages are essentially unmapped | low | Unknown number of real stepped passages; field audit required |
| NET-08 | Crowding in the geometry | 0.0 everywhere; set per scenario | D | Deliberate: a static value would look measured | low | Scenario tables below |
| NET-09 | Boundary gates | 66 junctions within 40 m of the network-box edge | C | `GATE_BUFFER_M`; used by evacuation demand | medium | Gate set follows the extract boundary, not a site boundary |
| NET-10 | Elevation / slope | **Absent** (no fine DEM). SRTM refused at ≥ 50 m posting | B/C | `COARSE_DEM_MAX_RESOLUTION_M`; a 90 m grid cannot represent a 3 m lane | high (that SRTM is too coarse) | Lane elevations unknown |
| NET-11 | Inferred alley candidates | 222 chains, 3.3 km, median clearance 4.0 m | D | Medial axis between footprints (`scripts/build_inferred_alleys.py`); **inferred, not observed**; not loaded by the model | low | Needs QGIS review before any use |

## 2. Demand (who walks from where to where)

File: `src/kapan_abm/demand.py`; inputs `kapan_nodes.csv`.

| ID | Parameter (description) | Value | Ev. | Source & justification | Conf. | Uncertainty |
|---|---|---|---|---|---|---|
| DEM-01 | Origin weight = buildings snapped to a junction | 1,574 buildings over 297 junctions | M/C | OSM footprints; more buildings → more departures is an assumption | medium | Building locations are mapped, not surveyed |
| DEM-02 | Attraction weight per POI class | school 8, college 6, kindergarten 5, hospital 5, worship 4, marketplace 4, bus station 4, supermarket 3, restaurant/cafe 1.5, bank 2, clinic 2, atm/pharmacy/fast food 1 ... | C/D | `ATTRACTOR_CLASSES`; a demand assumption, not a trip-rate survey | low | No observed trip rates |
| DEM-03 | Distance decay | `exp(-d / 350 m)` | D | 350 m ≈ five minutes' walk; author assumption | low | Not estimated |
| DEM-04 | Trip volume | website 1,200; night-crowd case 2,000; demonstration 1,200 × 40 seeds | D | Configuration, not data | low | Chosen for demonstration |
| DEM-05 | Demand seed | 20261208 (website/demo) | D | Fixed so runs are reproducible | high (reproducibility) | n/a |
| DEM-06 | Contained demand (website) | Homes weighted by `core_buildings`; routing restricted to the block's edges | D | `home_trips` + `allowed_edges`; a website demand mode | low | Not the thesis baseline |
| DEM-08 | Average household size (home capacity) | 3.932 people/household; capacity = `core_buildings` x size, scaled uniformly when walkers exceed it (1.88x at 1,200) | B (external census statistic) | 48,463 people in 12,324 households, 2011 census, CBS 2012 (cited on the study-area page); published statistic, not this project's measurement | medium | The 2011 average is dated and area-wide; a local survey would replace it. Scale factor is an author rule, not data |
| DEM-07 | Evacuation demand | Nearest **reachable** gate by network distance | C | `evacuation_trips`; a diagnostic, not an evacuation model | low | No evacuation behaviour data |

## 3. Route choice

Files: `src/kapan_abm/route_choice.py`, `profiles.py`, `variation.py`.

| ID | Parameter (description) | Value | Ev. | Source & justification | Conf. | Uncertainty (swept range) |
|---|---|---|---|---|---|---|
| RC-01 | Cost function form: `length × (1 + w_unlit·[unlit] + w_crowding·crowding + w_uphill·climb + w_downhill·descent) + step_penalty_m·[steps]` | - | B/C | Perceived-distance convention of pedestrian route-choice research; multiplicative for lighting/crowding (scales with length), additive for steps (fixed flight cost) | medium (shape) | Alternative model forms not compared |
| RC-02 | Gradient share saturation | `GRADIENT_FULL_SHARE = 0.10` | C | A 10 % grade costs the full share; steeper saturates | low | Not estimated |
| RC-03 | `w_unlit` per profile | male 0.20, female 1.10, child 0.15, elderly 0.25, PWD 0.30, SM 0.70 | D | Author-defined priors informed by night-safety mechanisms (Filomena & Wozniak 2025; Cui et al. 2023) - magnitudes are not theirs | low | Swept 0-2.0 (`scripts/sensitivity.py`) |
| RC-04 | `w_crowding` per profile | male +0.10, female -0.35, child +0.30, elderly +0.15, PWD +0.35, SM -0.20 | D | Crowd as nuisance by day, company at night (sign flip from the literature mechanism) | low | Swept -0.35 to +0.35 |
| RC-05 | `w_uphill` per profile | 0.4 / 1.0 / 0.5 / 2.5 / 3.0 / 0.6 | D | Mobility-based assumption; inert without a fine DEM | low | Swept 0-2.5 |
| RC-06 | `w_downhill` per profile | male 0, female 0, child 0, elderly 0.5, PWD 0.8, SM 0 | D | Same; descent costs braking for stick/wheelchair users | low | Not swept separately |
| RC-07 | `step_penalty_m` per profile | 20 / 30 / 25 / 220 / 300 / 45 | D | Stairs as fixed perceived metres; effectively impassable for PWD/elderly. **Inert: 0 stepped segments** | low | Swept 0-220 |
| RC-08 | Walking speed per profile | default 72 m/min; child 60, elderly 52, PWD 45 | C/D | 1.2 m/s is a common design speed (see MOV-01); the lower values are assumptions | low | Not estimated |
| RC-09 | Population shares | day: 34/34/14/11/3/4 %; night: 38/38/4/11/5/4 % | D | Ward-level composition where possible, literature otherwise; author assumption | low | Not estimated |
| RC-10 | Heterogeneity (routing variants) | weights .25/.5/.25; lighting ±25 %, crowding ±10 %, stairs/gradient ±20 %, pace ±10 % at 0.25; leader gap 2.2-3.3 m; lane factor .85-1.15 | D | `variation.py`; off by default, on at 0.25 in the website | low | Not estimated |
| RC-11 | Rerouting rule | Replan from the current junction when the next segment is impassable; stranding recorded | C | Standard reactive behaviour; no learning | medium | n/a |
| RC-12 | Sensing assumption | Every walker knows the whole network and its attributes | C | Stated as a strong assumption in the ODD draft | low | Familiarity not modelled |
| RC-13 | Zero-weight baseline | `RoutePreferences()` all zeros, labelled `baseline_shortest_path` | B (method) | The geometry control that separates behavioural effects from network shape | high | n/a |

## 4. Movement and speed

File: `src/kapan_abm/agents.py`.

| ID | Parameter (description) | Value | Ev. | Source & justification | Conf. | Uncertainty |
|---|---|---|---|---|---|---|
| MOV-01 | Default walking speed | 72 m/min (1.2 m/s) | B/C | Common pedestrian-planning design value, not a Kapan measurement | medium | Local speed unknown |
| MOV-02 | Slope speed factor | Tobler's hiking function, normalised flat = 1.0 | B | Tobler 1993 (Swiss hiking data); urban applicability limited | medium (shape) | Not validated in Kapan |
| MOV-03 | Slope factor clamp | 0.25-1.20 | C | Keeps steep grades walkable instead of approaching zero | low | n/a |
| MOV-04 | Keep-left lane offset | `0.25 × width`, clamped 0.3-1.5 m | D | Diagrammatic; Nepal drives on the left | low | Not measured |
| MOV-05 | Step speed factor | 1.0 default; 0.6 in the website | D | Stairs slower than level lanes | low | Not measured |
| MOV-06 | Sub-steps per tick | 1 default; 4 in the website | C | Integration resolution only | medium | n/a |
| MOV-07 | Speed jitter | 0 default; 0.15 in the website; band 0.5-1.5 | D | Seeded personal variation | low | Not estimated |
| MOV-08 | Density slowdown | Free flow ≤ 0.5 walkers/m², slope 0.35, floor 0.3 | C | Linear speed-density rule shape from pedestrian-dynamics research; magnitudes assumed | low | Not calibrated |
| MOV-09 | Leader lookahead | 3.0 m gap, minimum factor 0.2 | D | Simple car-following analogue | low | Not estimated |

## 5. Congestion and interaction

| ID | Parameter (description) | Value | Ev. | Source & justification | Conf. | Uncertainty |
|---|---|---|---|---|---|---|
| INT-01 | `pedestrian_interaction` | Off by default; on in the website | D | Optional flag; baseline stays reproducible | low | Not validated |
| INT-02 | `emergent_crowding` | Off; saturates at 5 walkers per metre of width | C/D | A stated prior, not a measured capacity | low | Not calibrated |
| INT-03 | Scenario crowding by class | day: spine .55, lane .25, passage .10, open .30; night: .30/.10/.03/.15 | D | Scenario input, not produced by the agents | low | Not estimated |

## 6. Scenarios and runs

| ID | Parameter (description) | Value | Ev. | Source & justification | Conf. | Uncertainty |
|---|---|---|---|---|---|---|
| SCN-01 | Scenario set | reference, day, night, night_lighted, night_spine, night_spine_lighted, closure (+ website all_profiles, dusk) | C/D | `scenarios.py`; each is a lighting prior × crowding × shares (× closure) | medium (structure) | n/a |
| SCN-02 | Closure segments | 3 diagnostic dead-end access lanes from the full run (or a 3-pair fallback) | C | `_closure_segments()`; a connectivity diagnostic, not a hazard model | medium | n/a |
| SCN-03 | Seeds and repetitions | website seed 0; demonstration 40 seeds; `max_steps` 720 cap | D | Configuration; ensembles are the reporting unit | high (reproducibility) | Number of seeds not justified by a convergence test |
| SCN-04 | Parallel ensemble | `n_workers > 1` process pool | B (method) | Asserted identical to serial in tests | high | n/a |

## 7. Terrain gate

| ID | Parameter (description) | Value | Ev. | Source & justification | Conf. | Uncertainty |
|---|---|---|---|---|---|---|
| TER-01 | Coarse-DEM refusal | Postings ≥ 50 m or SRTM-tagged → gradient terms forced to 0, warning | B/C | Cannot resolve a 3 m lane; refusal prevents fake slope | high (that it is too coarse) | n/a |

## Summary

| Class | Count (parameter groups above) |
|---|---|
| A - measured in Kapan | **0** |
| B - published mechanism/method | RC-01, RC-13, MOV-02, SCN-04, part of MOV-01, NET-10, TER-01 |
| C - expert-derived | NET-02, NET-09, DEM-07, RC-02, RC-11, RC-12, MOV-06, parts of RC-01/RC-08 |
| D - synthetic | All profile weight magnitudes, shares, demand decay, POI weights, crowding tables, lighting priors, movement micro-parameters, heterogeneity |
| M - open mapped data | NET-01, NET-07, part of NET-03, part of DEM-01 |

**Calibrated parameters: 0. Empirically validated outputs: 0.**

## Rules for updating this register

1. A new parameter enters with its evidence class, source and confidence in
   the same commit that adds it.
2. A value may move to a stronger class only with the data that supports it
   (a survey table, a field count, a published estimate with a DOI) - never by
   "it looks better".
3. Never delete a superseded entry: mark it superseded with the date and the
   reason, so the thesis can cite the decision history.
4. Anything labelled A must name the dataset in `data/README.md` that produced
   it.
5. Field observations follow `docs/field_observation_framework.md`; when a
   dataset arrives, the affected rows change class in the same commit that
   registers the data.
