"""Mobile/responsive browser tests (Playwright).

Runs the real site at phone/tablet/desktop viewports and asserts the
Phase 0-7 outcomes: no horizontal overflow, >=44px touch targets on touch
viewports, tappable transport, bottom-sheet behaviour, canvas touch
gestures, docs menu. Skips cleanly when Playwright or a browser is
unavailable (the CSS/JS marker tests in test_build_docs.py still cover
the static side). Desktop at 1440 keeps its dense mouse-oriented UI by
design, so the 44px assertion runs on touch viewports only.
"""

from __future__ import annotations

import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

playwright = pytest.importorskip("playwright.sync_api")

REPO_ROOT = Path(__file__).resolve().parents[1]
PORT = 8199
BASE = f"http://127.0.0.1:{PORT}"

VIEWPORTS = {
    "phone390": {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2},
    "small320": {"viewport": {"width": 320, "height": 568}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2},
    "tablet768": {"viewport": {"width": 768, "height": 1024}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2},
    "landscape844": {"viewport": {"width": 844, "height": 390}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2},
    "desktop1440": {"viewport": {"width": 1440, "height": 900}, "is_mobile": False, "has_touch": False, "device_scale_factor": 1},
}


@pytest.fixture(scope="module")
def server_url():
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "website.server:app", "--port", str(PORT)],
        cwd=REPO_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(BASE + "/api/meta", timeout=5) as res:
                    if res.status == 200:
                        break
            except Exception:
                time.sleep(0.5)
        else:
            pytest.skip("uvicorn test server did not come up")
        yield BASE
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    with sync_playwright() as pw:
        kwargs = {"args": ["--enable-unsafe-swiftshader", "--use-angle=swiftshader", "--no-first-run"]}
        if edge.is_file():
            kwargs["executable_path"] = str(edge)
        try:
            browser = pw.chromium.launch(**kwargs)
        except Exception as exc:  # no usable browser in this environment
            pytest.skip(f"playwright browser unavailable: {exc}")
        yield browser
        browser.close()


def make_page(browser, viewport_name):
    context = browser.new_context(**VIEWPORTS[viewport_name])
    page = context.new_page()
    page.set_default_timeout(30000)
    return context, page


def load_sim(page, base):
    page.goto(base + "/kapan", wait_until="domcontentloaded")
    page.wait_for_function("agentList.length > 0 && playing === true", timeout=60000)


def test_no_horizontal_overflow(browser, server_url):
    for name in ("small320", "phone390", "tablet768", "landscape844", "desktop1440"):
        context, page = make_page(browser, name)
        try:
            load_sim(page, server_url)
            dims = page.evaluate(
                "({sw: document.documentElement.scrollWidth, iw: window.innerWidth})"
            )
            assert dims["sw"] <= dims["iw"] + 1, (name, dims)
            page.goto(server_url + "/docs/results/", wait_until="domcontentloaded")
            page.wait_for_selector("#docsNavToggle", state="attached", timeout=15000)
            dims = page.evaluate(
                "({sw: document.documentElement.scrollWidth, iw: window.innerWidth})"
            )
            assert dims["sw"] <= dims["iw"] + 1, (name + " docs", dims)
        finally:
            context.close()


def test_tap_targets_at_least_44px_on_touch_viewports(browser, server_url):
    small = """
    () => {
      const out = [];
      const effRect = el => {
        const lab = el.closest('label');
        const t = (el.tagName === 'INPUT' && lab) ? lab : el;
        const r = t.getBoundingClientRect();
        const s = getComputedStyle(t);
        const sv = getComputedStyle(el).visibility;
        const ok = s.display !== 'none' && sv !== 'hidden' && r.width > 1 && r.height > 0 &&
          r.bottom > 0 && r.top < window.innerHeight;
        return ok ? r : null;
      };
      for (const el of document.querySelectorAll('button, a[href], select, input, label.tog')) {
        if (el.classList.contains('skipLink')) continue;
        if (el.closest('.stagebar')) continue; // compact map chrome: 38 px by the author's request
        if (el.type === 'checkbox' && el.closest('label')) continue; // label is the target
        const r = effRect(el);
        if (!r) continue;
        if (r.width < 44 || r.height < 44) {
          out.push(el.tagName + '#' + el.id + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
        }
      }
      return out;
    }
    """
    for name in ("small320", "phone390", "landscape844"):
        context, page = make_page(browser, name)
        try:
            load_sim(page, server_url)
            offenders = page.evaluate(small)
            assert offenders == [], (name, offenders)
        finally:
            context.close()


def test_transport_by_tap(browser, server_url):
    context, page = make_page(browser, "phone390")
    try:
        load_sim(page, server_url)
        page.tap("#playBtn")  # pause
        page.wait_for_function("playing === false", timeout=10000)
        minute0 = page.evaluate("snapshot.minute")
        page.tap("#moreBtn")  # Step and Reset live in the More menu on phones
        page.wait_for_function("document.body.classList.contains('more-open')", timeout=10000)
        page.tap("#stepBtn")
        page.wait_for_function(f"snapshot.minute > {minute0}", timeout=15000)
        page.tap("#resetBtn")
        page.wait_for_function("snapshot.minute < 2", timeout=20000)
        page.tap("#moreBtn")  # close the menu again
    finally:
        context.close()


def test_bottom_sheet_snaps_and_keyboard(browser, server_url):
    context, page = make_page(browser, "phone390")
    try:
        load_sim(page, server_url)
        state = page.evaluate(
            "({snap: sheetSnap, expanded: sheetHandle.getAttribute('aria-expanded')})"
        )
        assert state == {"snap": "peek", "expanded": "false"}
        page.tap("#sheetHandle")
        page.wait_for_function("sheetSnap === 'half'", timeout=10000)
        assert page.get_attribute("#sheetHandle", "aria-expanded") == "true"
        page.tap("#sheetHandle")
        page.wait_for_function("sheetSnap === 'full'", timeout=10000)
        page.focus("#sheetHandle")
        page.keyboard.press("ArrowDown")
        page.wait_for_function("sheetSnap === 'half'", timeout=10000)
        page.keyboard.press("Escape")
        page.wait_for_function("sheetSnap === 'peek'", timeout=10000)
        focused = page.evaluate("document.activeElement.id")
        assert focused == "sheetHandle"
    finally:
        context.close()


def test_touch_gestures_move_camera_without_scrolling(browser, server_url):
    context, page = make_page(browser, "phone390")
    try:
        load_sim(page, server_url)
        cdp = context.new_cdp_session(page)
        rect = page.evaluate(
            "() => { const r = document.querySelector('#gl canvas').getBoundingClientRect();"
            " return {x: r.left + r.width / 2, y: r.top + r.height / 2}; }"
        )
        start_theta = page.evaluate("cam.gTheta")
        theta1 = start_theta
        for _attempt in range(2):
            cdp.send("Input.dispatchTouchEvent", {
                "type": "touchStart",
                "touchPoints": [{"x": rect["x"], "y": rect["y"], "id": 1}],
            })
            for i in range(1, 9):
                cdp.send("Input.dispatchTouchEvent", {
                    "type": "touchMove",
                    "touchPoints": [{"x": rect["x"] + i * 14, "y": rect["y"], "id": 1}],
                })
                page.wait_for_timeout(60)
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
            page.wait_for_timeout(900)
            theta1 = page.evaluate("cam.gTheta")
            if abs(theta1 - start_theta) > 0.1:
                break
        assert abs(theta1 - start_theta) > 0.1, (start_theta, theta1)
        assert page.evaluate("window.scrollY") == 0
        radius0 = page.evaluate("cam.gRadius")
        cdp.send("Input.dispatchTouchEvent", {
            "type": "touchStart",
            "touchPoints": [
                {"x": rect["x"] - 30, "y": rect["y"], "id": 1},
                {"x": rect["x"] + 30, "y": rect["y"], "id": 2},
            ],
        })
        for i in range(1, 7):
            cdp.send("Input.dispatchTouchEvent", {
                "type": "touchMove",
                "touchPoints": [
                    {"x": rect["x"] - 30 - i * 12, "y": rect["y"], "id": 1},
                    {"x": rect["x"] + 30 + i * 12, "y": rect["y"], "id": 2},
                ],
            })
            page.wait_for_timeout(60)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        page.wait_for_timeout(600)
        radius1 = page.evaluate("cam.gRadius")
        assert radius1 < radius0 - 20, (radius0, radius1)
    finally:
        context.close()


def test_2d_map_view_toggle_touch_and_persist(browser, server_url):
    # The flat 2D map is the same live simulation drawn on a canvas:
    # switching keeps the run going, hides the WebGL view, pans/zooms by
    # touch without scrolling, and the choice survives a reload.
    context, page = make_page(browser, "phone390")
    errors = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        load_sim(page, server_url)
        minute0 = page.evaluate("snapshot.minute")
        page.tap("#view2dBtn")
        page.wait_for_function("viewMode === '2d'", timeout=10000)
        assert page.evaluate("document.getElementById('flat2d').hidden") is False
        assert page.evaluate("getComputedStyle(document.getElementById('gl')).display") == "none"
        assert page.evaluate("localStorage.getItem('kapanViewMode')") == "2d"
        # The run keeps going in 2D: same clock advancing, still playing.
        page.wait_for_function(f"snapshot.minute > {minute0}", timeout=20000)
        assert page.evaluate("playing") is True

        cdp = context.new_cdp_session(page)
        rect = page.evaluate(
            "() => { const r = document.getElementById('flat2d').getBoundingClientRect();"
            " return {x: r.left + r.width / 2, y: r.top + r.height / 2}; }"
        )
        cx0, cz0 = page.evaluate("[flat.cx, flat.cz]")
        cdp.send("Input.dispatchTouchEvent", {
            "type": "touchStart",
            "touchPoints": [{"x": rect["x"], "y": rect["y"], "id": 1}],
        })
        for i in range(1, 9):
            cdp.send("Input.dispatchTouchEvent", {
                "type": "touchMove",
                "touchPoints": [{"x": rect["x"] - i * 12, "y": rect["y"] - i * 8, "id": 1}],
            })
            page.wait_for_timeout(40)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        page.wait_for_timeout(300)
        cx1, cz1 = page.evaluate("[flat.cx, flat.cz]")
        assert (cx1, cz1) != (cx0, cz0), ((cx0, cz0), (cx1, cz1))
        assert page.evaluate("window.scrollY") == 0

        scale0 = page.evaluate("flat.scale")
        cdp.send("Input.dispatchTouchEvent", {
            "type": "touchStart",
            "touchPoints": [
                {"x": rect["x"] - 30, "y": rect["y"], "id": 1},
                {"x": rect["x"] + 30, "y": rect["y"], "id": 2},
            ],
        })
        for i in range(1, 7):
            cdp.send("Input.dispatchTouchEvent", {
                "type": "touchMove",
                "touchPoints": [
                    {"x": rect["x"] - 30 - i * 10, "y": rect["y"], "id": 1},
                    {"x": rect["x"] + 30 + i * 10, "y": rect["y"], "id": 2},
                ],
            })
            page.wait_for_timeout(50)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        page.wait_for_timeout(300)
        assert page.evaluate("flat.scale") > scale0 * 1.05

        page.tap("#view3dBtn")
        page.wait_for_function("viewMode === '3d'", timeout=10000)
        assert page.evaluate("document.getElementById('flat2d').hidden") is True
        assert page.evaluate("getComputedStyle(document.getElementById('gl')).display") != "none"
        assert page.evaluate("localStorage.getItem('kapanViewMode')") == "3d"

        # The saved choice is restored on the next load.
        page.evaluate("localStorage.setItem('kapanViewMode', '2d')")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function("agentList.length > 0 && playing === true", timeout=60000)
        assert page.evaluate("viewMode") == "2d"
        assert errors == [], errors
    finally:
        context.close()


def test_mobile_app_shell(browser, server_url):
    # Ground-up phone shell: floating header pill, full-bleed stage,
    # floating transport pill, Layers popover, no overlapping chrome.
    overlap_js = """
    () => {
      const boxes = {};
      for (const [name, sel] of [['header','header'], ['stats','.stats'],
        ['stagebar','.stagebar'], ['mini','.miniMapWrap'], ['dock','.dock']]) {
        const el = document.querySelector(sel);
        if (!el) continue;
        const r = el.getBoundingClientRect();
        if (r.width > 1 && r.height > 1 && getComputedStyle(el).display !== 'none') boxes[name] = r;
      }
      const out = [];
      const names = Object.keys(boxes);
      for (let i = 0; i < names.length; i++) for (let j = i + 1; j < names.length; j++) {
        const a = boxes[names[i]], b = boxes[names[j]];
        const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (ox > 2 && oy > 2) out.push(names[i] + '/' + names[j]);
      }
      return out;
    }
    """
    for name, min_share in (("small320", 0.80), ("phone390", 0.88)):
        context, page = make_page(browser, name)
        try:
            load_sim(page, server_url)
            assert page.evaluate("getComputedStyle(document.querySelector('header')).position") == "absolute"
            share = page.evaluate(
                "document.getElementById('stage').getBoundingClientRect().height / window.innerHeight"
            )
            assert share >= min_share, (name, share)
            assert page.is_visible(".stats")
            # Phone bar: Play, the four cases, Speed and More - the layer
            # toggles live in the sheet now.
            assert page.is_visible("#moreBtn") and not page.is_visible("#layersBtn")
            assert page.evaluate("[...document.querySelectorAll('.transport .case')].length") == 4
            page.tap("#moreBtn")
            page.wait_for_function("document.body.classList.contains('more-open')", timeout=10000)
            assert page.get_attribute("#moreBtn", "aria-expanded") == "true"
            assert not page.is_visible("#togglesGroup")
            page.tap("#moreBtn")
            page.wait_for_function("!document.body.classList.contains('more-open')", timeout=10000)
            # The sheet keeps the layer toggles, one fold away.
            page.evaluate("setSheetSnap('half')")
            page.wait_for_timeout(200)
            assert page.evaluate(
                "document.getElementById('togglesGroup').closest('#layersBlock') !== null")
            page.evaluate("setSheetSnap('peek')")
            assert page.evaluate(overlap_js) == [], (name, page.evaluate(overlap_js))
        finally:
            context.close()


def test_satellite_split_pane_closes_by_tap(browser, server_url):
    # Phones omit the inset; the satellite action is available from More and
    # opens the existing split pane, which remains closable by touch.
    hit_js = """(sel) => {
      const el = document.querySelector(sel);
      if (!el) return 'missing';
      const r = el.getBoundingClientRect();
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return hit && el.contains(hit) ? 'self' : (hit ? hit.tagName + '#' + (hit.id || '') : 'none');
    }"""

    def hit_target(page, sel):
        return page.evaluate(hit_js, sel)

    for name in ("phone390", "small320", "landscape844"):
        context, page = make_page(browser, name)
        try:
            load_sim(page, server_url)
            # 3D Earth is the primary mode: the pane always opens in it
            # (the source button cycles alternatives for the session).
            assert page.evaluate("satSource") == "3d", (name, page.evaluate("satSource"))
            assert not page.is_visible("#miniMapWrap"), name
            page.tap("#moreBtn")
            page.wait_for_function("document.body.classList.contains('more-open')", timeout=10000)
            assert page.locator("#satToggle").evaluate(
                "el => el.parentElement.id"
            ) == "moreMenu", name
            assert page.is_visible("#satToggle"), name
            page.tap("#satToggle")
            page.wait_for_function("document.body.classList.contains('splitView')", timeout=10000)
            page.wait_for_timeout(600)
            assert page.is_visible("#satPane"), name
            assert not page.is_visible("#miniMapWrap"), name
            assert hit_target(page, "#satPaneClose") == "self", (name, hit_target(page, "#satPaneClose"))
            assert hit_target(page, "#satSourceBtn") == "self", (name, hit_target(page, "#satSourceBtn"))
            page.tap("#satPaneClose", timeout=8000)
            page.wait_for_function("!document.body.classList.contains('splitView')", timeout=10000)
            assert not page.is_visible("#satPane"), name
            assert not page.is_visible("#miniMapWrap"), name
            # The pane can also collapse to the mini inset instead of closing,
            # and the inset (or its expand control) reopens the half screen.
            page.tap("#moreBtn")
            page.wait_for_function("document.body.classList.contains('more-open')", timeout=10000)
            page.tap("#satToggle")
            page.wait_for_function("document.body.classList.contains('splitView')", timeout=10000)
            page.wait_for_timeout(400)
            assert hit_target(page, "#satMiniBtn") == "self", (name, hit_target(page, "#satMiniBtn"))
            page.tap("#satMiniBtn", timeout=8000)
            page.wait_for_function("!document.body.classList.contains('splitView')", timeout=10000)
            assert page.is_visible("#miniMapWrap"), name
            page.tap("#miniExpand", timeout=8000)
            page.wait_for_function("document.body.classList.contains('splitView')", timeout=10000)
            page.tap("#satPaneClose", timeout=8000)
            page.wait_for_function("!document.body.classList.contains('splitView')", timeout=10000)
            # The More tile dismisses the inset for good.
            page.tap("#moreBtn")
            page.wait_for_function("document.body.classList.contains('more-open')", timeout=10000)
            page.tap("#satToggle")
            page.wait_for_timeout(300)
            assert not page.is_visible("#miniMapWrap"), name
        finally:
            context.close()

    context, page = make_page(browser, "desktop1440")
    try:
        load_sim(page, server_url)
        assert page.is_visible("#miniMapWrap")
        assert page.locator("#satToggle").evaluate(
            "el => el.parentElement.id"
        ) == "togglesGroup"
        page.click("#layersBtn")
        page.click("#satToggle")
        page.wait_for_function("!document.body.classList.contains('sat-open')", timeout=10000)
        assert not page.is_visible("#miniMapWrap")
    finally:
        context.close()


def test_personal_accent_recolors_title_without_changing_agent_palette(browser, server_url):
    context, page = make_page(browser, "phone390")
    try:
        load_sim(page, server_url)
        palette = page.evaluate("""() => ({
          accent: getComputedStyle(document.documentElement).getPropertyValue('--ui-accent').trim(),
          titleAccent: getComputedStyle(document.querySelector('header h1'), '::after').color,
          agents: personas.map(p => p.tone)
        })""")
        assert palette["accent"] == "#0f6b63"
        assert palette["titleAccent"] == "rgb(15, 107, 99)"
        assert palette["agents"] == [
            "#0072B2", "#009E73", "#E69F00", "#D55E00", "#CC79A7", "#56B4E9"
        ]
    finally:
        context.close()


@pytest.mark.parametrize("viewport", ["phone390", "small320"])
def test_mobile_run_summary_is_compact_swipe_dismissible_and_download_lives_in_more(browser, server_url, viewport):
    context, page = make_page(browser, viewport)
    try:
        load_sim(page, server_url)
        page.evaluate("""() => {
          snapshot.minute = 17;
          Object.assign(snapshot.stats, {
            total: 1200, arrived: 1200, stranded: 0, mean_travel_min: 4.3
          });
          runComplete = true;
          showRunSummary();
        }""")
        page.wait_for_selector("#banner", state="visible")
        summary = page.evaluate("""() => {
          const banner = document.getElementById('banner');
          const r = banner.getBoundingClientRect();
          return {
            text: banner.innerText,
            height: r.height,
            width: r.width,
            downloadInSummary: [...banner.querySelectorAll('button')].some(b => /download/i.test(b.innerText)),
            dismiss: !!banner.querySelector('[aria-label="Dismiss run summary"]')
          };
        }""")
        assert summary["height"] <= 64
        max_width = VIEWPORTS[viewport]["viewport"]["width"] - 24
        assert summary["width"] <= max_width
        assert "4.3" in summary["text"] and "1200/1200" in summary["text"]
        assert not summary["downloadInSummary"]
        assert summary["dismiss"]
        page.tap('#moreBtn')
        assert page.locator("#exportBtn").is_visible()
        page.tap('#moreBtn')

        # Swipe left across the strip, as a touch user would.
        page.evaluate("""() => {
          const el = document.getElementById('banner');
          const r = el.getBoundingClientRect();
          const y = r.top + r.height / 2;
          const common = {bubbles:true, pointerId:41, pointerType:'touch', isPrimary:true,
            clientY:y, button:0, buttons:1};
          el.dispatchEvent(new PointerEvent('pointerdown', {...common, clientX:r.right - 8}));
          el.dispatchEvent(new PointerEvent('pointermove', {...common, clientX:r.left + 8}));
          el.dispatchEvent(new PointerEvent('pointerup', {...common, clientX:r.left + 8, buttons:0}));
        }""")
        page.wait_for_function("document.getElementById('banner').style.display === 'none'")

        page.evaluate("runCase(activeCase)")
        if page.evaluate("!document.getElementById('banner').dataset.cue"):
            # A busy test server can drop the reset; one retry keeps this check
            # about the banner rather than about network timing.
            page.evaluate("runCase(activeCase)")
        page.wait_for_function("document.getElementById('banner').dataset.cue === 'start'")
        assert page.get_attribute("#banner", "aria-hidden") == "false"
    finally:
        context.close()


def test_layer_and_mode_toggles_by_tap(browser, server_url):
    context, page = make_page(browser, "phone390")
    try:
        load_sim(page, server_url)
        # The layer toggles live in the sheet, one fold away.
        page.evaluate("setSheetSnap('half')")
        page.wait_for_timeout(200)
        page.tap("#layersBlock summary")
        page.tap("label.tog:has(#showTrees)")
        page.wait_for_function("treesGroup && treesGroup.visible === false", timeout=10000)
        # The two cases sit on the dock: Night switches the run, Day switches back.
        page.tap(".transport .case:has-text('Night')")
        page.wait_for_function("snapshot.scenario === 'night_spine'", timeout=20000)
        page.wait_for_function("lampsSpine && lampsSpine.visible === true", timeout=10000)
        page.tap(".transport .case:has-text('Normal day')")
        page.wait_for_function("snapshot.scenario === 'day'", timeout=20000)
    finally:
        context.close()


def test_offline_reopens_the_last_state_read_only(browser, server_url):
    # PWA offline: the shell and the last received state are kept, so a phone
    # with no network still opens the map - read-only, because the Mesa model
    # runs on the server.
    context, page = make_page(browser, "phone390")
    try:
        load_sim(page, server_url)
        page.wait_for_function("snapshot.minute > 0", timeout=30000)
        page.wait_for_function(
            "(() => { try { return !!JSON.parse(localStorage.getItem('kapanOfflineState')); }"
            " catch (e) { return false; } })()", timeout=15000)
        # The worker caches the shell and takes control of this page.
        page.wait_for_function("navigator.serviceWorker.controller !== null", timeout=30000)
        page.wait_for_function("caches.keys().then(k => k.length > 0)", timeout=15000)
        page.wait_for_timeout(1500)  # let the static assets land in the cache
        context.set_offline(True)
        page.reload(wait_until="domcontentloaded")
        page.wait_for_function(
            "document.getElementById('offlineBar') && !document.getElementById('offlineBar').hidden",
            timeout=60000)
        assert page.evaluate("offlineMode") is True
        # The map is rebuilt from the saved meta and the last state is shown.
        assert page.evaluate("document.querySelectorAll('#legend .agent').length") == 6
        assert page.evaluate("snapshot.minute") >= 1
        # Read-only: Play does nothing and the run does not advance.
        assert page.is_disabled("#playBtn")
        page.evaluate("setPlaying(true)")
        assert page.evaluate("playing") is False
        before = page.evaluate("snapshot.minute")
        page.wait_for_timeout(1200)
        assert page.evaluate("snapshot.minute") == before
        # Back online: the retry reloads into the live app.
        context.set_offline(False)
        page.evaluate("void retryOnline()")  # fires location.reload() after its probe
        for _ in range(120):
            try:
                if page.evaluate("typeof agentList !== 'undefined' && !offlineMode && agentList.length > 0"):
                    break
            except Exception:
                pass  # the reload is in flight: the execution context is gone
            page.wait_for_timeout(500)
        else:
            raise AssertionError("the app did not come back online")
    finally:
        context.close()


def test_docs_menu_opens_and_table_scrolls_inside(browser, server_url):
    context, page = make_page(browser, "phone390")
    try:
        page.goto(server_url + "/docs/results/", wait_until="domcontentloaded")
        page.wait_for_selector("#docsNavToggle", state="attached", timeout=30000)
        assert page.evaluate("getComputedStyle(document.getElementById('docsSidebar')).display") == "none"
        page.tap("#docsNavToggle")
        page.wait_for_function(
            "document.getElementById('docsSidebar').classList.contains('open')", timeout=10000
        )
        assert page.get_attribute("#docsNavToggle", "aria-expanded") == "true"
        wrap = page.evaluate(
            "() => { const w = document.querySelector('.table-wrap');"
            " return w ? getComputedStyle(w).overflowX : null; }"
        )
        assert wrap == "auto"
    finally:
        context.close()


def test_no_console_errors_on_phone(browser, server_url):
    context, page = make_page(browser, "phone390")
    errors = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        load_sim(page, server_url)
        page.wait_for_timeout(2000)
        assert errors == [], errors
    finally:
        context.close()
