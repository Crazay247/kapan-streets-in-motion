# Mesa performance pass (2026-12-14)

What changed, why, and the evidence that results did not change. This is an
optimisation pass only: no weights, demand, or scenario definitions moved.

## Measured bottleneck (cProfile, day scenario, 1,200 trips, seed 0)

| Phase | Before | Share |
|---|---|---|
| Spawn, incl. one `nx.dijkstra_path` **per pedestrian** | 0.88 s | 81 % |
| Stepping 26 ticks to clear | 0.20 s | 19 % |

376k calls into the `RoutePreferences.cost` callable during spawn. Function
calls: 3,643,224 total.

## Changes

1. **Single-source routing trees** (`KapanModel.find_route`,
   `weighted_graph_for`). Perceived cost is precomputed once per profile into
   an edge attribute; one `single_source_dijkstra_path` per
   `(profile, source junction)` replaces one search per pedestrian
   (1200 searches -> 252 tree builds on the benchmark run). The predecessor
   tree is the same one target-terminated `dijkstra_path` follows, and the
   printed summary is bit-identical before/after (mean 8.435, median 7.896,
   p90 14.373, 13,544 segment entries). Route-level equivalence was also
   checked directly: 7,758 origin-destination-profile comparisons across the
   day, night-spine and reference scenarios, **0 differing routes**.
2. **O(1) bookkeeping.** `n_active` from a finished-id set (was: filter the
   whole population after every tick for `run_until_clear` and the
   DataCollector), a running arrival-time sum for `mean_travel_min()`
   (same values, same arrival order, no per-tick rescan of `arrivals`), and
   a set-backed stranded check (was a list scan).
3. **Cached live edge data** (`model.edge_data`, both directions, same dict
   objects as the graph). `Pedestrian.step` fetched `graph[u][v]` four times
   per segment; it now fetches once. Because the dicts are shared, mid-run
   `passable` flips are still seen immediately; routing caches are cleared
   by `invalidate_route_graph()` as before.
4. **Opt-in parallel ensembles** (`run_ensemble(..., n_workers=...)`,
   `run_demo.py --workers N`). Serial stays the default. Seeds are explicit,
   so per-seed RNG streams are execution-order independent and parallel ==
   serial frame-for-frame (asserted in tests). Mesa's `batch_run` was not
   used because it draws run seeds from a SeedSequence, which would change
   the streams the published demonstration used.

Deliberately *not* changed: profile assignment still draws from
`self.rng` one pedestrian at a time (vectorising it could change the
stream), and `CellAgent.move_to` is kept per segment even though the
project never reads `agent.cell` - a stale cell would be a lying state,
and it costs ~0.03 s.

## After (same benchmark)

- Profiled total 0.40 s (spawn 0.30 s, stepping 0.10 s); unprofiled single
  run 0.15–0.19 s. Function calls 1,239,274.
- 40-seed ensemble (1,200 trips, day): serial 7.21 s, 4 workers 3.62 s,
  8 workers 3.15 s. At 8 seeds parallelism *loses* (1.38 s vs 1.83 s):
  worker spawn/import dominates. Rule of thumb: use `--workers` for
  ensembles of roughly 40+ seeds or larger trip counts.

## Guard

`tests/test_mesa_performance.py`: `find_route` vs direct NetworkX Dijkstra
for every toy-network OD pair under three profiles; cache invalidation on
close/reopen; unreachable => `None`; `n_active`/running mean vs the trip
table; parallel ensemble == serial ensemble. Gate: `uv run python -m pytest`
(33 tests).
