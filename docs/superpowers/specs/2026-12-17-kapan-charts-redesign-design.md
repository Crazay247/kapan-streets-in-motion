# Charts / Analysis redesign - design spec

Date: 2026-12-17. Status: draft for author review (no code written yet).
Scope: the Charts pane of the Kapan viewer only. The Mesa model, the FastAPI
API, the 3D map and the deployment are untouched.

The brief asks for a "minimal academic urban research interface". This spec
translates it into the project's existing design language, keeps only controls
that are backed by real data, and states what is dropped and why.

## 1. Goals and non-goals

**Goals**

- One consistent chart-card anatomy across every analytical block.
- Seven-view information architecture over content that already exists.
- An explicit data-status system (simulated / empirical / calibrated /
  validated) so nothing looks more credible than it is.
- Responsive, keyboard-accessible, print- and export-friendly.
- Reuse the existing tokens, chart helpers and API payloads.

**Non-goals**

- No new simulation behaviour, no new statistical definitions in JavaScript
  (the R pipeline stays the authoritative statistics engine; the page shows
  the server's numbers).
- No new UI dark theme (the app has none; the day/night grade is the 3D
  scene, and the brief says not to force a theme on the rest of the app).
- No fake selectors, no invented KPIs, no decorative trend arrows.

## 2. Design system

The site already has a minimal academic language; the brief's palette is
translated into it rather than replacing it (author decision).

### 2.1 Tokens (existing, reused)

| Role | Token | Value |
|---|---|---|
| Page background | `--paper` | `#f3efe6` |
| Card surface | `--panel` | `#fffdf8` |
| Primary text | `--ink` | `#1b1712` |
| Secondary text | `--muted` | `#5b564c` |
| Tertiary text | `--faint` | `#6f6a5f` |
| Borders | `--line` | warm hairline |
| Accent (chrome only) | `--brick` | `#b3402a` |

Data colours are **not** chrome: the six profiles keep the Okabe-Ito palette
(`#0072B2 #009E73 #E69F00 #D55E00 #CC79A7 #56B4E9`) everywhere - map, legend,
charts - because it is colour-blind-safe and already consistent. The brief's
green/gold accents are used only for status and selection states
(`.active`, focus rings, the selected chart tab), never as a second profile
palette.

Status colours: neutral ink for normal chrome; amber `#b45309` for raised
counts (stranded); brick `#b3402a` only for the "not validated" honesty note
and destructive emphasis. No green/red "good/bad" styling on scenario
differences (the brief's rule - an increase is not automatically good).

### 2.2 Typography

Existing system stack (`system-ui`), no new font dependency:

| Level | Size / weight |
|---|---|
| View title ("Pedestrian Movement Analysis") | 18 px / 650 |
| Section heading | 13 px / 700, small caps label above |
| Chart title | 12 px / 650 |
| Axis label / tick | 10 px / 500 |
| Body / description | 11.5 px / 400 |
| Caption / source | 9.5 px / 400, `--faint` |
| Numeric metrics | 11-14 px, `font-variant-numeric: tabular-nums` |

### 2.3 Spacing and surfaces

4 / 8 / 12 / 16 / 24 px scale. Cards use a 1 px `--line` border, 12-16 px
radius, `--panel` surface, no heavy shadow (the existing `--shadow-sm` at
most). Section gap 16 px, card gap 12 px.

## 3. Page structure

```
chartsPane
├── analysisHeader      KAPAN / ANALYSIS · title · subtitle · live metadata
├── analysisControls    scenario · profile · lane typology   (real only)
├── analysisNav         Overview · Movement · Morphology · Behaviour ·
│                       Spatial · Comparison · Reliability
└── analysisViews       one section per nav item, only one visible
```

### 3.1 Header metadata (all real)

| Field | Source |
|---|---|
| Experiment | active case name + `seed` (`snapshot.seed`) |
| Scenario | `snapshot.scenario` key |
| Status | existing run state (Ready / Running / Paused / Done) |
| Last update | `t + N min` (snapshot minute) and wall-clock time of the last applied snapshot |

### 3.2 Controls (author decision: only real ones)

| Control | Backing data | Behaviour |
|---|---|---|
| Scenario | the seven cases | switches the run (existing behaviour) |
| Profile | `isolateProfile` (already used by the Map panel) | highlights that profile in every chart and dims the other five; "All" clears |
| Lane typology | `meta.edges[].kind` (`spine` / `lane` / `passage`) | restricts the lanes drawn in the route mini-maps and included in the heat grid; "All" is the default |

**Dropped, with reasons** (shown as an honest note, not as dead dropdowns):

- *Experiment selector / run selector* - there is no run archive; the app
  keeps one live run per session (and the analysis payload compares the
  previous run automatically).
- *Time-interval selector* - the live snapshot has one minute clock; the
  full minute series only ships in the Download ZIP.

If any of those is wanted later, the data plumbing (a run archive / the
series in the snapshot) comes first.

### 3.3 Navigation

Seven text tabs, one row, horizontally scrollable on phones (no wrapping
into a multi-row button grid). Active = ink text + 2 px brick underline;
inactive = muted. Keyboard: arrow keys move, Enter/Space activate,
`aria-selected` + `role=tab`.

## 4. Chart card anatomy

Every analytical block uses one component:

```
[CATEGORY / 01]                              [status chip] [export]
Chart title
One sentence explaining what is measured.
-------------------------------------------------------------
[ visualisation ]
-------------------------------------------------------------
axis labels · legend (if required)
Source: Mesa simulation output · Unit: pedestrians/min · Scenario: ...
```

- The category label is uppercase, 9 px, letter-spaced, `--faint`.
- The status chip is the data-status system (§5).
- Export menu: CSV of the underlying numbers (existing analysis export
  extended per card), SVG download for the SVG charts, PNG for the canvas
  heat map. Print stylesheet hides the controls.

## 5. Data-status system

One small chip per card, with a tooltip explaining it:

| Chip | Meaning | When shown |
|---|---|---|
| SIMULATED | Mesa model output | Every block by default |
| EMPIRICAL | Observed field measurement | Never yet - no field data exists |
| CALIBRATED | Fitted against observations | Never until a real fit exists |
| VALIDATED | Independently checked | Never |

The chip component maps a status string to label + tooltip; a card must name
its source in the caption. This is the brief's "never visually imply
simulated data is validated" made structural, not a disclaimer.

## 6. The seven views

Content is existing; the mapping says where each block goes and what it
reads. Nothing new is computed in JavaScript.

| View | Blocks | Data source |
|---|---|---|
| **Overview** | headline summary (six understated stat rows with units), path-heat map + clumping numbers, the six profile rows | `snapshot.stats`, `snapshot.loads`, `stats.profiles` |
| **Movement** | travel-time and speed histograms with mean/median/p90, walking-over-time sparkline per profile, arrived/stranded | `/api/analysis` movement, `stats.profiles` |
| **Morphology** | width↔density and betweenness↔flow Spearman rho + scatter, top-density lanes table | `/api/analysis` morphology |
| **Behaviour** | six route-choice cards (map left, legend right - already done), per-profile outcomes with 95 % half-widths + Kruskal-Wallis H | route analysis, `/api/analysis` behaviour |
| **Spatial** | the heat grid enlarged, lane flow map (graduated lines from `loads`), centrality ranking, bottleneck list (top lanes by load/width) | `snapshot.loads`, `meta.edges`, morphology centrality |
| **Comparison** | baseline vs intervention dumbbell per metric (previous run kept by the server), absolute and percentage differences, scenario description | `/api/analysis` comparison |
| **Reliability** | seed uncertainty note, H/rho values, CI plot of per-profile means, the honest "not calibrated / not validated" statement | `/api/analysis` reliability |

If a payload block is absent (e.g. no previous run), the card renders an
honest empty state: "No comparison run yet - switch scenario or replay."

## 7. Visualisation standards

Hand-rolled inline SVG (there is no charting library; the existing helpers
`anSvgHistogram`, `anSvgScatter`, profile sparklines and `routeMiniSVG` are
reused and extended):

- line / sparkline for temporal series, histogram for distributions,
  scatter for relationships, horizontal bar for rankings, grid heat map for
  spatial concentration, dumbbell for scenario comparison, CI dot-whisker
  for uncertainty, graduated polylines for lane flow.
- Flat, no gradients except the existing heat ramp (a data ramp, not
  decoration), no animation, 3-4 gridlines max per axis, axis labels with
  units, one consistent colour per category.
- Fixed aspect per chart family, `preserveAspectRatio` so labels never clip.

## 8. Spatial view

The heat grid stays canvas (it is a raster field) with its legend, scale in
metres and north indicator; the lane-flow and centrality maps are SVG drawn
from real edge geometry (`edgesLocal`) with a 3-step graduated legend and a
scale bar. Attribution line: OpenStreetMap contributors, ODbL. CRS note:
EPSG:32645 model, displayed north-up.

## 9. Scenario comparison

Dumbbell rows: metric name (unit), baseline dot, intervention dot, the
difference printed; percentage only where the baseline is non-zero. The
caption names what the scenario changes (existing case brief). No green/red
semantics.

## 10. Responsive and accessibility

- Breakpoints: ≥1100 desktop (nav row, 2-3 column card grid), 601-1099
  tablet (1-2 columns), ≤600 phone (1 column, nav scrolls, header wraps).
- All charts are SVG/canvas with `role="img"` + `aria-label` carrying the
  numbers, and a visually available caption (no hover-only information - the
  heat and route tooltips have text equivalents in the cards).
- Native `<select>`s for the controls (44 px targets on touch), visible focus
  rings, semantic sections with headings, skip link already exists.
- No horizontal overflow at 320 px; verified.

## 11. Performance

- `/api/analysis` fetched at most once per 3 s and only when the Charts view
  is visible (existing throttle), cached; charts re-rendered only on data
  change or filter change.
- Canvas heat map sizes to its container with device-pixel-ratio clamping.
- SVG charts aggregate before drawing (histograms are binned server-side).
- The route analysis keeps its existing 3 s throttle and per-O-D cache.

## 12. Export and print

- CSV: the existing analysis export, extended so every card's numbers are
  included once.
- SVG: serialise the inline SVG to a Blob download.
- PNG: the heat canvas `toDataURL`.
- Print stylesheet: white background, hides nav/controls/buttons, one card
  per page break where sensible, keeps captions.

## 13. Testing plan

- Marker tests in `tests/test_build_docs.py` for the structural tokens
  (seven views, nav roles, status chip, real-control ids, no dropped
  selectors) and for the no-fake-data rule.
- Browser probe at 1366 / 768 / 390 / 320: nav switches views, controls
  change what they claim, every card shows a number or an honest empty
  state, keyboard tab through nav, no overflow, 0 console errors.
- Print emulation screenshot (`page.emulate_media(media='print')`).
- Export smoke: CSV/SVG/PNG blobs produced with non-zero size.

## 14. Deliverables

The final report lists: components modified, files touched, design-system
documentation (this file, kept current), responsive results, chart test
results, and remaining limitations (no experiment/run/time-interval selectors;
no dark theme; the statistical tests remain the R pipeline's).
