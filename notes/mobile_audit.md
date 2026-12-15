# Mobile audit — Phase 0 (master prompt)

Date: 2026-12-15 · Codebase: `main` at `bde5c52` (mobile layout pass) +
`38bd5c8` (parallel Phase 0 audit, `notes/audit_2026-12-15.md`).
Method: headless Edge device emulation via CDP against
`http://127.0.0.1:8017`, plus code inspection and Lighthouse mobile.
Scripts and raw results live in `%TEMP%\opencode\` (`cdp-phase0-audit.mjs`,
`cdp-phase0-probe.mjs`, `phase0-results-*.json`, `phase0-lighthouse-*.json`,
`phase0-*.png`) — same convention as earlier CDP checks in this project.

**Emulator-only caveat.** Headless Edge with SwiftShader software WebGL is
not a phone: no real GPU, no mobile URL bar, no notch, no iOS Safari.
Items marked *(emulator-only)* or *(code-verified)* could not be observed on a real
device in this pass and need an author's-device check later.

## Baselines

| Measure | Sim page `/` | Docs `/docs/` |
|---|---|---|
| Lighthouse mobile Performance | **38** | 100 |
| Lighthouse mobile Accessibility | **96** | 100 |
| Lighthouse desktop (parallel audit) | 92 / 96 | — |
| CLS | 0.03 | 0 |
| LCP (simulated) | 4.2 s | — |
| Time to interactive (simulated) | 154.2 s *(inflated: simulated throttling + software WebGL)* | 0.8 s |
| Slow-4G load to interactive (CDP, local server) | **7.1 s**, 934 KB transferred | — |
| FPS @390 opening view, headless SwiftShader | 3.4 fps (3.6 at 4× CPU throttle) *(software-raster bound, emulator-only — not a phone measure)* | — |
| Static data (`website/static/data`) | 0.42 MB total (buildings 338 KB, trees 63 KB, contours 23 KB) | — |
| Three.js vendor | 608 KB on disk, served uncompressed locally | — |

Lighthouse failing audits on `/`: color-contrast (score 0; **32 text
elements** fail — see also `notes/audit_2026-12-15.md`), total byte weight
(5,254 KiB across the trace, which includes recurring snapshot polling),
unused JavaScript, boot-up time, render-blocking, unminified CSS/JS,
cache lifetime. Docs pages pass everything at 15 KiB.

Renderer state at 390 px: 32 draw calls, 868,612 triangles, DPR capped at
2 in code (`Math.min(devicePixelRatio, 2)`), render loop runs every rAF
even when paused/idle.

Tests at audit time: `uv sync --extra web --extra dev` then
`uv run python -m pytest -q` → **86 passed**. (A plain `uv sync` prunes
the pytest/web extras; `PLAN.md`'s gate command is broken on a fresh
environment — already recorded in `notes/audit_2026-12-15.md`.)

## Viewport matrix

17 page loads, **0 console errors** on every one, **no page-level
horizontal overflow** at any size (after the `bde5c52` pass). "Small" =
interactive elements under 44×44 CSS px above the fold; "tiny" = leaf text
under 11 px.

| Page | Viewport | Overflow-X | Small targets | Tiny text | Screenshot |
|---|---|---|---|---|---|
| `/` | 320×568 | no | 23 | 15 | `phase0-320x568-home.png` |
| `/docs/` | 320×568 | no | 15 | 0 | `phase0-320x568-docs-.png` |
| `/docs/references/` | 320×568 | no | 14 | 0 | `phase0-320x568-docs-references.png` |
| `/` | 360×740 | no | 23 | 20 | `phase0-360x740-home.png` |
| `/docs/simulation-guide/` | 360×740 | no | 15 | 0 | `phase0-360x740-docs-simulation-guide.png` |
| `/` | 390×844 | no | 23 | 22 | `phase0-390x844-home.png` |
| `/docs/` | 390×844 | no | 15 | 0 | `phase0-390x844-docs-.png` |
| `/docs/study-area/` | 390×844 | no | 3 | 1 | `phase0-390x844-docs-study-area.png` |
| `/docs/results/` | 390×844 | no | 3 | 1 | `phase0-390x844-docs-results.png` |
| `/` | 430×932 | no | 23 | 22 | `phase0-430x932-home.png` |
| `/` | 768×1024 (portrait) | no | 23 | 25 | `phase0-768x1024-home.png` |
| `/docs/` | 768×1024 | no | 14 | 0 | `phase0-768x1024-docs-.png` |
| `/docs/simulation-guide/` | 768×1024 | no | 14 | 0 | `phase0-768x1024-docs-simulation-guide.png` |
| `/` | 1024×768 (landscape) | no | 29 | 33 | `phase0-1024x768-home.png` |
| `/` | 844×390 (phone landscape) | no | 20 | 8 | `phase0-844x390-home.png` |
| `/docs/` | 844×390 | no | 12 | 0 | `phase0-844x390-docs-.png` |
| `/` | 1440×900 (desktop control) | no | 29 | 33 | `phase0-1440x900-home.png` |

Elements whose rects extend past the viewport on docs pages are children
of intentional inner scrollers (the horizontal sidebar nav, `pre` blocks,
`.table-wrap`) — the page itself never scrolls sideways. That part of the
prompt's goal is already met and must not regress.

## Findings by group

### Horizontal overflow
None at page level on any tested page/viewport. This is the one group
that is already green (fixed in `bde5c52`: docs `overflow-wrap: anywhere`,
canvas CSS size). Keep the Phase 7 assertion as a regression guard.

### Clipped or unreachable controls
- **320 px: the Q/E tilt buttons are occluded by the scale bar.**
  Probe: `elementFromPoint` at both button centres returns `#scaleBar`.
  Stagebar spans 17–268 px, scale bar 180–299 px. Screenshot:
  `phase0-320x568-home.png` (Orbit/Plan/Block visible, Q/E hidden under
  the scale pill).
- **Phone landscape (844×390): primary transport is below the fold.**
  Header ~67 px + stage 300 px leaves the play/step/reset dock starting
  at the very bottom edge; document height 1460 px. Screenshot:
  `phase0-844x390-home.png`. The user must scroll the page to pause —
  the exact opposite of the prompt's "always visible, thumb-reachable".
- **Portrait phones:** transport sits below the stage (fine), but at
  320×568 the stats row is cut at the fold and the sidebar content
  requires a long page scroll (document height 1327 px). There is no
  bottom sheet; the desktop sidebar is simply stacked under the stage.
- **Tablet portrait (768×1024):** the stacked phone layout stretches to
  full width — the profile legend's numbers sit at the far right edge
  with a large empty middle (`phase0-768x1024-home.png`). No capped
  side-panel layout exists between 601–900 px.

### Text too small (+ contrast)
- Sim page at phone sizes: 22 leaf elements under 11 px at 390 px —
  clock (10.5), case numbers (10), stagebar buttons (10.5), legend
  column heads, chart names/axes (9.5–10), stat labels (8.5).
  Body-copy minimum of 16 px is not met anywhere on the sim page; that
  is a deliberate dense-dashboard aesthetic, but it is below the
  prompt's floor for *body text and inputs*, and the smallest labels
  fail contrast (next bullet).
- **Contrast:** Lighthouse `color-contrast` scores 0 on `/`; 32 elements
  fail (small `--muted`/`--faint` text on white — case numbers, case
  brief, legend heads, arrived/average columns). Corroborated by
  `notes/audit_2026-12-15.md`. This fails the prompt's WCAG AA
  requirement in both day and night modes and is a Phase 1 token fix.
- Docs pages are clean: no tiny text, contrast passes (100 a11y).

### Tap targets under 44×44
- Sim page at ≤900 px: essentially **every** control is 40 px tall —
  Documentation link, view presets (40), tilt buttons (40×40), play
  (88×40), step/reset (40), export (41×40), toggles (40), speed ± (40),
  day/night (40). 23 elements under 44 px above the fold at 390 px.
- Docs at ≤760 px: header nav links 40 px, sidebar links 43 px,
  prev/next 40 px. Inline prose links are exempt (WCAG 2.5.8 inline
  exception) and should stay natural.
- Checkboxes themselves are 16 px but sit inside 40 px labels, so the
  effective target is the label; the lift to 44 px is a padding change.

### Hover-only interactions
- **Agent and facility tooltips are mouse-hover only.** Picking runs on
  `pointermove` with no buttons held (`index.html` ~lines 1521–1539);
  a touch user never triggers it. Tap currently only toggles lane
  closure. Agent/facility information is unreachable on touch.
- **Lane tooltip** appears on hover within 12 px of an edge; on touch,
  tap closes/opens the lane with no prior information shown.
- **`title=` attributes are the only explanation** for ~18 controls:
  the R/T/F/C layer letters, the −/＋ speed (which is *camera* speed —
  there is no playback-speed control; the sim advances 1 tick per
  800 ms fixed), the ♀ female-view toggle, Q/E tilt. Title tooltips do
  not exist on touch.
- The keyboard-hint overlay (`.orbitHint`) is hidden ≤900 px with no
  touch equivalent. There is no on-screen gesture help.
- Tooltip dismissal on touch: none (no tap-away handling; tooltips hide
  only on drag/hover-out).

### 3D canvas touch gestures
Measured with synthesised CDP touch events at 390 px:
- One-finger drag orbits (θ 0.72 → −0.15), page does not scroll. ✓
- Pinch zooms (radius 235 → 90, hits the minimum clamp). ✓
- Pointer Events + `touch-action: none` on the canvas only. ✓
- **No two-finger pan.** Code pans only on `buttons & 2` or Shift —
  impossible with fingers. Pinch is zoom-only.
- **No double-tap** (focus/reset) and **no tap-to-select** agent/facility.
- Camera presets are Orbit/Plan/Block; there is no "follow agent"
  preset. World-rectangle clamp exists; terrain-clip protection is via
  phi/radius clamps (not explicitly terrain-aware).

### Scroll conflicts
Canvas dragging does not scroll the page (`touch-action: none`,
verified `scrollY` unchanged during synthesised drags). The conflict is
structural instead: the stacked mobile layout makes the *page* the
scroller for everything below the stage, so watching the sim in
landscape means the page (and stage) scrolls under the user's finger
the moment they drag outside the canvas. A bottom-sheet/full-screen
stage removes this class of problem (Phase 2).

### 100vh / URL-bar problems *(code-verified, emulator-only)*
- Mobile stage height is `48vh` (`index.html` line 311) — no `dvh`/`svh`
  anywhere. On real mobile browsers the URL bar show/hide will resize
  and jump the stage; worst in landscape where 300 px min-height already
  eats the viewport.
- Docs sidebar uses `max-height: 100vh` (desktop only, harmless there).

### Notch / safe-area overlap *(code-verified, emulator-only)*
- Neither page sets `viewport-fit=cover` (both metas are plain
  `width=device-width, initial-scale=1`). There are **zero**
  `env(safe-area-inset-*)` usages in sim or docs CSS.
- At risk if `cover` is added without insets: stagebar (bottom-left),
  scale bar + north arrow (right), facility legend (top-right), header.
  Headless Edge cannot emulate a notch; needs a real-device check.

### Slow load / frame rate
- Sim page first load is the perf problem (docs are 15 KiB and score
  100). Costs: `three.min.js` 608 KB uncompressed locally (Vercel gzip
  behaviour unverified from here — Phase 4 to confirm on the live URL),
  `index.html` 121 KB inline everything, buildings/trees/contours
  fetched eagerly after boot (~425 KB). Total local wire to interactive
  under simulated Slow 4G: 934 KB, 7.1 s.
- **Steady-state polling:** every step snapshot carries all 1,200
  agents' full paths (author's earlier choice over delta encoding);
  decoded snapshot JSON ≈168 KB per step, every 800 ms, forever. On
  mobile data/battery this dominates the static payload within seconds.
  (Numbers are identical under delta encoding — wire format only.)
- Render loop renders every frame even when paused or idle; no
  render-on-demand, no visibility pause (rAF stops when hidden, but
  there is no idle-frame reduction), no adaptive quality / low-power
  detection, no Performance-mode toggle. DPR cap of 2 exists.
- 868k triangles at the opening view, 32 draw calls (instancing/merging
  already good). FPS numbers in this environment are SwiftShader-bound
  and must be re-measured on a real mid-range Android before/after any
  Phase 4 work.
- Cold-start messaging: a failed `/api/meta` shows "Could not reach the
  simulation server." — plain, but it does not say the server may be
  waking up or what to do. Loading pill shows "…" with no progress.

### Console errors
None on any tested page/viewport (17 loads). Desktop 1440 control also
clean.

### Honesty cues (ground rule 2) — currently failing
- **No demonstration/priors badge exists on the sim page at any size.**
  The page body contains neither "demonstration" nor "prior" outside
  the hidden lab panel's "modified priors" badge (visible only after a
  local lab override). Confirmed by grep and by the parallel audit.
- **Illustrative layers are unlabelled in the UI.** Trees (all
  illustrative — OSM maps none) and SRTM contours carry no on-screen
  distinction; the wording exists only in `layers.meta.json` and the
  docs. The prompt requires this visible on small screens, linked to
  the explanation page. Neither docs nor sim pages link the sim's
  data/illustrative distinction from the map itself.

### Information architecture today (for Phase 2 design)
- ≤900 px: single stacked scroll — header, stage, dock, sidebar
  (cases → legend → charts → lab). Nothing is sticky; play/pause is one
  screenful down in landscape and reachable-but-scrolling in portrait.
- The "speed" control is camera speed; playback speed does not exist.
  The prompt wants speed always visible on the map — whether that means
  promoting a real playback-speed control is an author decision.
- Charts (`.chart svg`, 260×64 viewBox) scale to container width and
  survive at 320 px, but axis/key text is 9.5–10 px.
- Lab inputs at 390 px measured: **12 px font, 30 px tall, `type=number`,
  no `inputmode`** — guaranteed iOS focus zoom and under every target
  in the prompt. Apply/Priors buttons are full-width flex (good).

## Already good — do not regress
- No page-level horizontal overflow at any tested size; docs long-string
  wrapping works (references page).
- Canvas CSS size fixed for DPR 2 (`bde5c52`); canvas receives touches
  correctly for orbit/pinch; page-scroll conflicts on the canvas itself
  are absent.
- Skip link first in DOM, ARIA names on controls, keyboard camera
  (arrows/WASD/Q/E + presets), `prefers-reduced-motion` honoured,
  colour-blind-safe Okabe–Ito profile colours with non-colour cues
  (names, silhouettes, props).
- Docs pages: Lighthouse mobile 100/100, inner scrollers for tables/
  code/figures, horizontal thumb nav.
- 86 pytest green; model untouched by all responsive work so far.

## Proposed decisions for the author (Checkpoint 0)
1. **Structural split first?** `index.html` is 121 KB / ~2,600 lines of
   CSS+markup+JS (docs CSS already lives in `build_docs.py`). Phase 1
   can either split into `static/css` + `static/js` modules as its own
   behaviour-identical commit (prompt's option a), or keep one file and
   absorb the risk. Recommendation: split — the bottom sheet and touch
   work will touch most of the file anyway.
2. **Bottom sheet as the Phase 2 target**, with an interim sticky
   transport bar? Or go straight to the sheet (peek/half/full) on
   ≤900 px and a slim dock on the stage in landscape?
3. **Snapshot payload:** revisit delta-encoded paths (all on reset,
   changed-only after) purely as a wire/perf change? Numbers identical;
   earlier kept full-every-snapshot for simplicity. On mobile data this
   is the largest single saving available.
4. **Playback speed:** add a real sim-speed control (ticks/sec) and
   demote/rename the camera-speed control? The prompt's "speed always
   visible" implies playback speed.
5. **Playwright `dev` extra** for Phase 7 (no automated browser tests
   exist today; audits above are ad-hoc CDP scripts in TEMP).
6. Fold the 32 contrast failures into Phase 1 design tokens
   (darken `--muted`/`--faint` small-text usages; verify AA at small
   sizes in day and night).

## Not verified here (needs real device or author)
- Real-device FPS and frame pacing (GPU) on mid-range Android.
- iOS Safari: input zoom behaviour, `dvh` URL-bar behaviour, pinch
  gesture conflicts, safe-area/notch rendering.
- Live Vercel compression/caching of `three.min.js` and geojson
  (CLI login expired on this machine; dashboard redeploy is the live
  check, as before).
- Pull-to-refresh / back-swipe interference in real mobile browsers
  (canvas is `touch-action: none`; page-level behaviour outside the
  canvas is default).
