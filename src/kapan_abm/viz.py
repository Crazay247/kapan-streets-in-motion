"""Figures for the thesis.

Design rules, so that eleven figures look like one thesis
--------------------------------------------------------
* One palette, defined once at the top. Street class colours never change
  between figures; a reader who learns the legend in Figure 1 can read Figure 4
  without looking it up.
* Every map carries a scale bar, a north arrow and the OSM attribution. A map
  without a scale is a picture.
* Sequential quantities (load, travel time) use a perceptually uniform,
  colour-blind-safe ramp (``viridis``). Changes use a diverging ramp
  (``RdBu``) centred on zero, because "more" and "less" are not ordered.
* Junction ids are only labelled on the base map. On a load map they would be
  unreadable and would hide the pattern, which is the thing the figure exists
  to show.
* 300 dpi PNG for print. Nothing here writes a GUI window.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Iterable

import matplotlib

matplotlib.use("Agg")  # headless: never block on a GUI backend

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, Rectangle  # noqa: E402

# --------------------------------------------------------------------------
# palette
# --------------------------------------------------------------------------
INK = "#1b1b1b"
MUTED = "#6b6b6b"
PAPER = "#ffffff"

KIND_COLOUR = {
    "spine": "#16324f",
    "lane": "#9aa5b1",
    "passage": "#c98a3f",
    "steps": "#a23b2a",
    "open_space": "#4f7942",
}
KIND_LABEL = {
    "spine": "Bazaar spine (tertiary)",
    "lane": "Residential lane",
    "passage": "Pedestrian passage / service way",
    "steps": "Stepped passage",
    "open_space": "Open space",
}
KIND_LW = {"spine": 2.6, "lane": 1.5, "passage": 1.2, "steps": 1.2, "open_space": 2.0}

PROFILE_COLOUR = {
    "P0_shortest_path": "#4d4d4d",
    "P1_day_ambient": "#3b7ea1",
    "P2_evening_cautious": "#e0a33a",
    "P3_evening_avoidant": "#a23b2a",
    "P4_mobility_limited": "#6a4c93",
    "P5_evacuation": "#2e7d32",
}
PROFILE_LABEL = {
    "P0_shortest_path": "Shortest path (no behaviour)",
    "P1_day_ambient": "Daytime, ambient",
    "P2_evening_cautious": "Cautious walker (lighting-sensitive)",
    "P3_evening_avoidant": "Strongly lighting-avoidant walker",
    "P4_mobility_limited": "Mobility-limited",
    "P5_evacuation": "Evacuation",
}


def setup_style() -> None:
    plt.rcParams.update({
        "figure.facecolor": PAPER,
        "axes.facecolor": PAPER,
        "savefig.facecolor": PAPER,
        "font.family": "DejaVu Sans",
        "font.size": 9,
        "axes.titlesize": 11,
        "axes.titleweight": "bold",
        "axes.labelsize": 9,
        "axes.edgecolor": "#bbbbbb",
        "axes.linewidth": 0.8,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "legend.frameon": False,
        "figure.dpi": 110,
        "savefig.dpi": 300,
    })


# --------------------------------------------------------------------------
# geometry helpers
# --------------------------------------------------------------------------
def edge_line(network, u: str, v: str, data: dict | None = None) -> np.ndarray:
    """Return the polyline for a segment as an (n, 2) array.

    Uses the stored ``geometry`` when the exporter kept it, so a street that
    bends is drawn bending. Falling back to a straight chord between the two
    junctions is correct for a segment that really is straight, and visibly
    wrong (a diagonal cut across a block) when it is not - which is why the
    builder writes it.
    """
    if data is None:
        data = network.graph[u][v]
    points = data.get("geometry")
    if points and len(points) >= 2:
        return np.asarray(points, dtype=float)
    return np.array([network.positions[u], network.positions[v]], dtype=float)


def draw_network(
    ax,
    network,
    *,
    colour_by: str = "kind",
    linewidth_by_kind: bool = True,
    values: dict[tuple[str, str], float] | None = None,
    norm=None,
    cmap: str = "viridis",
    base_colour: str = "#c9c9c9",
    zero_colour: str | None = None,
    alpha: float = 0.9,
    highlight: Iterable[tuple[str, str]] = (),
) -> None:
    """Draw the street network, optionally coloured by a per-segment value."""
    segments = []
    colours: list[Any] = []
    widths: list[float] = []

    for u, v, data in network.graph.edges(data=True):
        segments.append(edge_line(network, u, v, data))

        if values is not None:
            key = (u, v) if (u, v) in values else (v, u)
            value = values.get(key, 0.0)
            if zero_colour is not None and value <= 0:
                colours.append(zero_colour)
            elif norm is None:
                colours.append(cmap(value))  # type: ignore[arg-type]
            else:
                colours.append(plt.get_cmap(cmap)(norm(value)))
        else:
            if colour_by == "kind":
                colours.append(KIND_COLOUR.get(data.get("kind", "lane"), "#888888"))
            elif colour_by == "lit":
                colours.append("#2f6f4f" if data.get("lit", True) else "#b03030")
            else:
                colours.append(base_colour)

        if linewidth_by_kind:
            widths.append(KIND_LW.get(data.get("kind", "lane"), 1.2))
        else:
            widths.append(1.6)

    collection = LineCollection(
        segments, colors=colours, linewidths=widths,
        alpha=alpha, capstyle="round", joinstyle="round", zorder=2,
    )
    ax.add_collection(collection)

    if highlight:
        hl = [edge_line(network, u, v) for u, v in highlight if network.graph.has_edge(u, v)]
        ax.add_collection(LineCollection(hl, colors="#d62728", linewidths=3.2,
                                         zorder=3, alpha=0.9, capstyle="round"))


def draw_core(ax, network, *, colour: str = "#111111", label: str | None = None) -> None:
    """Outline the core study block (the rectangle the proposal calls the block)."""
    core_nodes = [n for n, d in network.graph.nodes(data=True) if d.get("core")]
    if not core_nodes:
        return
    xs = [network.positions[n][0] for n in core_nodes]
    ys = [network.positions[n][1] for n in core_nodes]
    pad = 12.0
    rect = Rectangle(
        (min(xs) - pad, min(ys) - pad),
        max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad,
        fill=False, edgecolor=colour, linewidth=1.4, linestyle=(0, (6, 3)),
        zorder=5, label=label,
    )
    ax.add_patch(rect)


def draw_gates(ax, network, *, colour: str = "#2e7d32", label: str = "Boundary gate") -> None:
    gates = [n for n, d in network.graph.nodes(data=True) if d.get("gate")]
    if not gates:
        return
    ax.scatter(
        [network.positions[n][0] for n in gates],
        [network.positions[n][1] for n in gates],
        s=26, marker="s", facecolor="white", edgecolor=colour, linewidth=1.1,
        zorder=6, label=label,
    )


def scale_bar(ax, length_m: float = 100.0, *, pad_frac: float = 0.04, colour: str = INK) -> None:
    """Draw a scale bar in data units (metres) in the lower-left corner."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    width = x1 - x0
    height = y1 - y0
    x = x0 + pad_frac * width
    y = y0 + pad_frac * height
    ax.plot([x, x + length_m], [y, y], color=colour, linewidth=2.4,
            solid_capstyle="butt", zorder=10)
    ax.plot([x, x], [y - height * 0.008, y + height * 0.008], color=colour, linewidth=1.2, zorder=10)
    ax.plot([x + length_m, x + length_m], [y - height * 0.008, y + height * 0.008],
            color=colour, linewidth=1.2, zorder=10)
    ax.text(x + length_m / 2, y + height * 0.018, f"{length_m:.0f} m",
            ha="center", va="bottom", fontsize=8, color=colour, zorder=10,
            bbox=dict(facecolor=PAPER, edgecolor="none", pad=1.2))


def north_arrow(ax, *, size_frac: float = 0.07, colour: str = INK) -> None:
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    width = x1 - x0
    height = y1 - y0
    x = x1 - 0.06 * width
    y = y1 - 0.14 * height
    d = size_frac * height
    ax.annotate("", xy=(x, y + d), xytext=(x, y),
                arrowprops=dict(arrowstyle="-|>", color=colour, linewidth=1.4), zorder=10)
    ax.text(x, y + d * 1.12, "N", ha="center", va="bottom", fontsize=8,
            color=colour, fontweight="bold", zorder=10,
            bbox=dict(facecolor=PAPER, edgecolor="none", pad=1.0))


def attribution(ax, *, text: str = "Base data © OpenStreetMap contributors (ODbL 1.0)") -> None:
    ax.text(0.995, 0.005, text, transform=ax.transAxes, ha="right", va="bottom",
            fontsize=6.5, color=MUTED, zorder=11,
            bbox=dict(facecolor=PAPER, edgecolor="none", alpha=0.8, pad=1.2))


def tidy_map(ax, *, xlabel: str = "Easting (m, UTM 45N)", ylabel: str = "Northing (m, UTM 45N)") -> None:
    ax.set_aspect("equal")
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.ticklabel_format(style="plain", useOffset=False)
    ax.tick_params(labelsize=7)
    for spine in ax.spines.values():
        spine.set_color("#cccccc")


def kind_legend(ax, **kwargs) -> None:
    handles = [
        Line2D([0], [0], color=KIND_COLOUR[k], lw=KIND_LW[k], label=KIND_LABEL[k])
        for k in ("spine", "lane", "passage")
    ]
    ax.legend(handles=handles, loc="upper left", fontsize=7.5, **kwargs)


# --------------------------------------------------------------------------
# figure 1: the study area
# --------------------------------------------------------------------------
def plot_study_area(network, path: str | Path, *, title: str | None = None) -> Path:
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(7.2, 7.6))
    draw_network(ax, network)
    draw_core(ax, network)
    draw_gates(ax, network)

    xs = [p[0] for p in network.positions.values()]
    ys = [p[1] for p in network.positions.values()]
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    ax.set_xlim(min(xs) - 0.05 * span_x, max(xs) + 0.05 * span_x)
    ax.set_ylim(min(ys) - 0.05 * span_y, max(ys) + 0.08 * span_y)

    scale_bar(ax, 100.0)
    north_arrow(ax)
    attribution(ax)
    tidy_map(ax)

    handles = [
        Line2D([0], [0], color=KIND_COLOUR[k], lw=KIND_LW[k], label=KIND_LABEL[k])
        for k in ("spine", "lane", "passage")
    ]
    handles.append(Rectangle((0, 0), 1, 1, fill=False, edgecolor="#111111",
                             linestyle=(0, (6, 3)), label="Core study block (~15 ha)"))
    handles.append(Line2D([0], [0], marker="s", color="none", markerfacecolor="white",
                          markeredgecolor="#2e7d32", markersize=6, label="Boundary gate"))
    # Above the axes rather than over them: the block is dense everywhere, so
    # any in-map legend hides the very streets the figure is about.
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.0, 1.004),
              ncol=3, fontsize=7.5, handlelength=1.8, columnspacing=1.2,
              borderaxespad=0.0)

    n = network.graph.number_of_nodes()
    e = network.graph.number_of_edges()
    length = sum(d["length_m"] for *_, d in network.graph.edges(data=True))
    ax.set_title(
        title or f"Kapan study network — {n} junctions, {e} segments, {length / 1000:.1f} km",
        loc="left", pad=42,
    )
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


# --------------------------------------------------------------------------
# load maps
# --------------------------------------------------------------------------
def plot_loads(
    network,
    edges: pd.DataFrame,
    path: str | Path,
    *,
    title: str,
    subtitle: str | None = None,
    value_col: str = "mean_count",
    core_only: bool = False,
    vmax: float | None = None,
    cmap: str = "YlGnBu",
) -> Path:
    """Segment load map. Colour is the quantity, width is fixed by street class."""
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    values = {
        (row.u, row.v): float(getattr(row, value_col))
        for row in edges.itertuples()
    }
    if vmax is None:
        vmax = max(values.values(), default=1.0) or 1.0
    norm = plt.Normalize(vmin=0.0, vmax=vmax)

    fig, ax = plt.subplots(figsize=(6.6, 7.0))
    draw_network(ax, network, values=values, norm=norm, cmap=cmap, alpha=0.95,
                 zero_colour="#e2e2e2")
    if not core_only:
        draw_core(ax, network, colour="#444444")
    else:
        draw_core(ax, network, colour="#444444")

    xs = [p[0] for p in network.positions.values()]
    ys = [p[1] for p in network.positions.values()]
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    ax.set_xlim(min(xs) - 0.04 * span_x, max(xs) + 0.04 * span_x)
    ax.set_ylim(min(ys) - 0.04 * span_y, max(ys) + 0.06 * span_y)

    scale_bar(ax, 100.0)
    north_arrow(ax)
    attribution(ax)
    tidy_map(ax)

    sm = plt.cm.ScalarMappable(norm=norm, cmap=cmap)
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax, shrink=0.62, pad=0.02)
    cbar.set_label("Pedestrians per segment (mean over seeds)", fontsize=8)
    cbar.ax.tick_params(labelsize=7)
    cbar.outline.set_visible(False)

    ax.set_title(title, loc="left", pad=24)
    if subtitle:
        ax.text(0.0, 1.004, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_closures(
    network,
    edges: pd.DataFrame,
    path: str | Path,
    *,
    closed: Iterable[tuple[str, str]],
    trapped: Iterable[str] = (),
    title: str,
    subtitle: str | None = None,
    value_col: str = "mean_count",
    vmax: float | None = None,
    cmap: str = "YlGnBu",
) -> Path:
    """Load map with the segments whose loss cuts a pocket off the network.

    The closures are drawn thick and dashed; the junctions they strand are
    ringed. The point of the figure is that the load on the remaining streets
    is *not* what changes - the access is.
    """
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    values = {
        (row.u, row.v): float(getattr(row, value_col))
        for row in edges.itertuples()
    }
    if vmax is None:
        vmax = max(values.values(), default=1.0) or 1.0
    norm = plt.Normalize(vmin=0.0, vmax=vmax)

    fig, ax = plt.subplots(figsize=(6.6, 7.0))
    draw_network(ax, network, values=values, norm=norm, cmap=cmap, alpha=0.95,
                 zero_colour="#e2e2e2")
    draw_core(ax, network, colour="#444444")

    closed = list(closed)
    for u, v in closed:
        data = network.graph.get_edge_data(u, v) or {}
        line = edge_line(network, u, v, data)
        ax.plot(line[:, 0], line[:, 1], color="#c0392b", linewidth=4.6,
                solid_capstyle="round", zorder=5)
        mid = line[len(line) // 2]
        ax.plot(mid[0], mid[1], marker="x", markersize=9, markeredgewidth=2.2,
                color=PAPER, zorder=6)

    trapped = list(trapped)
    if trapped:
        tx = [network.positions[n][0] for n in trapped if n in network.positions]
        ty = [network.positions[n][1] for n in trapped if n in network.positions]
        ax.scatter(tx, ty, s=110, facecolors="none", edgecolors="#c0392b",
                   linewidths=1.5, zorder=7)

    fit_extent(ax, network)
    scale_bar(ax, 100.0)
    north_arrow(ax)
    attribution(ax)
    tidy_map(ax)

    sm = plt.cm.ScalarMappable(norm=norm, cmap=cmap)
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax, shrink=0.62, pad=0.02)
    cbar.set_label("Pedestrians per segment (mean over seeds)", fontsize=8)
    cbar.ax.tick_params(labelsize=7)
    cbar.outline.set_visible(False)

    handles = [
        Line2D([0], [0], color="#c0392b", linewidth=4.0, label="Segment closed"),
        Line2D([0], [0], marker="o", linestyle="none", markersize=8,
               markerfacecolor="none", markeredgecolor="#c0392b",
               markeredgewidth=1.5, label="Junction cut off"),
    ]
    ax.legend(handles=handles, loc="lower right", bbox_to_anchor=(1.0, 0.055),
              fontsize=7.5, frameon=True, facecolor=PAPER, edgecolor="none",
              framealpha=0.92)

    ax.set_title(title, loc="left", pad=24)
    if subtitle:
        ax.text(0.0, 1.004, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_load_change(
    network,
    before: pd.DataFrame,
    after: pd.DataFrame,
    path: str | Path,
    *,
    title: str,
    subtitle: str | None = None,
    value_col: str = "mean_count",
    label_true: str = "more",
    label_false: str = "fewer",
) -> Path:
    """Diverging map of the change in segment load between two scenarios."""
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    a = {(r.u, r.v): float(getattr(r, value_col)) for r in before.itertuples()}
    b = {(r.u, r.v): float(getattr(r, value_col)) for r in after.itertuples()}
    keys = set(a) | set(b)
    delta = {k: b.get(k, 0.0) - a.get(k, 0.0) for k in keys}
    limit = max((abs(v) for v in delta.values()), default=1.0) or 1.0
    norm = plt.Normalize(vmin=-limit, vmax=limit)

    fig, ax = plt.subplots(figsize=(6.6, 7.0))
    draw_network(ax, network, values=delta, norm=norm, cmap="RdBu", alpha=0.95)
    draw_core(ax, network, colour="#333333")

    xs = [p[0] for p in network.positions.values()]
    ys = [p[1] for p in network.positions.values()]
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    ax.set_xlim(min(xs) - 0.04 * span_x, max(xs) + 0.04 * span_x)
    ax.set_ylim(min(ys) - 0.04 * span_y, max(ys) + 0.06 * span_y)

    scale_bar(ax, 100.0)
    north_arrow(ax)
    attribution(ax)
    tidy_map(ax)

    sm = plt.cm.ScalarMappable(norm=norm, cmap="RdBu")
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax, shrink=0.62, pad=0.02)
    cbar.set_label(f"Change in pedestrians per segment  ({label_true} ← 0 → {label_false})", fontsize=8)
    cbar.ax.tick_params(labelsize=7)
    cbar.outline.set_visible(False)

    ax.set_title(title, loc="left", pad=24)
    if subtitle:
        ax.text(0.0, 1.004, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_load_scatter(
    before: pd.DataFrame,
    after: pd.DataFrame,
    path: str | Path,
    *,
    title: str,
    subtitle: str | None = None,
    xlabel: str = "Load before",
    ylabel: str = "Load after",
    value_col: str = "mean_count",
    highlight: Iterable[tuple[str, str]] = (),
    highlight_label: str = "Closed segment",
) -> Path:
    """Segment-by-segment scatter of two scenarios against the 1:1 line.

    A map of the *difference* between two scenarios with a handful of closed
    lanes shows a lot of noise. This figure answers a narrower question -
    did the closure change the flow anywhere, or only remove people? - and a
    point on the diagonal is a segment where nothing moved.
    """
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    a = {(r.u, r.v): float(getattr(r, value_col)) for r in before.itertuples()}
    b = {(r.u, r.v): float(getattr(r, value_col)) for r in after.itertuples()}
    # Keep segments that disappear from ``after``: a closed lane carries zero,
    # and dropping it from the plot would hide exactly the segments the figure
    # exists to show.
    keys = list(a)
    x = np.array([a[k] for k in keys])
    y = np.array([b.get(k, 0.0) for k in keys])
    top = float(max(x.max(initial=0.0), y.max(initial=0.0), 1.0))
    limit = top * 1.05

    fig, ax = plt.subplots(figsize=(5.6, 5.2))
    ax.plot([0, limit], [0, limit], color="#999999", linewidth=1.0,
            linestyle=(0, (4, 3)), zorder=1, label="No change")
    ax.scatter(x, y, s=14, color="#16324f", alpha=0.55, linewidth=0, zorder=2)

    wanted = set(highlight) | {(v, u) for u, v in highlight}
    hx = [a[k] for k in keys if (k[0], k[1]) in wanted]
    hy = [b.get(k, 0.0) for k in keys if (k[0], k[1]) in wanted]
    if hx:
        ax.scatter(hx, hy, s=46, marker="X", color="#c0392b", linewidth=0.6,
                   zorder=3, label=highlight_label)

    within = int(np.sum(np.abs(y - x) <= 1.0))
    busier = int(np.sum(y - x > 1.0))
    r = float(np.corrcoef(x, y)[0, 1]) if len(x) > 2 and x.std() and y.std() else float("nan")
    ax.text(0.04, 0.96,
            f"{len(keys)} segments · {within} unchanged (±1 pedestrian)\n"
            f"{busier} busier · Pearson r = {r:.2f}",
            transform=ax.transAxes, va="top", fontsize=8, color=INK)

    ax.set_xlim(0, limit)
    ax.set_ylim(0, limit)
    ax.set_aspect("equal")
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.grid(alpha=0.2, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.legend(loc="lower right", fontsize=7.5)

    ax.set_title(title, loc="left", pad=24)
    if subtitle:
        ax.text(0.0, 1.004, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_profile_share_diff(
    network,
    edges_by_profile: pd.DataFrame,
    path: str | Path,
    *,
    profile_a: str,
    profile_b: str,
    title: str,
    subtitle: str | None = None,
) -> Path:
    """Map where profile B walks more (or less) than profile A, per segment.

    Both profiles are normalised to their own total, so the map compares
    *route choice*, not group size.
    """
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    def share(profile: str) -> dict[tuple[str, str], float]:
        frame = edges_by_profile[edges_by_profile["profile"] == profile]
        total = float(frame["mean_count"].sum()) or 1.0
        return {(r.u, r.v): float(r.mean_count) / total for r in frame.itertuples()}

    sa, sb = share(profile_a), share(profile_b)
    keys = set(sa) | set(sb)
    delta = {k: (sb.get(k, 0.0) - sa.get(k, 0.0)) * 100 for k in keys}
    limit = max((abs(v) for v in delta.values()), default=1.0) or 1.0
    norm = plt.Normalize(vmin=-limit, vmax=limit)

    fig, ax = plt.subplots(figsize=(6.6, 7.0))
    draw_network(ax, network, values=delta, norm=norm, cmap="RdBu", alpha=0.95)
    draw_core(ax, network, colour="#333333")

    xs = [p[0] for p in network.positions.values()]
    ys = [p[1] for p in network.positions.values()]
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    ax.set_xlim(min(xs) - 0.04 * span_x, max(xs) + 0.04 * span_x)
    ax.set_ylim(min(ys) - 0.04 * span_y, max(ys) + 0.06 * span_y)

    scale_bar(ax, 100.0)
    north_arrow(ax)
    attribution(ax)
    tidy_map(ax)

    sm = plt.cm.ScalarMappable(norm=norm, cmap="RdBu")
    sm.set_array([])
    cbar = fig.colorbar(sm, ax=ax, shrink=0.62, pad=0.02)
    cbar.set_label(
        f"{profile_b} minus {profile_a}\nshare of walking, percentage points",
        fontsize=7.5,
    )
    cbar.ax.tick_params(labelsize=7)
    cbar.outline.set_visible(False)

    ax.set_title(title, loc="left", pad=24)
    if subtitle:
        ax.text(0.0, 1.004, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


# --------------------------------------------------------------------------
# diagnostic charts
# --------------------------------------------------------------------------
def plot_travel_time_distributions(
    trips: pd.DataFrame,
    path: str | Path,
    *,
    title: str,
    subtitle: str | None = None,
) -> Path:
    """One horizontal box per profile, sorted by median."""
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    arrived = trips[trips["arrived"]].copy()
    order = (arrived.groupby("profile")["travel_min"].median()
             .sort_values().index.tolist())

    fig, ax = plt.subplots(figsize=(7.0, 0.62 * len(order) + 1.9))
    data = [arrived.loc[arrived["profile"] == p, "travel_min"].dropna().to_numpy() for p in order]
    bp = ax.boxplot(
        data, vert=False, widths=0.55, patch_artist=True,
        medianprops=dict(color="#111111", linewidth=1.4),
        whiskerprops=dict(color="#777777"), capprops=dict(color="#777777"),
        flierprops=dict(marker="o", markersize=3, markerfacecolor="#bbbbbb",
                        markeredgecolor="none", alpha=0.7),
    )
    for patch, profile in zip(bp["boxes"], order):
        patch.set_facecolor(PROFILE_COLOUR.get(profile, "#cccccc"))
        patch.set_alpha(0.75)
        patch.set_edgecolor("#444444")

    ax.set_yticks(range(1, len(order) + 1))
    ax.set_yticklabels([PROFILE_LABEL.get(p, p) for p in order])
    ax.set_xlabel("Door-to-door walking time (minutes)")
    ax.grid(axis="x", alpha=0.25, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_title(title, loc="left", pad=12)
    if subtitle:
        ax.text(0.0, 1.02, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_sweep(
    sweep: pd.DataFrame,
    path: str | Path,
    *,
    x: str,
    y: str,
    ylabel: str,
    xlabel: str,
    title: str,
    subtitle: str | None = None,
    yerr: str | None = None,
    ylim: tuple[float, float] | None = None,
) -> Path:
    """Line + band for a one-at-a-time sensitivity sweep."""
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(6.6, 3.8))
    ax.plot(sweep[x], sweep[y], color="#16324f", linewidth=1.8, marker="o", markersize=4)
    if yerr and yerr in sweep:
        ax.fill_between(sweep[x], sweep[y] - sweep[yerr], sweep[y] + sweep[yerr],
                        color="#16324f", alpha=0.16, linewidth=0)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    if ylim is not None:
        ax.set_ylim(*ylim)
    ax.set_title(title, loc="left", pad=24)
    if subtitle:
        ax.text(0.0, 1.004, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    ax.grid(alpha=0.25, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_scenario_bars(
    summary: pd.DataFrame,
    path: str | Path,
    *,
    metric: str,
    ylabel: str,
    title: str,
    subtitle: str | None = None,
    order: list[str] | None = None,
    colour: str = "#16324f",
) -> Path:
    """Bar chart of an ensemble median with a min-max range across seeds."""
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    order = order or list(summary["scenario"].unique())
    med = summary.groupby("scenario")[metric].median().reindex(order)
    lo = summary.groupby("scenario")[metric].min().reindex(order)
    hi = summary.groupby("scenario")[metric].max().reindex(order)

    fig, ax = plt.subplots(figsize=(7.2, 3.9))
    x = np.arange(len(order))
    ax.bar(x, med.to_numpy(), color=colour, width=0.58, alpha=0.88, zorder=2)
    ax.errorbar(x, med.to_numpy(),
                yerr=[(med - lo).to_numpy(), (hi - med).to_numpy()],
                fmt="none", ecolor="#333333", elinewidth=1.0, capsize=4, zorder=3)
    ax.set_xticks(x)
    ax.set_xticklabels([o.replace("_", "\n") for o in order], fontsize=8)
    ax.set_ylabel(ylabel)
    ax.grid(axis="y", alpha=0.25, linewidth=0.6, zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.set_title(title, loc="left", pad=12)
    if subtitle:
        ax.text(0.0, 1.02, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_evacuation_curve(
    timeseries: pd.DataFrame,
    path: str | Path,
    *,
    title: str,
    subtitle: str | None = None,
    total: int | None = None,
) -> Path:
    """Share of the population still inside the block, against minutes."""
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(6.4, 3.6))
    ax.plot(timeseries["minute"], timeseries["share_inside"],
            color="#a23b2a", linewidth=2.0)
    ax.fill_between(timeseries["minute"], timeseries["share_inside"],
                    color="#a23b2a", alpha=0.12, linewidth=0)
    ax.set_xlabel("Minutes after the earthquake")
    ax.set_ylabel("Share still inside the block")
    ax.set_ylim(0, 1.02)
    ax.grid(alpha=0.25, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.set_title(title, loc="left", pad=12)
    if subtitle:
        ax.text(0.0, 1.02, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


# --------------------------------------------------------------------------
# lighting priors, demand, multi-curve comparisons
# --------------------------------------------------------------------------
LIT_COLOUR = "#e8b23a"
DARK_COLOUR = "#2b3a55"


def fit_extent(ax, network, *, pad: float = 0.04) -> None:
    xs = [p[0] for p in network.positions.values()]
    ys = [p[1] for p in network.positions.values()]
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    ax.set_xlim(min(xs) - pad * span_x, max(xs) + pad * span_x)
    ax.set_ylim(min(ys) - pad * span_y, max(ys) + (pad + 0.02) * span_y)


def plot_lighting_priors(network, path: str | Path, *, title: str | None = None) -> Path:
    """The two lighting priors side by side - the model's largest assumption.

    A reader should be able to see, in one glance, why the night result is
    reported under both: the left panel says almost everything is lit, the
    right says almost everything is dark, and neither is in the data.
    """
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fig, axes = plt.subplots(1, 2, figsize=(10.4, 6.2))

    for ax, attr, label in zip(
        axes,
        ("lit_class", "lit_spine"),
        ("Optimistic prior — lanes lit", "Pessimistic prior — only the spine lit"),
    ):
        segments, colours, widths = [], [], []
        for u, v, data in network.graph.edges(data=True):
            segments.append(edge_line(network, u, v, data))
            colours.append(LIT_COLOUR if data.get(attr, True) else DARK_COLOUR)
            widths.append(KIND_LW.get(data.get("kind", "lane"), 1.2))
        ax.add_collection(LineCollection(segments, colors=colours, linewidths=widths,
                                         alpha=0.95, capstyle="round", zorder=2))
        fit_extent(ax, network)
        tidy_map(ax)
        ax.set_title(label, loc="left", pad=8, fontsize=10)
        n_dark = sum(1 for *_, d in network.graph.edges(data=True) if not d.get(attr, True))
        length_dark = sum(d["length_m"] for *_, d in network.graph.edges(data=True)
                          if not d.get(attr, True))
        ax.text(0.01, 0.985, f"{n_dark} of {network.graph.number_of_edges()} segments dark\n"
                             f"{length_dark / 1000:.1f} km of {network.total_length_m() / 1000:.1f} km",
                transform=ax.transAxes, va="top", fontsize=8, color=INK,
                bbox=dict(facecolor=PAPER, edgecolor="none", alpha=0.85, pad=2.0))

    handles = [
        Line2D([0], [0], color=LIT_COLOUR, lw=3, label="Lit"),
        Line2D([0], [0], color=DARK_COLOUR, lw=3, label="Unlit"),
    ]
    axes[0].legend(handles=handles, loc="lower left", fontsize=8, frameon=True,
                   facecolor=PAPER, edgecolor="none", framealpha=0.92)
    attribution(axes[1])
    fig.suptitle(title or "Kapan: the lighting assumption, stated as a range",
                 x=0.01, ha="left", fontsize=11, fontweight="bold")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_demand(network, nodes: pd.DataFrame, path: str | Path, *,
                title: str | None = None) -> Path:
    """Where the trips come from (buildings) and where they are pulled to (POIs)."""
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    fig, axes = plt.subplots(1, 2, figsize=(10.4, 6.2))
    positions = network.positions

    ax = axes[0]
    draw_network(ax, network, alpha=0.5)
    table = nodes[nodes.get("buildings", 0) > 0]
    sizes = 6 + 4.2 * table["buildings"].to_numpy(dtype=float)
    ax.scatter([positions[n][0] for n in table["node"]],
               [positions[n][1] for n in table["node"]],
               s=sizes, color="#3b7ea1", alpha=0.55, edgecolor="none", zorder=3)
    draw_core(ax, network, colour="#333333")
    fit_extent(ax, network)
    tidy_map(ax)
    total_b = int(nodes["buildings"].sum())
    core_b = int(nodes.loc[nodes["core"].astype(bool), "buildings"].sum())
    ax.set_title(f"Origins — {total_b} buildings on {len(table)} junctions",
                 loc="left", pad=8, fontsize=10)
    ax.text(0.01, 0.02, f"Trips start only inside the dashed block ({core_b} buildings)",
            transform=ax.transAxes, fontsize=7.5, color=INK,
            bbox=dict(facecolor=PAPER, edgecolor="none", alpha=0.85, pad=2.0))

    ax = axes[1]
    draw_network(ax, network, alpha=0.5)
    table = nodes[nodes.get("poi_weight", 0) > 0]
    sizes = 18 + 9.0 * table["poi_weight"].to_numpy(dtype=float)
    ax.scatter([positions[n][0] for n in table["node"]],
               [positions[n][1] for n in table["node"]],
               s=sizes, marker="*", color="#a23b2a", alpha=0.85,
               edgecolor="white", linewidth=0.4, zorder=4)
    draw_core(ax, network, colour="#333333")
    fit_extent(ax, network)
    tidy_map(ax)
    ax.set_title(f"Destinations — {len(table)} junctions with attractors",
                 loc="left", pad=8, fontsize=10)

    attribution(axes[1])
    fig.suptitle(title or "Trip demand built from the fabric, not from a uniform draw",
                 x=0.01, ha="left", fontsize=11, fontweight="bold")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_curves(
    curves: dict[str, pd.DataFrame],
    path: str | Path,
    *,
    y: str,
    title: str,
    xlabel: str,
    ylabel: str,
    subtitle: str | None = None,
    colours: dict[str, str] | None = None,
    styles: dict[str, str] | None = None,
) -> Path:
    """Several ensemble curves on one axes, for before/after comparisons."""
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    colours = colours or {}
    styles = styles or {}
    fallback = ["#a23b2a", "#16324f", "#2e7d32", "#e0a33a", "#6a4c93"]

    fig, ax = plt.subplots(figsize=(6.6, 3.9))
    for k, (label, frame) in enumerate(curves.items()):
        ax.plot(frame["minute"], frame[y],
                label=label,
                color=colours.get(label, fallback[k % len(fallback)]),
                linestyle=styles.get(label, "-"),
                linewidth=2.0)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_ylim(0, 1.02)
    ax.grid(alpha=0.25, linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.legend(fontsize=8, loc="upper right")
    ax.set_title(title, loc="left", pad=12)
    if subtitle:
        ax.text(0.0, 1.02, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_grouped_bars(
    table: pd.DataFrame,
    path: str | Path,
    *,
    groups: list[str],
    series: list[str],
    title: str,
    ylabel: str,
    subtitle: str | None = None,
    colours: dict[str, str] | None = None,
) -> Path:
    """Grouped bars for a few named series across a few named scenarios."""
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    colours = colours or {}
    fallback = ["#16324f", "#a23b2a", "#e0a33a", "#2e7d32"]
    fig, ax = plt.subplots(figsize=(7.4, 3.9))
    width = 0.8 / max(len(series), 1)
    x = np.arange(len(groups))
    for k, name in enumerate(series):
        values = table.reindex(groups)[name].to_numpy(dtype=float)
        ax.bar(x + (k - (len(series) - 1) / 2) * width, values, width=width * 0.94,
               label=name, color=colours.get(name, fallback[k % len(fallback)]),
               alpha=0.9, zorder=2)
    ax.set_xticks(x)
    ax.set_xticklabels([g.replace("_", "\n") for g in groups], fontsize=8)
    ax.set_ylabel(ylabel)
    ax.grid(axis="y", alpha=0.25, linewidth=0.6, zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.legend(fontsize=8, frameon=False)
    ax.set_title(title, loc="left", pad=12)
    if subtitle:
        ax.text(0.0, 1.02, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_metric_panels(
    table: pd.DataFrame,
    path: str | Path,
    *,
    groups: list[str],
    metrics: list[tuple[str, str]],
    title: str,
    subtitle: str | None = None,
    colours: dict[str, str] | None = None,
) -> Path:
    """One panel per metric, same scenarios along the x axis.

    Two quantities with different units - minutes and a share - do not belong
    on one axis, and a twin axis invites the reader to compare bar heights
    that mean different things. Separate panels are the honest layout.
    """
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    colours = colours or {}
    fig, axes = plt.subplots(1, len(metrics), figsize=(4.1 * len(metrics) + 1.4, 3.9))
    if len(metrics) == 1:
        axes = [axes]

    x = np.arange(len(groups))
    for ax, (column, ylabel) in zip(axes, metrics):
        values = table.reindex(groups)[column].to_numpy(dtype=float)
        colour = colours.get(column, ["#16324f", "#a23b2a", "#2e7d32"][
            [m[0] for m in metrics].index(column) % 3
        ])
        ax.bar(x, values, width=0.62, color=colour, alpha=0.9, zorder=2)
        for xi, value in zip(x, values):
            ax.text(xi, value, f"{value:.2f}" if value < 3 else f"{value:.0f}",
                    ha="center", va="bottom", fontsize=7.5, color=INK)
        ax.set_xticks(x)
        ax.set_xticklabels([g.replace("_", "\n") for g in groups], fontsize=7.5)
        ax.set_ylabel(ylabel)
        ax.grid(axis="y", alpha=0.25, linewidth=0.6, zorder=0)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)

    fig.suptitle(title, x=0.012, y=0.99, ha="left", va="top",
                 fontsize=11, fontweight="bold")
    if subtitle:
        fig.text(0.012, 0.945, subtitle, ha="left", va="top", fontsize=8, color=MUTED)
    fig.tight_layout(rect=(0, 0, 1, 0.885))
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def plot_paths(
    network,
    trips: pd.DataFrame,
    path: str | Path,
    *,
    title: str,
    subtitle: str | None = None,
    max_trips: int = 60,
    seed: int | None = 0,
) -> Path:
    """A sample of walked routes, coloured by profile.

    This is the 'what the simulation actually does' figure: not a load
    aggregate but individual trajectories, so a reader can see people taking
    different lines through the same block.
    """
    setup_style()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    sample = trips
    if seed is not None and "seed" in trips.columns:
        sample = trips[trips["seed"] == seed]
    sample = sample.head(max_trips)

    fig, ax = plt.subplots(figsize=(7.0, 7.2))
    draw_network(ax, network, colour_by="none", base_colour="#dddddd", alpha=0.9)

    for row in sample.itertuples():
        nodes_on_route = str(row.route).split(">") if row.route else []
        if len(nodes_on_route) < 2:
            continue
        for a, b in zip(nodes_on_route, nodes_on_route[1:]):
            if network.graph.has_edge(a, b):
                line = edge_line(network, a, b)
                ax.plot(line[:, 0], line[:, 1],
                        color=PROFILE_COLOUR.get(row.profile, "#333333"),
                        linewidth=1.1, alpha=0.55, zorder=3)

    fit_extent(ax, network)
    scale_bar(ax, 100.0)
    north_arrow(ax)
    attribution(ax)
    tidy_map(ax)

    present = [p for p in PROFILE_COLOUR if p in set(sample["profile"])]
    handles = [Line2D([0], [0], color=PROFILE_COLOUR[p], lw=2.2, label=PROFILE_LABEL[p])
               for p in present]
    # Above the map: the routes occupy every corner of it.
    ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.0, 1.004),
              ncol=2, fontsize=7.5, handlelength=1.8, columnspacing=1.4,
              borderaxespad=0.0)
    ax.set_title(title, loc="left", pad=40)
    if subtitle:
        ax.text(0.0, 1.004, subtitle, transform=ax.transAxes, fontsize=8,
                color=MUTED, ha="left", va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


