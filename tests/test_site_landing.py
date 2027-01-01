"""Phase 1 site shell: landing page, /kapan viewer route, credits and SW shell."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
STATIC = REPO_ROOT / "website" / "static"


def load_server():
    spec = importlib.util.spec_from_file_location(
        "kapan_website_server_landing_test", REPO_ROOT / "website" / "server.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def server():
    return load_server()


@pytest.fixture()
def client(server):
    from fastapi.testclient import TestClient

    server.STATE = server._State()
    server._SESSION_STATES.clear()
    return TestClient(server.app)


def test_landing_page_at_root_has_both_study_cards(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    html = res.text
    # Kapan study card: what it studies, where it opens, honest status line.
    assert "Pedestrian movement and earthquake evacuation" in html
    assert 'href="/kapan"' in html
    assert "behaviour is expert priors, not yet measured" in html
    # Khusibu study card: what it studies and honest status line.
    assert "Land prices and sales in a land pooled neighbourhood" in html
    assert "synthetic demonstration — real data not yet loaded" in html
    # Credits link, and the landing page is not the API-injected viewer page.
    assert 'href="/credits"' in html
    assert "__KAPAN_API_BASE__" not in html


def test_landing_links_to_khusibu_results_page(client):
    # Phase C1: the card links to /khusibu, which serves the synthetic
    # demonstration results (exported summaries only, warning visible).
    html = client.get("/").text
    assert 'href="/khusibu"' in html
    res = client.get("/khusibu")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    page = res.text
    assert "SYNTHETIC demonstration" in page
    assert "No real Malpot transactions" in page
    assert "Live simulation" in page
    assert 'href="/khusibu/live"' in page
    for figure in (
        "coefficients.png", "predicted_vs_observed.png", "price_gap_map.png",
        "price_over_time.png", "price_vs_river.png", "scenario_ranges.png",
        "location-map.png", "pooling-boundary-map.png", "bishnumati-river-2015.jpg",
    ):
        assert f"/static/media/khusibu/{figure}" in page, figure
        asset = client.get(f"/static/media/khusibu/{figure}")
        assert asset.status_code == 200, figure
    # Trailing slash canonicalises like /kapan/.
    slash = client.get("/khusibu/", follow_redirects=False)
    assert slash.status_code in (307, 308)



def test_viewer_served_at_kapan_with_api_base_injection(client, monkeypatch):
    page = client.get("/kapan")
    assert page.status_code == 200
    assert "Kapan Agents Based Modelling" in page.text
    assert "/static/js/sim.js" in page.text
    assert 'window.KAPAN_API_BASE = "";' in page.text
    monkeypatch.setenv("VITE_API_BASE_URL", "https://kapan-streets-in-motion.onrender.com/")
    page = client.get("/kapan")
    assert 'window.KAPAN_API_BASE = "https://kapan-streets-in-motion.onrender.com";' in page.text
    monkeypatch.setenv("KAPAN_API_BASE", "http://127.0.0.1:8018")
    page = client.get("/kapan")
    assert 'window.KAPAN_API_BASE = "http://127.0.0.1:8018";' in page.text
    # Trailing slash canonicalises; the old direct index.html path redirects.
    slash = client.get("/kapan/", follow_redirects=False)
    assert slash.status_code in (307, 308)
    old = client.get("/index.html", follow_redirects=False)
    assert old.status_code in (301, 307, 308)
    assert old.headers["location"].endswith("/kapan")
    # Old links stay alive. /admin is fail-closed (private archive, 404 when
    # unconfigured) and is deliberately not linked from landing or credits.
    for path in ("/docs", "/manifest.webmanifest", "/sw.js", "/static/favicon.svg"):
        res = client.get(path, follow_redirects=False)
        assert res.status_code in (200, 302, 303, 307, 401, 403), path


def test_credits_and_methods_page_links_tools_and_papers(client):
    res = client.get("/credits")
    assert res.status_code == 200
    html = res.text
    for tool in ("Mesa", "NetworkX", "Three.js", "Cesium", "FastAPI", "QGIS"):
        assert tool in html, tool
    for href in (
        "https://mesa.readthedocs.io/",
        "https://networkx.org/",
        "https://threejs.org/",
        "https://cesium.com/platform/cesiumjs/",
        "https://fastapi.tiangolo.com/",
        "https://qgis.org/",
    ):
        assert f'href="{href}"' in html, href
    # Plain statement of what was written ourselves.
    assert "What was written here" in html
    assert "website/server.py" in html and "src/kapan_abm" in html
    # Proposal-cited papers and framework papers, with links.
    for token in (
        "Helbing", "Moln", "ter Hoeven", "Kazil", "Grimm", "Khatakho", "Yamada",
        "https://doi.org/10.1103/PhysRevE.51.4282",
        "https://doi.org/10.21105/joss.07668",
        "https://doi.org/10.3390/su13105369",
    ):
        assert token in html, token
    # Both studies' honest validation lines.
    assert "behaviour is expert priors, not yet measured" in html
    assert "to be filled once real data is loaded" in html
    assert 'href="/"' in html and 'href="/kapan"' in html


def test_sw_shell_cache_and_asset_versions_bumped_together():
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    sw = (STATIC / "sw.js").read_text(encoding="utf-8")
    assert "/static/css/sim.css?v=qa37" in index
    assert "/static/js/sim.js?v=qa36" in index
    assert 'const CACHE = "kapan-shell-v11";' in sw
    for entry in ('"/"', '"/kapan"', '"/khusibu"', '"/khusibu/live"', '"/credits"', '"/static/css/home.css"', '"/static/css/khusibu.css"', '"/static/css/khusibu-live.css"', '"/static/js/khusibu-live.js"'):
        assert entry in sw, entry
    # Never cache the API, and keep ?v= assets resolvable offline.
    assert 'url.pathname.startsWith("/api/")' in sw
    assert "caches.match(req, {ignoreSearch: true})" in sw


def test_internal_links_on_landing_and_credits_resolve(client):
    for path in ("/", "/credits", "/khusibu", "/khusibu/live"):
        html = client.get(path).text
        hrefs = set(re.findall(r'href="(/[^"#?]*)"', html))
        assert hrefs, path
        for href in hrefs:
            res = client.get(href, follow_redirects=False)
            assert res.status_code in (200, 301, 302, 307, 308), (path, href, res.status_code)
