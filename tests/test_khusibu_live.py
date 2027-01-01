"""Khusibu live simulation API: meta + stateless step on the built site dataset."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE_DIR = REPO_ROOT / "website" / "static" / "media" / "khusibu" / "site"


def load_server():
    spec = importlib.util.spec_from_file_location(
        "kapan_website_server_khusibu_live_test", REPO_ROOT / "website" / "server.py"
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
    server._KHUSIBU_SITE_CACHE = None
    return TestClient(server.app)


def _manifest():
    return json.loads((SITE_DIR / "manifest.json").read_text(encoding="utf-8"))


def test_live_deployment_bundles_the_market_config_dependency():
    # Regression pin: the live step failed on Vercel/Render because pyyaml
    # (khusibu_abm.market_config) was missing from requirements.txt and the
    # market YAML was outside the Vercel function bundle.
    requirements = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "pyyaml" in requirements
    # Vercel may install from pyproject.toml instead, so the main
    # dependencies there must carry it too (before optional-dependencies).
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    main_deps = pyproject.split("[project.optional-dependencies]")[0]
    assert "pyyaml" in main_deps
    vercel = json.loads((REPO_ROOT / "vercel.json").read_text(encoding="utf-8"))
    include = vercel["functions"]["website/server.py"]["includeFiles"]
    assert "config/khusibu_market.yaml" in include
    assert "src/khusibu_abm/**" in include


def test_khusibu_live_page_loads_with_kapan_style_shell(client):
    res = client.get("/khusibu/live")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    page = res.text
    # Same shell vocabulary as the Kapan viewer, Khusibu-specific data.
    assert "Khusibu Agents Based Modelling" in page
    for marker in ('id="caseList"', 'id="playBtn"', 'id="tabCharts"', 'id="flat2d"', 'id="miniMap"', 'id="satPane"', 'id="satSourceBtn"', "SYNTHETIC"):
        assert marker in page, marker
    slash = client.get("/khusibu/live/", follow_redirects=False)
    assert slash.status_code in (307, 308)


def test_khusibu_meta_describes_the_site(client):
    res = client.get("/api/khusibu/meta")
    assert res.status_code == 200
    meta = res.json()
    manifest = _manifest()
    assert meta["label"] == "SYNTHETIC"
    assert meta["plots"] == manifest["counts"]["plots_kept"] == 2801
    assert meta["khusibu_plots"] == manifest["counts"]["khusibu_plots"] == 1244
    assert meta["scopes"] == {"entire": 2801, "khusibu": 1244}
    assert meta["buyers_compete"] is False
    assert meta["rounds_max"] == 4
    names = {s["name"] for s in meta["scenarios"]}
    assert names == {
        "baseline", "wider_road", "new_service", "new_open_space",
        "river_improved", "river_degraded", "reduced_sunlight",
    }
    assert meta["reference_price_npr_m2"]["median"] > 0


def test_khusibu_step_round_zero_and_round_one(client):
    zero = client.post("/api/khusibu/step", json={
        "seed": 2000, "scenario": "baseline", "scope": "khusibu", "round": 0})
    assert zero.status_code == 200
    assert zero.json()["sold_count"] == 0
    assert zero.json()["sold"] == []

    one = client.post("/api/khusibu/step", json={
        "seed": 2000, "scenario": "baseline", "scope": "khusibu", "round": 1})
    assert one.status_code == 200
    body = one.json()
    assert body["label"] == "SYNTHETIC"
    assert body["buyers_compete"] is False
    assert body["plots"] == 1244
    assert body["sold_count"] > 0
    assert body["sold_count"] == len(body["sold"])
    assert all(row["round"] == 1 for row in body["sold"])
    # Synthetic prior prices sit in the built dataset's reference range.
    assert 50_000 < body["median_sold_price_per_m2"] < 300_000


def test_khusibu_step_is_deterministic_for_a_seed(client):
    payload = {"seed": 42, "scenario": "wider_road", "scope": "khusibu", "round": 2}
    first = client.post("/api/khusibu/step", json=payload)
    second = client.post("/api/khusibu/step", json=payload)
    assert first.status_code == second.status_code == 200
    assert first.json()["sold"] == second.json()["sold"]
    assert first.json()["median_sold_price_per_m2"] == second.json()["median_sold_price_per_m2"]


def test_khusibu_zero_change_scenario_matches_baseline(client):
    # Sunlight was dropped from the synthetic hedonic fit (no heights), so the
    # reduced-sunlight scenario changes no reference price and must reproduce
    # the baseline sales exactly on the same seed.
    base = {"seed": 7, "scope": "khusibu", "round": 2}
    baseline = client.post("/api/khusibu/step", json={**base, "scenario": "baseline"})
    sunlight = client.post("/api/khusibu/step", json={**base, "scenario": "reduced_sunlight"})
    assert baseline.status_code == sunlight.status_code == 200
    assert baseline.json()["sold"] == sunlight.json()["sold"]


def test_khusibu_step_rejects_unknown_scenario_scope_and_competition(client):
    bad_scenario = client.post("/api/khusibu/step", json={
        "seed": 1, "scenario": "nope", "scope": "entire", "round": 1})
    assert bad_scenario.status_code == 400
    assert "Unknown Khusibu scenario" in bad_scenario.json()["detail"]

    bad_scope = client.post("/api/khusibu/step", json={
        "seed": 1, "scenario": "baseline", "scope": "nowhere", "round": 1})
    assert bad_scope.status_code == 400
    assert "Unknown Khusibu scope" in bad_scope.json()["detail"]

    # Buyer competition is a hard rule off (AGENTS.md): unknown fields are
    # refused (this server's validation handler answers a readable 400).
    compete = client.post("/api/khusibu/step", json={
        "seed": 1, "scenario": "baseline", "scope": "entire", "round": 1,
        "buyers_compete": True})
    assert compete.status_code == 400
    assert "buyers_compete" in compete.text
