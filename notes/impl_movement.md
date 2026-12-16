# Continuous pathway movement (design record)

Status: implemented 2026-12-16. Supersedes the junction-hopping stage-1 walker.

## Why

The stage-1 walker existed only at junctions: `Pedestrian` is a `CellAgent`
whose `cell` is a node, and between nodes it had no position at all. The
website reconstructed a continuous position afterwards from the unspent
distance budget (`_agent_xy` in `server.py`), and `run_demo.point_along`
re-derived it again for the animation. Consequences:

* in the model itself nobody is ever *on* a pathway;
* opposing flows share one centreline and pass through each other;
* every agent of a profile walks at exactly the same speed;
* congestion cannot feed back into movement (routes are fixed at departure,
  all trips depart at t = 0);
* the viewer animates snapshots on wall-clock durations inherited from the
  previous request, so on-screen speed is unrelated to walking speed.

## What changed

### Geometry (`src/kapan_abm/geometry.py`)

`Polyline` - arc-length parameterisation of a segment's drawn geometry, with
`at(s)`, `heading(s)` and `at_fraction(f)`. Distances along a segment stay in
**model metres** (`length_m`, the plan length), mapped onto the drawn polyline
by fraction: a bent lane's polyline is longer than its plan length, and mixing
the units would make walkers arrive early or late.

### Agent state (`agents.py`)

`Pedestrian` now carries continuous state in Mesa:

* `_seg` - the segment `(u, v)` it is on (or `None` at a junction),
* `s_m` - metres along that segment from `u`,
* `x, y` - display position (centreline point + lateral lane offset),
* `heading` - unit travel direction at `s_m`.

Movement still consumes a distance budget (`speed * dt`), so travel time stays
`distance / speed` in minutes; only the bookkeeping is now geometric. At a
junction the agent enters the next segment and continues with the leftover
budget, exactly as before.

### Lane discipline

Keep-left (Nepal drives on the left): lateral offset is
`lateral = 0.25 * width_m`, clamped to `[0.3, 1.5] m`, applied along the
**left normal of the travel direction**. Two walkers going opposite ways on
one lane therefore occupy opposite sides. A diagrammatic prior, not a measured
lane split; it changes no travel time (it is pure lateral offset) and can be
switched off with `lane_offset=False`.

### Speed heterogeneity (`speed_jitter`)

Per-walker multiplier drawn once at spawn:
`1 + speed_jitter * U(-1, 1)`, clipped to `[0.5, 1.5]`. Default `0.0` - and
when it is zero **no random number is drawn**, so the published baseline's
RNG stream is bit-identical. The website runs `0.15`.

### Pedestrian interaction (`pedestrian_interaction`)

Recomputed by the model at the start of every sub-step from current
positions (synchronous update - agents move against a frozen environment):

1. *Occupancy slowdown*: `density = walkers / (length_m * width_m)`;
   `factor = max(floor, 1 - slope * max(0, density - free))` with
   `free = 0.5 p/m²`, `slope = 0.35`, `floor = 0.3`. A prior, not a
   calibrated fundamental diagram.
2. *Leader following*: per directed lane, walkers are sorted by `s_m`; a
   walker within `follow_gap = 3 m` of a slower walker ahead is capped to
   the leader's speed (scaled by gap/follow_gap, floor 0.2).

Honest note: at 1,200 walkers over 397 segments the occupancy term rarely
bites except in bottlenecks; leader following is what is visible, because
jittered fast walkers queue behind slower ones on shared lanes.

### Sub-steps (`substeps`)

The model may integrate a tick in `N` sub-steps (`advance(dt_min)`), refreshing
the interaction environment between them. Default `1`; the website runs `4`.
With every mechanism off and `substeps=1` the arithmetic is byte-for-byte the
stage-1 walker's (same budget accumulation, same per-segment consumption).

### Reporting

`record_traversal` still fires once per completed segment, so edge counts,
per-profile counts and conservation are unchanged in meaning. A closure that
hits a segment while a walker is on it no longer teleports the walker back to
the previous junction: it finishes the segment (you cannot vanish mid-street)
and replans at the far end. At junctions the old replan-on-closure rule is
unchanged.

## Parameter register

| dial | default | website | provenance |
|---|---|---|---|
| `lane_offset` | True | True | diagrammatic keep-left prior |
| `speed_jitter` | 0.0 | 0.15 | prior (no measured Kapan speed spread) |
| `pedestrian_interaction` | False | True | prior (linear density rule + leader cap) |
| `substeps` | 1 | 4 | integration resolution, not behaviour |
| `step_speed_factor` | 1.0 | 0.6 | prior (stairs are walked slower than a level lane) |
| `start_minute` | 0 | dusk case 17:50 | time of day; travel times are differences, so they do not change |

All remain labelled priors: none is estimated from data, and the baseline is
recoverable exactly by turning them off.

## Verification

* Geometry unit tests on hand-computed polylines.
* Baseline-identical: with mechanisms off, the toy and Kapan demo routes and
  travel times match the stage-1 walker (test pinned in `test_movement.py`).
* Conservation, determinism and closure tests from `test_model.py` stay green.
* Ensemble comparison before/after the mechanisms, reported in the session log.
