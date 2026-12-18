"""Kapan live link for Grasshopper (Rhino 8, Python 3 / CPython component).

Mesa stays authoritative: this script only asks the Render backend to run
and draws what it returns. Agent positions come back in local metres
east/north of the shared reference point (data/geo_reference.json), ready
to drop into Rhino at Z=0:

    local = UTM - origin_UTM      origin = (338060.049, 3069000.161)

Grasshopper inputs (create matching params on the component):
    base_url     text   "" or the Render URL (default: the public Render backend)
    scenario     text   e.g. "day", "night_spine", "all_profiles" (default day)
    seed         int    default 0
    trips        int    default 1200
    ticks        int    steps to advance per run (default 1)
    session_id   text   one simulation per id (default "grasshopper-1")
    do_reset     bool   reset the session's run first (default True)
    do_step      bool   advance ticks (default True)
    do_analysis  bool   also fetch /api/analysis (default False)

Grasshopper outputs:
    points       Point3d list, local metres at Z=0
    local_xy     (dx, dy) tuples in the same order
    agent_ids    snapshot agent ids
    profiles     profile label per point
    statuses     "walking" / "arrived" / "stranded" per point
    state        "minute X - scenario Y" summary text
    error        failure message, "" when the run succeeded

Use Rhino 8's Python 3 (CPython) component, not legacy GhPython/IronPython:
this file uses urllib.request. A free Render instance sleeps when idle, so
the first call after a lull can take ~30-60 s (timeout below is 120 s).

Outside Rhino the same file is a small CLI against any running backend:

    python kapan_live.py --base http://127.0.0.1:8017 --trips 120 --ticks 2
"""

import json

try:
    from urllib.request import Request, urlopen
    from urllib.error import HTTPError, URLError
except ImportError:  # pragma: no cover - legacy IronPython fallback
    from urllib2 import Request, urlopen, HTTPError, URLError

try:
    import Rhino.Geometry as RG

    HAS_RHINO = True
except Exception:  # CPython outside Rhino: client logic only
    RG = None
    HAS_RHINO = False

# The shared origin (data/geo_reference.json). run_live prefers the value
# served by /api/meta and falls back to these constants.
ORIGIN_E = 338060.049
ORIGIN_N = 3069000.161
DEFAULT_BASE = "https://kapan-streets-in-motion.onrender.com"
STATUS_LABELS = {0: "walking", 1: "arrived", 2: "stranded"}

_REFERENCE_CACHE = {}


def _decode(raw):
    return raw.decode("utf-8") if hasattr(raw, "decode") else raw


def api_request(base, path, payload=None, session_id=None, timeout=120):
    """One JSON call to the backend ([] = parsed response dict)."""
    url = (base or DEFAULT_BASE).rstrip("/") + path
    headers = {}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if session_id:
        headers["X-Kapan-Session"] = str(session_id)
    request = Request(url, data=data, headers=headers,
                      method="POST" if payload is not None else "GET")
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read()
    except HTTPError as exc:
        detail = ""
        try:
            detail = json.loads(_decode(exc.read())).get("detail", "")
        except Exception:
            pass
        raise RuntimeError("backend %s (%s)" % (exc.code, detail or path))
    except URLError as exc:
        raise RuntimeError("could not reach the simulation server at %s (%s)"
                           % (url, getattr(exc, "reason", exc)))
    return json.loads(_decode(body))


def fetch_reference(base, timeout=120):
    """(origin_easting, origin_northing) from /api/meta, constants as fallback."""
    key = (base or DEFAULT_BASE).rstrip("/")
    if key in _REFERENCE_CACHE:
        return _REFERENCE_CACHE[key]
    origin = (ORIGIN_E, ORIGIN_N)
    try:
        ref = api_request(key, "/api/meta", timeout=timeout).get("reference") or {}
        if "e" in ref and "n" in ref:
            origin = (float(ref["e"]), float(ref["n"]))
    except Exception:
        pass
    _REFERENCE_CACHE[key] = origin
    return origin


def reset_simulation(base, scenario, seed, trips, session_id, timeout=120):
    return api_request(base, "/api/reset",
                       {"scenario": scenario, "seed": int(seed),
                        "trips": int(trips), "w_unlit": None},
                       session_id, timeout)


def step_simulation(base, ticks, session_id, timeout=120):
    return api_request(base, "/api/step", {"ticks": int(ticks)}, session_id, timeout)


def get_state(base, session_id, timeout=120):
    return api_request(base, "/api/state", session_id=session_id, timeout=timeout)


def get_analysis(base, session_id, timeout=120):
    return api_request(base, "/api/analysis", session_id=session_id, timeout=timeout)


def snapshot_local_points(snapshot, origin_e=ORIGIN_E, origin_n=ORIGIN_N):
    """Snapshot agent rows -> local-metre points (both wire shapes accepted)."""
    profiles = snapshot.get("profiles") or []
    out = []
    for row in snapshot.get("agents") or []:
        if isinstance(row, dict):
            agent_id = row.get("id")
            x, y = row.get("x"), row.get("y")
            profile = row.get("profile")
            status = row.get("status", 0)
        else:
            agent_id, x, y = row[0], row[1], row[2]
            pidx = row[3] if len(row) > 3 else None
            profile = profiles[pidx] if isinstance(pidx, int) and 0 <= pidx < len(profiles) else pidx
            status = row[4] if len(row) > 4 else 0
        out.append({
            "id": agent_id,
            "profile": profile,
            "status": STATUS_LABELS.get(status, str(status)),
            "dx": float(x) - origin_e,
            "dy": float(y) - origin_n,
        })
    return out


def run_live(base_url=None, scenario="day", seed=0, trips=1200, ticks=1,
             session_id="grasshopper-1", do_reset=True, do_step=True,
             want_analysis=False, timeout=120):
    """Reset (optionally), step, and return local points (+ analysis)."""
    base = (base_url or DEFAULT_BASE).rstrip("/")
    snapshot = None
    if do_reset:
        snapshot = reset_simulation(base, scenario, seed, trips, session_id, timeout)
    if do_step:
        snapshot = step_simulation(base, ticks, session_id, timeout)
    if snapshot is None:
        snapshot = get_state(base, session_id, timeout)
    origin_e, origin_n = fetch_reference(base, timeout)
    result = {
        "snapshot": snapshot,
        "points": snapshot_local_points(snapshot, origin_e, origin_n),
        "origin": [origin_e, origin_n],
        "minute": snapshot.get("minute"),
        "scenario": snapshot.get("scenario"),
    }
    if want_analysis:
        result["analysis"] = get_analysis(base, session_id, timeout)
    return result


# ---------------------------------------------------------------------------
# Grasshopper glue (only runs inside Rhino; inputs/outputs are component vars)
# ---------------------------------------------------------------------------
if HAS_RHINO:
    try:
        _result = run_live(
            globals().get("base_url"),
            globals().get("scenario") or "day",
            int(globals().get("seed") or 0),
            int(globals().get("trips") or 1200),
            int(globals().get("ticks") or 1),
            globals().get("session_id") or "grasshopper-1",
            bool(globals().get("do_reset", True)),
            bool(globals().get("do_step", True)),
            bool(globals().get("do_analysis", False)),
        )
        local_xy = [(p["dx"], p["dy"]) for p in _result["points"]]
        points = [RG.Point3d(dx, dy, 0) for dx, dy in local_xy]
        agent_ids = [p["id"] for p in _result["points"]]
        profiles = [p["profile"] for p in _result["points"]]
        statuses = [p["status"] for p in _result["points"]]
        state = "minute %s - %s - %d walkers" % (
            _result["minute"], _result["scenario"], len(points))
        error = ""
    except Exception as _exc:  # a failed call must not break the whole canvas
        points, local_xy, agent_ids, profiles, statuses = [], [], [], [], []
        state = ""
        error = str(_exc)


if __name__ == "__main__":  # CPython smoke run against any running backend
    import argparse

    _p = argparse.ArgumentParser(description="Kapan live link (CLI smoke run)")
    _p.add_argument("--base", default=DEFAULT_BASE)
    _p.add_argument("--scenario", default="day")
    _p.add_argument("--seed", type=int, default=0)
    _p.add_argument("--trips", type=int, default=120)
    _p.add_argument("--ticks", type=int, default=2)
    _p.add_argument("--session", default="grasshopper-cli")
    _p.add_argument("--analysis", action="store_true")
    _a = _p.parse_args()
    _r = run_live(_a.base, _a.scenario, _a.seed, _a.trips, _a.ticks, _a.session,
                 want_analysis=_a.analysis)
    print(json.dumps({
        "minute": _r["minute"], "scenario": _r["scenario"],
        "points": len(_r["points"]), "first": _r["points"][:3],
    }, indent=2))
