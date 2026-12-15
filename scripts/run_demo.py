"""Run the Kapan demonstration end to end and write every artefact.

What this script produces
-------------------------
``outputs/demo/<stamp>/``
    ``run.json``              provenance: source data, network stats, seeds,
                              profile weights, scenario definitions
    ``scenario_summary.csv``  ensemble medians and ranges per scenario
    ``summary_all.csv``       one row per (scenario, seed)
    ``edges/<scenario>.csv``  per-segment mean load across seeds
    ``edges_by_profile/``     the same split by behavioural profile
    ``trips/``                a per-profile statistics table and a trip sample
    ``sweep_unlit.csv``       the one-at-a-time sensitivity sweep
    ``figures/``              every figure in the report, at 300 dpi
    ``animation/``            an MP4 of the day scenario, if ffmpeg exists
    ``README.md``             a plain-language index of the above

Design notes that matter
------------------------
**Paired design.** The same origin-destination pairs are used in every
scenario. Day and night therefore differ only in behaviour and street
conditions, not in who travels - otherwise the comparison would confound
demand with behaviour, which is the classic way a scenario comparison goes
wrong.

**Every scenario starts from a fresh network.** ``apply_scenario`` mutates
lighting and crowding in place, so reusing a network would leak the previous
scenario's street into the next one's route plans.

**Nothing is reported from a single run.** Every number is an ensemble over
seeds, and the summary carries the seed range.

Usage::

    uv run python scripts/run_demo.py --seeds 40 --trips 1200
    uv run python scripts/run_demo.py --quick      # 6 seeds, 300 trips
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.animation import FFMpegWriter  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

import mesa  # noqa: E402
import networkx as nx  # noqa: E402

from kapan_abm import viz  # noqa: E402
from kapan_abm.agents import DEFAULT_WALK_SPEED_M_PER_MIN  # noqa: E402
from kapan_abm.demand import gravity_trips, load_node_table  # noqa: E402
from kapan_abm.ensemble import run_ensemble  # noqa: E402
from kapan_abm.model import KapanModel  # noqa: E402
from kapan_abm.network import attach_node_table, load_from_csv  # noqa: E402
from kapan_abm.profiles import PROFILES, SHARES  # noqa: E402
from kapan_abm.route_choice import RoutePreferences  # noqa: E402
from kapan_abm.scenarios import SCENARIOS, apply_scenario  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data" / "processed"
EDGE_CSV = DATA / "kapan_block.csv"
NODE_CSV = DATA / "kapan_nodes.csv"
ATTRS_JSON = DATA / "kapan_block.attributes.json"

OUT_ROOT = REPO / "outputs" / "demo"

#: Fixed so the sweep, the scenarios and the report all describe the same
#: people making the same journeys.
OD_SEED = 20261208

SCENARIO_ORDER = [
    "reference",
    "day",
    "night",
    "night_lighted",
    "night_spine",
    "night_spine_lighted",
    "closure",
]

#: One-at-a-time sweep of the single most contested parameter.
UNLIT_SWEEP = (0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0)


# --------------------------------------------------------------------------
# setup
# --------------------------------------------------------------------------
def fresh_network():
    """A pristine network + its junction table.

    Reloaded per scenario on purpose: scenarios mutate ``lit``, ``crowding``
    and ``passable`` in place, and a shared object would carry the last
    scenario's street into the next scenario's route plans.
    """
    network = load_from_csv(EDGE_CSV)
    meta = attach_node_table(network, NODE_CSV)
    return network, meta


def edge_attribute_map(network) -> dict[tuple[str, str], dict]:
    out = {}
    for u, v, data in network.graph.edges(data=True):
        out[(u, v)] = data
        out[(v, u)] = data
    return out


def add_euclid(trips: pd.DataFrame, nodes: pd.DataFrame) -> pd.DataFrame:
    """Straight-line origin-destination distance per trip.

    Needed for the detour ratio: a route that is 600 m long means nothing
    until it is set against the 300 m the crow flies.
    """
    pos = nodes.set_index("node")[["x", "y"]]
    ox = trips["origin"].map(pos["x"]).to_numpy(dtype=float)
    oy = trips["origin"].map(pos["y"]).to_numpy(dtype=float)
    dx = trips["destination"].map(pos["x"]).to_numpy(dtype=float)
    dy = trips["destination"].map(pos["y"]).to_numpy(dtype=float)
    trips = trips.copy()
    trips["euclid_m"] = np.round(np.hypot(dx - ox, dy - oy), 2)
    return trips


def trip_stats(trips: pd.DataFrame) -> pd.DataFrame:
    """Per-profile distribution of walking time, detour and darkness."""
    arrived = trips[trips["arrived"]].copy()
    if arrived.empty:
        return pd.DataFrame()
    arrived["detour"] = arrived["travelled_m"] / arrived["euclid_m"].clip(lower=1.0)
    grouped = arrived.groupby("profile")
    table = pd.DataFrame({
        "n_trips": grouped.size(),
        "travel_median_min": grouped["travel_min"].median(),
        "travel_q1_min": grouped["travel_min"].quantile(0.25),
        "travel_q3_min": grouped["travel_min"].quantile(0.75),
        "travel_p90_min": grouped["travel_min"].quantile(0.90),
        "walked_mean_m": grouped["travelled_m"].mean(),
        "detour_median": grouped["detour"].median(),
        "unlit_share_of_walking": grouped["unlit_m"].sum() / grouped["travelled_m"].sum(),
    }).reset_index()
    for column in table.columns:
        if column not in {"profile", "n_trips"}:
            table[column] = table[column].round(3)
    return table


def walking_share_by_kind(edges: pd.DataFrame, attrs: dict, kind: str) -> float:
    """Share of all walked metres that fell on segments of one road class."""
    walked = 0.0
    on_kind = 0.0
    for row in edges.itertuples():
        data = attrs.get((row.u, row.v))
        if data is None:
            continue
        metres = float(row.mean_count) * float(data["length_m"])
        walked += metres
        if data.get("kind") == kind:
            on_kind += metres
    return on_kind / walked if walked else 0.0


def enrich_edges(edges: pd.DataFrame, network) -> pd.DataFrame:
    attrs = edge_attribute_map(network)
    rows = []
    for row in edges.itertuples():
        data = attrs.get((row.u, row.v), {})
        rows.append({
            **row._asdict(),
            "length_m": data.get("length_m"),
            "kind": data.get("kind", ""),
            "lit": data.get("lit"),
            "steps": data.get("steps", False),
            "core": data.get("core", False),
            "name": data.get("name", ""),
        })
    return pd.DataFrame(rows)


def lighting_prior_stats(network) -> dict:
    """Dark-segment counts under each lighting prior, for the run metadata.

    The report quotes these instead of recomputing them from the geometry, so
    that the numbers in the prose belong to the run that produced the figures.
    """
    stats: dict[str, dict] = {}
    for column in ("lit_class", "lit_spine"):
        dark = [
            data
            for _, _, data in network.graph.edges(data=True)
            if not bool(data.get(column, data.get("lit", True)))
        ]
        dark_m = sum(float(data.get("length_m", 0.0)) for data in dark)
        stats[column] = {
            "dark_segments": len(dark),
            "dark_m": round(dark_m, 1),
            "dark_km": round(dark_m / 1000.0, 2),
        }
    return stats


def block_exits(network) -> list[str]:
    """Junctions on the core perimeter that have a neighbour outside it.

    These are the block's own doorways. The neighbourhood boundary is a
    different, much larger ring - using it would have made every closure
    harmless, because a 1.1 x 0.9 km box has exits on all four sides.
    """
    core = {n for n, d in network.graph.nodes(data=True) if d.get("core")}
    return sorted({
        n for n in core
        for nb in network.graph.neighbors(n) if nb not in core
    })


def select_closures(network, *, k: int = 3) -> dict:
    """The ``k`` segments whose loss leaves the most residents without a way out.

    A closure matters only where the network has no alternative. Removing a
    segment inside a loop changes nothing; removing a cul-de-sac's only access
    cuts off every building behind it. Selection is sequential and measured on
    the *marginal* loss, so three closures in the same pocket are one failure
    rather than three.
    """
    graph = network.graph.copy()
    core = {n for n, d in graph.nodes(data=True) if d.get("core")}
    exits = block_exits(network)
    buildings = {n: float(d.get("buildings", 0.0)) for n, d in graph.nodes(data=True)}

    def reachable(g) -> set[str]:
        seen: set[str] = set()
        for gate in exits:
            if gate in g:
                seen |= nx.node_connected_component(g, gate)
        return seen

    closed: list[tuple[str, str]] = []
    for _ in range(k):
        before = reachable(graph)
        best = None
        for u, v in graph.edges():
            if u not in core and v not in core:
                continue
            trial = graph.copy()
            trial.remove_edge(u, v)
            cut = [n for n in before if n not in reachable(trial)]
            impact = sum(buildings.get(n, 0.0) for n in cut)
            if impact > 0 and (best is None or impact > best[0]):
                best = (impact, (u, v))
        if best is None:
            break
        graph.remove_edge(*best[1])
        closed.append(best[1])

    cut_off = sorted(n for n in core if n in graph and n not in reachable(graph))
    return {
        "segments": tuple(closed),
        "trapped": cut_off,
        "buildings_cut_off": int(sum(buildings.get(n, 0.0) for n in cut_off)),
    }


# --------------------------------------------------------------------------
# one scenario
# --------------------------------------------------------------------------
def run_scenario(
    key: str,
    trips: list[tuple[str, str]],
    nodes: pd.DataFrame,
    *,
    seeds: range,
    close_edges: tuple[tuple[str, str], ...] = (),
    verbose: bool = True,
    n_workers: int = 1,
) -> dict:
    scenario = SCENARIOS[key]
    network, meta = fresh_network()
    info = apply_scenario(network, scenario, close_edges=close_edges)
    trips_to_use = trips

    started = time.time()
    result = run_ensemble(
        seeds=seeds,
        network=network,
        trips=trips_to_use,
        profile_mix=scenario.mix(),
        keep_trips=True,
        n_workers=n_workers,
    )
    elapsed = time.time() - started

    summary = result["summary"]
    summary["scenario"] = key
    summary["question"] = scenario.question
    for field, value in info.items():
        summary[field] = value

    edges = enrich_edges(result["edges"], network)
    edges["scenario"] = key
    edges_by_profile = result["edges_by_profile"]
    if not edges_by_profile.empty:
        edges_by_profile["scenario"] = key

    trips_frame = add_euclid(result["trips"], nodes)
    trips_frame["scenario"] = key

    if verbose:
        med = summary.median(numeric_only=True)
        print(
            f"  {key:<20} arrived {med['arrived']:6.0f}/{med['n_pedestrians']:.0f}   "
            f"travel {med['mean_travel_min']:5.2f} min   "
            f"unlit {100 * (med['share_unlit'] or 0):5.1f}%   "
            f"stranded {med['stranded']:.0f}   [{elapsed:.1f}s]"
        )

    return {
        "key": key,
        "scenario": scenario,
        "info": info,
        "summary": summary,
        "edges": edges,
        "edges_by_profile": edges_by_profile,
        "trips": trips_frame,
        "timeseries": result["timeseries"],
        "meta": meta,
        "network": network,
        "seconds": elapsed,
    }


# --------------------------------------------------------------------------
# sensitivity sweep
# --------------------------------------------------------------------------
def run_sweep(
    trips: list[tuple[str, str]],
    nodes: pd.DataFrame,
    *,
    seeds: range,
    sweep: tuple[float, ...] = UNLIT_SWEEP,
    n_workers: int = 1,
) -> pd.DataFrame:
    """Vary ``w_unlit`` alone, with the night street and the avoidant profile.

    One parameter at a time, because the question is not "what is the best
    model" but "how much does the answer depend on the number nobody can
    estimate yet". The other two weights stay at the P3 values, so the curve
    is a slice through the parameter space, not a search of it.
    """
    rows = []
    for w in sweep:
        prefs = RoutePreferences(
            label=f"P3_w_unlit_{w:g}",
            w_unlit=w,
            w_crowding=-0.35,
            step_penalty_m=30.0,
            source="sweep",
        )
        network, _meta = fresh_network()
        apply_scenario(network, SCENARIOS["night_spine"])
        result = run_ensemble(
            seeds=seeds, network=network, trips=trips, prefs=prefs,
            keep_trips=True, n_workers=n_workers,
        )
        summary = result["summary"]
        edges = enrich_edges(result["edges"], network)
        arrivals = add_euclid(result["trips"], nodes)
        arrived = arrivals[arrivals["arrived"]]
        detour = float(
            (arrived["travelled_m"] / arrived["euclid_m"].clip(lower=1.0)).median()
        ) if not arrived.empty else float("nan")

        rows.append({
            "w_unlit": w,
            "mean_travel_min": float(summary["mean_travel_min"].median()),
            "share_unlit": float(summary["share_unlit"].median()),
            "spine_share_of_walking": walking_share_by_kind(edges, edge_attribute_map(network), "spine"),
            "detour_median": detour,
            "arrived": float(summary["arrived"].median()),
            "stranded": float(summary["stranded"].median()),
        })
        print(f"  w_unlit={w:<5g} travel {rows[-1]['mean_travel_min']:5.2f} min   "
              f"unlit {100 * rows[-1]['share_unlit']:5.1f}%   "
              f"spine {100 * rows[-1]['spine_share_of_walking']:5.1f}%   "
              f"detour {rows[-1]['detour_median']:.2f}x")
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# animation
# --------------------------------------------------------------------------
def point_along(agent, network) -> tuple[float, float]:
    """Metric position of an agent ``travelled_m`` along its planned route."""
    remaining = agent.travelled_m
    path = agent.path
    for a, b in zip(path, path[1:]):
        data = network.graph.get_edge_data(a, b)
        if data is None:
            continue
        length = float(data["length_m"])
        line = viz.edge_line(network, a, b, data)
        if remaining <= length or (a, b) == (path[-2], path[-1]):
            t = 0.0 if length <= 0 else min(1.0, remaining / length)
            # Walk the polyline by cumulative length so a bend is followed.
            seg = np.diff(line, axis=0)
            seg_len = np.hypot(seg[:, 0], seg[:, 1])
            total = seg_len.sum()
            if total <= 0:
                return float(line[0][0]), float(line[0][1])
            target = t * total
            acc = 0.0
            for k, sl in enumerate(seg_len):
                if acc + sl >= target:
                    frac = (target - acc) / sl if sl else 0.0
                    return (
                        float(line[k][0] + frac * seg[k][0]),
                        float(line[k][1] + frac * seg[k][1]),
                    )
                acc += sl
            return float(line[-1][0]), float(line[-1][1])
        remaining -= length
    if path:
        return network.positions[path[-1]]
    return network.positions[agent.origin]


def render_animation(network, path: Path, *, seed: int, n: int, fps: int = 14) -> Path | None:
    """A short MP4 of the day scenario: dots walking real routes.

    Not a load aggregate - the thing the model actually does, one frame per
    simulated minute. Useful in a defence because it shows in five seconds
    what a paragraph of method has to argue.
    """
    scenario = SCENARIOS["day"]
    net, _meta = fresh_network()
    apply_scenario(net, scenario)
    nodes = load_node_table(NODE_CSV)
    trips = gravity_trips(
        nodes, np.random.default_rng(OD_SEED), n,
        origin_mask=nodes["core"].astype(bool).to_numpy(),
    )
    model = KapanModel(
        network=net, trips=trips, profile_mix=scenario.mix(), rng=seed
    )

    frames: list[list[tuple[float, float, str]]] = []
    minutes: list[float] = []
    while model.active_pedestrians and len(frames) < 240:
        model.step()
        minutes.append(model.clock_min)
        frames.append([
            (*point_along(agent, net), agent.prefs.label)
            for agent in model.agents
            if not (agent.arrived or agent.stranded)
        ])

    viz.setup_style()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8.0, 8.2), dpi=110)
    viz.draw_network(ax, net, alpha=0.85)
    viz.draw_core(ax, net)
    viz.fit_extent(ax, net)
    viz.scale_bar(ax, 100.0)
    viz.north_arrow(ax)
    viz.attribution(ax)
    viz.tidy_map(ax)
    time_text = ax.text(0.015, 0.975, "", transform=ax.transAxes, va="top",
                        fontsize=10, fontweight="bold", color=viz.INK)
    ax.set_title("Kapan, midday — pedestrians on the measured street network",
                 loc="left", pad=10)
    present = [p for p in viz.PROFILE_COLOUR
               if p in {a.prefs.label for a in model.agents}]
    handles = [
        Line2D([0], [0], marker="o", linestyle="none", markersize=6,
               markerfacecolor=viz.PROFILE_COLOUR[p], markeredgecolor="none",
               label=viz.PROFILE_LABEL[p])
        for p in present
    ]
    ax.legend(handles=handles, loc="upper left", fontsize=7.5,
              bbox_to_anchor=(0.0, 0.955))
    scatter = ax.scatter([], [], s=16, zorder=6, edgecolor="white", linewidth=0.35)
    fig.tight_layout()

    try:
        writer = FFMpegWriter(fps=fps, bitrate=2400)
        with writer.saving(fig, str(path), dpi=110):
            for minute, frame in zip(minutes, frames):
                if frame:
                    scatter.set_offsets(np.array([(x, y) for x, y, _ in frame]))
                    scatter.set_facecolors([viz.PROFILE_COLOUR.get(p, "#333333")
                                            for _, _, p in frame])
                else:
                    scatter.set_offsets(np.empty((0, 2)))
                time_text.set_text(f"t = {minute:4.0f} min   ·   {len(frame)} walking")
                writer.grab_frame()
    except Exception as exc:  # pragma: no cover - environment dependent
        print(f"  animation skipped: {exc}")
        return None
    finally:
        plt.close(fig)
    return path


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seeds", type=int, default=40)
    parser.add_argument("--trips", type=int, default=1200)
    parser.add_argument("--sweep-seeds", type=int, default=20)
    parser.add_argument("--workers", type=int, default=1,
                        help="process-pool workers for the seed ensembles "
                             "(1 = serial; results identical either way)")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--quick", action="store_true",
                        help="6 seeds, 300 trips - for a smoke test, not for the report")
    parser.add_argument("--no-figures", action="store_true")
    parser.add_argument("--no-animation", action="store_true")
    args = parser.parse_args(argv)

    if args.quick:
        args.seeds, args.trips, args.sweep_seeds = 6, 300, 6

    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    out = args.out or (OUT_ROOT / f"{stamp}_kapan_demo")
    out.mkdir(parents=True, exist_ok=True)
    for sub in ("edges", "edges_by_profile", "trips", "figures", "animation"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    print(f"Kapan demonstration -> {out}")
    print(f"  {args.seeds} seeds, {args.trips} trips per scenario, "
          f"OD seed {OD_SEED}")

    network, meta = fresh_network()
    nodes = load_node_table(NODE_CSV)
    attrs = json.loads(ATTRS_JSON.read_text(encoding="utf-8"))
    total_m = network.total_length_m()
    print(f"  network: {network.graph.number_of_nodes()} junctions, "
          f"{network.graph.number_of_edges()} segments, {total_m / 1000:.2f} km, "
          f"{meta['n_gates']} gates")

    # -- demand: same people, same journeys, every scenario -----------------
    # A journey is walked out and back. One-way-only demand turns every lane
    # into an egress gradient toward the block edge, which is not what a
    # street count on a residential lane looks like; the return leg also
    # doubles the sample the load map is drawn from.
    core = nodes["core"].astype(bool).to_numpy()
    outbound = gravity_trips(
        nodes, np.random.default_rng(OD_SEED), max(1, args.trips // 2), origin_mask=core
    )
    gravity = outbound + [(d, o) for o, d in outbound]
    print(f"  demand: {len(gravity)} trips ({len(outbound)} journeys, both legs) "
          f"from {int(core.sum())} core junctions")
    trips_frame = pd.DataFrame(gravity, columns=["origin", "destination"])
    trips_frame = add_euclid(trips_frame, nodes)
    print(f"          straight-line O-D median "
          f"{trips_frame['euclid_m'].median():.0f} m, "
          f"p90 {trips_frame['euclid_m'].quantile(0.9):.0f} m")

    seeds = range(args.seeds)
    results: dict[str, dict] = {}

    # -- the behavioural scenarios -----------------------------------------
    for key in SCENARIO_ORDER:
        if key == "closure":
            continue
        results[key] = run_scenario(
            key, gravity, nodes, seeds=seeds, n_workers=args.workers
        )

    # -- the closure test: which lanes does the block depend on? ------------
    net_day = results["day"]["network"]
    print(f"  block exits: {len(block_exits(net_day))} junctions on the core perimeter")
    closures = select_closures(net_day, k=3)
    print(f"  closure: {closures['segments']}")
    print(f"           cuts off {closures['buildings_cut_off']} buildings "
          f"at {len(closures['trapped'])} junctions")
    results["closure"] = run_scenario(
        "closure", gravity, nodes, seeds=seeds, close_edges=closures["segments"],
        n_workers=args.workers,
    )

    # -- sweep --------------------------------------------------------------
    print("\nsensitivity: w_unlit one-at-a-time (night, spine-only lighting)")
    sweep = run_sweep(
        gravity, nodes, seeds=range(args.sweep_seeds), n_workers=args.workers
    )

    # -- tables -------------------------------------------------------------
    summary_all = pd.concat(
        [results[k]["summary"] for k in SCENARIO_ORDER], ignore_index=True
    )
    summary_all.to_csv(out / "summary_all.csv", index=False)

    def med(series: pd.Series) -> float:
        return float(series.median())

    scenario_rows = []
    for key in SCENARIO_ORDER:
        frame = results[key]["summary"]
        edges = results[key]["edges"]
        trips = results[key]["trips"]
        arrived = trips[trips["arrived"]]
        scenario_rows.append({
            "scenario": key,
            "question": SCENARIOS[key].question,
            "lighting": SCENARIOS[key].lighting,
            "mean_travel_min": med(frame["mean_travel_min"]),
            "travel_min_p10": float(trips.loc[trips["arrived"], "travel_min"].quantile(0.10)),
            "travel_min_p90": float(trips.loc[trips["arrived"], "travel_min"].quantile(0.90)),
            "mean_walked_m": med(frame["mean_travelled_m"]),
            "share_unlit": med(frame["share_unlit"]),
            "arrived": med(frame["arrived"]),
            "stranded": med(frame["stranded"]),
            "share_inside_end": med(frame["share_inside_end"]),
            "detour_median": float((arrived["travelled_m"] / arrived["euclid_m"].clip(lower=1)).median())
            if not arrived.empty else None,
            "spine_share_of_walking": walking_share_by_kind(
                edges, edge_attribute_map(results[key]["network"]), "spine"),
            "core_share_of_walking": (
                float(edges.loc[edges["core"].astype(bool), "mean_count"].sum())
                / float(edges["mean_count"].sum())
            ) if edges["mean_count"].sum() else 0.0,
        })
    scenario_table = pd.DataFrame(scenario_rows)
    scenario_table.to_csv(out / "scenario_summary.csv", index=False)

    for key in SCENARIO_ORDER:
        results[key]["edges"].to_csv(out / "edges" / f"{key}.csv", index=False)
        if not results[key]["edges_by_profile"].empty:
            results[key]["edges_by_profile"].to_csv(
                out / "edges_by_profile" / f"{key}.csv", index=False)
        stats = trip_stats(results[key]["trips"])
        if not stats.empty:
            stats.to_csv(out / "trips" / f"{key}_by_profile.csv", index=False)
        sample = results[key]["trips"].groupby("profile", group_keys=False).head(250)
        sample.to_csv(out / "trips" / f"{key}_sample.csv", index=False)

    sweep.to_csv(out / "sweep_unlit.csv", index=False)

    # -- figures ------------------------------------------------------------
    figures: list[str] = []
    if not args.no_figures:
        print("\nfigures")
        fig_dir = out / "figures"
        net_day = results["day"]["network"]

        figures.append(str(viz.plot_study_area(net_day, fig_dir / "fig01_study_area.png")))
        figures.append(str(viz.plot_lighting_priors(
            net_day, fig_dir / "fig02_lighting_priors.png")))
        figures.append(str(viz.plot_demand(
            net_day, nodes, fig_dir / "fig03_demand.png")))
        figures.append(str(viz.plot_paths(
            net_day, results["day"]["trips"], fig_dir / "fig04_walked_routes.png",
            title="Walked routes, midday",
            subtitle="A sample of 80 routes from one seed, coloured by behavioural profile",
            seed=int(seeds[0]), max_trips=80)))

        vmax = max(
            results["day"]["edges"]["mean_count"].max(),
            results["night_spine"]["edges"]["mean_count"].max(),
        )
        figures.append(str(viz.plot_loads(
            net_day, results["day"]["edges"], fig_dir / "fig05_load_day.png",
            title="Midday pedestrian load", vmax=vmax,
            subtitle="Mean entries per segment across seeds")))
        figures.append(str(viz.plot_loads(
            results["night_spine"]["network"], results["night_spine"]["edges"],
            fig_dir / "fig06_load_night.png",
            title="Night pedestrian load — only the spine lit", vmax=vmax,
            subtitle="Same journeys, after dark, pessimistic lighting prior")))
        figures.append(str(viz.plot_load_change(
            net_day, results["day"]["edges"], results["night_spine"]["edges"],
            fig_dir / "fig07_load_change.png",
            title="Night minus day", label_true="more at night", label_false="less at night",
            subtitle="Diverging scale centred on zero")))
        figures.append(str(viz.plot_profile_share_diff(
            net_day, results["night_spine"]["edges_by_profile"],
            fig_dir / "fig08_profile_diff.png",
            profile_a="P1_day_ambient", profile_b="P3_evening_avoidant",
            title="Who walks where after dark",
            subtitle="Share of each group's walking, percentage points")))

        figures.append(str(viz.plot_travel_time_distributions(
            results["day"]["trips"], fig_dir / "fig09_travel_times.png",
            title="Walking time by profile, midday")))
        figures.append(str(viz.plot_sweep(
            sweep, fig_dir / "fig10_sweep_unlit.png",
            x="w_unlit", y="share_unlit",
            xlabel="w_unlit — extra perceived distance on an unlit segment",
            ylabel="Share of walking on unlit streets",
            title="How much does the lighting weight matter?",
            subtitle="Night, spine-only lighting, strongly avoidant profile",
            ylim=(0.0, 0.85))))
        figures.append(str(viz.plot_sweep(
            sweep, fig_dir / "fig11_sweep_spine.png",
            x="w_unlit", y="spine_share_of_walking",
            xlabel="w_unlit — extra perceived distance on an unlit segment",
            ylabel="Share of walking on the lit spine",
            title="…and where does that walking go?",
            subtitle="The same sweep, measured as concentration on the bazaar road",
            ylim=(0.0, 0.6))))

        # Absolute travel time is 9 minutes in every scenario, so six identical
        # bars would hide the only thing that differs. Plot the difference
        # from the shortest-path reference instead.
        compare = scenario_table.set_index("scenario").copy()
        compare["extra_min"] = (
            compare["mean_travel_min"] - compare.loc["reference", "mean_travel_min"]
        )
        bar_table = compare[["extra_min", "share_unlit"]]
        figures.append(str(viz.plot_metric_panels(
            bar_table, fig_dir / "fig12_scenario_compare.png",
            groups=["reference", "day", "night", "night_lighted", "night_spine",
                    "night_spine_lighted"],
            metrics=[("extra_min", "Extra walking time vs shortest path (min)"),
                     ("share_unlit", "Share of walking on unlit streets")],
            title="Scenarios side by side",
            subtitle="Median across seeds; the left panel is a difference, so zero means 'no slower than pure distance'")))

        figures.append(str(viz.plot_closures(
            net_day, results["day"]["edges"], fig_dir / "fig13_closures.png",
            closed=closures["segments"], trapped=closures["trapped"],
            title="Three lanes the block cannot lose",
            subtitle=f"{closures['buildings_cut_off']} buildings at "
                     f"{len(closures['trapped'])} junctions lose their only way out",
            vmax=vmax)))

        figures.append(str(viz.plot_load_scatter(
            results["day"]["edges"], results["closure"]["edges"],
            fig_dir / "fig14_closure_scatter.png",
            title="Closing three lanes subtracts trips; it does not redistribute them",
            subtitle="Segment load before and after; a point on the diagonal is an unchanged lane",
            xlabel="Midday load (pedestrians per segment)",
            ylabel="Load with three lanes closed",
            highlight=closures["segments"])))

    # -- animation ----------------------------------------------------------
    animation = None
    if not args.no_animation:
        print("animation")
        animation = render_animation(
            network, out / "animation" / "day_scenario.mp4",
            seed=int(seeds[0]), n=min(120, args.trips),
        )
        print(f"  {animation if animation else 'skipped'}")

    # -- provenance ---------------------------------------------------------
    run_meta = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "command": " ".join([Path(sys.executable).name, *sys.argv]),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "mesa": mesa.__version__,
        "networkx": nx.__version__,
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "source_extract": attrs.get("source"),
        "network": {
            "junctions": network.graph.number_of_nodes(),
            "segments": network.graph.number_of_edges(),
            "total_length_m": round(total_m, 1),
            "gates": meta["n_gates"],
            "core_area_ha": attrs.get("core_area_ha"),
            "core_segments": attrs.get("core_segments"),
            "core_length_m": attrs.get("core_length_m"),
            "buildings": attrs.get("buildings"),
            "pois_snapped": attrs.get("pois_snapped"),
        },
        "lighting": lighting_prior_stats(network),
        "demand": {
            "model": "distance-decayed gravity, origins = core buildings, "
                     "destinations = POI attraction weights, decay 350 m",
            "n_trips": len(gravity),
            "od_seed": OD_SEED,
            "median_euclid_m": float(trips_frame["euclid_m"].median()),
            "p90_euclid_m": float(trips_frame["euclid_m"].quantile(0.9)),
        },
        "runs": {
            "seeds": list(seeds),
            "walk_speed_m_per_min": DEFAULT_WALK_SPEED_M_PER_MIN,
            "step_seconds": 60.0,
            "scenario_seconds": {k: round(results[k]["seconds"], 2) for k in SCENARIO_ORDER},
        },
        "profiles": {
            name: {
                "w_unlit": p.prefs.w_unlit,
                "w_crowding": p.prefs.w_crowding,
                "step_penalty_m": p.prefs.step_penalty_m,
                "speed_m_per_min": p.prefs.speed_m_per_min or DEFAULT_WALK_SPEED_M_PER_MIN,
                "source": p.prefs.source,
                "rationale": p.rationale,
            }
            for name, p in PROFILES.items()
        },
        "profile_shares": SHARES,
        "scenarios": {
            key: {
                "question": SCENARIOS[key].question,
                "lighting": SCENARIOS[key].lighting,
                "crowding": SCENARIOS[key].crowding,
                "shares": SCENARIOS[key].shares_key,
            }
            for key in SCENARIO_ORDER
        },
        "closures": {
            "segments": [list(e) for e in closures["segments"]],
            "trapped_junctions": closures["trapped"],
            "buildings_cut_off": closures["buildings_cut_off"],
        },
        "sweep": {"w_unlit": list(UNLIT_SWEEP), "seeds": args.sweep_seeds},
        "figures": [Path(f).name for f in figures],
        "animation": animation.name if animation else None,
        "assumptions": attrs.get("assumptions"),
    }
    (out / "run.json").write_text(
        json.dumps(run_meta, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    write_readme(out, run_meta, scenario_table, sweep)

    print(f"\ndone in {out}")
    print(scenario_table[[
        "scenario", "mean_travel_min", "share_unlit", "arrived", "stranded",
        "detour_median",
    ]].to_string(index=False))
    return 0


def _md_table(frame: pd.DataFrame, floatfmt: str = ".2f") -> str:
    """Minimal markdown table, so the run folder needs no extra dependency."""
    if frame.empty:
        return "_(empty)_"
    columns = list(frame.columns)
    lines = ["| " + " | ".join(columns) + " |",
             "|" + "|".join("---" for _ in columns) + "|"]
    for row in frame.itertuples(index=False):
        cells = []
        for value in row:
            if isinstance(value, float):
                cells.append(format(value, floatfmt))
            else:
                cells.append(str(value))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def write_readme(out: Path, meta: dict, table: pd.DataFrame, sweep: pd.DataFrame) -> None:
    lines = [
        "# Kapan demonstration run",
        "",
        f"Generated {meta['generated']} · {meta['runs']['seeds'][0]}–"
        f"{meta['runs']['seeds'][-1]} seeds · {meta['demand']['n_trips']} trips",
        "",
        "Every number in the report comes from this folder. Re-run with:",
        "",
        "```",
        "uv run python scripts/run_demo.py",
        "```",
        "",
        "## What is here",
        "",
        "| File | Contents |",
        "|---|---|",
        "| `run.json` | Full provenance: data source, network stats, weights, seeds |",
        "| `scenario_summary.csv` | One row per scenario, median across seeds |",
        "| `summary_all.csv` | One row per scenario per seed |",
        "| `edges/<scenario>.csv` | Mean pedestrian load per street segment |",
        "| `edges_by_profile/<scenario>.csv` | The same, split by behavioural profile |",
        "| `trips/<scenario>_by_profile.csv` | Time, detour and darkness by profile |",
        "| `sweep_unlit.csv` | Sensitivity of the night result to `w_unlit` |",
        "| `figures/` | Every figure in the report, 300 dpi |",
        "| `animation/` | The day scenario as an MP4 |",
        "",
        "## Scenario medians",
        "",
        _md_table(table[["scenario", "mean_travel_min", "share_unlit", "arrived",
                         "stranded", "detour_median"]]),
        "",
        "## Sensitivity sweep",
        "",
        _md_table(sweep, floatfmt=".3f"),
        "",
        "## Read this before quoting a number",
        "",
        "The behavioural weights are **expert-elicited priors, not estimates**.",
        "They are labelled `prior:*` in `run.json` and nothing here is a",
        "calibrated model. The demonstration shows the *mechanism*; the vignette",
        "survey replaces the weights.",
        "",
        "Lighting is a prior too: OSM carries no `lit` tags in Kapan. Two priors",
        "are carried and the night result is reported under both.",
    ]
    (out / "README.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())

