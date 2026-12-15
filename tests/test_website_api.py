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


def test_snapshot_v2_is_compact_and_names_profiles_once(client):
    snap = _reset(client, scenario="all_profiles", trips=24)
    assert snap["v"] == 2
    assert "lit" not in snap
    assert len(snap["agents"]) == 24
    assert all(isinstance(row, list) and len(row) == 5 for row in snap["agents"])
    labels = snap["profiles"]
    assert len(labels) == 6 and len(set(labels)) == 6
    for agent_id, x, y, idx, status in snap["agents"]:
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


def test_sim_page_has_minimal_dashboard_and_export():
    html = (REPO_ROOT / "website" / "static" / "index.html").read_text(encoding="utf-8")
    for token in (
        'id="caseBrief"', 'id="legendFoot"', 'id="exportBtn"',
        "AGENT_SCALE_STOPS", "decodeSnapshot", "stats.profiles",
        'id="mesaLive"', 'id="chartCrowd"', 'id="chartWalk"', "renderCharts",
        "snap.series",
    ):
        assert token in html, token
