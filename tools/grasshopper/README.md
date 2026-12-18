# Kapan live link for Grasshopper

`kapan_live.py` asks the Render Mesa backend to run the simulation and drops
the walkers into Rhino as points, in **local metres east/north of the shared
reference point** (the Kapan Handball Ground centroid — see
`docs/coordinate_reference.md`). Mesa stays authoritative; Grasshopper only
visualises and drives it.

## Use it in Rhino 8

1. Add a **Python 3** component (the CPython one — not legacy GhPython
   IronPython) and paste the contents of `kapan_live.py` into it.
2. Add these inputs: `base_url` (text), `scenario` (text), `seed` (int),
   `trips` (int), `ticks` (int), `session_id` (text), `do_reset` (bool),
   `do_step` (bool), `do_analysis` (bool).
3. Add these outputs: `points` (Point3d), `local_xy`, `agent_ids`,
   `profiles`, `statuses`, `state`, `error`.
4. Connect `points` to a pipeline/point display. Points sit at Z=0 in the
   local frame whose origin (0, 0) is the handball ground; +X is east,
   +Y is north, matching the Rhino model contract.

Defaults if an input is left unconnected: the public Render backend,
scenario `day`, seed 0, 1200 trips, 1 tick, session `grasshopper-1`.

## Notes

- **Sessions:** one simulation per `session_id`. Different ids run
  independent Mesa models on the server (LRU-capped); reuse an id to resume
  the same run, change it for a fresh comparison.
- **Sleep:** the free Render instance sleeps when idle; the first call after
  a lull can take ~30–60 s (the script's timeout is 120 s). A failure lands
  in the `error` output instead of breaking the canvas.
- **Origin:** fetched from `/api/meta` (`reference`); the constants in the
  script are the fallback if that field is absent.
- **Not for heavy ensembles:** use `scripts/export_analysis.py` +
  `analysis/` (R) for multi-seed experiments; this link is for one live run.
- Outside Rhino the same file runs as a CLI smoke test:
  `python tools/grasshopper/kapan_live.py --base http://127.0.0.1:8017 --trips 120 --ticks 2`
