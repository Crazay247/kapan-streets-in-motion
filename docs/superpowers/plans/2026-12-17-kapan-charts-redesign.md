# Charts / Analysis Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the Charts pane into a seven-view academic research instrument - consistent chart-card anatomy, an explicit data-status system, real-only controls, GIS-style spatial view, export and print - without touching the Mesa model, the API or the 3D map.

**Architecture:** Everything stays in the existing static frontend (`website/static/index.html`, `css/sim.css`, `js/sim.js`). The Charts pane is re-organised into header → controls → tab navigation → seven view sections; existing analytical blocks keep their element ids and move into the views, and their numbers keep coming from `snapshot` and `/api/analysis`. No server, model or deployment change.

**Tech Stack:** Plain HTML/CSS/JS (classic scripts), inline SVG and canvas hand-drawn charts (no charting library), FastAPI-served payloads already present, pytest marker tests + Playwright probes for verification.

**Spec:** `docs/superpowers/specs/2026-12-17-kapan-charts-redesign-design.md`

## Global Constraints

- Charts pane only: no change to `src/kapan_abm/`, `website/server.py`, the 3D map scene or the deployment.
- No new runtime dependency; system font stack (`system-ui`).
- Profile colours stay Okabe-Ito (`#0072B2 #009E73 #E69F00 #D55E00 #CC79A7 #56B4E9`); chrome keeps `--paper/--ink/--brick`.
- Every chart card carries a **status chip** and a source/unit caption. `EMPIRICAL`, `CALIBRATED`, `VALIDATED` may only appear when true - the chip map has no path that shows them on today's data.
- Controls only where data exists: **scenario, profile, lane typology**. No experiment/run/time-interval selectors.
- Preserve every existing id the tests pin: `tabMap`, `tabCharts`, `chartsPane`, `heatChart`, `heatStats`, `profileCharts`, `routeMinis`, `analysisCards`, `anExport`, `chMinute`, `chWalking`, `chArrived`, `chMean`, `chStrandedBox`.
- No UI dark theme (none exists; the day/night grade is the 3D scene).
- No hardcoded chart values: every number is read from `snapshot`, `meta` or `/api/analysis`.
- 0 console errors and no horizontal overflow down to 320 px.

## Review Focus

The failure modes the spec implies but no task's happy path exercises, most likely first - each has a test in the task named:

1. `/api/analysis` failing or a block being empty at t=0 (no arrivals yet) → the card shows an honest empty state and the page keeps running (**Task 5**).
2. A lane-typology filter that matches no used lane → empty state, no exception (**Task 3**).
3. Switching scenario mid-run → every card replaces its numbers, nothing stale survives from the previous run (**Task 4**).
4. Phone at 320 px with keyboard-only use → nav scrolls, 44 px targets, visible focus, no clipped axis labels (**Task 12**).
5. Export when a chart is empty or the canvas has no data → guarded (disabled or empty-file refusal), never a crash (**Task 11**).

---

## File Structure

| File | Responsibility | Change |
|---|---|---|
| `website/static/index.html` | Charts pane markup: header, controls, nav, seven view sections; existing blocks moved, ids kept | Modify (chartsPane only) |
| `website/static/css/sim.css` | Design tokens, card anatomy, nav, status chips, view grid, print styles | Modify (Charts section) |
| `website/static/js/sim.js` | Charts UI section: view switching, controls, card helpers, per-view renderers, exports | Modify (new clearly-marked section + existing renderers) |
| `tests/test_build_docs.py` | Marker tests for structure, statuses, controls, no-fake-selectors | Modify |
| `website/docs-src/simulation-guide.md` | One bullet describing the redesigned Charts view | Modify |
| `website/static/docs/simulation-guide.html` | Rebuilt guide page | Regenerate |

A separate `charts.js` is deliberately **not** created: another session shares this checkout's `sim.js`/index.html, and a script split would multiply conflicts. The plan keeps one file with a marked section; a split can follow once the tree is quiet.

---

### Task 1: Design tokens, chart-card header and status chip

**Files:**
- Modify: `website/static/css/sim.css` (Charts section, after the `.routeChoices` block)
- Modify: `website/static/js/sim.js` (new section "Charts / Analysis UI", before `renderRouteChoices`)
- Test: `tests/test_build_docs.py` (extend `test_charts_pane_intrinsic_layout_markers` neighbourhood with a new test)

**Interfaces:**
- Produces:
  - `DATA_STATUS: {simulated, empirical, calibrated, validated}` - each `{label: string, hint: string, tone: string}`.
  - `statusChip(kind: string) -> string` - HTML `<span class="statusChip" data-status="...">` with `title` = hint.
  - `cardHead({no, title, note, status = "simulated", source, unit}) -> string` - the card's header HTML (category line, title, one-sentence note, chip, source/unit caption).
  - CSS tokens `.chartCard`, `.cardHead`, `.cardNote`, `.cardFoot`, `.statusChip[data-status=...]`.

- [ ] **Step 1: Write the failing marker test**

```python
def test_chart_card_and_status_markers():
    # One card anatomy everywhere; the status map can only claim what is true.
    sim_html = _sim_sources()
    for token in ("DATA_STATUS", "statusChip", "cardHead", ".chartCard",
                  "data-status", "Simulated output"):
        assert token in sim_html, token
    # No path may show empirical/calibrated/validated without their data.
    assert 'empirical: {label: "EMPIRICAL"' in sim_html
    assert 'calibrated: {label: "CALIBRATED"' in sim_html
```

- [ ] **Step 2: Run it to see it fail**

Run: `uv run pytest tests/test_build_docs.py::test_chart_card_and_status_markers -q`
Expected: FAIL on the first missing token.

- [ ] **Step 3: Add the CSS tokens and the two JS helpers**

CSS (values from the spec §2): `.chartCard{border:1px solid var(--line);border-radius:14px;background:var(--panel);padding:12px 14px;min-width:0}`, `.cardCat{font-size:9px;letter-spacing:.14em;text-transform:uppercase;color:var(--faint);font-weight:750}`, `.cardTitle{margin:2px 0 0;font-size:12px;font-weight:650;color:var(--ink)}`, `.cardNote{margin:2px 0 0;font-size:11px;color:var(--muted);line-height:1.45}`, `.cardFoot{margin:8px 0 0;font-size:9.5px;color:var(--faint);line-height:1.5}`, `.statusChip{...}` with `[data-status="simulated"]` ink and `[data-status="empirical"], [data-status="calibrated"], [data-status="validated"]` never styled brighter than simulated (they cannot appear today).

JS:

```js
const DATA_STATUS = {
  simulated: {label: "SIMULATED", hint: "Mesa model output under documented priors.", tone: "ink"},
  empirical: {label: "EMPIRICAL", hint: "Observed field measurement.", tone: "ink"},
  calibrated: {label: "CALIBRATED", hint: "Fitted against observations.", tone: "ink"},
  validated: {label: "VALIDATED", hint: "Independently checked against observations.", tone: "ink"},
};
function statusChip(kind = "simulated"){ ... }
function cardHead({no, title, note, status = "simulated", source, unit}){ ... }
```

- [ ] **Step 4: Run the test again**

Run: `uv run pytest tests/test_build_docs.py::test_chart_card_and_status_markers -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add website/static/css/sim.css website/static/js/sim.js tests/test_build_docs.py
git commit -m "feat(charts): chart-card anatomy and the data-status chip"
```

---

### Task 2: Header, navigation shell and the seven views

**Files:**
- Modify: `website/static/index.html` (inside `<section class="chartsPane" id="chartsPane">`)
- Modify: `website/static/css/sim.css`
- Modify: `website/static/js/sim.js`
- Test: `tests/test_build_docs.py`

**Interfaces:**
- Consumes: `cardHead`, `statusChip` (Task 1).
- Produces:
  - `CHARTS_VIEWS = ["overview","movement","morphology","behaviour","spatial","comparison","reliability"]`
  - `setChartsView(name: string) -> void` - shows `#view-<name>`, hides the rest, sets `aria-selected`/`tabindex` on the nav tabs.
  - Markup ids: `analysisHeader`, `analysisNav`, `analysisViews`, `view-overview` … `view-reliability`; nav buttons `<button role="tab" data-view="...">`.
  - Header metadata elements: `anExperiment`, `anScenario`, `anStatus`, `anUpdated`.

- [ ] **Step 1: Write the failing marker test**

```python
def test_charts_views_shell_markers():
    sim_html = _sim_sources()
    for view in ("overview", "movement", "morphology", "behaviour",
                 "spatial", "comparison", "reliability"):
        assert f'id="view-{view}"' in sim_html, view
        assert f'data-view="{view}"' in sim_html, view
    for token in ('id="analysisHeader"', 'id="analysisNav"', 'id="analysisViews"',
                  'role="tablist"', "setChartsView", "CHARTS_VIEWS",
                  "Pedestrian Movement Analysis",
                  "Spatial patterns, behavioural characteristics and simulation outcomes."):
        assert token in sim_html, token
    # The Map | Charts switch survives the redesign.
    assert 'id="tabCharts"' in sim_html and 'id="tabMap"' in sim_html
```

- [ ] **Step 2: Run it; expect FAIL** on `id="view-overview"`.

- [ ] **Step 3: Write the markup and the switching JS**

Header: `KAPAN / ANALYSIS` (`.cardCat`), `<h2>Pedestrian Movement Analysis</h2>`, subtitle, and a metadata row (`Experiment` = active case + seed, `Scenario`, `Status`, `Updated`).

Nav: one `role="tablist"` with seven `role="tab"` buttons; each view `<section role="tabpanel" id="view-..." aria-labelledby="...">`.

Existing blocks move into views in this step **unchanged**: `#heatChart`/`#heatStats` + `#profileCharts` → `#view-overview`; `#routeMinis` → `#view-behaviour`; `#analysisCards` → `#view-reliability` (temporarily; later tasks distribute its blocks). Keep their ids exactly.

`setChartsView(name)`: toggles `.active` on the view sections and `aria-selected` on the tabs; called on nav click, on `ArrowLeft/ArrowRight` in the tablist, and with `"overview"` when the Charts tab is first opened. Metadata is updated from the active case and snapshot in the existing `applySnapshot`/`setCaseUI` path.

- [ ] **Step 4: Run the test; expect PASS.** Then a browser probe: open Charts, click each of the seven tabs, assert exactly one `#view-*` is visible each time and `aria-selected` matches.

- [ ] **Step 5: Commit**

```bash
git add website/static/index.html website/static/css/sim.css website/static/js/sim.js tests/test_build_docs.py
git commit -m "feat(charts): header, seven-view navigation shell and metadata"
```

---

### Task 3: Real-only controls (scenario, profile, lane typology)

**Files:**
- Modify: `website/static/index.html` (`#analysisControls` under the header)
- Modify: `website/static/css/sim.css`
- Modify: `website/static/js/sim.js`
- Test: `tests/test_build_docs.py`

**Interfaces:**
- Consumes: `meta.cases`, `personas`, `setIsolateProfile(label|null)` (existing), `meta.edges[].kind` (existing), `runCase(c)` (existing).
- Produces:
  - `#ctrlScenario`, `#ctrlProfile`, `#ctrlTypology` (`<select>` each, `aria-label`s).
  - `laneTypology: "all" | "spine" | "lane" | "passage"` + `setLaneTypology(value: string) -> void` - updates the global, re-renders heat and route choices.
  - `#controlsNote` paragraph listing the dropped selectors with their reason.

- [ ] **Step 1: Write the failing test**

```python
def test_charts_controls_are_real_only():
    sim_html = _sim_sources()
    for token in ('id="ctrlScenario"', 'id="ctrlProfile"', 'id="ctrlTypology"',
                  'id="controlsNote"', "laneTypology", "setLaneTypology"):
        assert token in sim_html, token
    # No selector is shipped without data behind it.
    for absent in ('id="ctrlExperiment"', 'id="ctrlRun"', 'id="ctrlInterval"'):
        assert absent not in sim_html, absent
```

- [ ] **Step 2: Run it; expect FAIL.**

- [ ] **Step 3: Implement**

Scenario `<select>`: options from `meta.cases` (label `no · name`), `change` → `runCase`. Profile: `All walkers` + six persona labels, `change` → `setIsolateProfile(value || null)` (keeps the Map panel's isolate behaviour identical; in Charts it dims the other cards' rows). Typology: `All lanes / Spine / Lane / Passage`, `change` → `setLaneTypology`.

`setLaneTypology(v)`: sets the global and calls `renderHeat()` + `renderRouteChoices(true)`. The filter is applied where lanes are drawn: `routeMiniSVG` draws only base lanes whose `kind` matches (the used lanes stay visible if they were walked - a walker did use them), and `renderHeat` skips loads of non-matching edges. `"all"` is the identity, so the default page is unchanged.

Empty case: a typology with no used lanes must render the heat legend as `no walks yet` (existing text) and the route mini-maps with their base lanes only - assert no exception in the probe.

- [ ] **Step 4: Run the test; expect PASS**, then probe: switch typology to each value, confirm the heat max changes only through matching lanes and the page never throws; switch profile and see the other profile cards dim.

- [ ] **Step 5: Commit**

```bash
git add website/static/index.html website/static/css/sim.css website/static/js/sim.js tests/test_build_docs.py
git commit -m "feat(charts): scenario, profile and lane-typology controls (real data only)"
```

---

### Task 4: Overview view

**Files:**
- Modify: `website/static/index.html` (`#view-overview`)
- Modify: `website/static/js/sim.js` (`renderOverview`-adjacent code only)
- Modify: `website/static/css/sim.css`
- Test: `tests/test_build_docs.py`

**Interfaces:**
- Consumes: `snapshot.stats`, `snapshot.loads`, `renderHeat`, `flatHeatLegend`.
- Produces: `#ovStats` (six stat rows with units), `#ovSource` caption. `renderHeat()` keeps writing `#heatChart`/`#heatStats`.

- [ ] **Step 1: Failing test** - extend `test_path_heat_overlay_and_chart_markers`:

```python
    for token in ('id="ovStats"', 'id="ovSource"', "unit:", "pedestrians"):
        assert token in sim_html, token
```

- [ ] **Step 2: Run; FAIL.**

- [ ] **Step 3: Implement** the Overview as one `.chartCard` header + the existing headline numbers as six aligned rows (label, value, unit: minutes / walkers / m/min) inside `#ovStats`, the heat card (unchanged canvas and legend), and the six profile rows (`#profileCharts` stays here until Task 5 moves its sparkline column). The source caption: `Source: Mesa simulation output · Scenario: <case> · Seed: <n> · Unit: walkers, minutes`.

Stale-data rule: on `freshRun`/`runCase`, `#ovStats` values are re-written from the new snapshot in the same `applySnapshot` call that clears the maps (no card may keep a previous run's number).

- [ ] **Step 4: Run; PASS.** Probe: switch a case and confirm every value changes in the same snapshot and the heat map resets.

- [ ] **Step 5: Commit**

```bash
git add website/static/index.html website/static/js/sim.js website/static/css/sim.css tests/test_build_docs.py
git commit -m "feat(charts): Overview view - aligned stat rows and sourced captions"
```

---

### Task 5: Movement view

**Files:**
- Modify: `website/static/index.html` (`#view-movement`)
- Modify: `website/static/js/sim.js` (`anPaint`/`renderAnalysis` split, `anSvgHistogram` reuse)
- Test: `tests/test_build_docs.py`

**Interfaces:**
- Consumes: `/api/analysis` `movement.{travel,speed,mean_travel_min,median_travel_min,p90_travel_min}`, `behaviour.profiles[].mean_speed`, existing `anState.data`.
- Produces: `#mvTravel`, `#mvSpeed`, `#mvProfiles`; `anPaintView(name, payload)` - routes each payload block into its view (replaces the single `anPaint`).

- [ ] **Step 1: Failing test**

```python
def test_movement_view_markers():
    sim_html = _sim_sources()
    for token in ('id="mvTravel"', 'id="mvSpeed"', 'id="mvProfiles"', "anPaintView"):
        assert token in sim_html, token
    assert "mean_travel_min" in sim_html and "p90_travel_min" in sim_html
```

- [ ] **Step 2: Run; FAIL.**

- [ ] **Step 3: Implement** two histogram cards (travel minutes, speed m/min) with unit-labelled axes, mean/median/p90 printed under each, and a per-profile walking sparkline column moved from `#profileCharts` (keep the row ids/classes the profile legend uses). Empty state when `counts` is empty: `No arrivals yet - the histograms appear as walkers finish.` API failure: the card shows `Analysis unavailable (server error)` and the rest of the page keeps running (`catch` already logs; add the visible message).

- [ ] **Step 4: Run; PASS.** Probe with a fresh run at t=0 (empty state) then after arrivals (histograms drawn).

- [ ] **Step 5: Commit**

```bash
git add website/static/index.html website/static/js/sim.js tests/test_build_docs.py
git commit -m "feat(charts): Movement view - distributions with honest empty states"
```

---

### Task 6: Morphology view

**Files:**
- Modify: `website/static/index.html` (`#view-morphology`)
- Modify: `website/static/js/sim.js`
- Test: `tests/test_build_docs.py`

**Interfaces:**
- Consumes: `morphology.{width_vs_density,betweenness_vs_count,lanes}` (`rho`, `n`), `anSvgScatter`.
- Produces: `#moWidth`, `#moBetweenness`, `#moLanes`.

- [ ] **Step 1: Failing test**

```python
def test_morphology_view_markers():
    sim_html = _sim_sources()
    for token in ('id="moWidth"', 'id="moBetweenness"', 'id="moLanes"',
                  "width_vs_density", "betweenness_vs_count"):
        assert token in sim_html, token
```

- [ ] **Step 2: Run; FAIL.**

- [ ] **Step 3: Implement** two scatter cards (x/y axis labels with units: width m, density walkers/m², betweenness, count) with `rho` and `n` printed, plus a ranked table of the top-density lanes (name, density, peak, count). When `rho` is `None`: `Not enough used lanes for a rank correlation (n = <n>).`

- [ ] **Step 4: Run; PASS.** Probe: table rows match the payload, scatter has as many points as lanes.

- [ ] **Step 5: Commit**

```bash
git add website/static/index.html website/static/js/sim.js tests/test_build_docs.py
git commit -m "feat(charts): Morphology view - rank correlations and lane ranking"
```

---

### Task 7: Behaviour view

**Files:**
- Modify: `website/static/index.html` (`#view-behaviour`)
- Modify: `website/static/js/sim.js`
- Test: `tests/test_build_docs.py`

**Interfaces:**
- Consumes: route analysis (`rows`, `best`, `sampled`, `traded`), `behaviour.profiles[]` (`label,n,mean_travel_min,ci95_half,median_travel_min,mean_speed,unlit_share`), `behaviour.kruskal` (`H,df,n`).
- Produces: `#bhProfiles`, `#bhKruskal`.

- [ ] **Step 1: Failing test**

```python
def test_behaviour_view_markers():
    sim_html = _sim_sources()
    for token in ('id="bhProfiles"', 'id="bhKruskal"', "kruskal", "ci95_half"):
        assert token in sim_html, token
```

- [ ] **Step 2: Run; FAIL.**

- [ ] **Step 3: Implement** the six existing route cards (already legend-right) and a per-profile outcome table: n, mean travel ± 95 % half-width, median, mean speed, unlit share; below it `Kruskal-Wallis H = <H>, df = <df>, n = <n> - the tested p-value is in the R report.` (exactly mirrors the server's honesty).

- [ ] **Step 4: Run; PASS.** Probe: table rows = profiles with arrivals; H string matches the payload.

- [ ] **Step 5: Commit**

```bash
git add website/static/index.html website/static/js/sim.js tests/test_build_docs.py
git commit -m "feat(charts): Behaviour view - route cards and profile outcomes"
```

---

### Task 8: Spatial view

**Files:**
- Modify: `website/static/index.html` (`#view-spatial`)
- Modify: `website/static/js/sim.js`
- Modify: `website/static/css/sim.css`
- Test: `tests/test_build_docs.py`

**Interfaces:**
- Consumes: `snapshot.loads`, `meta.edges[]` (`u,v,kind,width_m`), `edgesLocal` / `edgeGeomUtm` geometry, `spatial.{top_density,lanes_used,lanes}`, `morphology.lanes[].betweenness`.
- Produces: `#spHeat` (the enlarged heat canvas host - the same `#heatChart` element is moved here, not duplicated), `#spFlow` (SVG graduated lane map), `#spCentrality`, `#spBottlenecks`, `spScaleBar`.

- [ ] **Step 1: Failing test**

```python
def test_spatial_view_markers():
    sim_html = _sim_sources()
    for token in ('id="spFlow"', 'id="spCentrality"', 'id="spBottlenecks"',
                  "graduatedLegend", "OpenStreetMap contributors, ODbL",
                  "EPSG:32645"):
        assert token in sim_html, token
```

- [ ] **Step 2: Run; FAIL.**

- [ ] **Step 3: Implement**
  - Heat card enlarged (the existing canvas re-sizes to its column; `renderHeat` already draws from `meta.core_bounds`).
  - `#spFlow`: inline SVG using `flatToScreen`-style projection of `edgesLocal` (reuse `routeMiniBounds()` extent) with each used lane stroked in 3 classes of load (thin/medium/thick), a 3-swatch graduated legend with the count ranges, a scale bar computed with the existing `updateScaleBar` metres-per-pixel logic (a static label is enough), a north arrow (text `N ↑`) and the attribution + CRS line.
  - Centrality: ranked list of the top lanes by betweenness from `morphology.lanes` (name or point-to-point label, value).
  - Bottlenecks: lanes ranked by `count / width` (walkers per metre) with the top 8.
- [ ] **Step 4: Run; PASS.** Probe: flow SVG has one polyline per used lane, legend ranges match min/max loads, no overflow at 390.
- [ ] **Step 5: Commit**

```bash
git add website/static/index.html website/static/js/sim.js website/static/css/sim.css tests/test_build_docs.py
git commit -m "feat(charts): Spatial view - graduated lane flow, centrality, bottlenecks"
```

---

### Task 9: Comparison view

**Files:**
- Modify: `website/static/index.html` (`#view-comparison`)
- Modify: `website/static/js/sim.js`
- Test: `tests/test_build_docs.py`

**Interfaces:**
- Consumes: `compare.{previous,current,delta}` (`previous` = `{scenario,seed,minute,arrived,mean_travel_min}` or null).
- Produces: `#cmpChart` (dumbbell SVG), `#cmpDescribe`, `#cmpEmpty`.

- [ ] **Step 1: Failing test**

```python
def test_comparison_view_markers():
    sim_html = _sim_sources()
    for token in ('id="cmpChart"', 'id="cmpDescribe"', 'id="cmpEmpty"', "dumbbell"):
        assert token in sim_html, token
```

- [ ] **Step 2: Run; FAIL.**

- [ ] **Step 3: Implement** three dumbbell rows (arrived, mean travel min, minute at comparison), baseline dot left, current dot right, the absolute difference and a percentage only when the baseline is non-zero; text rows `Baseline: <scenario> seed <n> · <arrived> arrived · mean <x> min` and `Current: ...`; the scenario description from the active case brief. Empty state when `compare` is null: `No comparison run yet - switch scenario or replay to start one.` No green/red semantics; the dots are ink and brick, the difference is printed.
- [ ] **Step 4: Run; PASS.** Probe: after a scenario switch, the comparison card shows the previous run's numbers matching the payload.
- [ ] **Step 5: Commit**

```bash
git add website/static/index.html website/static/js/sim.js tests/test_build_docs.py
git commit -m "feat(charts): Comparison view - baseline vs current without good/bad colouring"
```

---

### Task 10: Reliability view

**Files:**
- Modify: `website/static/index.html` (`#view-reliability`, replacing the temporary `#analysisCards` home)
- Modify: `website/static/js/sim.js`
- Test: `tests/test_build_docs.py`

**Interfaces:**
- Consumes: `reliability.{note,profiles}`, `behaviour.kruskal`, `morphology` rho values, `labels`.
- Produces: `#rlCI` (dot-whisker SVG), `#rlStats`, `#rlStatement`.

- [ ] **Step 1: Failing test**

```python
def test_reliability_view_markers():
    sim_html = _sim_sources()
    for token in ('id="rlCI"', 'id="rlStats"', 'id="rlStatement"',
                  "not calibrated", "not validated"):
        assert token in sim_html, token
```

- [ ] **Step 2: Run; FAIL.**

- [ ] **Step 3: Implement** a CI dot-whisker per profile (mean travel, 95 % half-width), the H/rho values with their definitions, the server's reliability note, and the standing statement: `Not calibrated and not validated: no field observations of Kapan pedestrians exist yet. Weights are expert priors; see the evidence register.` The `#analysisCards` wrapper is removed here; `#anExport` moves to the Reliability footer (or the header - decide once and keep it).
- [ ] **Step 4: Run; PASS.** Probe: CI marks match `mean ± half`, the statement is visible.
- [ ] **Step 5: Commit**

```bash
git add website/static/index.html website/static/js/sim.js tests/test_build_docs.py
git commit -m "feat(charts): Reliability view - uncertainty and the standing honesty statement"
```

---

### Task 11: Exports and print

**Files:**
- Modify: `website/static/js/sim.js`
- Modify: `website/static/css/sim.css` (`@media print`)
- Test: `tests/test_build_docs.py`

**Interfaces:**
- Produces: `downloadSvg(svg: Element, name: string) -> void`, `downloadCanvas(canvas: Element, name: string) -> void`, `exportChartsCsv() -> void` (extends the existing `anExportCsv` tables with the Overview/Movement/Spatial tables).
- Guard: each export is disabled (`aria-disabled`) when the source is empty.

- [ ] **Step 1: Failing test**

```python
def test_export_and_print_markers():
    sim_html = _sim_sources()
    for token in ("downloadSvg", "downloadCanvas", "exportChartsCsv",
                  "@media print", "printHidden"):
        assert token in sim_html, token
```

- [ ] **Step 2: Run; FAIL.**

- [ ] **Step 3: Implement** Blob downloads for SVG (`XMLSerializer` + `image/svg+xml`) and canvas PNG (`toDataURL`), the CSV extension, and a print block that hides nav/controls/buttons, forces white surfaces and keeps card captions. Guard: exporting an empty canvas (no walks) is refused with the same toast pattern as other failures.
- [ ] **Step 4: Run; PASS.** Probe: click each export and assert a download event with a non-empty body; `emulate_media(media="print")` screenshot shows no nav and the captions.
- [ ] **Step 5: Commit**

```bash
git add website/static/js/sim.js website/static/css/sim.css tests/test_build_docs.py
git commit -m "feat(charts): CSV/SVG/PNG exports and a print stylesheet"
```

---

### Task 12: Responsive, accessibility and the verification sweep

**Files:**
- Modify: `website/static/css/sim.css` (breakpoints per spec §10)
- Modify: `website/docs-src/simulation-guide.md` (+ rebuild `website/static/docs/simulation-guide.html`)
- Test: `tests/test_build_docs.py`, `tests/test_mobile_playwright.py` (no new tests unless a selector changed)

**Interfaces:** none new; verifies Tasks 1-11.

- [ ] **Step 1: Write the failing responsive marker test**

```python
def test_charts_views_responsive_rules():
    sim_html = _sim_sources()
    for token in (".analysisNav{display:flex;overflow-x:auto",
                  "@media (max-width:600px)"):
        assert token in sim_html, token
```

- [ ] **Step 2: Run; FAIL**, then add the breakpoint rules: nav scrolls at ≤600 px, controls wrap to two rows, view grid 1 column at ≤900 px, cards keep fixed aspect.
- [ ] **Step 3: Run; PASS.**
- [ ] **Step 4: Full verification sweep**

- `uv run pytest -q` (full suite, excluding known flakes re-run in isolation)
- Playwright probe at **1366, 768, 390, 320**: every view opens, no horizontal overflow, no clipped axis labels, all controls 44 px on touch, tab-into-nav focus visible, one full keyboard pass (Tab → nav → arrows → Enter → controls → export), print emulation, 0 console errors.
- Performance rules (spec §11) verified in the same probe: no `/api/analysis` request while the Charts view is hidden, at most one per 3 s while visible, and no re-render of a view whose data and filter did not change (count requests and `anPaintView` calls).
- Guide bullet added and the one docs page rebuilt.

- [ ] **Step 5: Commit**

```bash
git add website/static/css/sim.css website/docs-src/simulation-guide.md website/static/docs/simulation-guide.html tests/test_build_docs.py
git commit -m "feat(charts): responsive and accessibility pass, guide updated"
```

---

## Final report (after Task 12)

Summarise for the author: components modified, files touched, design-system documentation (spec kept current), responsive results at the four widths, chart functionality results, and remaining limitations - no experiment/run/time-interval selectors (no data), no dark theme, statistical p-values remain the R pipeline's.
