"""Tests for the live simulation API: compact snapshot, summary, export."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _sim_sources() -> str:
    """Sim page markup + extracted CSS/JS."""
    static = REPO_ROOT / "website" / "static"
    parts = [(static / "index.html").read_text(encoding="utf-8")]
    for rel in ("css/sim.css", "js/sim.js"):
        f = static / rel
        if f.is_file():
            parts.append(f.read_text(encoding="utf-8"))
    return "\n".join(parts)


EXPORT_FILES = {
    "summary.json", "trips.csv", "edges.csv", "edges_by_profile.csv", "timeseries.csv",
}


def load_server():
    spec = importlib.util.spec_from_file_location(
        "kapan_website_server_api_test", REPO_ROOT / "website" / "server.py"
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


def _reset(client, scenario="day", seed=0, trips=20):
    res = client.post(
        "/api/reset",
        json={"scenario": scenario, "seed": seed, "trips": trips, "w_unlit": None},
    )
    assert res.status_code == 200
    return res.json()


def _identity(snap, **extra):
    payload = {
        "scenario": snap["scenario"], "seed": snap["seed"], "trips": snap["trips"],
        "w_unlit": None, "minute": snap["minute"], "events": [],
    }
    payload.update(extra)
    return payload


def test_snapshot_loads_p3_track_female_profile(client):
    day = _reset(client, scenario="day", trips=60)
    day = client.post("/api/step", json={"ticks": 6}).json()
    meta = client.get("/api/meta").json()
    assert len(day["loadsP3"]) == len(meta["edges"])
    assert sum(day["loadsP3"]) > 0
    night = _reset(client, scenario="night_spine", trips=60)
    night = client.post("/api/step", json={"ticks": 6}).json()
    assert sum(night["loadsP3"]) > 0
    assert day["loadsP3"] != night["loadsP3"]


def test_snapshot_loads_by_profile_cover_every_cohort(client):
    day = _reset(client, scenario="day", trips=60)
    day = client.post("/api/step", json={"ticks": 6}).json()
    meta = client.get("/api/meta").json()
    loads_by_profile = day["loadsByProfile"]
    assert set(loads_by_profile) == set(day["profiles"])
    for label, loads in loads_by_profile.items():
        assert len(loads) == len(meta["edges"]), label
    # The cohorts partition the total: per-edge sums match `loads`.
    for i in range(len(meta["edges"])):
        assert sum(loads[i] for loads in loads_by_profile.values()) == day["loads"][i]
    # Female's dedicated fields stay aligned with her cohort slice.
    assert loads_by_profile["P1_female"] == day["loadsFemale"] == day["loadsP3"]


def test_dusk_case_crosses_into_night(client, server):
    snap = client.post(
        "/api/reset",
        json={"scenario": "dusk", "seed": 0, "trips": 60, "w_unlit": None},
    ).json()
    assert snap["start"] == server.DUSK_START_MIN
    assert snap["night"] is False  # 17:50, before dusk
    model = server.STATE.model
    # A segment lit by the optimistic class prior but not by the spine prior.
    key = next(
        k for k, d in model.edge_data.items()
        if d.get("lit_class") and not d.get("lit_spine")
    )
    assert model.edge_data[key]["lit"] is True

    for _ in range(10):  # 17:50 + 10 min = 18:00 exactly
        snap = client.post("/api/step", json={"ticks": 1}).json()
    assert snap["minute"] >= server.DUSK_MINUTE
    assert snap["night"] is True
    assert model.edge_data[key]["lit"] is False  # spine-only prior now


def test_snapshot_rows_carry_next_node(client):
    _reset(client, scenario="day", trips=60)
    snap = client.post("/api/step", json={"ticks": 4}).json()
    meta = client.get("/api/meta").json()
    assert meta["nodes"]
    assert all(len(row) == 6 for row in snap["agents"])
    for _id, _x, _y, _idx, status, nxt in snap["agents"]:
        assert nxt == -1 or 0 <= nxt < len(meta["nodes"])
        if status == 0:
            assert nxt >= 0
    assert any(row[5] >= 0 for row in snap["agents"])


def test_snapshot_step_sends_delta_paths(client):
    reset = _reset(client, scenario="day", trips=60)
    meta = client.get("/api/meta").json()
    # Reset carries every agent's full route once.
    assert len(reset["paths"]) == len(reset["agents"])
    for path in reset["paths"]:
        assert len(path) >= 2
        assert all(0 <= i < len(meta["nodes"]) for i in path)
    by_id = {row[0]: path for row, path in zip(reset["agents"], reset["paths"])}
    # Steady-state steps carry only the routes that changed (usually none).
    snap = client.post("/api/step", json={"ticks": 3}).json()
    assert snap["paths"] == []
    assert isinstance(snap["pathUpdates"], dict)
    for aid, path in snap["pathUpdates"].items():
        by_id[int(aid)] = path
    # A forced-full snapshot (cold cache recovery) matches reset + deltas.
    full = client.post("/api/step", json={"ticks": 0, "full_paths": True}).json()
    assert len(full["paths"]) == len(full["agents"])
    for row, path in zip(full["agents"], full["paths"]):
        assert by_id[row[0]] == path


def test_api_responses_are_gzipped_when_accepted(client):
    res = client.get("/api/meta", headers={"Accept-Encoding": "gzip"})
    assert res.status_code == 200
    assert res.headers.get("content-encoding") == "gzip"


def test_snapshot_v2_is_compact_and_names_profiles_once(client):
    snap = _reset(client, scenario="all_profiles", trips=24)
    assert snap["v"] == 2
    assert "lit" not in snap
    assert len(snap["agents"]) == 24
    assert all(isinstance(row, list) and len(row) == 6 for row in snap["agents"])
    labels = snap["profiles"]
    assert len(labels) == 6 and len(set(labels)) == 6
    for agent_id, x, y, idx, status, _next in snap["agents"]:
        assert isinstance(agent_id, int)
        assert isinstance(x, (int, float)) and isinstance(y, (int, float))
        assert 0 <= idx < len(labels)
        assert status in (0, 1, 2)
    assert set(snap["stats"]["profiles"]) == set(labels)


def test_snapshot_stats_are_computed_server_side_and_match_model(client, server):
    _reset(client, scenario="day", trips=40)
    snap = client.post("/api/step", json={"ticks": 4}).json()
    model = server.STATE.model
    stats = snap["stats"]
    assert stats["total"] == len(model._all_pedestrians) == 40
    assert stats["active"] == model.n_active
    assert stats["arrived"] == len(model.arrivals)
    assert stats["stranded"] == len(model.stranded_agents)
    assert stats["reroutes"] == model.n_reroutes
    assert stats["mean_travel_min"] == model.mean_travel_min()

    expected: dict[str, dict] = {}
    for agent in model._all_pedestrians:
        bucket = expected.setdefault(agent.prefs.label, {
            "active": 0, "arrived": 0, "stranded": 0,
            "travel": [], "walked": 0.0, "unlit": 0.0,
        })
        if agent.arrived:
            bucket["arrived"] += 1
            bucket["travel"].append(agent.travel_min())
        elif agent.stranded:
            bucket["stranded"] += 1
        else:
            bucket["active"] += 1
        bucket["walked"] += agent.travelled_m
        bucket["unlit"] += agent.unlit_m
    assert set(stats["profiles"]) == set(expected)
    for label, bucket in expected.items():
        got = stats["profiles"][label]
        assert got["active"] == bucket["active"]
        assert got["arrived"] == bucket["arrived"]
        assert got["stranded"] == bucket["stranded"]
        if bucket["travel"]:
            assert got["mean_travel_min"] == pytest.approx(
                sum(bucket["travel"]) / len(bucket["travel"]), abs=0.001
            )
        else:
            assert got["mean_travel_min"] is None
        share = bucket["unlit"] / bucket["walked"] if bucket["walked"] else 0.0
        assert got["share_unlit"] == pytest.approx(share, abs=0.0001)

    walked = sum(a.travelled_m for a in model._all_pedestrians)
    unlit = sum(a.unlit_m for a in model._all_pedestrians)
    assert stats["share_unlit"] == pytest.approx(unlit / walked if walked else 0.0, abs=0.0001)
    assert sum(p["active"] for p in stats["profiles"].values()) == stats["active"]
    assert sum(p["arrived"] for p in stats["profiles"].values()) == stats["arrived"]


def test_snapshot_carries_mesa_timeseries_series(client, server):
    snap = _reset(client, scenario="day", seed=0, trips=40)
    series = snap["series"]
    assert set(series) == {"minutes", "active", "arrived", "stranded", "mean_travel_min"}
    for key, values in series.items():
        assert len(values) == 1, key
    assert series["minutes"] == [0.0]
    assert series["active"] == [40]
    assert series["arrived"] == [0]
    assert series["stranded"] == [0]
    assert series["mean_travel_min"] == [None]

    after = client.post("/api/step", json={"ticks": 4}).json()
    model = server.STATE.model
    data = model.timeseries()
    got = after["series"]
    n = len(model._all_pedestrians)
    assert len(data) == 5 == after["steps"] + 1
    for key in series:
        assert len(got[key]) == len(data), key
    assert got["minutes"] == [round(float(v), 2) for v in data["minute"]]
    assert got["active"] == [int(v) for v in data["active"]]
    assert got["arrived"] == [int(v) for v in data["arrived"]]
    assert got["stranded"] == [
        int(n - a - r) for a, r in zip(data["active"], data["arrived"])
    ]
    assert got["mean_travel_min"] == [
        None if pd.isna(v) else round(float(v), 3) for v in data["mean_travel_min"]
    ]
    # The last series point always agrees with the live snapshot summary.
    assert got["active"][-1] == after["stats"]["active"]
    assert got["arrived"][-1] == after["stats"]["arrived"]
    assert got["stranded"][-1] == after["stats"]["stranded"]
    assert got["mean_travel_min"][-1] == after["stats"]["mean_travel_min"]

    # Reset starts a fresh Mesa timeseries (no stale history from the old run).
    fresh = _reset(client, scenario="closure", seed=0, trips=40)
    for key, values in fresh["series"].items():
        assert len(values) == 1, key
    assert fresh["series"]["active"] == [fresh["stats"]["active"]]
    assert fresh["series"]["arrived"] == [0]
    assert fresh["series"]["stranded"] == [fresh["stats"]["stranded"]]
    assert sum(fresh["series"][k][0] for k in ("active", "arrived", "stranded")) == 40


def test_export_zip_matches_cli_run_artefacts(client, server):
    _reset(client, scenario="night_spine", seed=0, trips=24)
    snap = client.post("/api/step", json={"ticks": 3}).json()
    res = client.post("/api/export", json=_identity(snap))
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/zip")
    minute = int(round(snap["minute"]))
    assert f"kapan-night_spine-seed0-t{minute}.zip" in res.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(res.content))
    assert set(archive.namelist()) == EXPORT_FILES

    summary = json.loads(archive.read("summary.json"))
    model = server.STATE.model
    expected = model.summary()
    for key in (
        "arrived", "stranded", "n_pedestrians", "mean_travel_min", "reroutes",
        "mean_travelled_m", "share_unlit",
    ):
        assert summary[key] == expected[key], key
    assert summary["scenario"] == "night_spine"
    assert summary["seed"] == 0
    assert summary["trips"] == 24
    assert summary["minute"] == pytest.approx(snap["minute"])
    assert summary["closure_events"] == []

    trips = pd.read_csv(io.StringIO(archive.read("trips.csv").decode("utf-8")))
    assert len(trips) == 24
    assert {"agent_id", "profile", "travel_min", "travelled_m", "unlit_m", "arrived", "stranded"} <= set(trips.columns)
    edges = pd.read_csv(io.StringIO(archive.read("edges.csv").decode("utf-8")))
    assert len(edges) == len(model.edge_counts())
    by_profile = pd.read_csv(io.StringIO(archive.read("edges_by_profile.csv").decode("utf-8")))
    assert len(by_profile) >= 1
    assert set(by_profile.columns) == set(model.edge_counts_by_profile().columns)
    timeseries = pd.read_csv(io.StringIO(archive.read("timeseries.csv").decode("utf-8")))
    assert len(timeseries) == len(model.timeseries())
    assert {"minute", "active", "arrived", "mean_travel_min"} <= set(timeseries.columns)


def test_export_replays_statelessly_identically(server, client):
    _reset(client, scenario="night_spine", seed=3, trips=24)
    snap = client.post("/api/step", json={"ticks": 2}).json()
    identity = _identity(snap)
    first = client.post("/api/export", json=identity)
    assert first.status_code == 200
    # Wipe the in-memory model: the next export must rebuild and replay.
    server.STATE = server._State()
    second = client.post("/api/export", json=identity)
    assert second.status_code == 200
    z1 = zipfile.ZipFile(io.BytesIO(first.content))
    z2 = zipfile.ZipFile(io.BytesIO(second.content))
    for name in EXPORT_FILES:
        assert z1.read(name) == z2.read(name), name


def test_export_records_closure_events_and_rejects_unknown_scenario(client, server):
    edge = server.EDGES[0]
    payload = {
        "scenario": "day", "seed": 0, "trips": 12, "w_unlit": None, "minute": 1,
        "events": [{"u": edge["u"], "v": edge["v"], "closed": True, "minute": 0}],
    }
    res = client.post("/api/export", json=payload)
    assert res.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(res.content))
    summary = json.loads(archive.read("summary.json"))
    assert summary["closure_events"] == [
        {"u": edge["u"], "v": edge["v"], "closed": True, "minute": 0}
    ]
    model = server.STATE.model
    data = model.edge_data.get((edge["u"], edge["v"])) or model.edge_data.get((edge["v"], edge["u"]))
    assert data["passable"] is False
    bad = client.post("/api/export", json={**payload, "scenario": "nope"})
    assert bad.status_code == 400


def test_closure_case_closes_three_diagnostic_segments_without_outputs(client, server):
    # outputs/ is generated and absent from a fresh clone or hosted instance;
    # case 04 must still close the three diagnostic lanes from the full run.
    assert len(server.CLOSURE_SEGMENTS) == 3
    known = {frozenset((e["u"], e["v"])) for e in server.EDGES}
    for u, v in server.CLOSURE_SEGMENTS:
        assert frozenset((u, v)) in known
    snap = _reset(client, scenario="closure", trips=80)
    assert len(snap["closed"]) == 3
    assert {frozenset(pair) for pair in snap["closed"]} == {
        frozenset(pair) for pair in server.CLOSURE_SEGMENTS
    }
    after = client.post("/api/step", json={"ticks": 6}).json()
    assert len(after["closed"]) == 3
    stats = after["stats"]
    assert stats["active"] + stats["arrived"] + stats["stranded"] == 80
    assert sum(p["active"] for p in stats["profiles"].values()) == stats["active"]
    assert sum(p["arrived"] for p in stats["profiles"].values()) == stats["arrived"]


def test_health_endpoint_reports_ok(client):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["service"] == "kapan-streets-in-motion"
    assert "commit" in body and "sessions" in body
    assert body["api_base"] is False


def test_cors_allows_the_vercel_site_and_preflight(client):
    origin = "https://ai-ioe.vercel.app"
    res = client.get("/api/meta", headers={"Origin": origin})
    assert res.headers.get("access-control-allow-origin") == origin
    # Preflight for a JSON POST carrying the session header.
    pre = client.options(
        "/api/step",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-kapan-session",
        },
    )
    assert pre.status_code == 200
    assert pre.headers.get("access-control-allow-origin") == origin
    allow = pre.headers.get("access-control-allow-headers", "").lower()
    assert "x-kapan-session" in allow and "content-type" in allow
    # A Vercel preview URL is matched by pattern, a foreign origin is denied.
    prev = client.get("/api/meta", headers={"Origin": "https://ai-ioe-git-main-team.vercel.app"})
    assert prev.headers.get("access-control-allow-origin") == "https://ai-ioe-git-main-team.vercel.app"
    other = client.get("/api/meta", headers={"Origin": "https://example.com"})
    assert "access-control-allow-origin" not in other.headers


def test_api_base_injected_into_the_page(client, monkeypatch):
    page = client.get("/kapan")
    assert page.status_code == 200
    assert 'window.KAPAN_API_BASE = "";' in page.text
    monkeypatch.setenv("VITE_API_BASE_URL", "https://kapan-streets-in-motion.onrender.com/")
    page = client.get("/kapan")
    assert 'window.KAPAN_API_BASE = "https://kapan-streets-in-motion.onrender.com";' in page.text
    # The native name wins over the legacy Vite-style one.
    monkeypatch.setenv("KAPAN_API_BASE", "http://127.0.0.1:8018")
    page = client.get("/kapan")
    assert 'window.KAPAN_API_BASE = "http://127.0.0.1:8018";' in page.text


def test_visitors_get_isolated_simulation_sessions(client):
    a = {"X-Kapan-Session": "visitor-a"}
    b = {"X-Kapan-Session": "visitor-b"}
    client.post("/api/reset", json={"scenario": "night_spine", "seed": 0, "trips": 20}, headers=a)
    client.post("/api/reset", json={"scenario": "day", "seed": 0, "trips": 20}, headers=b)
    for _ in range(3):
        client.post("/api/step", json={"ticks": 1}, headers=a)
    sa = client.get("/api/state", headers=a).json()
    sb = client.get("/api/state", headers=b).json()
    assert sa["scenario"] == "night_spine" and sa["minute"] == 3
    assert sb["scenario"] == "day" and sb["minute"] == 0


def test_analysis_endpoint_reports_the_live_run(client):
    _reset(client, scenario="day", trips=40)
    client.post("/api/step", json={"ticks": 25})
    client.post("/api/reset", json={"scenario": "night_spine", "seed": 0, "trips": 40})
    client.post("/api/step", json={"ticks": 25})
    a = client.get("/api/analysis").json()
    assert a["labels"]["data"] == "simulated"
    assert "not observed" in a["labels"]["note"]
    assert a["behaviour"]["kruskal"]["df"] >= 1
    rho = a["morphology"]["betweenness_vs_count"]["rho"]
    assert rho is None or -1 <= rho <= 1
    assert a["compare"]["previous"]["scenario"] == "day"
    assert a["spatial"]["lanes_used"] >= 1
    lanes = a["compare"]["lanes"]
    n_edges = len(client.get("/api/meta").json()["edges"])
    assert len(lanes["baseline"]) == len(lanes["current"]) == n_edges
    assert sum(lanes["baseline"]) > 0 and sum(lanes["current"]) > 0
    assert 0 <= lanes["jaccard"] <= 1
    assert lanes["used_both"] >= 1
    rho = lanes["spearman"]["rho"]
    assert rho is None or -1 <= rho <= 1
    # Read-only: asking for the analysis never advances the run.
    before = client.get("/api/state").json()["minute"]
    client.get("/api/analysis")
    assert client.get("/api/state").json()["minute"] == before


def test_pwa_files_are_served_at_the_root_scope(client):
    # The manifest and the worker must answer at the root so the worker can
    # control the whole app (a /static/ worker would only see /static/).
    sw = client.get("/sw.js")
    assert sw.status_code == 200
    assert "javascript" in sw.headers["content-type"]
    assert "kapan-shell" in sw.text
    assert sw.headers.get("cache-control") == "no-cache"
    man = client.get("/manifest.webmanifest")
    assert man.status_code == 200
    assert "manifest" in man.headers["content-type"]
    data = man.json()
    assert data["start_url"] == "/" and data["scope"] == "/"
    assert {"192x192", "512x512"} <= {icon["sizes"] for icon in data["icons"]}


def test_rhino_geometry_exchange_round_trip(client, server):
    client.delete("/api/rhino-geometry")
    empty = client.get("/api/rhino-geometry").json()
    assert empty["features"] == [] and empty["count"] == 0
    e0, n0 = server.geo.reference_utm()
    payload = {"features": [
        {"type": "Feature", "properties": {"name": "spine test"},
         "geometry": {"type": "LineString", "coordinates": [[0, 0], [100, 50]]}},
        {"type": "Feature", "properties": {},
         "geometry": {"type": "Point", "coordinates": [10, 10]}},
    ]}
    res = client.post("/api/rhino-geometry", json=payload)
    assert res.status_code == 200 and res.json()["count"] == 2
    got = client.get("/api/rhino-geometry").json()
    line, point = got["features"]
    # Local metres in, absolute UTM out (origin added server-side).
    flat = [c for pair in line["geometry"]["coordinates"] for c in pair]
    assert flat == pytest.approx([e0, n0, e0 + 100, n0 + 50], abs=0.01)
    assert line["properties"]["name"] == "spine test"
    assert line["properties"]["source"] == "rhino"
    assert point["geometry"]["coordinates"] == pytest.approx([e0 + 10, n0 + 10], abs=0.01)
    bad = client.post("/api/rhino-geometry", json={"features": [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[0, 0]]}}]})
    assert bad.status_code == 400
    client.delete("/api/rhino-geometry")
    assert client.get("/api/rhino-geometry").json()["count"] == 0


def test_strict_accessibility_is_a_sensitivity_switch(client, server):
    """The hard width floor is opt-in per run, never the default."""
    from kapan_abm.profiles import PROFILES
    _reset(client, scenario="day", trips=60)
    assert server.STATE.model.strict_accessibility is False
    r = client.post("/api/reset", json={
        "scenario": "day", "trips": 60, "seed": 0, "strict_accessibility": True,
    })
    assert r.status_code == 200, r.text
    assert server.STATE.model.strict_accessibility is True
    # A step that names the identity keeps it; the flag travels with the run.
    client.post("/api/step", json={
        "ticks": 1, "scenario": "day", "seed": 0, "trips": 60, "minute": 1,
        "strict_accessibility": True,
    })
    assert server.STATE.model.strict_accessibility is True
    # Only PWD carries a usable-width floor; its soft penalty is the default.
    assert PROFILES["P4_pwd"].prefs.min_lane_width_m == 3.0
    assert PROFILES["P4_pwd"].prefs.narrow_lane_penalty == 3.0


def test_timed_events_survive_incremental_stepping(client, server):
    """Regression: stepping minute by minute must not drop a future event.

    The stateless sync records submitted events as applied; with per-minute
    calls (what the browser does) an event at t+2 sent at t+1 used to be
    skipped for ever, so closures silently never happened during playback.
    """
    meta = client.get("/api/meta").json()
    ev = next(c for c in meta["cases"] if c["key"] == "earthquake")["events"][0]
    _reset(client, scenario="earthquake", trips=200)
    snap = None
    for minute in range(1, int(ev["minute"]) + 3):
        snap = client.post("/api/step", json={
            "ticks": 0, "scenario": "earthquake", "seed": 0, "trips": 200,
            "minute": minute, "events": [ev],
        }).json()
    closed = {tuple(sorted(c)) for c in snap["closed"]}
    assert (ev["u"], ev["v"]) in closed or (ev["v"], ev["u"]) in closed


def test_earthquake_case_evacuates_to_open_space_with_aftershocks(client, server):
    meta = client.get("/api/meta").json()
    cases = {c["key"]: c for c in meta["cases"]}
    quake = cases["earthquake"]
    # Two aftershocks, both inside the 15-minute check window.
    assert len(quake["events"]) == 2
    assert all(e["minute"] < 15 for e in quake["events"])
    assert all(e["u"] and e["v"] for e in quake["events"])

    snap = _reset(client, scenario="earthquake", trips=60)
    assert snap["stats"]["total"] == 60
    model = server.STATE.model
    safe = set(server._open_space_nodes(model.network))
    # An open space is an area: its whole boundary contributes refuges, so
    # walkers spread out instead of all converging on the handball ground.
    assert len(safe) >= 10, len(safe)
    destinations = {a.destination for a in model._all_pedestrians}
    assert destinations <= safe
    assert len(destinations) >= 3, destinations

    # The first aftershock's lane is closed once the run passes its minute.
    ev = quake["events"][0]
    step = client.post("/api/step", json={
        "ticks": 0, "scenario": "earthquake", "seed": 0, "trips": 60,
        "minute": ev["minute"] + 1, "events": [ev],
    }).json()
    closed = {tuple(c) for c in step["closed"]}
    assert (ev["u"], ev["v"]) in closed or (ev["v"], ev["u"]) in closed


def test_session_store_is_capped(client, server, monkeypatch):
    monkeypatch.setattr(server, "MAX_SESSIONS", 2)
    for name in ("s1", "s2", "s3"):
        client.get("/api/state", headers={"X-Kapan-Session": name})
    assert len(server._SESSION_STATES) == 2
    assert "s1" not in server._SESSION_STATES  # least recently used evicted


def test_sim_page_has_minimal_dashboard_and_export():
    html = _sim_sources()
    for token in (
        'id="caseBrief"', 'id="legendFoot"', 'id="exportBtn"',
        "AGENT_SCALE_STOPS", "decodeSnapshot", "stats.profiles",
        'id="chWalking"', 'id="chArrived"', 'id="chMean"', 'id="heatChart"',
    ):
        assert token in html, token


# ---------------------------------------------------------------------------
# Hidden parameter lab
# ---------------------------------------------------------------------------
def test_lab_endpoint_reports_limits_and_profiles(client):
    info = client.get("/api/lab").json()
    assert info["enabled"] is True
    assert set(info["limits"]) == {
        "w_unlit", "w_crowding", "w_uphill", "w_downhill",
        "step_penalty_m", "speed_m_per_min",
        # 2026-12 behaviour extension: all priors, all validated here.
        "w_surveillance", "w_width", "w_visibility", "w_fatigue",
        "route_knowledge", "route_error_sigma", "blockage_tolerance",
        "reroute_speed", "panic_crowd", "accompanied",
    }
    assert info["limits"]["w_unlit"] == [0.0, 3.0]
    assert info["limits"]["w_crowding"] == [-1.0, 1.0]
    assert info["limits"]["w_uphill"] == [0.0, 3.0]
    assert {p["label"] for p in info["profiles"]} == {
        "P0_male", "P1_female", "P2_child",
        "P3_elderly", "P4_pwd", "P5_sexual_minority",
    }
    # The published priors come from PROFILES, so the page can diff edits
    # against them instead of against a run that already carries overrides.
    child = info["priors"]["P2_child"]
    assert child["w_unlit"] == 0.15 and child["w_crowding"] == 0.30
    assert child["w_uphill"] == 0.5 and child["w_downhill"] == 0.0
    assert child["step_penalty_m"] == 25.0 and child["speed_m_per_min"] == 60.0
    assert child["route_knowledge"] == 0.5  # extension prior, published like the rest
    assert info["priors"]["P3_elderly"]["speed_m_per_min"] == 52.0
    assert info["priors"]["P3_elderly"]["w_uphill"] == 2.5
    assert info["priors"]["P4_pwd"]["speed_m_per_min"] == 45.0


def test_meta_carries_terrain_block_and_edge_elevations(client):
    meta = client.get("/api/meta").json()
    terrain = meta["terrain"]
    assert terrain["enabled"] is False  # no fine DEM build loaded in this repo state
    assert "SRTM" in terrain["relief_note"]
    edge = meta["edges"][0]
    for field in ("elev_u", "elev_v", "gradient_pct", "slope_pct", "elev_source"):
        assert field in edge
    assert edge["elev_u"] is None and edge["gradient_pct"] is None


def test_cases_carry_outcome_names_and_briefs(client):
    meta = client.get("/api/meta").json()
    cases = {c["key"]: c for c in meta["cases"]}
    assert cases["midday"]["name"] == "Normal day"
    assert cases["evening"]["name"] == "Night"
    # Day and night, plus the two earthquake diagnostics (author decisions):
    # the published aftershocks and the controlled core-lane cut.
    assert list(cases) == ["midday", "evening", "earthquake", "quake_core"]
    assert cases["earthquake"]["name"] == "Earthquake"
    assert cases["quake_core"]["name"] == "Core lane cut"
    # The pair is labelled for what each shows, and the controlled cut is a
    # real lane the evacuation uses, not one of the aftershock lanes.
    quake_events = {(e["u"], e["v"]) for e in cases["earthquake"]["events"]}
    core_events = cases["quake_core"]["events"]
    assert len(core_events) == 1
    assert (core_events[0]["u"], core_events[0]["v"]) not in quake_events
    assert core_events[0]["minute"] == 2
    assert "controlled cut" in cases["quake_core"]["brief"]
    assert "off the evacuation routes" in cases["earthquake"]["watch"]
    for case in cases.values():
        assert case["name"] and case["brief"] and case["watch"]
        # The button is one outcome label: the old second descriptor line is gone.
        assert "short" not in case


def test_profile_overrides_reach_the_model_and_are_echoed(client, server):
    snap = client.post("/api/reset", json={
        "scenario": "night_spine", "seed": 0, "trips": 24,
        "profiles": {
            "P2_child": {"w_unlit": 0.0},
            "P1_female": {"speed_m_per_min": 60.0},
        },
    }).json()
    assert snap["params"]["overridden"] is True
    p2 = snap["params"]["profiles"]["P2_child"]
    assert p2["w_unlit"] == 0.0
    assert p2["w_crowding"] == 0.30  # untouched fields keep the published prior
    assert snap["params"]["profiles"]["P1_female"]["speed_m_per_min"] == 60.0
    prefs = {p.label: p for p in server.STATE.model._profile_choices}
    assert prefs["P2_child"].w_unlit == 0.0
    assert prefs["P1_female"].speed_m_per_min == 60.0
    # Profile overrides are per character: P0 keeps its published weights.
    assert prefs["P0_male"].w_unlit == 0.20

    plain = _reset(client, scenario="day", trips=24)
    assert plain["params"]["overridden"] is False
    assert plain["params"]["profiles"]["P2_child"]["w_unlit"] == 0.15


def test_shares_are_normalised_over_the_scenario_and_junk_is_rejected(client, server):
    res = client.post("/api/reset", json={
        "scenario": "night_spine", "trips": 24,
        "shares": {"P0_male": 1, "P2_child": 1, "P1_female": 2},
    })
    assert res.status_code == 200
    snap = res.json()
    assert snap["params"]["shares"] == pytest.approx({
        "P0_male": 0.25,
        "P2_child": 0.25,
        "P1_female": 0.50,
    })
    # Profiles not named in the override are dropped from the mix entirely.
    assert set(server.STATE.model.profile_mix) == set(snap["params"]["shares"])

    unknown = client.post("/api/reset", json={
        "scenario": "day", "trips": 12, "profiles": {"nope": {"w_unlit": 1}},
    })
    assert unknown.status_code == 400 and "Unknown profile" in unknown.json()["detail"]
    outside = client.post("/api/reset", json={
        "scenario": "day", "trips": 12,
        "profiles": {"P2_child": {"w_unlit": 4}},
    })
    assert outside.status_code == 400 and "outside" in outside.json()["detail"]
    not_in_scenario = client.post("/api/reset", json={
        "scenario": "night_spine", "trips": 12, "shares": {"P9_nope": 1},
    })
    assert not_in_scenario.status_code == 400


def test_lab_export_records_overrides_and_replays_identically(client, server):
    overrides = {
        "profiles": {"P2_child": {"w_unlit": 0.0}},
        "shares": {
            "P0_male": 1, "P1_female": 1,
            "P2_child": 1, "P3_elderly": 1,
        },
    }
    client.post("/api/reset", json={
        "scenario": "night_spine", "seed": 5, "trips": 16, **overrides,
    })
    snap = client.post("/api/step", json={
        "ticks": 2, **_identity(client.get("/api/state").json()), **overrides,
    }).json()
    identity = {**_identity(snap), **overrides}
    first = client.post("/api/export", json=identity)
    assert first.status_code == 200
    assert "-lab" in first.headers["content-disposition"]
    archive = zipfile.ZipFile(io.BytesIO(first.content))
    summary = json.loads(archive.read("summary.json"))
    assert summary["lab"] == {
        "profiles": {"P2_child": {"w_unlit": 0.0}},
        "shares": overrides["shares"],
    }
    # A cold server must rebuild and replay the same overridden run.
    server.STATE = server._State()
    second = client.post("/api/export", json=identity)
    assert second.status_code == 200
    assert zipfile.ZipFile(io.BytesIO(first.content)).read("trips.csv") == \
        zipfile.ZipFile(io.BytesIO(second.content)).read("trips.csv")


def test_lab_disabled_rejects_overrides(client, server, monkeypatch):
    monkeypatch.setattr(server, "LAB_ENABLED", False)
    info = client.get("/api/lab").json()
    assert info["enabled"] is False and info["profiles"] == []
    res = client.post("/api/reset", json={
        "scenario": "day", "trips": 12,
        "profiles": {"P2_child": {"w_unlit": 0.0}},
    })
    assert res.status_code == 403
    # The published model still runs normally.
    assert _reset(client, scenario="day", trips=12)["params"]["overridden"] is False


def test_sim_page_ships_the_lab_hidden():
    html = _sim_sources()
    assert 'id="labPanel" aria-labelledby="labTitle" hidden' in html
    for token in (
        'id="labBadge"', 'id="labApply"', 'id="labRevert"',
        "labIdentity", "snapshot.params", "/api/lab", "labRenderShares",
    ):
        assert token in html, token

def test_contained_walkers_never_leave_the_boundary(client, server):
    """User requirement: agents stay inside the red boundary for the whole run."""
    core = server.NODES_TABLE[server.NODES_TABLE["core"].astype(bool)]
    core_nodes = set(core["node"])
    pairs = server.STATE.trips(120)
    assert all(o in core_nodes and d in core_nodes for o, d in pairs)
    x0, x1 = float(core["x"].min()) - 5, float(core["x"].max()) + 5
    y0, y1 = float(core["y"].min()) - 5, float(core["y"].max()) + 5
    snap = client.post("/api/reset", json={"scenario": "day", "seed": 0, "trips": 60}).json()
    for _ in range(15):
        res = client.post("/api/step", json={
            "scenario": "day", "seed": 0, "trips": 60, "w_unlit": None,
            "minute": snap["minute"], "events": [], "ticks": 1,
        })
        assert res.status_code == 200
        snap = res.json()
        for row in snap["agents"]:
            x, y = float(row[1]), float(row[2])
            assert x0 <= x <= x1 and y0 <= y <= y1, row

def test_trips_are_capped_with_a_readable_error(client):
    # The request model caps a run at the measured 3,600-trip ceiling (3x the
    # published 1,200): one visitor cannot exhaust the 512 MB instance and
    # take every session down with it. The refusal is one readable sentence.
    res = client.post("/api/reset", json={"scenario": "day", "seed": 0, "trips": 5000})
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert "trips" in detail and "3600" in detail
    assert client.post("/api/reset", json={"scenario": "day", "trips": 0}).status_code == 400


def test_a_step_after_session_loss_reports_the_run_restored(client, server):
    headers = {"X-Kapan-Session": "restore-test-1"}
    snap = client.post(
        "/api/reset", json={"scenario": "day", "seed": 0, "trips": 20}, headers=headers
    ).json()
    first = client.post("/api/step", json=_identity(snap, ticks=2), headers=headers).json()
    assert "restored" not in first
    # Simulate the LRU dropping the session (or the process restarting).
    with server._SESSIONS_LOCK:
        server._SESSION_STATES.pop("restore-test-1")
    after = client.post("/api/step", json=_identity(first, ticks=1), headers=headers).json()
    assert after["restored"] is True
    # The run itself is rebuilt from its identity: same minute, same walkers.
    assert after["minute"] > first["minute"]
    assert len(after["agents"]) == len(first["agents"])
    again = client.post("/api/step", json=_identity(after, ticks=1), headers=headers).json()
    assert "restored" not in again
    # A different run identity rebuilds the model too - that is a case switch,
    # not a recovery, and it must not claim one.
    switched = client.post(
        "/api/step", json=dict(_identity(again, ticks=1), seed=7), headers=headers
    ).json()
    assert "restored" not in switched


def test_network_resilience_markers():
    # The wake message is driven by a real /health signal, a restored run is
    # announced, and drag-resizes settle instead of resizing every event.
    sim = _sim_sources()
    assert "async function pingHealth(timeoutMs = 3500){" in sim
    assert "if (!(await pingHealth())) showWake();" in sim
    assert 'fetch(API_BASE + "/health"' in sim
    assert "function showRestoredNote(){" in sim
    assert "if (snap.restored) showRestoredNote();" in sim
    assert "resizeTimer = setTimeout(() => { resizeTimer = 0; resizeGL(); }, 120);" in sim