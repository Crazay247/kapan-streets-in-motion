# Mobile app shell — ground-up phone redesign (≤600px)

Date: 2026-12-16 · Status: approved design (watch & play), pending spec review
Scope: `website/static/css/sim.css` mobile blocks + small `website/static/js/sim.js`
sheet/Chrome wiring + `website/static/index.html` atoms only if needed.
Desktop (≥1025px) and tablet (601–1024px) layouts are unchanged. Model, API,
snapshot format and numbers are unchanged.

## Intent (agreed)

The phone is for **watching and playing the simulation**. The map is the app;
everything else is thumb-reachable chrome that gets out of the way. Success =
at 320×568 / 390×844 the map is the majority of the viewport, primary
transport is one-thumb reachable at the bottom, and no control the user
needs on a phone is more than one tap/sheet-drag away.

## Current state (measured, b4ec958)

- 52px in-flow header, in-flow stage with padding/gaps, 158px bottom dock
  (transport + toggles + Day/Night flowing rows), stats as a 2×2 chip
  overlaid on the stage, Cases/People sheet (peek 56px / half / full) below
  the dock. Stage share: 48% @320×568, ~64% @390×844.
- Problems: chrome reads as desktop panels squeezed onto a phone; dock +
  sheet handle compete at the bottom; mini-map, scale bar, north arrow,
  stagebar and stats chip all fight for the same corners; layers (R/T/F/C,
  Perf) occupy prime thumb space despite being secondary.

## Design — Approach A: map-first app shell (phone only)

All rules live inside `@media (max-width:600px)` (portrait phones) and the
existing short-landscape block (`max-height:500px and min-width:601px`).
No new DOM ids for existing controls; existing ids/classes and JS hooks
(`sheetSnap`, `setSheetSnap`, transport buttons, toggles) keep working so
the Playwright suite and the parallel session's panel/agent work survive.
New elements, if any, are additive (e.g. a Layers toggle button that
reveals the existing toggles group).

### 1. App shell geometry

- `html,body` stay `100dvh`, `overscroll-behavior:none`, safe-area padding.
- The stage goes **full-bleed**: no page padding/gap around it, square
  corners on phones, filling the column between the floating header pill
  and the floating transport pill. Target: stage ≥55% of viewport height
  @320×568 and ≥70% @390×844 (from 48% / ~64% today), measured with the
  stage-measure CDP script before/after.
- Header stops consuming layout height: it becomes a **floating glass pill**
  absolutely positioned over the top of the stage (brand "Kapan", Demo ·
  priors pill, clock `t + N min`, docs icon-button, modified-priors badge
  when active). Same content/honesty cues, zero layout cost. Brand text
  stays truncated to one short word as today.
- The bottom sheet remains in flow below the stage (peek/half/full snaps
  unchanged: 56px peek handle with grip + label), but its handle is
  restyled as part of the app chrome (full-width bar, safe-area padding)
  and the transport pill floats **above** the stage's bottom edge instead
  of sitting in the dock row — so expanding the sheet never hides play.

### 2. Floating transport pill (primary, always visible)

One glass pill anchored bottom-centre of the stage, above the sheet:
Play/Pause (primary, ≥56px), Step, Reset, playback-speed select, and the
Day/Night segmented control. That is the whole primary set — nothing else
competes for the bottom. 44px min targets preserved (Playwright tap test).

### 3. Floating map chrome (right edge stack)

- View presets (Orbit/Plan/Block/Follow + Q/E tilt) become a vertical
  glass icon/text stack on the right edge of the stage, vertically centred
  enough to thumb without covering the mini-map. Active preset keeps its
  existing pressed/active styling hook.
- Mini-map: shrinks to the smallest legible size (`--miniH` ~104px) in the
  bottom-right of the stage **above** the transport pill, or hides behind
  its existing ⤢ expand affordance when the stage is short. Attribution
  stays (8.5px floor is accepted for attribution text only).
- Stats chip: single-row compact strip under the header pill (top-left):
  Walking · Arrived · Stranded · Mean walk as `label value` pairs. Must
  fit 320px without clipping (the b4ec958 2×2 grid is the fallback if a
  single row cannot fit at 320px).
- North arrow + scale bar: keep, nudged so they never collide with the
  header pill, stats strip, or view stack at 320px.

### 4. Secondary controls move out of prime space

- Layer toggles (Routes/Trees/Facilities/Contours) and Perf move into a
  **"Layers" popover panel**: on phones the existing `.toggles` group
  (which contains the four layer labels + Perf) is hidden by default and
  shown as a floating glass panel above the transport pill when open,
  toggled by a new "Layers" button in the pill area via a
  `body.layers-open` class (small additive JS). No DOM moves and no id
  changes, so the tap tests for `#showTrees` keep working (the test taps
  the label inside the now-open panel) and desktop is unaffected.
- Export stays as the small icon button already in the transport group,
  inside the pill. Camera-speed group stays hidden on phones (playback
  select + `[`/`]` keys remain, as today).
- Agents (behaviour pop-up) entry point stays one tap away from the sheet
  header area; the existing modal behaviour is unchanged.

### 5. Sheet = the app's second screen

Cases, people legend (+ isolate), agent panel, Mesa charts, lab and the
data/honesty note live in the sheet exactly as today. Restyle only:
larger case rows (44px), legend rows comfortably tappable, charts
full-width. Drag/keyboard snap behaviour (`setSheetSnap`, ArrowUp/Down,
Esc, focus return to handle) is unchanged and re-verified by the existing
Playwright sheet test.

### 6. Short landscape (phones sideways)

Same shell compressed: floating header pill, transport pill bottom, view
stack right, panel collapsed by default (b4ec958 behaviour kept). Stage
target ≥50% of 390px height. Camera-speed group hidden as today.

## Non-goals

- No desktop/tablet visual or layout changes.
- No model/API/snapshot changes; numbers bit-identical.
- No new runtime dependencies, fonts, or bundler. Cesium/Google/Esri
  satellite behaviour unchanged (phones still default to Esri canvas).
- No service-worker/PWA install prompt (follow-up candidate, not this pass).
- No changes to the parallel session's in-flight `sim.js` work beyond the
  additive sheet/chrome wiring listed above; stage by filtered patch.

## Testing / verification

- CDP stage-measure at 320×568, 390×844, 844×390 before/after: stage
  share, dock/pill height, no overlap of header pill / stats / view stack /
  mini-map bounding boxes.
- Playwright `tests/test_mobile_playwright.py` must pass 8/8 (overflow,
  ≥44px targets, tap transport, sheet snaps+keyboard, touch gestures,
  layer/mode toggles by tap, docs menu, 0 console errors). Update its
  selectors only if a control legitimately moves into the sheet popover —
  and say so in the commit.
- Screenshots at 320/390/844 landscape reviewed by eye; desktop 1440
  screenshot spot-checked unchanged.
- Marker tests (`test_build_docs.py`) updated with the new mobile tokens.

## Risks

- Floating overlays colliding at 320px (mitigated by measured bounding
  boxes + the 2×2 stats fallback).
- Sheet/transport stacking-context bugs (dock always reachable above an
  expanded sheet) — verified by tapping Play with the sheet at half/full.
- Parallel-session edits in `sim.js`/`sim.css` — commit by filtered patch,
  never whole-file.
