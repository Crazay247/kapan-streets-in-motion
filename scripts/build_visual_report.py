"""Build a short, image-led visual report from a completed Kapan demo run.

All maps are drawn from the run's OSM-derived network and scenario edge loads.
No generated or surveyed-looking building geometry is added.

Usage:
    python scripts/build_visual_report.py --run outputs/demo/full
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Rectangle
from pyproj import Transformer
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

PROJECT = Path(__file__).resolve().parents[1]
import sys as _sys
_SRC = PROJECT / "src"
if _SRC.is_dir() and str(_SRC) not in _sys.path:
    _sys.path.insert(0, str(_SRC))
from kapan_abm import geo  # noqa: E402
SEGMENTS_PATH = PROJECT / "data" / "processed" / "kapan_block.csv"
NODES_PATH = PROJECT / "data" / "processed" / "kapan_nodes.csv"
CORE_BOX = geo.CORE_BOX_WGS84  # west, south, east, north (data/geo_reference.json)
INK = "#07111f"
ROAD = "#23364a"
MUTED = "#7f93a8"
CYAN = "#40d9e8"
AMBER = "#ffb454"
RED = "#ff5b5b"
WHITE = "#edf4fb"


def _line_points(row: pd.Series) -> np.ndarray:
    value = row.get("geometry")
    points: list[tuple[float, float]] = []
    if isinstance(value, str) and value.strip():
        for token in value.split(";"):
            parts = token.strip().split()
            if len(parts) >= 2:
                try:
                    points.append((float(parts[0]), float(parts[1])))
                except ValueError:
                    continue
    if len(points) < 2:
        points = [
            (float(row["u_x"]), float(row["u_y"])),
            (float(row["v_x"]), float(row["v_y"])),
        ]
    return np.asarray(points, dtype=float)


def _edge_key(u: str, v: str) -> frozenset[str]:
    return frozenset((str(u), str(v)))


def _load_run(run: Path):
    meta = json.loads((run / "run.json").read_text(encoding="utf-8"))
    segments = pd.read_csv(SEGMENTS_PATH)
    nodes = pd.read_csv(NODES_PATH)
    summary = pd.read_csv(run / "scenario_summary.csv").set_index("scenario")
    seed_summary = pd.read_csv(run / "summary_all.csv")
    return meta, segments, nodes, summary, seed_summary


def _core_bounds() -> tuple[float, float, float, float]:
    west, south, east, north = CORE_BOX
    x0, y0 = geo.lonlat_to_utm(west, south)
    x1, y1 = geo.lonlat_to_utm(east, north)
    return min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)


def _add_core(ax, bounds, *, linewidth=1.5):
    x0, x1, y0, y1 = bounds
    ax.add_patch(
        Rectangle(
            (x0, y0), x1 - x0, y1 - y0, fill=False,
            edgecolor=AMBER, linewidth=linewidth, linestyle=(0, (5, 3)),
            zorder=7,
        )
    )


def _style_ax(ax, bounds, *, core=False):
    ax.set_facecolor(INK)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(bounds[0], bounds[1])
    ax.set_ylim(bounds[2], bounds[3])
    ax.set_xticks([])
    ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_color("#31445a")
        spine.set_linewidth(0.8)
    if core:
        _add_core(ax, _core_bounds(), linewidth=1.3)


def _draw_base(ax, segments, *, core=False, alpha=0.9):
    for _, row in segments.iterrows():
        points = _line_points(row)
        is_spine = str(row.get("kind", "")) == "spine"
        is_core = str(row.get("core", "")).lower() in {"true", "1"}
        colour = "#52677d" if is_spine else ROAD
        width = 1.15 if is_spine else 0.65
        if core and is_core:
            colour = "#49647b"
            width = 0.85
        ax.plot(
            points[:, 0], points[:, 1], color=colour, lw=width,
            alpha=alpha, solid_capstyle="round", zorder=2,
        )


def _draw_loads(
    ax, segments, run: Path, scenario: str, *,
    restrict_core=False, vmax: float | None = None,
):
    load_path = run / "edges" / f"{scenario}.csv"
    loads = pd.read_csv(load_path)
    load_by_edge = {
        _edge_key(r.u, r.v): float(r.mean_count)
        for r in loads.itertuples()
    }
    chosen = []
    for _, row in segments.iterrows():
        key = _edge_key(row["u"], row["v"])
        value = load_by_edge.get(key, 0.0)
        is_core = str(row.get("core", "")).lower() in {"true", "1"}
        if value > 0 and (not restrict_core or is_core):
            chosen.append((row, value))
    max_value = vmax or max((value for _, value in chosen), default=1.0)
    for row, value in chosen:
        points = _line_points(row)
        fraction = min(1.0, value / max_value)
        colour = plt.cm.magma(0.28 + 0.67 * fraction)
        width = 1.0 + 3.4 * math.sqrt(fraction)
        ax.plot(
            points[:, 0], points[:, 1], color=colour, lw=width * 2.3,
            alpha=0.14, solid_capstyle="round", zorder=3,
        )
        ax.plot(
            points[:, 0], points[:, 1], color=colour, lw=width,
            alpha=0.95, solid_capstyle="round", zorder=4,
        )
    return max_value


def _map_title(fig, title: str, subtitle: str):
    fig.text(0.055, 0.94, title, color=WHITE, fontsize=19, weight="bold",
             ha="left", va="top")
    fig.text(0.057, 0.89, subtitle, color=MUTED, fontsize=9.5,
             ha="left", va="top")


def _north_and_scale(ax, bounds):
    x0, x1, y0, y1 = bounds
    ax.text(x1 - (x1 - x0) * 0.035, y1 - (y1 - y0) * 0.05, "N ↑",
            color=WHITE, fontsize=10, ha="right", va="top", weight="bold")
    bar = 100.0 if (x1 - x0) > 350 else 40.0
    bx = x0 + (x1 - x0) * 0.045
    by = y0 + (y1 - y0) * 0.06
    ax.plot([bx, bx + bar], [by, by], color=WHITE, lw=2.2, zorder=8)
    ax.plot([bx, bx], [by - 2, by + 2], color=WHITE, lw=1.5, zorder=8)
    ax.plot([bx + bar, bx + bar], [by - 2, by + 2],
            color=WHITE, lw=1.5, zorder=8)
    ax.text(bx + bar / 2, by + (y1 - y0) * 0.018, f"{int(bar)} m",
            color=WHITE, fontsize=8, ha="center", va="bottom")


def _save_network_plates(run, out, meta, segments, nodes):
    core = _core_bounds()
    all_x = np.concatenate([_line_points(r)[:, 0] for _, r in segments.iterrows()])
    all_y = np.concatenate([_line_points(r)[:, 1] for _, r in segments.iterrows()])
    full_bounds = (
        float(all_x.min()), float(all_x.max()),
        float(all_y.min()), float(all_y.max()),
    )

    # Cover plate: a high-contrast, data-derived "glowing network" image.
    fig, ax = plt.subplots(figsize=(13, 7.35), facecolor=INK)
    fig.subplots_adjust(left=0.01, right=0.99, bottom=0.015, top=0.80)
    _draw_base(ax, segments, alpha=0.62)
    _draw_loads(ax, segments, run, "night_spine")
    _style_ax(ax, full_bounds)
    _add_core(ax, core, linewidth=2.4)
    _north_and_scale(ax, full_bounds)
    fig.text(0.065, 0.91, "KAPAN", color=WHITE, fontsize=34,
             weight="bold", ha="left", va="top")
    fig.text(0.068, 0.835, "STREETS IN MOTION", color=AMBER, fontsize=15,
             weight="bold", ha="left", va="top")
    fig.text(0.07, 0.79, "A pedestrian simulation atlas · Kathmandu Valley",
             color="#c5d3e0", fontsize=9.5, ha="left", va="top")
    fig.text(0.98, 0.025, "SIMULATED ROUTE LOAD  ·  40 SEEDS  ·  OSM NETWORK",
             color="#9aafc1", fontsize=7, ha="right")
    fig.savefig(out / "00_cover_hero.png", dpi=220, facecolor=INK)
    plt.close(fig)

    # Wider neighbourhood: exact OSM-derived street geometry and core extent.
    fig, ax = plt.subplots(figsize=(13, 7.35), facecolor=INK)
    fig.subplots_adjust(left=0.015, right=0.985, bottom=0.025, top=0.82)
    _draw_base(ax, segments)
    _draw_loads(ax, segments, run, "day")
    _style_ax(ax, full_bounds)
    _add_core(ax, core, linewidth=2.0)
    _north_and_scale(ax, full_bounds)
    _map_title(
        fig, "KAPAN · THE WALKING NETWORK",
        f"{meta['network']['junctions']} junctions  /  "
        f"{meta['network']['segments']} segments  /  "
        f"{meta['network']['total_length_m'] / 1000:.1f} km  ·  "
        "amber boundary = focused neighbourhood",
    )
    fig.text(0.06, 0.045, "MIDDAY ROUTE LOAD  ·  40-SEED MEAN",
             color=AMBER, fontsize=8, weight="bold")
    fig.text(0.98, 0.025, "OSM © OpenStreetMap contributors",
             color="#8192a4", fontsize=7, ha="right")
    fig.savefig(out / "01_kapan_network.png", dpi=220, facecolor=INK)
    plt.close(fig)

    # Focused block: exact core rectangle, OSM junction/building aggregates,
    # POI attractors and mean night-route loads.
    pad = 42.0
    focus_bounds = (core[0] - pad, core[1] + pad, core[2] - pad, core[3] + pad)
    fig, ax = plt.subplots(figsize=(13, 7.35), facecolor=INK)
    fig.subplots_adjust(left=0.015, right=0.985, bottom=0.025, top=0.82)
    _draw_base(ax, segments, core=True)
    _draw_loads(ax, segments, run, "night_spine", restrict_core=False)
    _style_ax(ax, focus_bounds)
    _add_core(ax, core, linewidth=2.2)

    near = nodes[
        (nodes["x"] >= focus_bounds[0]) & (nodes["x"] <= focus_bounds[1])
        & (nodes["y"] >= focus_bounds[2]) & (nodes["y"] <= focus_bounds[3])
    ]
    core_origins = near[
        near["core"].astype(bool) & (near["buildings"] > 0)
    ]
    if not core_origins.empty:
        sizes = 10 + np.sqrt(core_origins["core_buildings"].to_numpy()) * 10
        ax.scatter(
            core_origins["x"], core_origins["y"], s=sizes,
            c=CYAN, alpha=0.45, linewidths=0, zorder=5,
        )
    poi = near[near["poi_weight"] > 0]
    if not poi.empty:
        ax.scatter(
            poi["x"], poi["y"], s=30 + poi["poi_weight"] * 2,
            marker="*", c=AMBER, edgecolors=INK, linewidths=0.4, zorder=6,
        )
    _north_and_scale(ax, focus_bounds)
    _map_title(
        fig, "THE FOCUSED NEIGHBOURHOOD",
        f"{meta['network']['core_area_ha']:.1f} ha  /  "
        f"{meta['network']['core_segments']} core segments  /  "
        f"{meta['network']['core_length_m'] / 1000:.2f} km of core streets  ·  "
        "cyan = building origins  ·  amber stars = weighted facilities",
    )
    fig.text(0.06, 0.045, "NIGHT · SPINE-ONLY LIGHTING PRIOR",
             color=AMBER, fontsize=8, weight="bold")
    fig.text(0.98, 0.025, "Street geometry from cached OSM; lighting is assumed",
             color="#8192a4", fontsize=7, ha="right")
    fig.savefig(out / "02_focused_neighbourhood.png", dpi=220, facecolor=INK)
    plt.close(fig)

    # Difference plate: show where the night prior adds or removes route load,
    # instead of independently scaling two maps and hiding small changes.
    day_loads = pd.read_csv(run / "edges" / "day.csv")
    night_loads = pd.read_csv(run / "edges" / "night_spine.csv")
    day_by_edge = {
        _edge_key(r.u, r.v): float(r.mean_count) for r in day_loads.itertuples()
    }
    night_by_edge = {
        _edge_key(r.u, r.v): float(r.mean_count) for r in night_loads.itertuples()
    }
    differences = []
    for _, row in segments.iterrows():
        if str(row.get("core", "")).lower() not in {"true", "1"}:
            continue
        key = _edge_key(row["u"], row["v"])
        delta = night_by_edge.get(key, 0.0) - day_by_edge.get(key, 0.0)
        if abs(delta) > 0.01:
            differences.append((row, delta))
    max_delta = max((abs(delta) for _, delta in differences), default=1.0)
    fig, ax = plt.subplots(figsize=(13, 7.35), facecolor=INK)
    fig.subplots_adjust(left=0.015, right=0.985, bottom=0.035, top=0.82)
    _draw_base(ax, segments, core=True)
    for row, delta in differences:
        points = _line_points(row)
        colour = AMBER if delta > 0 else CYAN
        width = 1.0 + 3.2 * math.sqrt(abs(delta) / max_delta)
        ax.plot(points[:, 0], points[:, 1], color=colour, lw=width * 2.6,
                alpha=0.13, solid_capstyle="round", zorder=3)
        ax.plot(points[:, 0], points[:, 1], color=colour, lw=width,
                alpha=0.96, solid_capstyle="round", zorder=4)
    _style_ax(ax, focus_bounds)
    _add_core(ax, core, linewidth=1.5)
    _north_and_scale(ax, focus_bounds)
    _map_title(
        fig, "NIGHT SHIFTS THE FLOW",
        "Difference in mean segment load: night, spine-only lighting minus midday · core streets",
    )
    fig.text(0.065, 0.045, "AMBER  MORE NIGHT LOAD",
             color=AMBER, fontsize=8, weight="bold")
    fig.text(0.29, 0.045, "CYAN  LESS NIGHT LOAD",
             color=CYAN, fontsize=8, weight="bold")
    fig.text(0.98, 0.025, "40-SEED MEAN · ASSUMED PROFILES",
             color=MUTED, fontsize=7, ha="right")
    fig.savefig(out / "03_day_night_routes.png", dpi=220, facecolor=INK)
    plt.close(fig)

    # Lighting assumptions: visualise the two competing priors on the same area.
    fig, axes = plt.subplots(1, 2, figsize=(13, 6.9), facecolor=INK)
    fig.subplots_adjust(left=0.025, right=0.985, bottom=0.05, top=0.78, wspace=0.08)
    for ax, attr, title in zip(
        axes, ("lit_class", "lit_spine"),
        ("CLASS-BASED PRIOR", "SPINE-ONLY PRIOR"),
    ):
        _draw_base(ax, segments, core=True)
        for _, row in segments.iterrows():
            points = _line_points(row)
            lit = str(row.get(attr, "")).lower() in {"true", "1"}
            if str(row.get("core", "")).lower() not in {"true", "1"}:
                continue
            ax.plot(
                points[:, 0], points[:, 1],
                color=AMBER if lit else "#667487",
                lw=2.0 if lit else 1.3, alpha=0.95, zorder=4,
            )
        _style_ax(ax, focus_bounds)
        _add_core(ax, core, linewidth=1.3)
        ax.set_title(title, color=WHITE, fontsize=12, weight="bold", pad=10)
    _map_title(
        fig, "LIGHTING IS A SCENARIO ASSUMPTION",
        "OSM contains no mapped lighting tags for this area. These panels show alternative priors, not a lighting survey.",
    )
    fig.text(0.5, 0.025, "AMBER = treated as lit  ·  grey = treated as unlit",
             color=MUTED, fontsize=8, ha="center")
    fig.savefig(out / "04_lighting_priors.png", dpi=220, facecolor=INK)
    plt.close(fig)

    # Closure diagnostic: show the three exact closed segments in red.
    closures = json.loads((run / "run.json").read_text(encoding="utf-8"))["closures"]["segments"]
    closed_keys = {_edge_key(*pair) for pair in closures}
    fig, ax = plt.subplots(figsize=(13, 7.35), facecolor=INK)
    fig.subplots_adjust(left=0.015, right=0.985, bottom=0.025, top=0.82)
    _draw_base(ax, segments, core=True)
    _draw_loads(ax, segments, run, "closure")
    for _, row in segments.iterrows():
        if _edge_key(row["u"], row["v"]) in closed_keys:
            points = _line_points(row)
            ax.plot(points[:, 0], points[:, 1], color=RED, lw=8.0,
                    alpha=0.18, solid_capstyle="round", zorder=8)
            ax.plot(points[:, 0], points[:, 1], color=RED, lw=3.2,
                    solid_capstyle="round", zorder=9)
    closure_pad = 42.0
    closure_bounds = (
        core[0] - closure_pad, core[1] + closure_pad,
        core[2] - closure_pad, core[3] + closure_pad,
    )
    _style_ax(ax, closure_bounds)
    _add_core(ax, core, linewidth=1.8)
    trapped = set(json.loads((run / "run.json").read_text(encoding="utf-8"))
                  ["closures"]["trapped_junctions"])
    lost_nodes = nodes[nodes["node"].astype(str).isin(trapped)]
    if not lost_nodes.empty:
        ax.scatter(
            lost_nodes["x"], lost_nodes["y"], s=22 + lost_nodes["core_buildings"] * 2,
            c=RED, edgecolors=WHITE, linewidths=0.4, zorder=10,
        )
    _north_and_scale(ax, closure_bounds)
    _map_title(
        fig, "THREE CLOSED LANES · CONNECTIVITY DIAGNOSTIC",
        "Red = the three modelled closures  ·  amber dashed = focused neighbourhood",
    )
    fig.text(0.06, 0.045, "MEAN WALKING LOAD AFTER CLOSURE · 40 SEEDS",
             color=AMBER, fontsize=8, weight="bold")
    fig.text(0.98, 0.025, "Not an earthquake or evacuation forecast",
             color="#ffb4b4", fontsize=7, ha="right")
    fig.savefig(out / "05_closure_diagnostic.png", dpi=220, facecolor=INK)
    plt.close(fig)


def _add_page_number(paragraph):
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = " PAGE "
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instruction)
    run._r.append(end)


def _configure_doc(doc):
    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width = Inches(11.69)
    section.page_height = Inches(8.27)
    section.top_margin = Inches(0.30)
    section.bottom_margin = Inches(0.34)
    section.left_margin = Inches(0.42)
    section.right_margin = Inches(0.42)
    section.header_distance = Inches(0.12)
    section.footer_distance = Inches(0.16)
    normal = doc.styles["Normal"]
    normal.font.name = "Aptos"
    normal.font.size = Pt(9)
    normal.font.color.rgb = RGBColor(47, 62, 77)
    normal.paragraph_format.space_after = Pt(3)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = footer.add_run("KAPAN PEDESTRIAN ABM  ·  MODELLED DEMONSTRATION  ·  NOT FIELD-VALIDATED  ·  ")
    r.font.name = "Aptos"
    r.font.size = Pt(7)
    r.font.color.rgb = RGBColor(110, 124, 139)
    _add_page_number(footer)


def _page(doc, title, image_path, caption, *, kicker=None):
    if doc.paragraphs or doc.tables:
        doc.add_page_break()
    if kicker:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(1)
        r = p.add_run(kicker.upper())
        r.bold = True
        r.font.name = "Aptos"
        r.font.size = Pt(8)
        r.font.color.rgb = RGBColor(181, 104, 30)
    h = doc.add_paragraph()
    h.paragraph_format.space_before = Pt(0)
    h.paragraph_format.space_after = Pt(4)
    run = h.add_run(title)
    run.bold = True
    run.font.name = "Aptos Display"
    run.font.size = Pt(20)
    run.font.color.rgb = RGBColor(14, 31, 49)
    pic_p = doc.add_paragraph()
    pic_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pic_p.paragraph_format.space_after = Pt(3)
    pic_p.add_run().add_picture(str(image_path), width=Inches(10.75))
    cap = doc.add_paragraph()
    cap.paragraph_format.space_before = Pt(0)
    cap.paragraph_format.space_after = Pt(0)
    cap.alignment = WD_ALIGN_PARAGRAPH.LEFT
    cr = cap.add_run(caption)
    cr.font.name = "Aptos"
    cr.font.size = Pt(8)
    cr.font.color.rgb = RGBColor(76, 91, 106)


def build_report(run: Path, out: Path):
    run = run.resolve()
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    meta, segments, nodes, summary, _seed_summary = _load_run(run)
    _save_network_plates(run, out, meta, segments, nodes)

    dark_share = float(summary.loc["night_spine", "share_unlit"])
    lighted_share = float(summary.loc["night_spine_lighted", "share_unlit"])
    closure_arrived = int(summary.loc["closure", "arrived"])
    closure_stranded = int(summary.loc["closure", "stranded"])
    core_origin_buildings = int(
        nodes.loc[nodes["core"].astype(bool), "buildings"].sum()
    )
    n_seeds = len(meta["runs"]["seeds"])
    n_trips = int(meta["demand"]["n_trips"])
    core = _core_bounds()

    # Hero is a visualisation of the real network and simulated route loads,
    # rather than generated neighbourhood imagery.
    hero_path = out / "00_cover_hero.png"
    doc = Document()
    _configure_doc(doc)
    cover = doc.add_paragraph()
    cover.paragraph_format.space_before = Pt(4)
    cover.paragraph_format.space_after = Pt(2)
    title = cover.add_run("KAPAN")
    title.bold = True
    title.font.name = "Aptos Display"
    title.font.size = Pt(34)
    title.font.color.rgb = RGBColor(8, 26, 45)
    sub = doc.add_paragraph()
    sub.paragraph_format.space_after = Pt(7)
    sr = sub.add_run("STREETS IN MOTION  /  A VISUAL SIMULATION ATLAS")
    sr.bold = True
    sr.font.size = Pt(12)
    sr.font.color.rgb = RGBColor(190, 111, 28)
    pic = doc.add_paragraph()
    pic.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pic.paragraph_format.space_after = Pt(5)
    pic.add_run().add_picture(str(hero_path), width=Inches(10.75))
    bottom = doc.add_paragraph()
    bottom.paragraph_format.space_after = Pt(0)
    br = bottom.add_run(
        f"{n_seeds} seeds  ·  {n_trips:,} trips per scenario  ·  "
        f"{meta['network']['core_area_ha']:.1f} ha focus block  ·  "
        "Kapan, Kathmandu Valley"
    )
    br.font.size = Pt(9)
    br.font.color.rgb = RGBColor(73, 88, 102)

    _page(
        doc, "One neighbourhood, two scales",
        out / "01_kapan_network.png",
        "The model routes over the connected 89.7-hectare OSM network; the amber frame marks the 15.6-hectare block reported in the proposal. The lines show mean midday route loads across seeds.",
        kicker="01 · Wider Kapan",
    )
    _page(
        doc, "Inside the focused block",
        out / "02_focused_neighbourhood.png",
        f"The close-up shows the exact core rectangle and nearby access streets. Cyan points represent OSM origin aggregates ({core_origin_buildings:,} buildings snapped to core junctions); amber stars are weighted POI attractors. The glow shows a night scenario with a spine-only lighting prior.",
        kicker="02 · Core neighbourhood",
    )
    _page(
        doc, "Night shifts the flow",
        out / "03_day_night_routes.png",
        f"Amber marks core streets with higher mean load under the night, spine-only prior; cyan marks lower load relative to midday. This is a redistribution under assumed profiles, not observed pedestrian tracks ({n_seeds}-seed means).",
        kicker="03 · Route patterns",
    )
    _page(
        doc, "Lighting is an assumption—not a mapped fact",
        out / "04_lighting_priors.png",
        f"OSM has no lighting tags here. The model carries two alternatives: class-based ({meta['lighting']['lit_class']['dark_segments']} segments treated as dark) and spine-only ({meta['lighting']['lit_spine']['dark_segments']} dark). Under the latter, {dark_share:.1%} of walking is on assumed-unlit streets; with all streets treated as lit, this falls to {lighted_share:.1%}.",
        kicker="04 · Night-time scenarios",
    )
    _page(
        doc, "When three access lanes close",
        out / "05_closure_diagnostic.png",
        f"The closure diagnostic cuts off 45 buildings at five junctions; {closure_stranded:,} of {n_trips:,} trips are stranded and {closure_arrived:,} arrive in the scenario summary. This tests connectivity only—it is not an earthquake-damage or evacuation model.",
        kicker="05 · Connectivity stress test",
    )

    note = doc.add_paragraph()
    note.paragraph_format.space_before = Pt(4)
    note.paragraph_format.space_after = Pt(0)
    nr = note.add_run(
        "READ THIS AS A DEMONSTRATION: route-choice weights, lighting, POI attraction, "
        "and trip demand are explicit priors. The model is not calibrated or validated "
        "against field counts. Source street geometry: OpenStreetMap contributors (ODbL). "
        "See the accompanying technical report and run.json for methods and provenance."
    )
    nr.font.size = Pt(7.5)
    nr.italic = True
    nr.font.color.rgb = RGBColor(93, 105, 117)

    docx_path = out / "Kapan Visual Simulation Atlas.docx"
    doc.save(docx_path)
    return docx_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=PROJECT / "outputs" / "demo" / "full")
    parser.add_argument(
        "--out", type=Path,
        default=PROJECT / "outputs" / "demo" / "full" / "visual_report",
    )
    args = parser.parse_args()
    result = build_report(args.run, args.out)
    print(f"wrote {result}")
    print("5 visual pages + cover; factual maps are rendered from run data")


if __name__ == "__main__":
    main()
