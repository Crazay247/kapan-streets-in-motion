"""The Grasshopper live link: pure client logic against a stub backend.

The script itself runs inside Rhino's Python 3 component; here only the
transport-agnostic parts are exercised (HTTP via urllib against a local stub
server, snapshot -> local-metre conversion), so they are verified in CPython.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "tools" / "grasshopper" / "kapan_live.py"


def load_module():
    spec = importlib.util.spec_from_file_location("kapan_live", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _snapshot(minute):
    return {
        "minute": minute,
        "scenario": "day",
        "profiles": ["P0_male", "P1_female", "P2_child"],
        "agents": [
            [1, 338160.049, 3069050.161, 0, 0],   # +100 E, +50 N, walking
            [2, 338060.049, 3069000.161, 1, 1],   # the origin itself, arrived
            [3, 338000.0, 3068900.0, 2, 2],       # west/south of origin, stranded
        ],
    }


@pytest.fixture(scope="module")
def stub():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def _send(self, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _record(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            seen.append({
                "method": self.command, "path": self.path,
                "session": self.headers.get("X-Kapan-Session"),
                "body": json.loads(raw.decode("utf-8")) if raw else None,
            })

        def do_GET(self):
            self._record()
            if self.path == "/api/meta":
                self._send({"reference": {"e": 338060.049, "n": 3069000.161}})
            elif self.path == "/api/analysis":
                self._send({"labels": {"data": "simulated"}})
            elif self.path == "/api/state":
                self._send(_snapshot(0))
            else:
                self.send_error(404)

        def do_POST(self):
            self._record()
            if self.path == "/api/reset":
                self._send(_snapshot(0))
            elif self.path == "/api/step":
                self._send(_snapshot(1))
            elif self.path == "/api/rhino-geometry":
                body = seen[-1]["body"] or {}
                self._send({"ok": True, "count": len(body.get("features") or [])})
            else:
                self.send_error(404)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", seen
    server.shutdown()


def test_run_live_reset_step_and_local_points(stub):
    base, seen = stub
    seen.clear()
    gh = load_module()
    result = gh.run_live(base, scenario="day", seed=3, trips=120, ticks=2,
                         session_id="gh-test", do_reset=True, do_step=True,
                         want_analysis=True)
    points = result["points"]
    assert [(p["id"], p["profile"], p["status"]) for p in points] == [
        (1, "P0_male", "walking"), (2, "P1_female", "arrived"), (3, "P2_child", "stranded"),
    ]
    # Hand-worked against the origin (338060.049, 3069000.161).
    assert (points[0]["dx"], points[0]["dy"]) == pytest.approx((100.0, 50.0), abs=1e-6)
    assert (points[1]["dx"], points[1]["dy"]) == pytest.approx((0.0, 0.0), abs=1e-6)
    assert (points[2]["dx"], points[2]["dy"]) == pytest.approx((-60.049, -100.161), abs=1e-6)
    assert result["analysis"]["labels"]["data"] == "simulated"
    # Reset carried the run identity; both calls carried the session header.
    posts = [s for s in seen if s["method"] == "POST"]
    assert [s["path"] for s in posts] == ["/api/reset", "/api/step"]
    assert posts[0]["body"] == {"scenario": "day", "seed": 3, "trips": 120, "w_unlit": None}
    assert all(s["session"] == "gh-test" for s in posts)
    analysis_gets = [s for s in seen if s["path"] == "/api/analysis"]
    assert analysis_gets and all(s["session"] == "gh-test" for s in analysis_gets)


def test_step_without_reset_uses_the_session_model(stub):
    base, seen = stub
    seen.clear()
    gh = load_module()
    result = gh.run_live(base, ticks=1, session_id="gh-step-only",
                         do_reset=False, do_step=True)
    assert result["minute"] == 1
    assert [s["path"] for s in seen if s["method"] == "POST"] == ["/api/step"]


def test_snapshot_local_points_accepts_dict_rows():
    gh = load_module()
    snap = {"profiles": [], "agents": [
        {"id": 7, "x": 338060.049, "y": 3069000.161, "profile": "P4_pwd", "status": 1}]}
    (point,) = gh.snapshot_local_points(snap)
    assert point == {"id": 7, "profile": "P4_pwd", "status": "arrived", "dx": 0.0, "dy": 0.0}


def test_geometry_to_local_features_filters_and_rounds():
    gh = load_module()
    feats = gh.geometry_to_local_features([
        {"kind": "line", "points": [[0.123456, 1.5], [2, 3]], "name": "spine"},
        {"kind": "point", "points": [[float("nan"), 1.0], [5, 6]]},
        {"kind": "line", "points": [[1, 1]]},  # dropped: needs two points
    ])
    assert len(feats) == 2
    assert feats[0]["geometry"] == {"type": "LineString",
                                    "coordinates": [[0.123, 1.5], [2.0, 3.0]]}
    assert feats[0]["properties"] == {"name": "spine"}
    assert feats[1]["geometry"] == {"type": "Point", "coordinates": [5.0, 6.0]}


def test_send_geometry_posts_features(stub):
    base, seen = stub
    seen.clear()
    gh = load_module()
    feats = gh.geometry_to_local_features(
        [{"kind": "line", "points": [[0, 0], [10, 0]], "name": "test line"}])
    resp = gh.send_geometry(base, feats)
    assert resp == {"ok": True, "count": 1}
    posts = [s for s in seen if s["path"] == "/api/rhino-geometry"]
    assert posts
    assert posts[0]["body"]["features"][0]["geometry"]["coordinates"] == [[0.0, 0.0], [10.0, 0.0]]


def test_unreachable_backend_raises_a_readable_error(stub):
    gh = load_module()
    with pytest.raises(RuntimeError, match="could not reach"):
        gh.api_request("http://127.0.0.1:9", "/api/meta", timeout=5)
