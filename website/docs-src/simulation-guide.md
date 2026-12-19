# Simulation guide

[Open the simulation](/) — the live Mesa model running on the real
Kapan street network in 3D. This page explains what you are looking at
and every control. The simulation itself is the model's own behaviour
rendered in the browser, not a recording or a reimplementation.

## Meet the six agents

Six behavioural profiles, drawn as colour-coded pawns (deliberately
~2× life-size at the opening view, growing with zoom-out so they stay
readable from above, in flat saturated colour on a base disc). Colours are
the colour-blind-safe Okabe–Ito palette. **Hover any character** for
name, archetype, behaviour line and live state; arrived walkers fade,
stranded ones turn near-black.

| Key | Character | Behaviour in the model |
|---|---|---|
| P0 | **Male**, direct routes | Direct routes first; light, crowd and stairs rarely change the choice. |
| P1 | **Female**, strongest night detours | After dark, will walk twice the distance to stay lit; seeks busy, overlooked streets. |
| P2 | **Child**, with an adult · slower pace | Accompanied trips (60 m/min); mild crowd and stair sensitivity. |
| P3 | **Elderly**, avoids stairs and climbs | Slower (52 m/min); stepped passages are effectively impassable. |
| P4 | **PWD**, step-free, clear lanes | Slowest pace (45 m/min); stairs effectively impassable, climbs cost most. |
| P5 | **Sexual Minority**, safety-seeking at night | At night, detours to lit, busy, overlooked lanes; by day like the general population. |

Props are presentation only: Male's backpack, Female's wide hat,
Child's schoolbag, Elderly's walking cane, PWD's cap, Sexual Minority's
briefcase. Click a legend row (or focus it and press Enter) for that
character's traits. The numbers behind every line are on the Behaviour &
parameters page.

## The cases

Each case is a real model lever combination — a scenario, a trip count
and a seed — not invented physics. The page opens on case 01, playing.
Other scenarios (all lanes lit, closure, dusk, the six-profile showcase)
still exist in the model and are reachable through the API and the CLI.

| No. | Case | Scenario | Trips | What it is for |
|---|---|---|---:|---|
| 01 | Normal day | `day` | 1,200 | Ordinary midday movement. |
| 02 | Night | `night_spine` | 1,200 | After dark under the spine-only lighting prior. |
| 03 | Earthquake | `earthquake` | 1,200 | Evacuation to open space with two diagnostic lane cuts from the published demonstration run. |
| 04 | Core lane cut | `earthquake` | 1,200 | The same evacuation with the busiest evacuation lane cut at t+2 — the cut every walker on that lane must face. |

The two earthquake cases are a deliberate pair. Case 03 cuts two lanes chosen
by the completed demonstration run; measured on this network they sit off
every evacuation route, so no walker's outcome changes (an honest null, kept
because it is what the published lanes actually do). Case 04 cuts the lane
with the most evacuation traversals, which has no parallel route: a walker
whose blockage tolerance covers the closure severity (0.25) crosses the
debris slowly, and everyone else gives up and is stranded. That is where the
per-profile difference appears, and it is a property of the priors, not a
measurement of Kapan.

## Controls

- **Play / pause / step / reset.** One Mesa tick = 1 model minute.
  Each case runs ~30 model-minutes; stepping advances one minute.
  While playing, a finished run restarts automatically after a few
  seconds, so the streets are never left empty. Live stats show clock,
  walking / arrived / stranded counts, mean walk of arrivals, and
  per-character counts.
- **Run history.** The Charts headline strip shows walking / arrived /
  stranded counts and the mean walk as they stand, and the per-profile
  sparklines show walking over time. The full minute-by-minute series
  (walking, arrived, stranded, mean travel) is in the Download ZIP as
  `timeseries.csv`.
- **Parameter lab (hidden).** `#lab` in the URL or the **L** key opens a
  sandbox with the six characters' weights — including uphill/downhill
  gradient weights — stair penalties and speeds, plus the case's
  population shares. Apply restarts the case at t + 0 with those values;
  Priors discards them. A modified run is labelled (`modified priors`
  badge, `-lab` in the export name) and the endpoint is local-only by
  default, so the published priors cannot be rewritten from the public
  site. Esc hides the panel.
- **Slope view and figures.** When fine-DEM terrain is loaded a **Slope**
  toggle appears and tints lanes by signed gradient (until then the rail's
  data note states the SRTM relief source, and no dead toggle is shown). **Fig** saves the current view as an A4
  300 dpi PNG with scale bar, north arrow, scenario/seed and the
  demonstration disclaimer baked in; **?** lists the keyboard shortcuts.
- **Camera.** Drag to look around in place (with inertia), wheel or
  pinch to zoom, right-drag to pan; presets **Orbit / Plan / Block**,
  plus **Follow** (chase one walking agent) and the **Q / E** tilt
  buttons. The opening view settles on the core block. The camera is a
  damped, frame-rate-independent orbit — keyboard input writes to the
  same goal state as the pointer.
- **3D / 2D switch.** The two buttons above the map toggle between the
  3D city and a flat, north-up 2D map of the same live run: grey streets
  (darker and wider inside the brick-red study boundary), walker dots in
  their character colours, dashed red closed lanes, a small legend and
  the scale bar. Drag to pan, wheel or pinch to zoom, double-click to
  refit. The case, clock, speed and play state carry across the switch,
  3D rendering pauses while 2D is shown, and the chosen view is
  remembered on the next visit.
- **Satellite comparison.** The inset at the bottom right mirrors your
  view on real imagery. Click it (or its ⤢ button) for a side-by-side
  comparison: the right pane opens on **Cesium 3D Earth** synced live to
  the simulation camera (terrain and OSM buildings when a Cesium ion
  token is saved). The **3D Earth** button cycles the right pane
  through Google 2D and Esri tiles; **Key** accepts a Cesium ion token
  (free account, unlocks terrain + buildings) or a Google Maps Platform
  key (unlocks photorealistic 3D tiles; restrict it to this domain).
  Keys are stored only in this browser's local storage and are never
  sent to the server. Esc or ✕ closes the comparison; the inset keeps
  the Esri credit line required for the imagery.
- **Day/Night and isolate view.** The Day/Night pills rerun the midday
  or spine-lit night case (same seed). Clicking any agent in the left
  panel isolates that cohort (the Female profile included — the
  night-avoidant archetype modelled on the woman-walking-alone mechanism,
  an expert prior rather than measured women): its routes stay saturated
  while others dim, lanes it uses glow in its colour by its load, and
  busy lanes carrying none of it are muted tan. Click the agent again (or
  close its traits panel) to show everyone. Walkers travel along their street routes between ticks. At night
  the scene darkens to a blue-grey grade with warm lamps along the
  lit lanes (spine only under the pessimistic prior, everywhere
  when every lane is lit).
- **Click any lane to close it** (click again to reopen; closed lanes
  get black blocks). Walkers reroute on their next tick through the
  model's real closure logic; if the lane was their only way out they
  are stranded. This is the connectivity diagnostic, not an earthquake
  model.
- **Hover picking.** Any street segment shows its name, class, width,
  length, lighting priors and walker count; facility markers show
  name and category; characters introduce themselves (above).
- **Lane labels and per-character usage.** A picked lane is titled
  `Point (A) to Point (B)` and lists, for each of the six characters,
  how many walks have used it so far (they sum to the lane total). On
  the 2D map hover a lane to preview it or tap to pin it (the lane draws
  in ink with its endpoints dotted, and the label follows it while you
  pan or zoom; Esc or a tap on empty ground dismisses it). Junction
  points have no names of their own in OpenStreetMap, so a point is
  named by the road(s) meeting there, else the nearest mapped landmark
  (`near …`, within 80 m), else its real OSM point id.
- **Layer toggles.** Toggles hide trees, facilities or contours (C).

## Reading the map

- **Roads** render as asphalt ribbons with sidewalk bands and kerbs;
  OSM footways/paths render as narrower, warmer-toned footpaths.
  **Hover a lane** before closing it — class and width explain most
  rerouting you will see.
- **Buildings** are 2,557 footprints: the 1,581 QGIS-exported OSM
  footprints plus 976 ML-inferred fill (Microsoft Global Building
  Footprints, drawn lighter and labelled inferred), extruded by
  derived heights (see Data register for the provenance split — most
  heights are a 2-storey default, not a survey).
- **Green space** (6 mapped polygons: park, playground, pitch, wood,
  meadow) and **facilities** (28 points: civic, worship, education,
  health, food, safety) are only what OSM maps here. Named facilities
  inside the study boundary carry their name as a map label.
- **Trees** (535 canopies) are illustrative planting — OSM maps no
  trees in this extract. The simulation does not read them.
- The **core block** (the study boundary) is drawn darker inside a
  brick-red band with corner posts and a name tag; the wider
  network around it stays walkable and carries the through-routes. The
  outer dashed rectangle is the navigation bound — movement stops there.
- **Contained walkers.** Every trip starts and ends inside the marked
  block: each walker has a home junction (houses-weighted), routes only
  on the block's streets, and stays at home once arrived. Homes fill up
  to the Kapan average household size (3.93 people, 2011 census) rather
  than one junction taking hundreds; when a case has more walkers than
  the block houses, every home's capacity is scaled uniformly and that
  scale is documented. The run is not restarted automatically - Replay
  starts another one. This is a website demand mode; the thesis baseline
  uses the wider gravity demand.
- **Homes reached.** Every building attributed to a junction (the footprint
  nearest it) takes the colour of the largest group of walkers that arrived
  there - roof and walls - and the 2D map shows a ring in the same colour.
  The colour follows the majority as more walkers arrive (a tie keeps the
  current colour rather than flapping), and a new run clears every mark.
  This is a marker of the model's home area, not a claim that a particular
  person lives in a particular house.
- **Path heat.** On the 2D map each lane is tinted warm by how many
  walkers have used it so far (the legend above the agent legend shows
  the ramp). The Charts view adds a grid heat map of the boundary area
  with two clumping numbers: the share of all walking carried by the
  busiest 10 % of lanes, and a Gini coefficient (0 = every lane equally
  used, 1 = all walking on one lane). These read the whole run, not the
  current crowd.
- **Route choices.** Each profile's explanation compares the walk it
  actually made (Chosen) with the shortest path between the same
  junctions on the same lanes the walker may use (Shortest). The walk
  shown is the most revealing one of the run, not an arbitrary one:
  largest lighting saving or detour. When every walk is the only path
  between its junctions the card says so, and otherwise the sentence
  names the trade-off in metres (or how many walks found none). Steps
  and crowding are not in the page's lane data, so a detour they caused
  is reported as unexplained rather than invented.
- **Charts view, seven tabs.** The Charts pane is one analysis instrument:
  a header naming the run (experiment, scenario, status, updated) and
  seven tabs - **All walkers** is one long page with every chart (headline
  numbers, path heat, by-profile walking, Movement distributions,
  Morphology scatters, route-choice cards, lane-flow map, comparison and
  reliability), and each of the six agents gets its own tab showing only
  their charts: their stat tiles (walking, arrived, mean walk with its
  95 % half-width, median, speed, unlit share), their path-heat map, their
  lane-flow map, their route-choice card and their walking-over-time
  sparkline. Selecting an agent tab also isolates that agent on the map.
  Every card carries a status chip - SIMULATED today, and the page has no
  path to claim EMPIRICAL, CALIBRATED or VALIDATED without the data - plus
  a source/unit caption. Only controls with data behind them exist:
  scenario and lane typology. CSV, SVG and PNG exports sit on the views
  they read, and printing keeps the cards with their captions while
  dropping the app chrome.
- **Charts view layout.** On a wide screen the (near-square) path-heat
  map takes a narrow card beside the by-profile rows, and Route choices
  spans the width two across: each card is a boundary-cropped mini-map
  with its reading beside it - the character's name and walk count, its
  weights (`lighting`, `crowd`, `steps`), the chosen versus shortest
  distance and unlit exposure, and the explanation sentence. At tablet
  width the cards run full width, and on a phone the reading stacks under
  its chart. Everything else stacks in one column at its own height, so
  no card is stretched to a neighbour's height.
- **Building use.** Inside the study boundary, buildings with a mapped
  non-residential use are tinted whole (roof and walls) in the exact legend
  colour: commercial orange, schools sky blue, health purple, industrial
  vermillion. The legend sits on the map (and in Layers), its entries fly
  the camera to one of those buildings, and while the layer is on the
  untagged fabric pales so the tinted buildings stand out. Only 15 of the
  boundary's buildings carry such a tag; residential and untagged
  buildings stay untyped on purpose - painting them as houses would claim
  data that does not exist.
- **River and contours.** OSM waterways draw as muted ribbons with
  banks — the Dhobi Khola along the west edge, the Rudramati Khola
  stream — with raised decks where OSM tags bridges. Hairline contours
  (SRTM 90 m, diagrammatic; toggle **C**) drape the ground. The **N
  arrow** tracks true north as you turn; the **scale bar** recomputes
  a round distance as you zoom.

## Keyboard operation

Everything works without a pointer, from anywhere on the page (except
inside text fields):

| Keys | Action |
|---|---|
| Arrow keys or WASD | Fly along view (strafe left/right, forward/back) |
| Shift + arrows / WASD | Rotate in place (look around, tilt) |
| `Q` / `E` | Look up / down (or hold the Q/E buttons) |
| `[` / `]` | Slower / faster movement (`0` resets to 1×; dock −/+ buttons too) |
| `+` / `-` | Zoom in / out |
| `1` / `2` / `3` | Camera presets (Orbit / Plan / Street) |
| `R` | Reset the view |
| `Space` or `P` | Play / pause (a focused button keeps its own Space behaviour) |
| `Escape` | Hide the hover tooltip |

The canvas itself is focusable (Tab reaches it, with a skip link), and
focus rings stay visible throughout. In the 2D view the arrow keys pan
the flat map instead, `+` / `-` zoom it, `R` refits it, and the camera
presets `1` / `2` / `3` do nothing.

## Touch gestures

On phones and tablets: drag to orbit, pinch to zoom, two fingers to
pan, tap a person or lane to pin its tooltip, double-tap to reset the
view. In the 2D view one finger pans, two fingers pinch-zoom, and
double-tap refits the whole network. The map chrome stays out of the way on small screens: the phone
layout stacks the stage full-bleed with a floating transport pill, the
view stack on the right edge, and the layers popover behind the
**Layers** button. The hint text that used to float over the map now
lives here and in the **?** panel so the map itself stays clean.

## Honest limits

One shared simulation serves every visitor — no sessions, accounts or
persistence — which is right for a defence or classroom, not a
multi-user service. Behavioural weights, lighting priors and demand
remain the demonstration's stated assumptions; nothing on this page is
calibrated against field counts. The numbers are the model's, and the
model is a demonstration (see Overview).

## Sources

- `website/README.md` — cases, personas, layers and deployment notes.
- `website/static/index.html` — controls and the keyboard handler
  verified against the live page.
- `website/server.py` — endpoints behind the page (see Implementation).
