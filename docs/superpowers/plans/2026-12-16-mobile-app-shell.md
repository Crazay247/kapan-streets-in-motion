# Mobile App Shell Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the ≤600px phone layout as a map-first app shell — full-bleed map, floating glass header pill, floating transport pill, right-edge view stack, one-line stats chip, Layers popover, unchanged drag sheet.

**Architecture:** CSS-only restructure inside the existing phone/landscape media blocks of `sim.css`, plus one additive button + class toggle in `index.html`/`sim.js`. Same DOM ids, same JS hooks (`setSheetSnap`, transport, toggles), same model/API. Desktop and tablet untouched.

**Tech Stack:** Vanilla CSS (glass via existing `--glass`/`backdrop-filter`), vanilla JS, Playwright mobile suite, CDP stage-measure script in TEMP.

**Spec:** `docs/superpowers/specs/2026-12-16-mobile-app-shell-design.md`

## Global Constraints

- Phone breakpoints only: `@media (max-width:600px)` portrait; `@media (max-height:500px) and (min-width:601px)` short landscape. No desktop/tablet visual changes.
- All tap targets ≥44px on touch viewports (Playwright `test_tap_targets_at_least_44px_on_touch_viewports`).
- No model/API/snapshot changes; numbers bit-identical. No new dependencies/fonts.
- Honesty cues stay visible on phones: Demo · priors pill, clock, data note in sheet.
- Parallel session has uncommitted `sim.js` work: commit by filtered patch of own hunks only; check `git status` before staging.
- Stage targets (CDP measure): ≥55% height @320×568, ≥70% @390×844, ≥50% @844×390.

## Review Focus

- 320px collision: header pill, stats strip, view stack, mini-map and transport pill must not overlap (bounding-box check + screenshot).
- Play must stay tappable with the sheet at half/full (pill floats above sheet handle, not under it).
- Layers popover hidden by default must not trap focus or count as a <44px target; open state must expose the existing `#showTrees` label tap.
- Safe-area: pill bottom padding uses `env(safe-area-inset-bottom)`; header pill top uses `env(safe-area-inset-top)`.
- Reduced motion and split-view (satellite pane) on phones must still work — no new animation, mini-map hides in split view as today.

---

### Task 1: Full-bleed stage + floating header pill (≤600px + landscape)

**Files:**
- Modify: `website/static/css/sim.css` phone block (~L435-491) and landscape block (~L493-509)
- Test: `tests/test_mobile_playwright.py` (overflow), CDP stage-measure

**Interfaces:**
- Consumes: existing `header`, `.stageCol`, `#stage` structure.
- Produces: `body{position:relative}` on phones; `header` absolutely positioned glass pill (top: calc(8px + safe-area-inset-top), left/right 8px, radius 999px, `--glass` bg); in-flow header height removed from column flow; `.stageCol` padding 0, `#stage` radius 0.

- [ ] **Step 1: Baseline measure** — run TEMP `cdp-stage-measure.mjs` at 320/390/844, record stage share (expect 48% / ~64% / 47%).
- [ ] **Step 2: Implement** — in both mobile blocks: header → absolute pill; `main`/`stageCol` padding/gap → 0; `#stage{border-radius:0}`. Keep brand truncation, demo pill `::after`, docs icon-button, clock rules as-is.
- [ ] **Step 3: Verify** — re-measure; screenshot 320 + 390; confirm pill text/clock/badge legible and stage top starts under pill without clipping controls (stagebar moves below pill if needed).
- [ ] **Step 4: Commit** — filtered patch (CSS hunks only).

### Task 2: Floating transport pill + Layers popover

**Files:**
- Modify: `website/static/css/sim.css` (`.dock` phone rules), `website/static/index.html` (add `#layersBtn` in transport group), `website/static/js/sim.js` (toggle `body.layers-open`, aria-expanded; close on Esc)
- Test: `tests/test_mobile_playwright.py::test_layer_and_mode_toggles_by_tap`, `test_transport_by_tap`, tap-targets test

**Interfaces:**
- Consumes: `.transport`, `.toggles`, `.modeGroup`, `#playBtn/#stepBtn/#resetBtn/#simSpeedSel/#dayBtn/#nightBtn/#exportBtn`.
- Produces: `#layersBtn` (44px, `aria-expanded`, `aria-controls` toggles group); `.dock` becomes absolute pill (bottom: calc(10px + safe-area-inset-bottom), glass, radius 999px-ish 20px, single flowing row, secondary groups `display:contents` as today); `.toggles` hidden on phones unless `body.layers-open`, shown as floating panel above pill.

- [ ] **Step 1: Update test expectation** — `test_layer_and_mode_toggles_by_tap` taps `#layersBtn` before `#showTrees` label; all other transport taps unchanged.
- [ ] **Step 2: Run test, verify FAIL** — `#layersBtn` not found.
- [ ] **Step 3: Implement** — HTML button; JS toggle (Esc closes, focus stays sane); CSS pill + popover panel. Bump `?v=` asset versions in `index.html` (topbar8 → next).
- [ ] **Step 4: Run targeted tests** — tap-targets, transport, layer/mode; expect PASS. Note: hidden popover controls are skipped by the tap test's visibility check; open-state targets must still be ≥44px (verify in Step 5).
- [ ] **Step 5: Verify open popover** — CDP: open Layers at 390, screenshot, confirm R/T/F/C/Perf ≥44px and panel does not cover Play.
- [ ] **Step 6: Commit** — filtered patch (own hunks in all three files).

### Task 3: Right-edge view stack, one-line stats chip, mini-map shrink

**Files:**
- Modify: `website/static/css/sim.css` (`.stagebar`, `.stats`, `.miniMapWrap` phone rules)
- Test: CDP bounding-box overlap check; Playwright overflow + tap-targets

**Interfaces:**
- Consumes: `.stagebar` buttons, `.stats/.stat`, `.miniMapWrap`/`--miniH`.
- Produces: `.stagebar` vertical stack right-centre (column, glass); `.stats` single-row strip top-left below header pill (fallback: existing 2×2 grid if 320px clips — decide from screenshot, record choice); `--miniH:104px` phones, mini-map lifted above transport pill.

- [ ] **Step 1: Implement** in both mobile blocks.
- [ ] **Step 2: Measure overlaps** — CDP script evaluating bounding boxes of header, stats, stagebar, miniMapWrap, dock at 320/390/844; assert pairwise no overlap (mini-map may sit above pill, not under).
- [ ] **Step 3: Screenshots** at 320/390/844 landscape; adjust offsets until clean.
- [ ] **Step 4: Commit** — filtered patch.

### Task 4: Sheet restyle + full verification + ship

**Files:**
- Modify: `website/static/css/sim.css` (sheetHandle/sidebarBody phone polish)
- Test: full `tests/test_mobile_playwright.py`, `tests/test_build_docs.py` marker additions

**Interfaces:**
- Consumes: sheet snaps from Task 1–3 layout.
- Produces: handle bar restyled as app chrome (grip centred, label + Open hint), case/legend rows ≥44px; docs markers for `layersBtn`, `layers-open`, floating pill tokens if the marker test pattern requires.

- [ ] **Step 1: Sheet polish** — handle, `#sidebarBody` padding, case row min-heights.
- [ ] **Step 2: Full suite** — Playwright 8/8; pytest `test_build_docs.py` + `test_website_api.py` green.
- [ ] **Step 3: Final measures** — stage shares vs targets; desktop 1440 screenshot unchanged; sheet half/full Play-tap check.
- [ ] **Step 4: Commit + push** — filtered patch; verify live ai-ioe serves new asset version + `layersBtn`.
- [ ] **Step 5: Record** — update workspace AGENTS.md active state.

## Self-review notes

Spec coverage: §1 shell → Task 1; §2 pill → Task 2; §3 chrome → Task 3; §4 layers → Task 2; §5 sheet → Task 4; §6 landscape → Tasks 1–3 (both blocks each time); testing → Tasks 1–4. Review-focus items map to Task 2 Step 5 (popover), Task 3 Step 2 (collisions), Task 4 Step 3 (sheet-over-pill tap). No placeholder steps; interfaces use existing ids only plus the new `#layersBtn`/`body.layers-open` pair defined in Task 2.
