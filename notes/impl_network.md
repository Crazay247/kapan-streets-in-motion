# The study network — from QGIS to a graph

Milestone 2 in `PLAN.md`. Until this is done, every run uses the toy block,
and the toy block is a test fixture — it is not Kapan and no thesis claim may
rest on it.

## What the model needs

A **junction graph**: points where streets meet, and segments between them,
each with a plan length in metres and a few observable attributes.

| Attribute | Why it exists | How to get it |
|---|---|---|
| `length_m` | the whole cost model is in metres | QGIS field calculator: `$length` on a projected layer |
| `width_m` | crowding, narrow-lane effects | measure on the base plan / satellite, or classify (1.5 / 3 / 6 / 12 m) |
| `lit` | perceived safety | field observation, one pass at dusk; note the time |
| `steps` | level change / stair passage | field observation; Kathmandu's chowks and gullies have many |
| `crowding` | 0–1, share of comfortable width occupied | observational estimate at the counted hour, not a guess at peak |
| `passable` | scenario toggle | `True` everywhere in the baseline; earthquake sets some to `False` |
| `name`, `kind` | readable output; separates streets from passages | manual |
| `elev_u`, `elev_v`, `slope_pct`, `ascent_m`, `descent_m` | directional gradient cost + Tobler speed | **derived, never digitised**: `scripts/build_terrain.py` samples a ≤5 m DEM along each segment (see below) |

Everything else (surface, footpath presence, drainage, lamp counts, shade,
step counts, obstructions) can be added
later as a new attribute **only when a weight needs it**. Attributes with no
weight attached are decoration and add digitising work for nothing. Reserved
names for a future audited pass — `footpath`, `surface`, `obstruction`,
`lamp_count`, `shade`, `step_count` — must not enter the model until a weight
reads them and the register records the source.

## The export contract

One row per undirected segment, CSV, UTF-8, with a header:

```
u,v,length_m,u_x,u_y,v_x,v_y,width_m,lit,steps,crowding,passable,name,kind
n01,n02,100.0,0,100,100,100,6.0,true,false,0.0,true,E-W lane at y=100,street
```

- `u`, `v` are junction ids. Use short stable ids (`n01`, `j14`) — they appear
  in every output table.
- `u_x`, `u_y`, `v_x`, `v_y` are **projected metres**. For Kapan use
  UTM zone 45N (EPSG:32645). Ngis/everestian lat-lon will be silently wrong:
  one degree of longitude is ~96 km at this latitude, so it is not "close
  enough".
- `length_m` is the plan length. If you leave it `0`, `load_from_csv()` derives
  it from the coordinates rather than failing — the one error that is always
  recoverable.
- Booleans accept `true/false`, `yes/no`, `1/0`.

Export from QGIS: *Layer → Export → Save Features As → CSV*, with
`GEOMETRY = AS_XY` for the start point only. QGIS writes one point per feature,
so the easiest reliable route is to build the edge table in a spreadsheet or a
short Python script from two point layers (junctions) plus a segment list, then
save as CSV. Both are legitimate; the CSV is the contract, not the tool.

## Terrain block (optional, derived from a DEM)

`scripts/build_terrain.py` (the `terrain` extra adds rasterio) enriches a
copy of the network CSV — never the original — with:

- `elev_u`, `elev_v`: elevation (m) at the row's `u`/`v` junction, sampled
  from the DEM at the profile endpoints, so `elev_v − elev_u` telescopes
  with the cumulative totals below.
- `slope_pct`: mean absolute gradient along the sampled profile
  (total vertical variation ÷ profile length × 100), in the `u → v`
  direction’s terms of ascent/descent.
- `ascent_m`, `descent_m`: cumulative climb/descent `u → v` at 5 m sampling
  along the segment `geometry` (or the straight junction line).
- `elev_source`, `dem_resolution_m`: provenance. The model refuses
  `srtm90m` values and any DEM coarser than 50 m as lane-level slope
  (warning, gradient weights forced to zero): the committed SRTM 90 m grid
  is diagrammatic relief only, coarser than most lanes.

`validate_network()` checks the terrain block when present: finite,
plausible elevations; `|(elev_v − elev_u) − (ascent − descent)|` within
tolerance (hard error); grades over 60% without a `steps` flag warn as
probable DEM artefacts.

Build commands (DEM placed in `data/raw/dem/`, git-ignored):

```powershell
uv sync --extra terrain
uv run python scripts/build_terrain.py --dem data/raw/dem/kapan_5m.tif
# output: data/processed/kapan_block_terrain.csv + website/static/data/heightmap.json
```

With no DEM the script refuses rather than inventing elevations;
`--srtm-fallback` writes SRTM-tagged values for contour purposes only.

## The three mistakes that bite

1. **A disconnected graph.** One junction digitised twice with slightly
   different ids splits the network, and `validate_network()` will stop the run
   with a component-size message. Fix the ids; do not merge by hand in the
   model.
2. **Doubled segments.** A street entered once in each direction produces
   parallel edges; NetworkX keeps one and drops the other silently. Deduplicate
   on `(min(u,v), max(u,v))` before export.
3. **Wrong CRS.** If total network length comes out in the hundreds of
   thousands, the layer is in degrees. Re-project, re-export.

## Check before wiring it in

```powershell
uv run python -c "from kapan_abm.network import load_from_csv; n = load_from_csv(r'data/processed/kapan_block.csv'); print(n.name, n.graph.number_of_nodes(), n.graph.number_of_edges(), round(n.total_length_m()))"
```

Sanity targets: total length within ~10 % of the measured street length in the
base plan; every junction reachable; no segment shorter than 2 m (those are
digitising artefacts, not alleys).

Then run it:

```powershell
uv run python -m kapan_abm --csv data/processed/kapan_block.csv --pedestrians 300
```

## Keep the raw layer

Save the QGIS project and the raw digitised layer under `data/raw/` (git-ignored
— it may carry household locations). The processed CSV goes to
`data/processed/`, and both are registered in `data/README.md`. If a reviewer
asks how a junction got its width, the answer must be a file, not a memory.
