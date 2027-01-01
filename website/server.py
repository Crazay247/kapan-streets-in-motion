"""Live Mesa web server for the Kapan pedestrian simulation.

The browser does not reimplement the model. This process owns one real
``KapanModel`` (``src/kapan_abm``) at a time; the page asks it to reset,
step, and toggle segment closures, and renders the agent positions it
returns. What moves on screen is therefore the Mesa simulation itself -
same routing cache, same distance-budgeted walking, same reroute-on-closure
behaviour as the headless demonstration - not a recording of it.

Run from the project root::

    uv sync --extra web
    uv run python website/server.py          # http://127.0.0.1:8017

Deploying "online" means hosting this one Python process anywhere that
runs uvicorn, e.g. ``uvicorn website.server:app --host 0.0.0.0 --port $PORT``.
It is a single-session demo server (one model in memory, no accounts):
fine for a thesis defence or a classroom, not a multi-user service.

Endpoints
---------
GET  /api/meta     static network geometry, scenarios, profile legend
GET  /api/lab      parameter-lab availability, limits, profile legend
POST /api/reset    {scenario, seed, trips, w_unlit, profiles, shares} -> snapshot
POST /api/step     {ticks} -> snapshot after advancing the model
POST /api/toggle   {u, v} -> close/reopen one segment (agents reroute)
GET  /api/state    current snapshot (auto-creates a day run on first call)
POST /api/export   {run identity} -> ZIP of run artefacts (summary, trips,
                   edges, edges by profile, timeseries)

The optional ``profiles``/``shares`` fields are the hidden parameter lab
(see ``LAB_ENABLED``): per-profile behavioural weights and population
shares that override the published priors for one run. They are rejected on
a host where the lab is disabled, echoed back in every snapshot as
``params``, and recorded in the export so a modified run can never be
mistaken for the published model.
"""

from __future__ import annotations

import io
import json
import math
import os
import sys
import threading
import time
import zipfile
from collections import OrderedDict
from dataclasses import replace
from pathlib import Path

import networkx as nx

# src layout: make kapan_abm importable when run as `python website/server.py`
# or imported as website.server:app by Vercel, not only when pip-installed.
_SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import numpy as np
import pandas as pd
from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from pyproj import Transformer
from starlette.middleware.gzip import GZipMiddleware

from kapan_abm import geo
from kapan_abm.demand import (
    evacuation_trips,
    KAPAN_AVG_HOUSEHOLD_SIZE, gravity_trips, home_trips, load_node_table,
)
from kapan_abm.agents import DEFAULT_WALK_SPEED_M_PER_MIN
from kapan_abm.model import KapanModel
from kapan_abm.network import attach_node_table, load_from_csv
from kapan_abm.profiles import PROFILES, escorted
from kapan_abm.route_choice import directional_gradient_pct
from kapan_abm.scenarios import SCENARIOS, apply_scenario
# The private thesis-archive panel (website/admin.py). Imported relatively
# under uvicorn and from the file's own directory when loaded as a plain file.
try:
    from . import admin as thesis_admin
except ImportError:  # pragma: no cover - script / importlib spec mode
    if str(Path(__file__).resolve().parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    import admin as thesis_admin  # type: ignore[no-redef]

# The library API (website/library/api.py): items, files and collections on
# the same authenticated /admin surface, with the admin module's guards.
try:
    from .library import api as library_api
except ImportError:  # pragma: no cover - script / importlib spec mode
    from library import api as library_api  # type: ignore[no-redef]

# The public share router (website/library/share.py): a read-only showcase
# behind an expiring token, no session - the token is the only credential.
try:
    from .library import share as library_share
except ImportError:  # pragma: no cover - script / importlib spec mode
    from library import share as library_share  # type: ignore[no-redef]

PROJECT = Path(__file__).resolve().parents[1]
DATA = PROJECT / "data" / "processed"
#: Prefer the terrain-enriched network when a DEM build has produced it;
#: otherwise the flat baseline. The choice is recorded in meta.terrain.
TERRAIN_CSV = DATA / "kapan_block_terrain.csv"
EDGE_CSV = TERRAIN_CSV if TERRAIN_CSV.exists() else DATA / "kapan_block.csv"
NODE_CSV = DATA / "kapan_nodes.csv"
STATIC_DIR = Path(__file__).resolve().parent / "static"
DOCS_DIR = STATIC_DIR / "docs"
# Slugs of the generated documentation pages, in sidebar order. Keep in sync
# with PAGES in scripts/build_docs.py (enforced by tests/test_build_docs.py).
DOCS_PAGES: tuple[str, ...] = (
    "index",
    "thesis",
    "study-area",
    "model",
    "data",
    "behaviour",
    "results",
    "implementation",
    "simulation-guide",
    "survey",
    "references",
    "roadmap",
)
OD_SEED = 20261208  # same fixed demand as the headless demonstration

# ---------------------------------------------------------------------------
# Hidden parameter lab
# ---------------------------------------------------------------------------
# The page can reveal an override panel (URL hash ``#lab``, or the L key)
# and the Agents pop-up, which change the six behavioural profiles' weights
# and the run's population shares. It is a research tool, not part of the
# published model: overridden runs are labelled everywhere (badge, snapshot
# ``params.overridden``, export ``lab`` block). Overrides travel with each
# request and form part of the stateless-replay cache key, so a visitor's
# tweaks restart only their own replayed run — the published priors are
# never rewritten. Enabled by default, including on public hosts;
# ``KAPAN_LAB=0`` disables it entirely.
LAB_ENABLED = os.environ.get("KAPAN_LAB", "1") == "1"

#: Hard limits for lab overrides. Out-of-range values are rejected rather
#: than clamped, so a typo cannot quietly produce a plausible-looking run.
LAB_LIMITS: dict[str, tuple[float, float]] = {
    "w_unlit": (0.0, 3.0),
    "w_crowding": (-1.0, 1.0),
    "w_uphill": (0.0, 3.0),
    "w_downhill": (0.0, 3.0),
    "step_penalty_m": (0.0, 400.0),
    "speed_m_per_min": (30.0, 100.0),
    # Extension fields (2026-12 behaviour brief). All are priors; limits are
    # wide enough to explore but narrow enough to reject a typo.
    "w_surveillance": (0.0, 2.0),
    "w_width": (0.0, 3.0),
    "w_visibility": (0.0, 2.0),
    "w_fatigue": (0.0, 3.0),
    "route_knowledge": (0.0, 1.0),
    "route_error_sigma": (0.0, 1.0),
    "blockage_tolerance": (0.0, 1.0),
    "reroute_speed": (0.0, 1.0),
    "panic_crowd": (-1.0, 1.0),
    "accompanied": (0.0, 1.0),
}
LAB_FIELDS = tuple(LAB_LIMITS)

# The core study block in WGS84 (west, south, east, north), centred on the
# Kapan Handball Ground; converted to UTM metres so the page can draw the
# exact rectangle the model flags.
# One definition, in data/geo_reference.json (see kapan_abm.geo).
CORE_BOX_WGS84 = geo.CORE_BOX_WGS84

# docs_url=None: /docs serves the research documentation pages (below),
# not FastAPI's Swagger UI, which is unused by this demo.
app = FastAPI(title="Kapan Agents Based Modelling Simulation", docs_url=None)
# Private thesis archive: /admin (login-protected, fail-closed; see admin.py).
app.include_router(thesis_admin.router)
# Library API: /admin/api/library, upload, items, files, collections.
app.include_router(library_api.router)
# Public share page: /s/{token} (read-only showcase, token is the credential).
app.include_router(library_share.router)


@app.exception_handler(MemoryError)
async def _out_of_memory(request, exc):
    # Request sizes are capped (trips <= 3600), but if the host is still
    # exhausted, answer this one request with a readable error instead of
    # letting the worker die and take every session with it.
    return JSONResponse(status_code=503, content={"detail":
        "The simulation server is out of memory for this run; "
        "try fewer walkers or retry in a moment."})


@app.exception_handler(RequestValidationError)
async def _invalid_request(request, exc):
    # One readable sentence instead of FastAPI's list of error objects: the
    # page shows `detail` verbatim in its failure strip.
    first = (exc.errors() or [{}])[0]
    loc = ".".join(str(p) for p in first.get("loc", ()) if p != "body")
    msg = first.get("msg", "invalid request")
    return JSONResponse(status_code=400, content={"detail": f"{loc}: {msg}" if loc else msg})
app.add_middleware(GZipMiddleware, minimum_size=1024)


# ---------------------------------------------------------------------------
# Host wiring: split frontend/backend (Vercel page calling the Render API)
# ---------------------------------------------------------------------------
def _api_base() -> str:
    """Absolute API base the page should call, or ``""`` for same-origin.

    The frontend is plain JavaScript with no build step (not a Vite app), so
    an environment variable cannot reach the browser by itself: the server
    reads it and injects it into the page. ``KAPAN_API_BASE`` is the native
    name; ``VITE_API_BASE_URL`` is accepted too because the Vercel project
    already defines it. Unset = same origin (Render serves page and API, or
    local development).
    """
    base = os.environ.get("KAPAN_API_BASE") or os.environ.get("VITE_API_BASE_URL") or ""
    return base.strip().rstrip("/")


_DEFAULT_ORIGINS = "https://ai-ioe.vercel.app,http://127.0.0.1:8017,http://localhost:8017"


def _allowed_origins() -> list[str]:
    """Browser origins allowed to call the API cross-origin.

    Comma-separated ``KAPAN_ALLOWED_ORIGINS`` overrides the default (the
    Vercel site plus local development). No wildcard: only named origins,
    and no credentials are used (the session id is a plain request header),
    so the list stays explicit.
    """
    raw = os.environ.get("KAPAN_ALLOWED_ORIGINS") or _DEFAULT_ORIGINS
    return [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]


# Added after GZip so it is the outermost middleware: preflights and error
# responses keep their CORS headers. Preview deployments follow the
# https://ai-ioe-<hash>-<team>.vercel.app pattern.
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_origin_regex=r"https://ai-ioe[a-z0-9-]*\.vercel\.app",
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Kapan-Session"],
    max_age=600,
)


# ---------------------------------------------------------------------------
# Static network (built once; geometry never changes between scenarios)
# ---------------------------------------------------------------------------
def _fresh_network():
    network = load_from_csv(EDGE_CSV)
    attach_node_table(network, NODE_CSV)
    _apply_surveillance(network)
    return network


def _apply_surveillance(network) -> None:
    """Placeholder surveillance proxy on every lane (documented stand-in).

    No active-frontage or surveillance survey exists for Kapan, so this is a
    proxy from what OSM already maps: lit, width, and proximity to a mapped
    facility (shops, schools, temples...). It can rank lanes; it does not
    measure eyes on the street - see data/README.md.
    """
    try:
        data = json.loads((Path(__file__).resolve().parent / "static" / "data"
                           / "facilities.geojson").read_text(encoding="utf-8"))
        points = [tuple(f["geometry"]["coordinates"][:2]) for f in data["features"]]
    except Exception:
        points = []
    pos = network.positions
    for u, v, edge in network.graph.edges(data=True):
        (x0, y0), (x1, y1) = pos[u], pos[v]
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        near = 1.0 if any((mx - px) ** 2 + (my - py) ** 2 <= 60 ** 2 for px, py in points) else 0.0
        lit = 0.3 if edge.get("lit", True) else 0.0
        width = 0.2 * min(1.0, float(edge.get("width_m", 0.0)) / 4.0)
        edge["surveillance"] = round(min(1.0, 0.5 * near + lit + width), 3)


def _contained_setup() -> tuple[np.ndarray, list[tuple[str, str]]]:
    """Walkers confined to the marked block (the red boundary).

    Returns ``(node mask, edge list)``: routing may use only the block's
    street edges, and origins/homes only its main connected piece - the
    block's network is split into 46 + 2 + 1 + 1 + 1 junctions, so drawing
    endpoints from the small pieces would strand walkers.
    """
    graph = _fresh_network().graph
    core_edges = [(u, v) for u, v, d in graph.edges(data=True) if d.get("core")]
    adjacency: dict[str, set[str]] = {}
    for u, v in core_edges:
        adjacency.setdefault(u, set()).add(v)
        adjacency.setdefault(v, set()).add(u)
    best: set[str] = set()
    seen: set[str] = set()
    for start in adjacency:
        if start in seen:
            continue
        piece, stack = {start}, [start]
        seen.add(start)
        while stack:
            node = stack.pop()
            for neighbour in adjacency[node]:
                if neighbour not in seen:
                    seen.add(neighbour)
                    piece.add(neighbour)
                    stack.append(neighbour)
        if len(piece) > len(best):
            best = piece
    mask = NODES_TABLE["node"].isin(best).to_numpy()
    return mask, core_edges


def _build_static_edges(network) -> list[dict]:
    edges = []
    for u, v, data in network.graph.edges(data=True):
        points = data.get("geometry") or [
            network.positions[u], network.positions[v]
        ]
        elev_u = data.get("elev_u")
        elev_v = data.get("elev_v")
        edges.append({
            "u": u, "v": v,
            "name": data.get("name", "") or "",
            "kind": data.get("kind", "lane"),
            "highway": data.get("highway", ""),
            "width_m": float(data.get("width_m", 3.5)),
            "core": bool(data.get("core", False)),
            "length_m": float(data.get("length_m", 0.0)),
            "lit_class": bool(data.get("lit_class", True)),
            "lit_spine": bool(data.get("lit_spine", True)),
            "points": [[round(float(x), 1), round(float(y), 1)] for x, y in points],
            # Terrain (nulls when no DEM build is loaded): stored-direction
            # elevations + signed gradient for the slope view/tooltip.
            "elev_u": None if elev_u is None else round(float(elev_u), 1),
            "elev_v": None if elev_v is None else round(float(elev_v), 1),
            "gradient_pct": (
                None if elev_u is None
                else round(directional_gradient_pct(data, u, v), 2)
            ),
            "slope_pct": (
                None if elev_u is None else round(float(data.get("slope_pct", 0.0)), 2)
            ),
            "elev_source": str(data.get("elev_source") or ""),
            "dem_resolution_m": (
                None if data.get("dem_resolution_m") is None
                else float(data["dem_resolution_m"])
            ),
        })
    return edges


def _terrain_info(network) -> dict:
    """Terrain provenance for the viewer (source line + slope-mode gate)."""
    source = ""
    resolution = None
    has_elevation = False
    coarse = False
    for _u, _v, data in network.graph.edges(data=True):
        if data.get("elev_u") is None:
            continue
        has_elevation = True
        if not source:
            source = str(data.get("elev_source") or "")
            resolution = data.get("dem_resolution_m")
        res = data.get("dem_resolution_m")
        if "srtm" in str(data.get("elev_source") or "").lower():
            coarse = True
        elif res is not None and float(res) >= 50.0:
            coarse = True
    enabled = has_elevation and not coarse
    srtm_grid = (Path(__file__).resolve().parent / "static" / "data"
                 / "elevation_grid.json").exists()
    return {
        "enabled": enabled,
        "source": source,
        "resolution_m": None if resolution is None else float(resolution),
        "relief_note": (
            f"DEM {float(resolution):g} m ({source})" if enabled
            else "SRTM 90 m contours only, illustrative" if srtm_grid
            else "no elevation data"
        ),
    }


def _core_bounds() -> list[float]:
    west, south, east, north = CORE_BOX_WGS84
    x0, y0 = geo.lonlat_to_utm(west, south)
    x1, y1 = geo.lonlat_to_utm(east, north)
    return [round(min(x0, x1), 1), round(max(x0, x1), 1),
            round(min(y0, y1), 1), round(max(y0, y1), 1)]


# The three diagnostic closures selected by scripts/run_demo.py from the full
# run (the dead-end lanes that strand the most buildings). Kept here so a
# fresh clone - whose outputs/ tree is generated and not committed - still
# runs the "Close the bazaar lane" case for real; a local full run overrides.
_FALLBACK_CLOSURE_SEGMENTS = [
    ("j6225656990", "j6225657015"),
    ("j5049940899", "j5049940901"),
    ("j2169426628", "j2169426518"),
]


def _closure_segments() -> list[list[str]]:
    """The three diagnostic closures from the completed full run, if present."""
    run_json = PROJECT / "outputs" / "demo" / "full" / "run.json"
    try:
        segments = json.loads(run_json.read_text(encoding="utf-8"))["closures"]["segments"]
        if segments:
            return [[str(u), str(v)] for u, v in segments]
    except Exception:
        pass
    return [[u, v] for u, v in _FALLBACK_CLOSURE_SEGMENTS]


_BASE_NETWORK = _fresh_network()
EDGES = _build_static_edges(_BASE_NETWORK)
TERRAIN_INFO = _terrain_info(_BASE_NETWORK)

# Node index for snapshot next-node refs (agents carry the index of the
# junction they are heading to; the page maps it through meta["nodes"]).
# Coordinates are the junction positions themselves: the endpoints of an
# edge's drawn geometry can sit tens of metres away on split OSM ways, and
# mixing the two frames misplaces every interpolated walker.
NODE_INDEX: dict[str, int] = {}
NODE_COORDS: list[list[float]] = []
for _node in sorted(_BASE_NETWORK.positions):
    NODE_INDEX[_node] = len(NODE_COORDS)
    _x, _y = _BASE_NETWORK.positions[_node]
    NODE_COORDS.append([round(float(_x), 1), round(float(_y), 1)])
BOUNDS = [
    round(min(_BASE_NETWORK.positions[n][0] for n in _BASE_NETWORK.positions), 1),
    round(max(_BASE_NETWORK.positions[n][0] for n in _BASE_NETWORK.positions), 1),
    round(min(_BASE_NETWORK.positions[n][1] for n in _BASE_NETWORK.positions), 1),
    round(max(_BASE_NETWORK.positions[n][1] for n in _BASE_NETWORK.positions), 1),
]
CORE_BOUNDS = _core_bounds()
CLOSURE_SEGMENTS = _closure_segments()
NODES_TABLE = load_node_table(NODE_CSV)

# ---------------------------------------------------------------------------
# Six AI agent characters (the model's behavioural profiles, introduced)
# ---------------------------------------------------------------------------
# Colours: Okabe-Ito, the colour-blind-safe qualitative palette, so each
# character is distinguishable from the white/grey city fabric and from the
# other five. Names/roles are a presentation device for the demonstration -
# they personify the profiles, they do not add behaviour to them.
PERSONAS: dict[str, dict] = {
    "P0_male": {
        "name": "Male", "archetype": "Direct routes", "tone": "#0072B2",
        "line": "Shortest routes first; light, crowds and stairs rarely change the choice.",
        "watch": "Takes the direct line at any hour.",
    },
    "P1_female": {
        "name": "Female", "archetype": "Strongest night detours", "tone": "#009E73",
        "line": "After dark, will walk twice the distance to stay lit; seeks busy, overlooked streets.",
        "watch": "The strongest detours around darkness — the geography-of-fear mechanism.",
    },
    "P2_child": {
        "name": "Child", "archetype": "With an adult · slower pace", "tone": "#E69F00",
        "line": "Accompanied trips; slower (60 m/min), mild crowd and stair sensitivity.",
        "watch": "Follows the adult's route; steps cost little more than distance.",
    },
    "P3_elderly": {
        "name": "Elderly", "archetype": "Avoids stairs and climbs", "tone": "#D55E00",
        "line": "Slower (52 m/min); stepped passages are effectively impassable.",
        "watch": "Refuses the stepped shortcuts the others use.",
    },
    "P4_pwd": {
        "name": "PWD", "archetype": "Step-free, clear lanes", "tone": "#CC79A7",
        "line": "Slowest pace (45 m/min); stairs effectively impassable, climbs cost most.",
        "watch": "Only step-free, uncluttered routes are viable.",
    },
    "P5_sexual_minority": {
        "name": "Sexual Minority", "archetype": "Safety-seeking at night", "tone": "#56B4E9",
        "line": "At night, detours to lit, busy, overlooked lanes; by day behaves like the general population.",
        "watch": "Night routes trade distance for light and company.",
    },
}


def _persona_payload() -> list[dict]:
    payload = []
    for key, profile in PROFILES.items():
        persona = dict(PERSONAS.get(key, {}))
        prefs = profile.prefs
        persona.update({
            "key": key,
            "label": prefs.label,
            "source": prefs.source,
            "weights": {
                "w_unlit": prefs.w_unlit,
                "w_crowding": prefs.w_crowding,
                "w_uphill": prefs.w_uphill,
                "w_downhill": prefs.w_downhill,
                "step_penalty_m": prefs.step_penalty_m,
                "speed_m_per_min": prefs.speed_m_per_min,
            },
        })
        payload.append(persona)
    return payload


def _validate_lab(
    profiles: dict[str, dict[str, float]] | None,
    shares: dict[str, float] | None,
) -> tuple[dict[str, dict[str, float]], dict[str, float] | None]:
    """Check a lab request before it reaches the model.

    Raises ``ValueError`` for anything the model cannot honour (unknown
    profile or field, non-finite or out-of-range value); the HTTP layer turns
    that into a 400. A disabled lab raises 403 here rather than later, so the
    caller never half-applies an override.
    """
    if not LAB_ENABLED and (profiles or shares):
        raise HTTPException(
            status_code=403, detail="The parameter lab is disabled on this host."
        )
    clean: dict[str, dict[str, float]] = {}
    for key, fields in (profiles or {}).items():
        if key not in PROFILES:
            raise ValueError(f"Unknown profile {key!r}.")
        unknown = set(fields) - set(LAB_FIELDS)
        if unknown:
            raise ValueError(f"{key}: unknown fields {sorted(unknown)}.")
        values: dict[str, float] = {}
        for field, value in fields.items():
            low, high = LAB_LIMITS[field]
            number = float(value)
            if not np.isfinite(number) or not (low <= number <= high):
                raise ValueError(
                    f"{key}.{field}={number:g} is outside {low:g}..{high:g}."
                )
            values[field] = number
        if values:
            clean[key] = values
    clean_shares = None
    if shares:
        unknown = set(shares) - set(PROFILES)
        if unknown:
            raise ValueError(f"Unknown profiles in shares: {sorted(unknown)}.")
        clean_shares = {key: float(value) for key, value in shares.items()}
        if any(value < 0 for value in clean_shares.values()):
            raise ValueError("Shares cannot be negative.")
        if sum(clean_shares.values()) <= 0:
            raise ValueError("Shares must sum to a positive number.")
    return clean, clean_shares


def _profile_priors() -> dict[str, dict[str, float]]:
    """The published per-character parameters, for diffing lab edits.

    The page only sends fields that differ from these, so an untouched panel
    applies nothing and typing a published value back removes that override.
    """
    out: dict[str, dict[str, float]] = {}
    for label, profile in PROFILES.items():
        values: dict[str, float] = {}
        for field_name in LAB_FIELDS:
            value = getattr(profile.prefs, field_name)
            if field_name == "speed_m_per_min":
                value = value or DEFAULT_WALK_SPEED_M_PER_MIN
            values[field_name] = float(value or 0.0)
        out[label] = values
    return out


def _lab_mix(mix, profiles, shares):
    """Apply lab overrides to a scenario's ``(prefs, weight)`` mix.

    Shares are renormalised over the profiles the scenario actually uses, so
    an override can never smuggle a profile into a run that does not have it.
    Weights are replaced per profile on a copy of the frozen dataclass.
    """
    if shares:
        labels = {prefs.label for prefs, _weight in mix}
        kept = {key: float(value) for key, value in shares.items() if key in labels}
        if not kept:
            raise ValueError("No overridden share belongs to this scenario.")
        total = sum(kept.values())
        if total <= 0:
            raise ValueError("Overridden shares for this scenario sum to zero.")
        mix = [
            (prefs, kept[prefs.label] / total)
            for prefs, _weight in mix
            if prefs.label in kept
        ]
    if profiles:
        mix = [
            (
                replace(prefs, **profiles[prefs.label])
                if prefs.label in profiles
                else prefs,
                weight,
            )
            for prefs, weight in mix
        ]
    return mix


# ---------------------------------------------------------------------------
# Named simulation cases (what the page offers the viewer to run)
# ---------------------------------------------------------------------------
CASES: list[dict] = [
    {
        "key": "midday", "no": "01", "name": "Normal day",
        "scenario": "day", "trips": 1200, "seed": 0,
        "brief": "A normal weekday, midday. Four behavioural profiles share the block.",
        "watch": "The child steps around the crowded bazaar spine; nobody is chasing light yet.",
    },
    {
        "key": "evening", "no": "02", "name": "Night",
        "scenario": "night_spine", "trips": 1200, "seed": 0,
        "brief": "After dark under the pessimistic lighting prior: only the bazaar spine is lit.",
        "watch": "Female and sexual-minority walkers trade distance for light; elderly and PWD walkers avoid the stepped passages.",
    },
    {
        "key": "earthquake", "no": "03", "name": "Earthquake",
        "scenario": "earthquake", "trips": 1200, "seed": 0,
        "brief": "Midday earthquake: everyone runs from the buildings to the nearest mapped open space, and two diagnostic lanes (from the full demonstration run) are cut at t+1 and t+8.",
        "watch": "On this network those two lanes sit off the evacuation routes, so outcomes barely move - the Core lane cut case shows a cut walkers must cross.",
        "events": [
            {"minute": 1, "u": None, "v": None, "closed": True},  # filled from CLOSURE_SEGMENTS below
            {"minute": 8, "u": None, "v": None, "closed": True},
        ],
    },
    {
        "key": "quake_core", "no": "04", "name": "Core lane cut",
        "scenario": "earthquake", "trips": 1200, "seed": 0,
        "brief": "The same earthquake with one controlled cut: the busiest lane of the evacuation (184 walkers in the default run) is closed at t+2.",
        "watch": "Tolerance decides - peers cross the debris slowly, while child, elderly and PWD walkers give up and strand.",
        "events": [
            # Chosen by demand, not by outcome: the lane with the most
            # evacuation traversals in the default run (1,200 trips, seed 0).
            {"minute": 2, "u": "j2169426541", "v": "j2169426588", "closed": True},
        ],
    },
    # Day and night only for now (author decision). The other scenarios
    # (all lanes lit, closure, dusk, the six-profile showcase) still exist in
    # SCENARIOS and stay reachable through the API, the CLI and the tests;
    # they simply have no case button on the page.
]

def _open_space_nodes(network) -> list[str]:
    """Junctions along the mapped green/open spaces - earthquake refuges.

    An open space is a refuge as an *area*, not one point: the polygon's
    boundary is sampled every few metres and each sample snaps to its nearest
    junction, so a walker heads for the nearest reachable edge of the closest
    open space instead of everyone converging on one centroid junction.
    Falls back to the boundary gates when no green space is mapped.
    """
    safe: list[str] = []
    try:
        gj = json.loads((STATIC_DIR / "data" / "green.geojson").read_text(encoding="utf-8"))
        graph = network.graph
        xs = {n: float(d.get("x", 0.0)) for n, d in graph.nodes(data=True)}
        ys = {n: float(d.get("y", 0.0)) for n, d in graph.nodes(data=True)}
        for feature in gj.get("features", []):
            if (feature.get("properties") or {}).get("kind") not in (
                    "park", "playground", "pitch", "meadow", "common",
                    "recreation_ground", "garden", "grass"):
                continue
            ring = feature["geometry"]["coordinates"][0]
            samples = []
            for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
                length = math.hypot(x1 - x0, y1 - y0)
                parts = max(1, int(length // 15))
                samples.extend(
                    (x0 + (x1 - x0) * i / parts, y0 + (y1 - y0) * i / parts)
                    for i in range(parts))
            for sx, sy in samples:
                node = min(graph.nodes,
                           key=lambda n: (xs[n] - sx) ** 2 + (ys[n] - sy) ** 2)
                if str(node) not in safe:
                    safe.append(str(node))
    except Exception:
        pass
    return safe

# The earthquake case's two aftershocks close the first two diagnostic lanes
# at t+1 and t+8 min (the page sends them as timed closure events). Filled
# here because CLOSURE_SEGMENTS is resolved above and CASES is this list.
#: Severity of a timed aftershock closure (0-1 blockage scale): debris that
#: can be crossed by a tolerant walker, not a collapsed structure. A prior,
#: not a measurement - see notes/impl_route_choice.md.
AFTERSHOCK_BLOCKAGE = 0.25
for _case in CASES:
    if _case["key"] == "earthquake":
        for _event, _pair in zip(_case["events"], CLOSURE_SEGMENTS):
            _event["u"], _event["v"] = _pair[0], _pair[1]

#: The dusk case starts at 17:50 and crosses 18:00. Before dusk the class
#: lighting prior holds; at dusk the model switches to the spine-only prior
#: and invalidates the routing cache, so walkers re-plan at their next
#: junction. The same threshold drives the page's day/night grade.
DUSK_START_MIN = 17 * 60 + 50
DUSK_MINUTE = 18 * 60


# ---------------------------------------------------------------------------
# Simulation state (one model; a lock because endpoints run in threads)
# ---------------------------------------------------------------------------
class _State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.model: KapanModel | None = None
        self.scenario: str = "day"
        self.seed: int = 0
        self.n_trips: int = 1200
        self.w_unlit: float | None = None
        #: Strict wheelchair-accessibility sensitivity case (excludes lanes
        #: under a walker's usable-width floor instead of pricing them).
        self.strict_accessibility: bool = False
        # Lab overrides of the published priors; empty / None = the published model.
        self.profiles_override: dict[str, dict[str, float]] = {}
        self.shares_override: dict[str, float] | None = None
        # Closure-event log the cached model has applied, as
        # (minute, u, v, closed) tuples. None = unknown (legacy /api/toggle
        # mutated the model directly), which forces a rebuild on next sync.
        self.events_key: tuple | None = None
        #: Every walker is confined to the marked block: routing only on its
        #: edges, origins and homes only inside it (see _contained_setup).
        self.contained: bool = True
        self.allowed_edges: list[tuple[str, str]] | None = None
        self._contained_mask: np.ndarray | None = None
        self._trips_cache: dict[tuple[int, bool], list[tuple[str, str]]] = {}
        # Last full-paths map sent for this session, for delta-encoded step
        # snapshots (per session: interleaved visitors must not consume
        # each other's deltas). Numbers are unaffected by a miss.
        self.sent_paths: dict[int, tuple[int, ...]] = {}
        self.sent_key: tuple | None = None
        #: Headline of the visitor's previous run, kept when the scenario or
        #: seed changes so the Analysis view can show what moved.
        self.previous_run: dict | None = None
        #: Set when a request had to rebuild the run from its identity because
        #: the session was gone (server restart, idle expiry, LRU eviction).
        #: Read once by the next snapshot so the page can say the run came back.
        self.restored: bool = False

    def containment(self) -> tuple[np.ndarray, list[tuple[str, str]]]:
        if self.allowed_edges is None:
            self._contained_mask, self.allowed_edges = _contained_setup()
        assert self._contained_mask is not None
        return self._contained_mask, self.allowed_edges

    def trips(self, n_trips: int) -> list[tuple[str, str]]:
        key = (n_trips, self.contained)
        if key not in self._trips_cache:
            if self.contained:
                # Start and end inside the red boundary, ending at a home
                # junction weighted by the houses around it; the model gets
                # the same block's edges as its only routing options.
                mask, _edges = self.containment()
                # Homes fill up to the Kapan average household size (2011
                # census) instead of one junction taking hundreds of walkers;
                # above the block's capacity every home is scaled uniformly.
                self._trips_cache[key] = home_trips(
                    NODES_TABLE, np.random.default_rng(OD_SEED), n_trips,
                    node_mask=mask,
                    household_size=KAPAN_AVG_HOUSEHOLD_SIZE,
                )
            else:
                core_mask = NODES_TABLE["core"].astype(bool).to_numpy()
                self._trips_cache[key] = gravity_trips(
                    NODES_TABLE, np.random.default_rng(OD_SEED),
                    n_trips, origin_mask=core_mask,
                )
        return self._trips_cache[key]


STATE = _State()


# ---------------------------------------------------------------------------
# Sessions: one Mesa model per visitor, so nobody controls anyone else's run
# ---------------------------------------------------------------------------
# The module-level STATE stays the default session (no header: tests, curl,
# docs). Browsers send X-Kapan-Session with an id they keep in localStorage,
# so a reload resumes the same run; idle sessions expire and the LRU keeps
# Render's free instance within its memory.
_DEFAULT_SESSION = "default"
_SESSION_STATES: "OrderedDict[str, tuple[_State, float]]" = OrderedDict()
_SESSIONS_LOCK = threading.Lock()
MAX_SESSIONS = int(os.environ.get("KAPAN_MAX_SESSIONS", "4"))
SESSION_IDLE_S = float(os.environ.get("KAPAN_SESSION_IDLE_S", "1800"))


def _session_state(session_id: str | None) -> _State:
    """The calling visitor's simulation state (created on first use)."""
    sid = (session_id or "").strip()[:64] or _DEFAULT_SESSION
    if sid == _DEFAULT_SESSION:
        return STATE
    now = time.monotonic()
    with _SESSIONS_LOCK:
        for old in [k for k, (_, seen) in _SESSION_STATES.items()
                    if now - seen > SESSION_IDLE_S]:
            _SESSION_STATES.pop(old)
        if sid in _SESSION_STATES:
            state, _ = _SESSION_STATES.pop(sid)
            _SESSION_STATES[sid] = (state, now)
            return state
        state = _State()
        _SESSION_STATES[sid] = (state, now)
        while len(_SESSION_STATES) > MAX_SESSIONS:
            _SESSION_STATES.popitem(last=False)  # least recently used
        return state


def _session_count() -> int:
    with _SESSIONS_LOCK:
        return 1 + len(_SESSION_STATES)


def _reset_model(
    state: _State,
    scenario: str,
    seed: int,
    n_trips: int,
    w_unlit: float | None,
    profiles: dict[str, dict[str, float]] | None = None,
    shares: dict[str, float] | None = None,
    strict_accessibility: bool | None = None,
) -> KapanModel:
    # Keep the finished run's headline when the visitor switches scenario or
    # seed (a replay of the same run is not a new comparison point).
    if (state.model is not None and round(state.model.clock_min) > 0
            and (state.scenario != scenario or state.seed != int(seed))):
        prev = state.model
        _by_key: dict[tuple[str, str], int] = {}
        for (pu, pv), pcount in prev.traversals.items():
            _k = (pu, pv) if pu <= pv else (pv, pu)
            _by_key[_k] = _by_key.get(_k, 0) + int(pcount)
        state.previous_run = {
            "scenario": state.scenario, "seed": state.seed,
            "minute": round(prev.clock_min, 1),
            "arrived": len(prev.arrivals),
            "mean_travel_min": prev.mean_travel_min(),
            # Per-lane entries, aligned with EDGES: the overlap chart needs
            # the whole lane picture, not just the headline.
            "loads": [
                _by_key.get(
                    (e["u"], e["v"]) if e["u"] <= e["v"] else (e["v"], e["u"]), 0)
                for e in EDGES
            ],
        }
    if scenario == "dusk":
        # Evening case: the class lighting prior holds until 18:00, then the
        # model flips to the spine-only prior (see DUSK_MINUTE).
        base = "night"
    elif scenario == "earthquake":
        base = "day"   # midday, so the evacuation is visible
    elif scenario == "all_profiles" or scenario in SCENARIOS:
        base = scenario
    else:
        raise ValueError(f"Unknown scenario {scenario!r}.")
    network = _fresh_network()
    if scenario == "all_profiles":
        # Website showcase only (not a demonstration scenario): midday street
        # conditions with all six profiles P0-P5 in equal shares, so every
        # walker category is visible in the 3D view at once.
        apply_scenario(network, SCENARIOS["day"])
        mix = [(profile.prefs, 1.0) for profile in PROFILES.values()]
    elif scenario == "earthquake":
        # Midday lighting; the aftershocks are timed closures sent by the page.
        apply_scenario(network, SCENARIOS["day"])
        mix = SCENARIOS["day"].mix()
        # Panic: a running speed (a stated prior, 1.5x the profile's walk pace).
        mix = [
            (replace(prefs, speed_m_per_min=float(
                prefs.speed_m_per_min or DEFAULT_WALK_SPEED_M_PER_MIN) * 1.5), w)
            for prefs, w in mix
        ]
    else:
        close = [tuple(pair) for pair in CLOSURE_SEGMENTS] if scenario == "closure" else []
        apply_scenario(network, SCENARIOS[base], close_edges=close)
        mix = SCENARIOS[base].mix()
    if w_unlit is not None:
        mix = [(replace(prefs, w_unlit=float(w_unlit)), weight) for prefs, weight in mix]
    mix = _lab_mix(mix, profiles, shares)
    # An accompanied child routes with the escort's norms (prior).
    mix = [(escorted(prefs), weight) for prefs, weight in mix]

    dusk: dict = {}
    if scenario == "dusk":
        dusk = dict(
            start_minute=float(DUSK_START_MIN),
            lighting_by_time=True,
            dusk_minute=float(DUSK_MINUTE),
        )

    # An evacuation spills out of the block, so it is never lane-restricted.
    containment_edges = (None if scenario == "earthquake"
                         else state.containment()[1] if state.contained else None)
    if scenario == "earthquake":
        # Everyone runs from a building to the nearest reachable open space;
        # network distance decides, as in the existing evacuation demand.
        safe_nodes = _open_space_nodes(network) or [
            str(row.node) for row in NODES_TABLE.itertuples() if bool(row.gate)]
        trips = evacuation_trips(
            NODES_TABLE, np.random.default_rng(OD_SEED), int(n_trips),
            safe_nodes, graph=network.graph)
    else:
        trips = state.trips(int(n_trips))
    model = KapanModel(
        network=network,
        trips=trips,
        allowed_edges=containment_edges,
        profile_mix=mix,
        rng=int(seed),
        # The earthquake/closure case reads each agent's panic crowding prior
        # instead of its everyday crowd preference (author-approved 2026-12-18).
        stress_mode=scenario == "closure",
        # Continuous pathway movement with the interaction mechanisms on
        # (see notes/impl_movement.md): walkers keep their lane, carry
        # seeded speed heterogeneity and slow behind slower walkers or in
        # dense bottlenecks. All are labelled priors; the published
        # baseline is these flags off.
        lane_offset=True,
        speed_jitter=0.15,
        pedestrian_interaction=True,
        substeps=4,
        step_speed_factor=0.6,
        # Per-walker variation (notes/impl_heterogeneity.md): three documented
        # variants per profile plus micro-variation. A labelled prior - no
        # field pedestrian counts exist to calibrate it; 0 is the baseline.
        heterogeneity=0.25,
        # The strict wheelchair-accessibility sensitivity case (author
        # decision 2026-12-19): lanes under a walker's usable-width floor are
        # excluded instead of steeply priced. Not the default behaviour.
        strict_accessibility=bool(strict_accessibility) if strict_accessibility is not None
        else state.strict_accessibility,
        **dusk,
    )
    state.model = model
    state.scenario = scenario
    state.seed = int(seed)
    state.n_trips = int(n_trips)
    state.w_unlit = w_unlit
    state.profiles_override = dict(profiles or {})
    state.shares_override = dict(shares) if shares else None
    if strict_accessibility is not None:
        state.strict_accessibility = bool(strict_accessibility)
    state.events_key = ()
    return model


def _agent_xy(model: KapanModel, agent) -> tuple[float, float]:
    """Continuous metric position of an agent, owned by the model.

    Since the continuous-movement core the walker carries its own position in
    Mesa (segment, arclength, keep-left lane offset), so the website simply
    reads it instead of reconstructing one from the distance budget.
    """
    return agent.pos_xy


def _series_payload(model: KapanModel) -> dict:
    """The Mesa DataCollector run timeseries as compact parallel arrays.

    ``minute``/``active``/``arrived`` come straight from the collector;
    ``stranded`` is the remainder of the population (finished without
    arriving) and ``mean_travel_min`` is ``None`` until the first arrival.
    """
    data = model.timeseries()
    total = len(model._all_pedestrians)
    active = [int(v) for v in data["active"]]
    arrived = [int(v) for v in data["arrived"]]
    return {
        "minutes": [round(float(v), 2) for v in data["minute"]],
        "active": active,
        "arrived": arrived,
        "stranded": [int(total - a - r) for a, r in zip(active, arrived)],
        "mean_travel_min": [
            None if pd.isna(v) else round(float(v), 3)
            for v in data["mean_travel_min"]
        ],
    }


def _params_payload(state: _State, model: KapanModel) -> dict:
    """Effective behavioural parameters of the live run (lab echo).

    Read from the profile objects the model is actually using, not from the
    request, so the page always shows server truth: shares are the normalised
    mix and weights include any global ``w_unlit`` override.
    """
    return {
        "profiles": {
            prefs.label: {
                "w_unlit": round(float(prefs.w_unlit), 4),
                "w_crowding": round(float(prefs.w_crowding), 4),
                "w_uphill": round(float(prefs.w_uphill), 4),
                "w_downhill": round(float(prefs.w_downhill), 4),
                "step_penalty_m": round(float(prefs.step_penalty_m), 2),
                "speed_m_per_min": round(
                    float(
                        prefs.speed_m_per_min
                        if prefs.speed_m_per_min is not None
                        else model.walk_speed
                    ),
                    2,
                ),
            }
            for prefs in model._profile_choices
        },
        "shares": {
            label: round(float(weight), 4)
            for label, weight in model.profile_mix.items()
        },
        "overridden": bool(
            state.profiles_override
            or state.shares_override
            or state.w_unlit is not None
        ),
    }


def _is_night(state: _State, model: KapanModel) -> bool:
    """Whether the scene should read as night right now.

    Night cases are night from the start; the dusk case only once the clock
    passes its dusk minute - the same threshold the model flips the lighting
    prior at. The page grades the scene from this flag, so the switch happens
    mid-run instead of being a case-level choice.
    """
    sc = state.scenario
    if not (sc.startswith("night") or sc == "dusk"):
        return False
    return model.dusk_minute is None or model.clock_min >= model.dusk_minute


def _snapshot(state: _State, model: KapanModel, routes_sample: int = 0,
              full_paths: bool = True) -> dict:
    """Compact live snapshot (wire format v2).

    Agents travel as rows ``[id, x, y, profile_index, status]`` with the
    profile labels listed once in ``profiles``; the page rebuilds its render
    objects from that. The whole live summary - overall and per character -
    is computed here so the browser never recounts agents.
    """
    agents = []
    paths = []
    routes = []
    walked_m = 0.0
    unlit_m = 0.0
    active = []
    profile_labels: list[str] = []
    profile_index: dict[str, int] = {}
    buckets: dict[str, dict] = {}
    for agent in model.agents:
        label = agent.prefs.label
        idx = profile_index.get(label)
        if idx is None:
            idx = len(profile_labels)
            profile_index[label] = idx
            profile_labels.append(label)
            buckets[label] = {
                "active": 0, "arrived": 0, "stranded": 0,
                "travel_sum": 0.0, "travel_n": 0,
                "walked_m": 0.0, "unlit_m": 0.0,
            }
        bucket = buckets[label]
        x, y = _agent_xy(model, agent)
        if agent.arrived:
            status = 1
            bucket["arrived"] += 1
            travel = agent.travel_min()
            if travel is not None:
                bucket["travel_sum"] += float(travel)
                bucket["travel_n"] += 1
        elif agent.stranded:
            status = 2
            bucket["stranded"] += 1
        else:
            status = 0
            bucket["active"] += 1
            active.append(agent)
        next_idx = -1
        if status == 0 and agent.path:
            _ni = agent._path_index + 1
            if _ni < len(agent.path):
                next_idx = NODE_INDEX.get(agent.path[_ni], -1)
        paths.append(
            [NODE_INDEX[n] for n in agent.path if n in NODE_INDEX] if agent.path else []
        )
        agents.append([
            int(agent.unique_id), round(float(x), 1), round(float(y), 1), idx, status, next_idx,
        ])
        travelled = float(agent.travelled_m)
        unlit = float(agent.unlit_m)
        walked_m += travelled
        unlit_m += unlit
        bucket["walked_m"] += travelled
        bucket["unlit_m"] += unlit
    if routes_sample:
        stride = max(1, len(active) // routes_sample) if active else 1
        for agent in active[::stride][:routes_sample]:
            pts = [_agent_xy(model, agent)]
            for node in agent.path[agent._path_index + 1:]:
                pts.append(model.positions[node])
            routes.append({
                "profile": agent.prefs.label,
                "points": [[round(float(x), 1), round(float(y), 1)] for x, y in pts],
            })

    load_by_key: dict[tuple[str, str], int] = {}
    for (u, v), count in model.traversals.items():
        key = (u, v) if u <= v else (v, u)
        load_by_key[key] = load_by_key.get(key, 0) + int(count)

    # Per-profile loads, aligned with EDGES like `loads`, so the page can
    # isolate any cohort (left-panel click) and show where it walks and
    # where busy lanes carry others but none of it.
    by_profile_key: dict[str, dict[tuple[str, str], int]] = {}
    for label, traversals in model.traversals_by_profile.items():
        by_key: dict[tuple[str, str], int] = {}
        for (u, v), count in traversals.items():
            key = (u, v) if u <= v else (v, u)
            by_key[key] = by_key.get(key, 0) + int(count)
        by_profile_key[label] = by_key

    loads, closed = [], []
    loads_by_profile: dict[str, list[int]] = {label: [] for label in profile_labels}
    for edge in EDGES:
        key = (edge["u"], edge["v"]) if edge["u"] <= edge["v"] else (edge["v"], edge["u"])
        loads.append(load_by_key.get(key, 0))
        for label in profile_labels:
            loads_by_profile[label].append(by_profile_key.get(label, {}).get(key, 0))
        data = model.edge_data.get((edge["u"], edge["v"]), {})
        if not data.get("passable", True):
            closed.append([edge["u"], edge["v"]])
    loads_female = loads_by_profile.get("P1_female", [0] * len(EDGES))

    params = _params_payload(state, model)
    snap = {
        "v": 2,
        "scenario": state.scenario,
        "seed": state.seed,
        "trips": state.n_trips,
        "minute": round(model.clock_min, 2),
        "start": round(float(model.start_minute), 1),
        "night": _is_night(state, model),
        "steps": int(model.steps),
        "series": _series_payload(model),
        "params": params,
        "profiles": profile_labels,
        "agents": agents,
        "routes": routes,
        "loads": loads,
        "loadsByProfile": loads_by_profile,
        "loadsFemale": loads_female,
        "loadsP3": loads_female,
        "paths": paths,
        "closed": closed,
        "stats": {
            "active": int(model.n_active),
            "arrived": len(model.arrivals),
            "stranded": len(model.stranded_agents),
            "total": len(model._all_pedestrians),
            "mean_travel_min": model.mean_travel_min(),
            "share_unlit": round(unlit_m / walked_m, 4) if walked_m else 0.0,
            "reroutes": int(model.n_reroutes),
            "profiles": {
                label: {
                    "active": bucket["active"],
                    "arrived": bucket["arrived"],
                    "stranded": bucket["stranded"],
                    "mean_travel_min": (
                        round(bucket["travel_sum"] / bucket["travel_n"], 3)
                        if bucket["travel_n"] else None
                    ),
                    "share_unlit": (
                        round(bucket["unlit_m"] / bucket["walked_m"], 4)
                        if bucket["walked_m"] else 0.0
                    ),
                }
                for label, bucket in buckets.items()
            },
        },
    }
    key = (
        state.scenario, state.seed, state.n_trips, state.w_unlit,
        json.dumps(params, sort_keys=True, default=str), state.events_key,
    )
    current = {row[0]: tuple(p) for row, p in zip(agents, paths)}
    if full_paths or state.sent_key != key:
        snap["pathUpdates"] = {}
    else:
        snap["paths"] = []
        snap["pathUpdates"] = {
            str(aid): list(p) for aid, p in current.items()
            if state.sent_paths.get(aid) != p
        }
    state.sent_paths = current
    state.sent_key = key
    return snap


def _export_zip(model: KapanModel, meta: dict) -> bytes:
    """Run artefacts in the same shape as a CLI run folder, as one ZIP."""
    summary = dict(model.summary())
    summary.update({
        "scenario": meta["scenario"],
        "trips": int(meta["trips"]),
        "minute": round(float(model.clock_min), 2),
        "steps": int(model.steps),
        "w_unlit": meta.get("w_unlit"),
        "closure_events": meta.get("events", []),
        "lab": meta.get("lab"),
    })
    by_profile = model.edge_counts_by_profile()
    if by_profile.empty and not len(by_profile.columns):
        by_profile_csv = (
            "u,v,count,count_uv,count_vu,length_m,name,kind,lit,steps,passable,core,profile\n"
        )
    else:
        by_profile_csv = by_profile.to_csv(index=False)
    files = {
        "summary.json": json.dumps(summary, indent=2),
        "trips.csv": model.trip_table().to_csv(index=False),
        "edges.csv": model.edge_counts().to_csv(index=False),
        "edges_by_profile.csv": by_profile_csv,
        "timeseries.csv": model.timeseries().to_csv(index=False),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return buffer.getvalue()


def _ensure_model(state: _State) -> KapanModel:
    if state.model is None:
        _reset_model(state, "day", 0, 1200, None)
    return state.model


# ---------------------------------------------------------------------------
# Stateless sync (for serverless hosts such as Vercel)
# ---------------------------------------------------------------------------
# The page sends its full run identity with every step: scenario, seed,
# trips, current minute and the closure-event log. The server can therefore
# reconstruct the model on any instance: reuse the cached model when it
# matches and is at/behind the requested minute (fast-forward, applying only
# newly appended events), otherwise rebuild from scratch and replay the
# events at their minutes. Deterministic demand + routing make the replay
# identical to the uninterrupted run.
def _apply_event(model: KapanModel, event) -> None:
    key = None
    for candidate in ((event.u, event.v), (event.v, event.u)):
        if candidate in model.edge_data:
            key = candidate
            break
    if key is None:
        raise ValueError(f"No such segment: {event.u!r}-{event.v!r}.")
    if event.closed:
        # A timed aftershock cuts a lane with debris, not a collapsed
        # structure: severity 0.25 on the 0-1 blockage scale is an
        # author-defined prior (no field measure exists), so high-tolerance
        # walkers can still cross slowly while low-tolerance ones give up.
        model.close_edges([key], blockage=AFTERSHOCK_BLOCKAGE)
    else:
        model.reopen_edges([key])


def _advance_to(model: KapanModel, target_minute: int, events) -> None:
    by_minute: dict[int, list] = {}
    for event in events:
        by_minute.setdefault(int(event.minute), []).append(event)
    while int(round(model.clock_min)) < target_minute:
        minute = int(round(model.clock_min))
        for event in by_minute.get(minute, ()):
            _apply_event(model, event)
        model.step()
    for event in by_minute.get(target_minute, ()):
        _apply_event(model, event)


def _sync_model(state: _State,
                scenario: str, seed: int, trips: int, w_unlit: float | None,
                minute: float, events,
                profiles: dict[str, dict[str, float]] | None = None,
                shares: dict[str, float] | None = None,
                strict_accessibility: bool | None = None) -> KapanModel:
    target = max(0, int(round(float(minute))))
    key = tuple((int(e.minute), e.u, e.v, bool(e.closed)) for e in events)
    model = state.model
    strict = (state.strict_accessibility if strict_accessibility is None
              else bool(strict_accessibility))
    # Nothing cached for this session: the run is about to be rebuilt from the
    # identity the page sends (after a restart, idle expiry or LRU eviction).
    was_empty = model is None
    params_match = (
        model is not None
        and state.scenario == scenario
        and state.seed == int(seed)
        and state.n_trips == int(trips)
        and state.w_unlit == w_unlit
        and state.strict_accessibility == strict
        and state.profiles_override == (profiles or {})
        and state.shares_override == (shares or None)
        and state.events_key is not None
        and int(round(model.clock_min)) <= target
    )
    if params_match:
        old = state.events_key
        assert old is not None and model is not None
        clock = int(round(model.clock_min))
        # Events not yet reached at the current clock must travel along: the
        # key records what was submitted, so skipping them here would mark
        # them applied and they would never fire (regression: the browser's
        # per-minute stepping silently dropped every timed closure).
        if old == key:
            _advance_to(model, target, [e for e in events if int(e.minute) >= clock])
        elif len(old) <= len(key) and key[:len(old)] == old:
            _advance_to(model, target, [e for e in events[len(old):] if int(e.minute) >= clock])
        else:
            model = _reset_model(
                state, scenario, int(seed), int(trips), w_unlit, profiles, shares
            )
            _advance_to(model, target, events)
    else:
        model = _reset_model(
            state, scenario, int(seed), int(trips), w_unlit, profiles, shares
        )
        _advance_to(model, target, events)
    state.events_key = key
    if was_empty:
        state.restored = True
    return model


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
class ResetRequest(BaseModel):
    scenario: str = "day"
    seed: int = 0
    # 3600 is the measured capacity ceiling (3x the published 1,200-trip
    # demo): one model at 3,600 trips holds ~53 MB, so five sessions stay
    # inside Render's 512 MB instance. Beyond it the API refuses clearly
    # instead of letting the process run out of memory and drop every session.
    trips: int = Field(default=1200, ge=1, le=3600)
    w_unlit: float | None = None
    # Hidden parameter lab (see LAB_ENABLED). Omit for the published priors.
    profiles: dict[str, dict[str, float]] | None = None
    shares: dict[str, float] | None = None
    # Sensitivity case: exclude lanes under a walker's usable-width floor
    # instead of pricing them. The main analysis keeps the default (False).
    strict_accessibility: bool = False


class ClosureEvent(BaseModel):
    u: str
    v: str
    closed: bool = True
    minute: int = 0


class StepRequest(BaseModel):
    ticks: int = 1
    routes: int = 0
    # Optional run identity for stateless sync (see _sync_model). When
    # scenario/minute are absent the legacy in-process behaviour applies.
    scenario: str | None = None
    seed: int | None = None
    trips: int | None = Field(default=None, ge=1, le=3600)
    w_unlit: float | None = None
    minute: float | None = None
    events: list[ClosureEvent] = []
    profiles: dict[str, dict[str, float]] | None = None
    shares: dict[str, float] | None = None
    # Sensitivity case identity (see ResetRequest); None keeps the session's.
    strict_accessibility: bool | None = None
    # True forces every route in the reply (cold-cache recovery); the page
    # otherwise receives only changed routes as pathUpdates.
    full_paths: bool = False


class ToggleRequest(BaseModel):
    u: str
    v: str


class ExportRequest(BaseModel):
    # Same run identity the page sends with every step, so export works on
    # stateless hosts too. Omit scenario/minute to export the in-memory run.
    scenario: str | None = None
    seed: int | None = None
    trips: int | None = Field(default=None, ge=1, le=3600)
    w_unlit: float | None = None
    minute: float | None = None
    events: list[ClosureEvent] = []
    profiles: dict[str, dict[str, float]] | None = None
    shares: dict[str, float] | None = None
    # Sensitivity case identity (see ResetRequest); None keeps the session's.
    strict_accessibility: bool | None = None


@app.get("/api/meta")
def meta() -> dict:
    return {
        "bounds": BOUNDS,
        "core_bounds": CORE_BOUNDS,
        "reference": geo.reference_payload(),
        "nodes": NODE_COORDS,
        "node_index": NODE_INDEX,
        "edges": EDGES,
        "scenarios": [
            {"key": key, "question": scenario.question}
            for key, scenario in SCENARIOS.items()
        ] + [{
            "key": "all_profiles",
            "question": "Showcase: all six walker profiles (P0-P5) in one population, midday streets.",
        }, {
            "key": "dusk",
            "question": "Evening falls: from 18:00 only the bazaar spine stays lit, and walkers re-plan in the dark.",
        }],
        "pois": [
            {
                "x": round(float(row.x), 1), "y": round(float(row.y), 1),
                "weight": float(row.poi_weight),
                "buildings": int(row.buildings),
                "core": bool(row.core),
            }
            for row in NODES_TABLE[NODES_TABLE["poi_weight"] > 0].itertuples()
        ],
        "profiles": _persona_payload(),
        "cases": CASES,
        "terrain": TERRAIN_INFO,
        "network": {
            "junctions": int(_BASE_NETWORK.graph.number_of_nodes()),
            "segments": len(EDGES),
            "total_length_m": round(_BASE_NETWORK.total_length_m(), 1),
        },
    }


@app.get("/api/lab")
def lab() -> dict:
    """Availability of the hidden parameter lab, its limits, and the legend."""
    return {
        "enabled": LAB_ENABLED,
        "limits": {field: list(bounds) for field, bounds in LAB_LIMITS.items()},
        "profiles": _persona_payload() if LAB_ENABLED else [],
        "priors": _profile_priors() if LAB_ENABLED else {},
    }


@app.post("/api/reset")
def reset(request: ResetRequest, routes: int = 0,
          x_kapan_session: str | None = Header(default=None)) -> dict:
    state = _session_state(x_kapan_session)
    with state.lock:
        try:
            profiles, shares = _validate_lab(request.profiles, request.shares)
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            model = _reset_model(
                state, request.scenario, request.seed, request.trips,
                request.w_unlit, profiles, shares, request.strict_accessibility,
            )
        except Exception as exc:  # keep the API error readable, not a stack trace
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _snapshot(state, model, routes_sample=routes)


@app.post("/api/step")
def step(request: StepRequest,
         x_kapan_session: str | None = Header(default=None)) -> dict:
    state = _session_state(x_kapan_session)
    with state.lock:
        try:
            profiles, shares = _validate_lab(request.profiles, request.shares)
            if request.scenario is not None and request.minute is not None:
                model = _sync_model(
                    state,
                    request.scenario,
                    0 if request.seed is None else int(request.seed),
                    1200 if request.trips is None else int(request.trips),
                    request.w_unlit,
                    request.minute,
                    request.events,
                    profiles,
                    shares,
                    request.strict_accessibility,
                )
            else:
                model = _ensure_model(state)
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        for _ in range(max(0, min(int(request.ticks), 120))):
            if not model.n_active:
                break
            model.step()
        payload = _snapshot(
            state, model, routes_sample=max(0, int(request.routes)),
            full_paths=bool(request.full_paths),
        )
        if state.restored:
            # Once only: the page says the run survived a server reset.
            state.restored = False
            payload["restored"] = True
        return payload


@app.post("/api/export")
def export_run(request: ExportRequest,
               x_kapan_session: str | None = Header(default=None)) -> Response:
    state = _session_state(x_kapan_session)
    with state.lock:
        try:
            profiles, shares = _validate_lab(request.profiles, request.shares)
            if request.scenario is not None and request.minute is not None:
                model = _sync_model(
                    state,
                    request.scenario,
                    0 if request.seed is None else int(request.seed),
                    1200 if request.trips is None else int(request.trips),
                    request.w_unlit,
                    request.minute,
                    request.events,
                    profiles,
                    shares,
                    request.strict_accessibility,
                )
            else:
                model = _ensure_model(state)
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        state.restored = False  # export never reports a restore; keep it for step
        overridden = bool(
            state.profiles_override
            or state.shares_override
            or state.w_unlit is not None
        )
        payload = _export_zip(model, {
            "scenario": state.scenario,
            "trips": state.n_trips,
            "w_unlit": state.w_unlit,
            "events": [event.model_dump() for event in request.events],
            "lab": (
                {
                    "profiles": state.profiles_override,
                    "shares": state.shares_override,
                }
                if state.profiles_override or state.shares_override
                else None
            ),
        })
        filename = (
            f"kapan-{state.scenario}-seed{state.seed}-t{int(round(model.clock_min))}"
            f"{'-lab' if overridden else ''}.zip"
        )
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/toggle")
def toggle(request: ToggleRequest,
           x_kapan_session: str | None = Header(default=None)) -> dict:
    state = _session_state(x_kapan_session)
    with state.lock:
        model = _ensure_model(state)
        data = model.edge_data.get((request.u, request.v))
        if data is None:
            raise HTTPException(status_code=400, detail="No such segment.")
        if data.get("passable", True):
            model.close_edges([(request.u, request.v)])
        else:
            model.reopen_edges([(request.u, request.v)])
        # Direct mutation is outside the closure-event log; the next
        # stateless sync must rebuild rather than trust this cache.
        state.events_key = None
        return _snapshot(state, model)


@app.get("/api/state")
def state(routes: int = 0,
          x_kapan_session: str | None = Header(default=None)) -> dict:
    st = _session_state(x_kapan_session)
    with st.lock:
        return _snapshot(st, _ensure_model(st), routes_sample=max(0, routes))


# ---------------------------------------------------------------------------
# In-page analysis: what the live run can answer without R
# ---------------------------------------------------------------------------
# The R pipeline in analysis/ stays the authoritative statistics engine
# (p-values, intervals, publication figures). This endpoint computes the same
# descriptives in Python so the deployed site - which runs no R - can show a
# live reading: distributions, rank correlations and the Kruskal-Wallis H.
# Every payload is labelled simulated; nothing here is observed data.
_CENTRALITY: dict = {}


def _edge_centrality() -> dict:
    """Node centrality of the physical network (static, computed once)."""
    if not _CENTRALITY:
        graph = _BASE_NETWORK.graph
        _CENTRALITY["betweenness"] = nx.betweenness_centrality(
            graph, weight="length_m", normalized=True)
        _CENTRALITY["closeness"] = nx.closeness_centrality(graph, distance="length_m")
    return _CENTRALITY


def _spearman(x, y) -> dict:
    """Rank correlation with a Fisher normal-approximation p.

    The R report's cor.test is the authoritative p; this is a quick reading
    beside a scatter, rounded for display.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    n = int(x.size)
    if n < 4 or np.ptp(x) == 0 or np.ptp(y) == 0:
        return {"rho": None, "n": n}
    rx = pd.Series(x).rank().to_numpy()
    ry = pd.Series(y).rank().to_numpy()
    rho = float(np.corrcoef(rx, ry)[0, 1])
    z = math.atanh(max(-0.999999, min(0.999999, rho))) * math.sqrt(n - 3)
    p = float(2 * (1 - 0.5 * (1 + math.erf(abs(z) / math.sqrt(2)))))
    return {"rho": round(rho, 4), "p_approx": round(p, 5), "n": n}


def _kruskal(groups: list) -> dict:
    """Kruskal-Wallis H from ranks (the tested p rides in the R report)."""
    groups = [np.asarray(g, dtype=float) for g in groups if len(g) >= 2]
    n = int(sum(g.size for g in groups))
    if len(groups) < 2:
        return {"H": None, "df": 0, "n": n}
    ranks = pd.Series(np.concatenate(groups)).rank().to_numpy()
    h = 12.0 / (n * (n + 1)) * sum(
        r.sum() ** 2 / g.size
        for g, r in zip(groups, np.split(ranks, np.cumsum([g.size for g in groups])[:-1]))
    )
    return {"H": round(float(h - 3 * (n + 1)), 3), "df": len(groups) - 1, "n": n}


def _hist(values, bins: int = 18) -> dict:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if not values.size:
        return {"bins": [], "counts": []}
    counts, edges = np.histogram(values, bins=bins)
    return {"bins": [round(float(v), 3) for v in edges],
            "counts": [int(c) for c in counts]}


def _analysis_payload(state: _State, model: KapanModel) -> dict:
    trips = model.trip_table()
    arrived = trips[trips["arrived"]].copy()
    if not arrived.empty:
        arrived["speed"] = arrived["travelled_m"] / arrived["travel_min"].clip(lower=1e-9)
        arrived["unlit_share"] = arrived["unlit_m"] / arrived["travelled_m"].clip(lower=1e-9)
    cent = _edge_centrality()
    edges = model.edge_counts()
    if not edges.empty:
        edges["betweenness"] = [
            (cent["betweenness"].get(u, 0.0) + cent["betweenness"].get(v, 0.0)) / 2
            for u, v in zip(edges["u"], edges["v"])
        ]
    travel = arrived["travel_min"] if not arrived.empty else pd.Series(dtype=float)
    profiles = []
    if not arrived.empty:
        for label, group in arrived.groupby("profile"):
            times = group["travel_min"]
            half = (1.96 * times.std(ddof=1) / math.sqrt(len(times))) if len(times) > 1 else None
            profiles.append({
                "label": label, "n": int(len(times)),
                "mean_travel_min": round(float(times.mean()), 3),
                "ci95_half": None if half is None else round(float(half), 3),
                "median_travel_min": round(float(times.median()), 3),
                "mean_speed": round(float(group["speed"].mean()), 2),
                "unlit_share": round(float(group["unlit_share"].mean()), 4),
            })
    summary_now = {
        "scenario": state.scenario, "seed": state.seed,
        "minute": round(model.clock_min, 1), "arrived": len(model.arrivals),
        "mean_travel_min": model.mean_travel_min(),
    }
    compare = None
    if state.previous_run:
        prev = state.previous_run
        compare = {
            "previous": prev,
            "current": summary_now,
            "delta": {
                key: (None if prev.get(key) is None or summary_now.get(key) is None
                      else round(float(summary_now[key]) - float(prev[key]), 3))
                for key in ("arrived", "mean_travel_min", "minute")
            },
        }
        # Lane overlap: how much the two runs walk the same lanes. Jaccard
        # counts lanes (shared / union), the rank correlation says whether
        # the busy lanes are busy in both, and the raw loads feed the chart.
        base = prev.get("loads")
        if base and len(base) == len(EDGES) and not edges.empty:
            current_by_key = {
                (row["u"], row["v"]): int(row["count"]) for _, row in edges.iterrows()
            }
            cur = [
                current_by_key.get(
                    (e["u"], e["v"]) if e["u"] <= e["v"] else (e["v"], e["u"]), 0)
                for e in EDGES
            ]
            both = sum(1 for a, b in zip(base, cur) if a > 0 and b > 0)
            base_only = sum(1 for a, b in zip(base, cur) if a > 0 and b == 0)
            cur_only = sum(1 for a, b in zip(base, cur) if b > 0 and a == 0)
            union = both + base_only + cur_only
            compare["lanes"] = {
                "baseline": base, "current": cur,
                "used_both": both, "baseline_only": base_only, "current_only": cur_only,
                "jaccard": round(both / union, 4) if union else None,
                "spearman": _spearman(base, cur),
            }
    top_density = []
    if not edges.empty:
        for _, row in edges.sort_values("mean_density_per_m2", ascending=False).head(8).iterrows():
            top_density.append({
                "u": row["u"], "v": row["v"], "name": row["name"],
                "density": round(float(row["mean_density_per_m2"]), 4),
                "peak": int(row["peak_pedestrians"]), "count": int(row["count"]),
            })
    lanes = []
    if not edges.empty:
        for _, row in edges.sort_values("count", ascending=False).head(60).iterrows():
            lanes.append({
                "u": row["u"], "v": row["v"], "width": float(row["width_m"]),
                "count": int(row["count"]),
                "density": round(float(row["mean_density_per_m2"]), 5),
                "betweenness": round(float(row["betweenness"]), 5),
            })
    return {
        "scenario": state.scenario, "seed": state.seed,
        "minute": round(model.clock_min, 2), "n_walkers": len(trips),
        "movement": {
            "travel": _hist(travel), "speed": _hist(arrived["speed"] if not arrived.empty else []),
            "mean_travel_min": None if arrived.empty else round(float(travel.mean()), 3),
            "median_travel_min": None if arrived.empty else round(float(travel.median()), 3),
            "p90_travel_min": None if arrived.empty else round(float(travel.quantile(0.9)), 3),
        },
        "behaviour": {
            "profiles": profiles,
            "kruskal": _kruskal([g["travel_min"].to_numpy()
                                 for _, g in arrived.groupby("profile")] if not arrived.empty else []),
        },
        "morphology": {
            "width_vs_density": _spearman(edges["width_m"], edges["mean_density_per_m2"]) if not edges.empty else {"rho": None, "n": 0},
            "betweenness_vs_count": _spearman(edges["betweenness"], edges["count"]) if not edges.empty else {"rho": None, "n": 0},
            "lanes": lanes,
        },
        "spatial": {
            "top_density": top_density,
            "lanes_used": int((edges["count"] > 0).sum()) if not edges.empty else 0,
            "lanes": int(len(edges)),
        },
        "compare": compare,
        "reliability": {
            "note": "One run per session: seed spread and tested p-values are the R pipeline's job.",
            "profiles": profiles,
        },
        "labels": {
            "data": "simulated",
            "note": "Simulated output under documented priors - not observed pedestrian behaviour.",
        },
    }


@app.get("/api/analysis")
def analysis(x_kapan_session: str | None = Header(default=None)) -> dict:
    st = _session_state(x_kapan_session)
    with st.lock:
        return _analysis_payload(st, _ensure_model(st))


# ---------------------------------------------------------------------------
# Rhino exchange: one shared geometry slot (Grasshopper sends, site draws)
# ---------------------------------------------------------------------------
# The slot is deliberately NOT per-visitor: it is the shared design geometry
# both sides look at. It lives in memory only (a Render restart clears it,
# like a run), is capped, and the last POST wins. Coordinates arrive in
# local metres east/north of the reference point and are served back in
# absolute UTM metres, like every other layer on the site.
_RHINO_MAX_FEATURES = 2000
_RHINO_MAX_POINTS = 200_000
_RHINO_LOCK = threading.Lock()
_RHINO_GEOMETRY: dict | None = None


def _rhino_convert(payload: dict) -> dict:
    features_in = payload.get("features") if isinstance(payload, dict) else None
    if not isinstance(features_in, list) or not features_in:
        raise HTTPException(status_code=400, detail="features must be a non-empty list.")
    if len(features_in) > _RHINO_MAX_FEATURES:
        raise HTTPException(status_code=400,
                            detail=f"at most {_RHINO_MAX_FEATURES} features per exchange.")
    origin_e, origin_n = geo.reference_utm()
    total = 0

    def conv_pair(p) -> list[float]:
        nonlocal total
        if not (isinstance(p, (list, tuple)) and len(p) >= 2):
            raise HTTPException(status_code=400, detail="each coordinate needs [x, y].")
        try:
            x, y = float(p[0]), float(p[1])
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="coordinates must be numbers.")
        if not (math.isfinite(x) and math.isfinite(y)):
            raise HTTPException(status_code=400, detail="coordinates must be finite.")
        total += 1
        if total > _RHINO_MAX_POINTS:
            raise HTTPException(status_code=400,
                                detail=f"at most {_RHINO_MAX_POINTS} points per exchange.")
        return [round(x + origin_e, 3), round(y + origin_n, 3)]

    def conv_line(coords, what: str) -> list:
        if not isinstance(coords, list) or len(coords) < 2:
            raise HTTPException(status_code=400, detail=f"{what} needs at least 2 points.")
        return [conv_pair(p) for p in coords]

    out = []
    for feature in features_in:
        geom = (feature or {}).get("geometry") or {}
        gtype, coords = geom.get("type"), geom.get("coordinates")
        if gtype == "Point":
            converted = conv_pair(coords)
        elif gtype == "MultiPoint":
            if not isinstance(coords, list) or not coords:
                raise HTTPException(status_code=400, detail="MultiPoint needs points.")
            converted = [conv_pair(p) for p in coords]
        elif gtype == "LineString":
            converted = conv_line(coords, "LineString")
        elif gtype == "MultiLineString":
            if not isinstance(coords, list) or not coords:
                raise HTTPException(status_code=400, detail="MultiLineString needs lines.")
            converted = [conv_line(line, "MultiLineString part") for line in coords]
        elif gtype in ("Polygon", "MultiPolygon"):
            polys = [coords] if gtype == "Polygon" else coords
            if not isinstance(polys, list) or not polys:
                raise HTTPException(status_code=400, detail="Polygon needs rings.")
            converted = [[conv_pair(p) for p in ring] for poly in polys
                         if isinstance(poly, list) for ring in poly
                         if isinstance(ring, list) and len(ring) >= 2]
            if not converted:
                raise HTTPException(status_code=400, detail="Polygon rings need points.")
        else:
            raise HTTPException(status_code=400,
                                detail=f"unsupported geometry type {gtype!r}.")
        props_in = (feature or {}).get("properties") or {}
        props = {k: str(props_in[k])[:80] for k in ("name", "layer", "kind")
                 if isinstance(props_in.get(k), str) and props_in.get(k)}
        props["source"] = "rhino"
        out.append({"type": "Feature", "properties": props,
                    "geometry": {"type": gtype, "coordinates": converted}})
    return {"type": "FeatureCollection", "crs": "EPSG:32645", "features": out}


@app.post("/api/rhino-geometry")
def post_rhino_geometry(payload: dict) -> dict:
    converted = _rhino_convert(payload)
    global _RHINO_GEOMETRY
    with _RHINO_LOCK:
        _RHINO_GEOMETRY = {**converted, "count": len(converted["features"]),
                           "updated": time.time()}
        return {"ok": True, "count": len(converted["features"])}


@app.get("/api/rhino-geometry")
def get_rhino_geometry() -> dict:
    with _RHINO_LOCK:
        if _RHINO_GEOMETRY is None:
            return {"type": "FeatureCollection", "crs": "EPSG:32645",
                    "features": [], "count": 0, "updated": None}
        return _RHINO_GEOMETRY


@app.delete("/api/rhino-geometry")
def clear_rhino_geometry() -> dict:
    global _RHINO_GEOMETRY
    with _RHINO_LOCK:
        _RHINO_GEOMETRY = None
    return {"ok": True, "count": 0}


@app.get("/health")
def health() -> dict:
    """Liveness for Render's health check and cold-start probes.

    Deliberately does not build a model: it answers in milliseconds even
    while sessions are heavy, and reports which commit the host runs.
    """
    return {
        "status": "ok",
        "service": "kapan-streets-in-motion",
        "commit": (
            os.environ.get("RENDER_GIT_COMMIT")
            or os.environ.get("VERCEL_GIT_COMMIT_SHA")
            or None
        ),
        "sessions": _session_count(),
        "api_base": bool(_api_base()),
    }


@app.get("/")
def landing() -> HTMLResponse:
    # Site root is the studies landing page (Kapan + Khusibu cards).
    return HTMLResponse((STATIC_DIR / "landing.html").read_text(encoding="utf-8"))


@app.get("/landing.html", include_in_schema=False)
def landing_alias() -> RedirectResponse:
    return RedirectResponse(url="/", status_code=301)


@app.get("/kapan")
def kapan_viewer() -> HTMLResponse:
    # Inject the API base so a frontend hosted on Vercel can call the Mesa
    # backend on Render without any build step (see _api_base).
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace('"__KAPAN_API_BASE__"', json.dumps(_api_base())))


@app.get("/kapan/", include_in_schema=False)
def kapan_viewer_slash() -> RedirectResponse:
    return RedirectResponse(url="/kapan", status_code=307)


@app.get("/index.html", include_in_schema=False)
def old_viewer_path() -> RedirectResponse:
    # The viewer used to be served at the site root and at /index.html;
    # keep old bookmarks alive by sending them to the new address.
    return RedirectResponse(url="/kapan", status_code=301)


@app.get("/credits")
def credits() -> HTMLResponse:
    return HTMLResponse((STATIC_DIR / "credits.html").read_text(encoding="utf-8"))


# --- Khusibu live simulation (separate study; additive routes only) ----------------------------
# Reuses the khusibu_abm Mesa market on the built site dataset (actual building
# footprints as plot proxies, SYNTHETIC hedonic prior prices). Stateless replay:
# every step request rebuilds the seeded run and advances it `round` rounds, so
# the same seed always gives the same sales. Buyer competition stays off (hard
# rule in AGENTS.md) and is not accepted in requests. Nothing here touches the
# Kapan session/CORS logic above.

_KHUSIBU_SITE_CACHE: dict | None = None
_KHUSIBU_SITE_LOCK = threading.Lock()
_KHUSIBU_SCENARIO_LABELS = {
    "baseline": "Baseline (today)",
    "wider_road": "Wider road",
    "new_service": "New service",
    "new_open_space": "New open space",
    "river_improved": "River corridor improved",
    "river_degraded": "River corridor degraded",
    "reduced_sunlight": "Reduced sunlight",
}


class KhusibuStepRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed: int = Field(default=2000, ge=0, le=2147483647)
    scenario: str = "baseline"
    scope: str = "entire"
    round: int = Field(default=0, ge=0, le=4)


def _khusibu_site_dir() -> Path:
    return STATIC_DIR / "media" / "khusibu" / "site"


def _load_khusibu_site() -> dict:
    global _KHUSIBU_SITE_CACHE
    if _KHUSIBU_SITE_CACHE is not None:
        return _KHUSIBU_SITE_CACHE
    with _KHUSIBU_SITE_LOCK:
        if _KHUSIBU_SITE_CACHE is not None:
            return _KHUSIBU_SITE_CACHE
        site_dir = _khusibu_site_dir()
        manifest_path = site_dir / "manifest.json"
        features_path = site_dir / "site-features.csv"
        plots_path = site_dir / "site-plots.geojson"
        missing = [p.name for p in (manifest_path, features_path, plots_path) if not p.is_file()]
        if missing:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Khusibu site dataset is not built on this deployment "
                    f"(missing {', '.join(missing)}). Run: python -m khusibu_abm.site"
                ),
            )
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        features = pd.read_csv(features_path)
        geojson = json.loads(plots_path.read_text(encoding="utf-8"))
        geom_by_id = {
            str(f["properties"]["plot_id"]): f["geometry"]
            for f in geojson.get("features") or []
        }
        hedonic = (manifest.get("assumptions") or {}).get("hedonic") or {}
        coefs = {
            str(k): v for k, v in hedonic.items()
            if isinstance(v, dict) and "coef" in v
        }
        _KHUSIBU_SITE_CACHE = {
            "dir": site_dir,
            "manifest": manifest,
            "features": features,
            "geom_by_id": geom_by_id,
            "coefs": coefs,
            "site_point": tuple(manifest["site_points"]["open_space_site_lonlat"]),
        }
        return _KHUSIBU_SITE_CACHE


def _khusibu_dataset(scope: str):
    site = _load_khusibu_site()
    features = site["features"]
    df = features if scope == "entire" else features[features["khusibu"] == "yes"]
    if df.empty:
        raise HTTPException(status_code=400, detail=f"No Khusibu site plots for scope '{scope}'.")
    try:
        from khusibu_abm.loader import KhusibuDataset, Plot, Readiness
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="Khusibu simulation is unavailable on this deployment (missing dependency).",
        ) from exc
    plots = []
    for row in df.itertuples():
        geom = site["geom_by_id"].get(str(row.plot_id))
        if geom is None:
            raise HTTPException(
                status_code=503,
                detail=f"Khusibu site data is inconsistent: no geometry for plot {row.plot_id}.",
            )
        plots.append(Plot(
            plot_id=str(row.plot_id),
            khusibu=str(row.khusibu) == "yes",
            geometry=geom,
            properties={"block_id": str(row.block_id)},
        ))
    dataset = KhusibuDataset(
        source_dir=site["dir"],
        plots=plots,
        transactions=pd.DataFrame(columns=["plot_id", "area_m2"]),
        assessed_rates=pd.DataFrame(
            columns=["plot_id", "assessed_rate_npr_per_m2", "rate_year"]),
        roads=[],
        amenities=[],
        readiness=Readiness(
            plots=len(plots),
            khusibu_plots=int((df["khusibu"] == "yes").sum()),
            transactions=0,
            khusibu_transactions=0,
            assessed_rates=0,
            roads=0,
            amenities=0,
            first_sale_year=None,
            last_sale_year=None,
        ),
    )
    refs = {str(r.plot_id): float(r.ref_price_npr_m2) for r in df.itertuples()}
    return site, dataset, refs, df


def _khusibu_adjusted_refs(site: dict, df, refs: dict, scenario_name: str):
    try:
        from khusibu_abm.scenarios import apply_scenario, default_scenarios
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="Khusibu simulation is unavailable on this deployment (missing dependency).",
        ) from exc
    scenarios = {s.name: s for s in default_scenarios(site["site_point"])}
    if scenario_name not in scenarios:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unknown Khusibu scenario '{scenario_name}'. "
                f"Use one of: {', '.join(sorted(scenarios))}."
            ),
        )
    scenario = scenarios[scenario_name]
    if scenario.name == "new_open_space":
        # No existing open-space layer was supplied for the site, so the
        # baseline distance is to the demonstration site point itself and
        # the scenario distance there is 0 (apply_scenario needs an existing
        # open-space distance, which the site builder records as this proxy).
        coef = float(site["coefs"]["dist_open_space_m"]["coef"])
        dists = {str(r.plot_id): float(r.dist_open_space_m) for r in df.itertuples()}
        adjusted = {
            pid: base * math.exp(coef * (0.0 - dists[pid]))
            for pid, base in refs.items()
        }
        note = (
            "New open space is a demonstration scenario: no existing open-space "
            "layer was supplied, so baseline distance is to the site point and "
            "scenario distance is 0 there (config/khusibu_site.json)."
        )
        return adjusted, scenarios, note
    adjusted, _report = apply_scenario(refs, df, scenario, site["coefs"])
    return adjusted, scenarios, ""


@app.get("/api/khusibu/meta")
def khusibu_meta() -> dict:
    site = _load_khusibu_site()
    features = site["features"]
    scenarios_error = None
    try:
        from khusibu_abm.scenarios import default_scenarios
        scenario_objs = default_scenarios(site["site_point"])
    except ImportError as exc:
        scenario_objs = []
        scenarios_error = f"{type(exc).__name__}: {exc}"
    scenarios = []
    for scen in scenario_objs:
        terms = scen.terms_used()
        includes_zero = any(
            site["coefs"][t]["ci_low"] <= 0 <= site["coefs"][t]["ci_high"]
            for t in terms if t in site["coefs"]
        )
        scenarios.append({
            "name": scen.name,
            "label": _KHUSIBU_SCENARIO_LABELS.get(scen.name, scen.name),
            "terms_used": terms,
            "includes_zero": bool(includes_zero),
        })
    manifest = site["manifest"]
    return {
        "label": manifest.get("label", "SYNTHETIC"),
        "warning": manifest.get("warning", ""),
        "plots": int(len(features)),
        "khusibu_plots": int((features["khusibu"] == "yes").sum()),
        "scopes": {
            "entire": int(len(features)),
            "khusibu": int((features["khusibu"] == "yes").sum()),
        },
        "bounds_lonlat": [
            round(float(features["centroid_lon"].min()), 7),
            round(float(features["centroid_lat"].min()), 7),
            round(float(features["centroid_lon"].max()), 7),
            round(float(features["centroid_lat"].max()), 7),
        ],
        "site_point": list(site["site_point"]),
        "scenarios": scenarios,
        "scenarios_import_error": scenarios_error,
        "rounds_max": 4,
        "buyers_compete": False,
        "reference_price_npr_m2": manifest.get("reference_price_npr_m2"),
    }


@app.post("/api/khusibu/step")
def khusibu_step(req: KhusibuStepRequest) -> dict:
    if req.scope not in ("entire", "khusibu"):
        raise HTTPException(
            status_code=400,
            detail=f"Unknown Khusibu scope '{req.scope}'. Use 'entire' or 'khusibu'.",
        )
    site, dataset, refs, df = _khusibu_dataset(req.scope)
    adjusted, _scenarios, note = _khusibu_adjusted_refs(site, df, refs, req.scenario)
    try:
        from khusibu_abm.model import LandMarket, MarketScenario
    except ImportError as exc:
        raise HTTPException(
            status_code=503,
            detail="Khusibu simulation is unavailable on this deployment (missing dependency).",
        ) from exc
    try:
        # Research-paper basic form: buyer budgets/preferences/reservation,
        # seller minimum + concession, broker noisy quotes. Competition,
        # personas and price learning stay off (MarketScenario defaults).
        market_scenario = MarketScenario(
            float(site["site_point"][0]), float(site["site_point"][1]),
            bonus=0.0, rounds=4,
        )
        model = LandMarket(
            dataset, market_scenario, int(req.seed),
            preset="evidence", reference_prices=adjusted,
        )
        for _ in range(int(req.round)):
            model.step()
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=f"Khusibu run failed: {exc}") from exc
    except OSError as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Khusibu market config unavailable on this deployment: {exc}",
        ) from exc
    sold = [
        {
            "plot_id": s.plot_id,
            "price_per_m2": round(float(s.sold_price / s.area), 2),
            "round": int(s.sale_round),
        }
        for s in model.sellers if s.sold_price is not None
    ]
    median_price = (
        round(float(np.median([row["price_per_m2"] for row in sold])), 2) if sold else None
    )
    return {
        "label": site["manifest"].get("label", "SYNTHETIC"),
        "scenario": req.scenario,
        "scope": req.scope,
        "seed": int(req.seed),
        "round": int(req.round),
        "plots": int(len(dataset.plots)),
        "sold_count": int(len(sold)),
        "median_sold_price_per_m2": median_price,
        "sold": sold,
        "notes": [note] if note else [],
        "buyers_compete": False,
    }


@app.get("/khusibu")
def khusibu_page() -> HTMLResponse:
    # Separate Khusibu study page: exported SYNTHETIC summaries plus the live
    # synthetic site simulation (TASKS.md Phase C1 + live mode). No raw records.
    return HTMLResponse((STATIC_DIR / "khusibu.html").read_text(encoding="utf-8"))


@app.get("/khusibu/", include_in_schema=False)
def khusibu_page_slash() -> RedirectResponse:
    return RedirectResponse(url="/khusibu", status_code=307)


@app.get("/khusibu/live")
def khusibu_live_page() -> HTMLResponse:
    # Kapan-style live viewer for the Khusibu site simulation (separate page,
    # like /kapan). Runs the Mesa market through /api/khusibu/step.
    return HTMLResponse((STATIC_DIR / "khusibu-live.html").read_text(encoding="utf-8"))


@app.get("/khusibu/live/", include_in_schema=False)
def khusibu_live_page_slash() -> RedirectResponse:
    return RedirectResponse(url="/khusibu/live", status_code=307)


@app.get("/manifest.webmanifest", include_in_schema=False)
def web_manifest() -> FileResponse:
    # Installable web app: the manifest and the worker must sit at the root
    # scope (not under /static), or the worker cannot control the page.
    return FileResponse(STATIC_DIR / "manifest.webmanifest",
                        media_type="application/manifest+json")


@app.get("/sw.js", include_in_schema=False)
def service_worker() -> FileResponse:
    # Never let the browser pin an old worker: no-cache revalidates each load.
    return FileResponse(STATIC_DIR / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


def _docs_notice() -> HTMLResponse:
    return HTMLResponse(
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<link rel="icon" type="image/svg+xml" href="/static/favicon.svg">'
        '<meta name="theme-color" content="#ffffff">'
        "<title>Documentation not built</title><style>"
        "body{margin:0;background:#ffffff;color:#1b1712;"
        "font-family:'Times New Roman',Times,Georgia,serif;font-size:18px;line-height:1.7}"
        "main{max-width:640px;margin:12vh auto;padding:0 20px;text-align:center}"
        "h1{font-weight:700;"
        "font-size:1.9rem;margin:0 0 14px}"
        "p{color:#45403a}"
        "code{background:#f5f5f2;border:1px solid #e5e3dc;border-radius:5px;padding:1px 5px}"
        "a{display:inline-block;margin-top:10px;font-size:11px;font-weight:650;"
        "color:#3c3a35;text-decoration:none;border:1px solid #dbd7cd;"
        "border-radius:999px;padding:6px 12px;background:#ffffff}"
        "</style></head><body><main>"
        "<h1>Documentation not built</h1>"
        "<p>Documentation is not built on this deployment. Run "
        "<code>uv run python scripts/build_docs.py</code> locally.</p>"
        '<p><a href="/">Back to the simulation</a></p>'
        "</main></body></html>"
    )


def _docs_file(page: str) -> Path | None:
    # DOCS_DIR is read from the module globals at request time so tests can
    # monkeypatch it; never capture it in a default argument.
    candidate = DOCS_DIR / "index.html" if page in ("", "index") else DOCS_DIR / f"{page}.html"
    return candidate if candidate.is_file() else None


#: The docs are rebuilt in place with the same file names, so a cached page
#: silently shows yesterday's menu and styles. Revalidate on every load.
_NO_CACHE = {"Cache-Control": "no-cache"}


@app.get("/docs")
def docs_index():
    found = _docs_file("index")
    return FileResponse(found, headers=_NO_CACHE) if found else _docs_notice()


@app.get("/docs/{page}")
def docs_page(page: str):
    slug = page[: -len(".html")] if page.endswith(".html") else page
    if "/" in slug or ".." in slug:
        return HTMLResponse("Unknown documentation page.", status_code=404)
    found = _docs_file(slug)
    if found:
        return FileResponse(found, headers=_NO_CACHE)
    if slug not in DOCS_PAGES:
        valid = ", ".join(f"/docs/{s}" for s in DOCS_PAGES)
        return HTMLResponse(
            f"Unknown documentation page. Valid pages: {valid}",
            status_code=404,
        )
    return _docs_notice()


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8017"))
    host = os.environ.get("HOST", "127.0.0.1")
    print(f"Kapan live Mesa simulation -> http://{host}:{port}")
    uvicorn.run(app, host=host, port=port)
