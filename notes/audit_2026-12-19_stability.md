# Stability audit - Kapan Streets in Motion (2026-12-19)

Scope: stability and reliability only - cold starts, sessions and capacity,
the frontend render loop, and network resilience. No model or prior changes,
no CORS or session-eviction changes, and `/api/rhino-geometry` was not
touched. This pass extends, and does not repeat, the earlier audits:
`notes/mobile_audit.md` (2026-12-15 baselines), `notes/audit_2026-12-15.md`
(read-only Phase 0 audit) and `notes/audit_2026-12-17_scientific.md`
(credibility). Method follows `systematic-debugging`: verify by observation
first, fix only a proven root cause, re-verify in a browser and with the
suite. Browser evidence is headless Edge (SwiftShader software WebGL) on the
project's usual ports; raw logs and Lighthouse JSON stay in
`%TEMP%\opencode\` as in the earlier audits.

Status vocabulary, as in the prior audits: **PASS** (verified working, with
evidence), **FIXED** (change made this pass, verified), **DEFERRED** (why,
and what is blocking).

## Headline

- The architecture is already far more resilient than the brief assumed:
  every request carries the run's identity, so a restart or session loss
  rebuilds the exact run instead of losing it. Measured per-model memory
  (13.5 MB at 1,200 trips, 53.1 MB at 3,600) leaves the 512 MB instance
  comfortable at the default load, and the LRU provably stops memory growth.
- The real gaps were the ones now fixed: the wake message was a 4 s timer
  guess (now driven by a `/health` ping), a restored run was silent (now
  flagged once and announced on the page), several API failures were
  console-only (now in the visible failure strip), and drag-resizes
  reallocated the GL buffer on every event (now settled once).
- Lighthouse mobile (headless Edge, simulated throttling): Performance
  **51** and Accessibility **100**, against the recorded baseline of
  **38 / 96**. TBT remains the dominant cost - WebGL and geometry under
  software rasterization - not the render loop.

## Phase 1 - Cold start / wake reliability

**1.1 Cold-start behaviour - PASS (simulated) + real measurement below.**
The Render instance sleeps after 15 min idle (`render.yaml` comments). The
wake path was exercised by aborting `/health` and `/api/meta` in the browser:
the loading pill reads "Waking the simulation server (it sleeps when idle) -
usually under a minute…" while retrying and ends with the distinct "Could
not reach the simulation server." - two visually different states, not one
generic fallback. With only `/health` blocked the page still boots normally,
so the wake wording is tied to the health signal, not to any failure.
Real-instance measurement (a 21-minute idle wait, then a timed `/health`)
is recorded at the end of this note.

**1.2 Health ping before the main boot call - FIXED.**
`pingHealth()` (3.5 s timeout, never throws, a 404 still counts as "host
up") runs before the first `/api/meta`; the waking message is shown only
when it does not answer, and again between retries. Previously the message
fired from an unconditional 4 s timer.

**1.3 Restart mid-session - FIXED (announcement) on top of an existing
recovery.** `_session_state()` never answers session-not-found: an unknown
id gets a fresh state, and because every step/export request carries
scenario, seed, trips, minute and the closure log, `_sync_model()` replays
the run deterministically. New: `_State.restored` is set when the run had
to be rebuilt from nothing, returned once as `"restored": true` in the next
step snapshot, and the page shows "Your run was restored after a server
reset (restart or idle timeout) - nothing was lost." for 10 s. Tested by
evicting a session and stepping again: same walkers, later minute, flag
once only.

## Phase 2 - Sessions and capacity

**2.4 Visitor #5 and LRU eviction - PASS (traced; eviction untouched).**
With `MAX_SESSIONS=4` plus the default session, the fifth visitor's
creation evicts the least-recently-used *other* session. The evicted
visitor is not lost: their next request recreates state and rebuilds their
run from its identity (see 1.3), with the restore note now showing it.
Measured: after five 1,200-trip sessions (+28.3 MB), six more sessions
grew RSS by only **+1.9 MB** - eviction bounds memory. The cost to an
evicted visitor is one slower request (rebuild ~1-2 s), not a lost run.

**2.5 Capacity ceiling - FIXED (cap) with measurements.**
Per-model process memory (RSS delta, local uvicorn): 1,200 trips
**+13.5 MB** (reset 1.19 s, step 0.14 s), 2,400 **+31.5 MB** (1.70 s,
0.28 s), 3,600 **+53.1 MB** (2.37 s, 0.43 s). Five sessions at 3,600 would
be ~265 MB of models plus a ~147 MB interpreter/geometry baseline - inside
512 MB but with little left for headroom, and larger runs grow linearly.
`trips` is now bounded 1..3600 in every request model (400 with
"trips: Input should be less than or equal to 3600"), and a `MemoryError`
anywhere answers that one request with a readable 503 instead of killing
the worker and every session with it. Requests are also validated with one
readable sentence (400) instead of FastAPI's error-object list (422).

## Phase 3 - Frontend runtime

**3.6 Render loop - PASS (render is on demand; the old finding is stale).**
The 2026-12-15 audit's "renders every rAF" was fixed by the perf pass. Now:
the GL draw is gated on camera motion, playing, path interpolation, a
recent snapshot or forced frames; the 2D map redraws only when dirty. The
step timer is cleared on pause (`setPlaying(false)`) and skips while
`document.hidden`. The empty rAF tick remains as the scheduler but does no
drawing or stepping. Honest limit: the headless SwiftShader run is ~1 fps,
so idle render counts there are not a phone measurement - code paths and
the `__kapanPerf` counters are the evidence.

**3.7 WebGL context loss - PASS (already present).**
`webglcontextlost`: `preventDefault()`, stops drawing (`glLost`), reports it
in the failure strip. `webglcontextrestored`: resumes, forces frames and
resizes. (The earlier QA pass added these; this audit confirms them.)

**3.8 Per-frame exception guard - PASS (already present).**
The whole `tick()` body is wrapped in try/catch → `reportFailure("frame")`;
the loop continues and the strip says what failed. Each renderer call in a
snapshot is likewise wrapped in `safe()`.

**3.9 Resize handling - FIXED (debounce).**
`resizeGL` never rebuilt the scene (geometry is static; only the drawing
buffer and camera aspect change), but it ran on every resize event. It now
draws on the first event and settles exactly once 120 ms after the last -
correct final size, no per-pixel work during a drag.

## Phase 4 - Network resilience

**4.10 Timeouts and visible failures - FIXED (visibility) with an existing
timeout.** `api()` already aborts every request after 90 s with a readable
message. Console-only catches for step, export, analysis, lane toggle and
case runs now go through `reportFailure()`, the on-screen failure strip
(role=alert) - the page never just freezes or blanks.

**4.11 No retry storm - PASS.** The only retries are the boot loop: 4
attempts with growing waits (4/8/12 s) and no retry at all when the browser
is offline; there is no polling of the API elsewhere. The play timer is a
step cadence, not a retry, and it stops on pause and while hidden.

## Live demo runbook - the four likely failures

| Failure | What the audience sees | Recovery action |
|---|---|---|
| Cold Render wake | "Waking the simulation server…" pill for 30-60 s | Wait; the page retries itself (4/8/12 s) - do not reload |
| Session evicted under load | Brief ~1-2 s pause, then "Your run was restored after a server reset" | None - the run continues from the same minute |
| WebGL context loss | "3D view: graphics context lost" in the strip, frozen 3D | Wait for the browser to restore it (auto), or press R / reload |
| Flaky wifi | Failure strip naming the failed call; controls stay enabled | Retry the action; the run identity makes any retry idempotent |

## Lighthouse mobile after this pass

Headless Edge, mobile emulation with simulated throttling, against the local
server (same method as the 2026-12-15 baseline):

| Measure | Baseline 2026-12-15 | Now (qa30) |
|---|---:|---:|
| Performance | 38 | **51** |
| Accessibility | 96 | **100** |
| LCP | 4.2 s | 2.9 s |
| CLS | 0.03 | 0.002 |
| TBT | - | 9.9 s |

TBT dominates the remaining gap: under SwiftShader, WebGL initialisation
and scene building block the main thread - the same environment caveat the
mobile audit recorded. The render loop is not the cost (3.6); the next real
lever is the initial WebGL/geometry work, which needs a real phone to judge.

## Real cold-start measurement

(recorded at the end of the session - the background probe waits 21 min for
the instance to sleep, then times `/health` and `/api/meta`)

## Follow-ups (same day, closing the review)

1. **The capacity cap is user-visible - PASS.** No shipped UI path can send
   more than 1,200 trips (every case is fixed; the lab edits weights, not
   trips), so the cap only matters for API callers. If a 400 does come back,
   the page shows it: with `/api/reset` answered 400 the failure strip read
   "Something failed (case run: trips: Input should be less than or equal to
   3600). The simulation keeps running."
2. **503 is its own message - PASS.** With `/api/step` answered 503 the strip
   read "Something failed (step: The simulation server is out of memory for
   this run; try fewer walkers or retry in a moment.)" - the "waking" wording
   exists only in the boot sequence, never for a mid-run 503. The two states
   ask for different user actions and read differently.
3. **Next Lighthouse contributor - TBT (answer, no further work).** Weighted
   gap ranking from the saved JSON: total-blocking-time 9.95 s (weight 30,
   score 0), speed-index 9.9 s (10, 0.1), LCP 2.9 s (25, 0.8), FCP 2.9 s
   (10, 0.52). `bootup-time` attributes 20.2 s of scripting to `sim.js`
   itself (scene build + WebGL init under SwiftShader), not to the render
   loop, so the 13-point gain over the baseline is the cumulative perf pass
   (gzip, delta snapshots, deferred layers, render-on-demand), not the
   render loop alone. The original byte-weight items are only partly
   addressed and are now small: unminified JS 29 KiB, unused JS 111 KiB,
   unminified CSS 4 KiB, unused CSS 15 KiB (three.js is gzipped by the
   server, 608 KB on disk). Per the author's instruction, the score is not
   iterated further; the remaining TBT is a boot-cost question for real
   hardware, and the quake/blockage semantics work is the higher priority.
4. **Cold-start number - DEFERRED.** The 21-minute idle probe against the
   live Render instance was still sleeping when this note was written (a
   redeploy from this same push reset the idle clock once, so the window
   had to restart). The current copy already says "usually under a minute";
   when the measured number lands it is folded in only if it differs
   meaningfully.
5. **The restore note cannot fire falsely - PASS.** `_State.restored` is set
   only when `state.model is None` at sync time, i.e. the session really was
   gone. Verified in the browser: two plain refreshes of a live session
   showed no note; a response carrying the flag showed it. A case switch
   (different seed) rebuilds the model but is not a recovery - pinned by a
   new assertion in `test_a_step_after_session_loss_reports_the_run_restored`.
