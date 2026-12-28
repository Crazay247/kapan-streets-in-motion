# Instruction set — Kapan Agents Based Modelling

*Created 2026-12-28. Revised 2026-12-28 (consolidates the UI, stability, touch, QoL and private-archive passes).*

This is the working instruction set for the Kapan pedestrian ABM repository: what has been built, the conventions every new pass must preserve, and the checks that close a pass. It is written for a human collaborator or an agent resuming work; the evidence behind each rule lives in the linked audit notes under `notes/`.

## Contents

- [Quick start](#quick-start)
- [1. Public simulation UI](#1-public-simulation-ui)
- [2. Stability and network](#2-stability-and-network)
- [3. Touch, motion and keyboard](#3-touch-motion-and-keyboard)
- [4. Quality-of-life and onboarding](#4-quality-of-life-and-onboarding)
- [5. Private archive `/admin`](#5-private-archive-admin)
- [6. Guardrails and worktree discipline](#6-guardrails-and-worktree-discipline)
- [7. Evidence index](#7-evidence-index)
- [8. Open items and recovery](#8-open-items-and-recovery)

## Quick start

The repository holds a Mesa/NetworkX pedestrian model, a FastAPI server, a Three.js public viewer deployed to `ai-ioe.vercel.app` (frontend) and Render (API), and a login-protected private thesis archive at `/admin` on Render.

| Gate | Command or check |
|---|---|
| Test suite | `.venv\Scripts\python.exe -m pytest -q` (or `uv run --extra web --extra dev pytest -q`) |
| Local server | `.venv\Scripts\python.exe -m uvicorn website.server:app --port 8017` → `http://127.0.0.1:8017` |
| Browser checks | Headless Edge with touch emulation; verify 1440×900 and 390×844 (plus 320×568 and a short landscape for layout work) |
| Asset versioning | Bump `?v=qaNN` on `sim.css`/`sim.js` in `website/static/index.html` on every public viewer change |
| Service worker | Bump `CACHE` in `website/static/sw.js` when the shell list changes (network-first keeps online loads fresh) |
| Deployment | Push to `main`: Vercel auto-deploys the frontend, Render deploys the API |

Treat the earlier audits as the baseline record; do not re-derive their numbers. Start with [`notes/mobile_audit.md`](notes/mobile_audit.md), [`notes/audit_2026-12-15.md`](notes/audit_2026-12-15.md) and [`notes/audit_2026-12-17_scientific.md`](notes/audit_2026-12-17_scientific.md).

## 1. Public simulation UI

Keep the academic-paper palette: warm paper `#f1efea`, panel `#fbfaf7`, ink `#1a1916`, teal interface accent `#0f6b63`, blue-grey secondary `#68818a`. Data colours (the six Okabe–Ito agent tones, arrived green, stranded amber) and the brick study boundary `#b3402a` are separate semantics and must stay unchanged.

- **Header:** wordmark + Documentation pill + clock only. The "Demonstration model: priors, not measured behaviour" badge was removed from the header; honesty lives in the sidebar data note ("Behaviour: expert priors, not measured."), the SIMULATED chip and the analysis footer.
- **Simulation | Analysis switch:** on phones a centred, translucent glass pill under the header; desktop keeps the right-aligned pill in the bar.
- **Phone dock:** one line at *every* phone width (`flex-wrap: nowrap`). Play · Day/Night/Quake/Cut · speed · More. The case strip shrinks and scrolls horizontally rather than wrapping; every chip keeps a 44 px tap target.
- **Busiest lanes table:** ranked lanes are named `Lane 1 … Lane 10`, with the full junction pair in the row's `title` tooltip. On phones each lane becomes a card row (name, then width / walkers / density / betweenness with micro labels) so no horizontal scroll is needed at 320 or 390 px. Desktop keeps a normal table. The `.anTableScroll` wrapper has no `overflow-x:auto`.
- **2D map lane labels:** the ten busiest lanes are traced as whole segments in quiet teal (`rgba(15,107,99,.7)`) and numbered at their clearest point by `flatBusiestLanes(10)` / `flatLanePoint(pts, f)`; numbers match the Analysis table. No dot badges.
- **Mini map:** can be hidden with its own × (`#miniClose`), remembered in `localStorage["kapanMiniMap"]`, restored from Layers ("Mini map"; More → "Satellite view" on phones). On every screen, including phones, the inset shows the 3D Earth via Cesium (`miniWantsCesium()` has no width gate); one viewer is moved between the inset and the split pane, never duplicated.
- **Failure strip:** styled by `.failureStrip`, positioned above the dock and any open menu (`--dockH + --menuH + 26px`), and 78 px higher in `body.offlineMode` so it clears the offline bar. It must never overlap `#playBtn` or `.dock` at any viewport.

## 2. Stability and network

Built and verified in [`notes/audit_2026-12-19_stability.md`](notes/audit_2026-12-19_stability.md) and its follow-ups.

- **Boot wake:** `pingHealth()` (3.5 s timeout, 404 counts as "host up") runs before `/api/meta`; the "Waking the simulation server…" message follows that real signal. Boot retries at 4/8/12 s, never a tight poll, and skips retries when offline.
- **Restored run:** every step/export request carries the full run identity (scenario, seed, trips, minute, closure events). `_State.restored` is set only when `state.model is None` at sync time, returned once as `"restored": true`, and shown as a 10 s notice. A case switch (different seed) must never claim a restore.
- **Capacity:** `trips` is capped 1..3600 in the request models (measured 13.5 MB per 1,200-trip model; 53.1 MB at 3,600). Validation errors return one readable 400 sentence; `MemoryError` returns 503 with "out of memory for this run". The 400/503 land in the visible failure strip, never the "waking" copy.
- **Render loop:** GL drawing is on demand (camera motion, playing, interpolation, recent snapshot, forced frames); the step timer clears on pause and skips while `document.hidden`. Cesium uses `requestRenderMode = true` with `maximumLevel: 19`. `webglcontextlost/restored` and the `tick()` try/catch → `reportFailure` are required.
- **Resize:** `resizeGL` draws on the first event and settles once 120 ms after the last; it never rebuilds scene geometry.
- **Timeouts:** `api()` aborts at 90 s with a readable message. Console-only catches for step, export, analysis, lane toggle and case runs must go through `reportFailure()`.
- **Service worker:** `/api/` is *never* cached; online requests are network-first. Bump `CACHE` in `website/static/sw.js` in the same deploy as a shell change, and keep the `controllerchange` → "A new version … Refresh" prompt.

## 3. Touch, motion and keyboard

From [`notes/audit_2026-12-19_touch_ux.md`](notes/audit_2026-12-19_touch_ux.md) and its follow-ups.

- **Tap highlight:** baseline `-webkit-tap-highlight-color: transparent` and `touch-action: manipulation` on `a, button, [role="button"], input, select, summary, .tog` - never on `*`; map canvases and the sheet handle keep `touch-action: none`.
- **Pressed state:** every control has deliberate feedback (`.case:active`, `.transport button:active` scale .97, and the extended `:active` block). Because touch does not reliably fire `:active` in Chromium, `pointerdown` adds `.pressed` (same scale, existing 0.12 s transition), cleared on `pointerup`, `pointercancel` **and** `pointerleave`. The listener only adds/removes a class - it must never dispatch a second action.
- **Hover:** only layout-shifting hovers are wrapped in `@media (hover:hover) and (pointer:fine)` (currently `.case:hover`). Colour-only hovers stay.
- **Scroll:** `overscroll-behavior: contain` on every scrollable panel (`aside`, `.chartsPane`, `#togglesGroup`, `#moreMenu`, `.agentMenuList`, `.agentMenuBody`, `#sidebarBody`), x-axis contain on `.analysisNav`.
- **Reduced motion:** the global `prefers-reduced-motion` rule zeroes animations and transitions; the pressed scale stays as an instant state.
- **Keyboard:** skip link first, no focus traps, every control reachable (play/pause, cases, day/night shortcuts, layer toggles, export, view tabs, agent rows, `#lab` via L/`#lab`).

## 4. Quality-of-life and onboarding

From [`notes/audit_2026-12-19_qol.md`](notes/audit_2026-12-19_qol.md) and its follow-ups.

- **Idle warning:** any answered API call refreshes `lastServerAt`; `checkIdle()` warns at 25 idle minutes that the run will be freed after 30, with a "Keep my run" ping. That ping refreshes the LRU normally (no absolute age cap, but `MAX_SESSIONS=4` bounds it) - do not change eviction logic.
- **Export guards:** say what would enable export ("run the simulation first", "let the walkers move first").
- **First-visit card:** one-time, dismissible card (remembered via `kapanIntroSeen`) opening "This is a live simulation, not a recording." with the priors framing. It is `pointer-events:none` except its 44 px button, so it never blocks the map.
- **localStorage:** all 17 accesses are wrapped in try/catch; private mode must boot, run, toggle and show zero uncaught errors (only cross-reload persistence is lost).

## 5. Private archive `/admin`

The private research workspace lives on Render behind a single-user login and is fail-closed: nothing exists unless `THESIS_ADMIN_PASSWORD_HASH` and a storage backend (R2 credentials or `THESIS_ARCHIVE_DIR`) are set. See [`notes/impl_private_admin.md`](notes/impl_private_admin.md).

- **Section order, fixed:** Dashboard → Literature → Case Studies → Simulation → Analysis. **Case Studies sits directly below Literature.** Each of the four sections is backed by a collection of the same name, auto-created on first load; Dashboard is the overview card plus all other collections.
- **Frontend speaks only to the library API:** `/admin/api/library`, `/admin/api/collections`, `/admin/api/upload?collection=<id>&name=<name>`, `/admin/api/items/<id>` (+ `/delete`, `/file`), `/admin/api/session`, `/admin/api/login`, `/admin/api/logout`. Non-GET requests require the `X-Thesis-Admin: 1` CSRF header. The old file-manager endpoints (`/admin/api/files`, `mkdir`, `view`, `download`, `toggle`) no longer exist - calling them is what produced "Not Found".
- **Capabilities:** dashboard with counts/sizes/latest dates and storage line; section views with upload (button + drop), view/download, edit (title, description, tags, collection, pinned) and delete; new collections; auth.
- **Design language:** Zone 7-style formal dashboard with self-hosted League Spartan, icon-led categorisation, cached WebP thumbnails in the figures gallery and full images in the lightbox. Keep the private panel out of the public site and out of `robots.txt` indexing (`noindex, nofollow`).

## 6. Guardrails and worktree discipline

These guardrails were set explicitly by the author and must hold in every future pass:

1. Do not change `src/kapan_abm/` model logic, route-choice cost functions or profile priors unless the task is explicitly model work.
2. Do not touch `/api/rhino-geometry`; it is a separate workstream.
3. Do not change CORS config or session-eviction logic; both are already correct.
4. Never cache `/api/` routes in the service worker; a stale run shown as live would misrepresent the thesis.
5. No changelog/what's-new system and no new backend state for frontend-only QoL features.
6. This machine has run several agents in one shared worktree. Stage **only** the hunks belonging to the current task (filter patches or `git apply --cached` on your blob), check `git diff --cached --stat` before committing, and never sweep another session's edits into a commit.
7. Leave `website/static/data/buildings.geojson.bak` alone unless asked to delete it; regenerated data CSVs and docs assets are shared-tree artifacts.

## 7. Evidence index

| Record | Covers |
|---|---|
| [`notes/mobile_audit.md`](notes/mobile_audit.md) | Phase 0 mobile baseline (Lighthouse 38, slow-4G 7.1 s / 934 KB) and viewport matrix |
| [`notes/audit_2026-12-15.md`](notes/audit_2026-12-15.md) | Read-only baseline audit, real network counts, doc/code drift |
| [`notes/audit_2026-12-17_scientific.md`](notes/audit_2026-12-17_scientific.md) | Scientific credibility, priors register, readiness level 3 |
| [`notes/audit_2026-12-19_stability.md`](notes/audit_2026-12-19_stability.md) | Cold starts, sessions/capacity, render loop, network resilience, Lighthouse 51/100, live-demo runbook |
| [`notes/audit_2026-12-19_touch_ux.md`](notes/audit_2026-12-19_touch_ux.md) | Tap highlight, pressed states, hover wrap, z-index/overlap matrix, overscroll |
| [`notes/audit_2026-12-19_qol.md`](notes/audit_2026-12-19_qol.md) | SW update prompt, idle warning, private mode, export guards, onboarding, reduced motion, keyboard |
| [`notes/impl_private_admin.md`](notes/impl_private_admin.md) | Private archive auth, storage, API, operations |

## 8. Open items and recovery

As of 2026-12-28, the full suite has one red test: `tests/test_mobile_playwright.py::test_satellite_split_pane_closes_by_tap` times out on tapping `#miniExpand` after collapsing the phone satellite pane to the inset (the hit-target itself is `#miniExpand`; likely the Cesium-backed inset's touch handling in headless emulation - verify on a real phone before changing the inset). The two earlier quake/blockage failures were resolved by later model commits.

Live demo recovery, given this specific stack:

| Failure | Recovery action |
|---|---|
| Cold Render wake | Wait; the page retries itself (4/8/12 s) with a real `/health`-driven message - do not reload |
| Session evicted under load | None needed; the run rebuilds from its identity with a "restored" note |
| WebGL context loss | Wait for the browser to restore it, or press R / reload |
| Flaky wifi | Retry the action; the run identity makes a retry idempotent |
