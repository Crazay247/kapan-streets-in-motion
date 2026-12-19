# Touch/UX polish audit - Kapan Streets in Motion (2026-12-19)

Scope: visual and interaction correctness only, extending
`notes/audit_2026-12-19_stability.md` and the recorded baselines in
`notes/mobile_audit.md`. No model, server or security changes (`server.py`
and `src/kapan_abm/` untouched in this pass).

Method: headless Edge with Chromium touch emulation (CDP touch events,
`hasTouch`, `isMobile`) - the same device-equivalent used by every earlier
audit. No physical phone exists in this environment; that caveat stands
exactly as `mobile_audit.md` states it. Raw probe scripts and screenshots
live in `%TEMP%\opencode\` (`probe_touch*.py`, `touch-*.png`).

## Phase 1 - Tap highlight and touch-action

**1.1 Baseline - FIXED.** No `-webkit-tap-highlight-color` rule existed.
Added one baseline (not on `*`): `a,button,[role="button"],input,select,
summary,.tog` get `-webkit-tap-highlight-color:transparent` and
`touch-action:manipulation`. Measured before/after on `#playBtn` in the same
page (rule removed via CSSOM for the "before"): default
`rgba(51, 181, 229, 0.4)` (Chromium's blue flash) -> `rgba(0, 0, 0, 0)`.

**1.2 Pressed states - FIXED (CSS + one scripted addition).** The only
`:active` rules before this pass: `.case:active` (scale .985),
`.transport button:active` (scale .97), `#moreMenu > button/.tog:active`
(scale .97), and the two canvas cursors. Every other control relied on the
OS flash alone. Added the same .97 pattern (no new pattern invented) for:
`.stagebar button`, `.tog`, `.speed button`, `.modeGroup button`,
`.analysisNav button`, `.viewTabs button`, `header .docsLink`,
`header .panelToggle`, `.agent`, `.useLegend .uKey`, `.mlRows button`,
`.chartExport`, `#anExport`, `#runDone button`, `#agentPanelClose`,
`#agentMenuClose`, `.labActions button`, `.miniClose`, `.miniExpand`,
`#satSourceBtn`, `#satKeyBtn`, `#satMiniBtn`, `#layersBtn`, `#moreBtn`,
`#exportBtn`, `.sheetHandle`.
Flagged as needing JS: measured in Chromium, a held touch never fires
`:active` on these controls (720 ms CDP touch hold on `#moreBtn`, six
samples - none). A `pointerdown` listener now applies a `.pressed` class
(the same scale .97, with the existing 0.12 s transform transition) while a
touch is down, cleared on `pointerup`/`pointercancel`. Verified: the class
is present during the hold and `.pressed => scale(0.97)` is the only
matching transform rule; the interpolated matrix could not be sampled
reliably in the headless SwiftShader run, so the rendered press itself
needs a real-device glance.

**1.3 touch-action - FIXED.** `manipulation` on all controls (the baseline
above) removes the 300 ms double-tap delay and double-tap zoom on buttons,
toggles and menu items; the map surfaces keep their deliberate
`touch-action:none` (`#gl canvas`, `#flat2d`, phone `#stage`, `.sheetHandle`
- verified unchanged).

## Phase 2 - Sticky hover on touch

**2.1 Hover audit - FIXED (one rule wrapped).** Every `:hover` rule in
`sim.css` was read. Exactly one changes layout/position: `.case:hover`
(`transform:translateY(-1px)`, plus background/shadow). It is now inside
`@media (hover:hover) and (pointer:fine)`. All other hovers change only
colour, border or shadow and were left as-is per the brief.
Verified: in the touch context `(hover: hover)` is false and a tapped case
reads `transform: none` after release (no stuck lift); on desktop the same
media query is true, so hovering is unchanged there.

## Phase 3 - Overlap / stacking

**3.1 z-index audit - PASS with one FIXED collision.** Stack order found:
stage overlays 6 (stagebar, north arrow, scale bar, mini map, legends,
run-done) < dock 25 = viewTabs 24 < phone header 30 < popovers 40 <
skip link / failure strip / restored note 60 < offline bar 70 < agent dialog
backdrop 80 < chart toast 420. The one real collision: the failure strip sat
at the bottom edge, which on phones is exactly where the dock (and an open
More menu) lives. It is now positioned by a class:
`bottom: calc(var(--dockH) + var(--menuH) + 26px)` - above the dock and any
open menu on every layout, 14 px from the edge on desktop where the dock is
at the top. Measured during the fix: with a 14 px offset the short-landscape
dock overlapped the strip by 2 px; at 26 px it is clear.

**3.2 Viewport matrix - PASS.** Measured rect intersections at 320x568,
360x740, 390x844, 740x360 and 1440x900 with the More menu open, the sheet at
half (where it exists), an active failure strip and the restored note on
screen: `failure strip vs play`, `vs dock`, `vs More menu`,
`sheet handle vs header`, `vs viewTabs`, `restored note vs viewTabs`,
`More menu vs dock` - all clear, and at 1440 `mini map vs stagebar`,
`vs scale bar` and `failure strip vs mini map` are clear too. Screenshots:
`touch-320.png`, `touch-360.png`, `touch-390.png`, `touch-land740.png`,
`touch-1440.png`.

**3.3 Failure strip vs pause/restart - PASS (explicitly confirmed).** The
strip never intersects `#playBtn` or `.dock` at any of the five sizes
(rect test above), so a stuck simulation can always be paused/restarted
while the error is readable. It is also never covered by the popovers
(z 60 > 40) and only a deliberate modal (agent dialog, z 80) sits above it.

## Phase 4 - Double-tap and scroll bounce

**4.1 Double-tap zoom - PASS via 1.3.** Every button/toggle/menu item
(including the sheet handle and the viewTabs/agentMenu tab groups) is
`touch-action:manipulation`, so iOS/Android double-tap zoom cannot fire on
them; the map keeps `none`. The handle already had `none` for dragging.

**4.2 Overscroll - FIXED.** `overscroll-behavior:contain` added to every
scrollable panel (`aside`, `.chartsPane`, `#togglesGroup`, `#moreMenu`,
`.agentMenuList`, `.agentMenuBody`, `#sidebarBody`) and `contain` on the x
axis of `.analysisNav`; the page itself already had
`overscroll-behavior:none` in the phone layout. Verified computed on a
phone viewport: `aside` and `#moreMenu` report `contain`.

## Deliverable status

1. Tap-highlight before/after: computed values above (blue flash ->
   transparent), with the replacement pressed state on desktop verified as
   `matrix(0.97, ...)` while held. No physical phone was available - the
   touch evidence is Chromium touch emulation, as in every prior audit.
2. Hover rules wrapped in `(hover: hover) and (pointer: fine)`: one,
   `.case:hover`; before/after on the touch context measured (no stuck
   transform after a tap).
3. Screenshot matrix at the five viewport sizes - no overlap regressions.
4. Failure strip and open panels/sheet coexist without collision
   (measured, not assumed).

## Follow-ups (same day, closing the review)

1. **`.pressed` clearing - PASS after one addition.** It was cleared on
   `pointerup` and `pointercancel`; `pointerleave` is now handled too (a
   finger sliding off a control while held ends its press). Measured with a
   CDP touch hold: the class is present while held (`held: ["perfToggle"]`)
   and gone after release; Chromium's touch pointers use implicit pointer
   capture, so `pointerleave` only fires at release in that flow - the
   up/cancel handlers are what guarantee no stuck state, and the extra
   `pointerleave` listener covers the non-captured cases.
2. **No double-fire - PASS.** The listener only adds/removes a class; it
   dispatches nothing. Event log for one touch on a control:
   `pointerdown -> pointerup -> click` - exactly one click (one
   `change` per checkbox click, verified with a counter). The pressed look
   is feedback, not a second trigger.
3. **Stack above the strip - checked, one gap closed.** Elements at or
   above z 60 in the shipped CSS/JS: skip link (60, top-left, only while
   focused), restored note (60, top), offline bar (70), agent dialog
   backdrop (80), chart toast (420). There is no confirm dialog (no
   `confirm()` in the page; the agent dialog is the only modal, and it is
   above the strip by design). The one collision the check found: the
   offline bar (70) is bottom-anchored like the strip and would cover it -
   fixed with `body.offlineMode .failureStrip{bottom: ... + 78px}`, so both
   stay readable in offline mode.
