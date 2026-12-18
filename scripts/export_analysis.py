"""Export a tidy, reproducible analysis dataset from the Mesa model.

Runs the published baseline (gravity demand with core origins, a scenario's
profile mix, matched seeds across scenarios) and writes raw per-seed tables
beside processed aggregates and a manifest:

    outputs/analysis/<experiment-id>/
        raw/trips.csv             one row per pedestrian per run
        raw/timeseries.csv        the DataCollector frame per run
        raw/edges_by_seed.csv     per-segment counts, exposure and metadata
        raw/trajectories.csv      per-tick positions (only with --trajectories)
        processed/experiment_summary.csv   one row per run
        processed/edges_mean.csv           per-segment mean/sd across seeds
        processed/street_attributes.csv    geometry ends + network centrality
        manifest.json             provenance, CRS, units, evidence classes

Everything here is simulated or derived from the documented priors - no
table is observed pedestrian data. The R pipeline in analysis/ reads this
folder; it never runs inside the deployed website.

Usage::

    uv run python scripts/export_analysis.py --seeds 8 --trips 300 \\
        --scenarios midday,evening
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if SRC.is_dir() and str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from kapan_abm import provenance  # noqa: E402
from kapan_abm.demand import gravity_trips, load_node_table  # noqa: E402
from kapan_abm.model import KapanModel  # noqa: E402
from kapan_abm.network import attach_node_table, load_from_csv  # noqa: E402
from kapan_abm.scenarios import SCENARIOS, apply_scenario  # noqa: E402

DATA = REPO_ROOT / "data" / "processed"
EDGE_CSV = DATA / "kapan_block.csv"
NODE_CSV = DATA / "kapan_nodes.csv"
OUT_ROOT = REPO_ROOT / "outputs" / "analysis"

#: The fixed demand seed used everywhere (website/server.py, run_demo.py):
#: the same people are drawn for the same scenario in every run.
OD_SEED = 20261208

#: Web-API scenario keys mapped to the model's published scenarios.
SCENARIO_ALIASES = {"midday": "day", "evening": "night_spine"}


def fresh_network():
    network = load_from_csv(EDGE_CSV)
    attach_node_table(network, NODE_CSV)
    return network


def street_attributes(nodes: pd.DataFrame) -> pd.DataFrame:
    """Per-segment metadata plus node centrality averaged over both ends.

    Centrality is computed once on the physical network (shortest by walked
    length): betweenness says which lanes lie on many shortest paths,
    closeness how near everything is, degree how connected the ends are.
    These describe the street, not the walkers - they are joined to the
    movement tables by (u, v) in R.
    """
    network = fresh_network()
    graph = network.graph
    betweenness = nx.betweenness_centrality(graph, weight="length_m", normalized=True)
    closeness = nx.closeness_centrality(graph, distance="length_m")
    degree = dict(graph.degree())
    pos = network.positions

    rows = []
    for u, v, data in graph.edges(data=True):
        # Same unordered key convention as the edge tables, so (u, v) joins.
        u, v = (u, v) if u <= v else (v, u)
        a, b = pos.get(u), pos.get(v)
        # The lane's real polyline as WKT (UTM metres) so R/sf draws the
        # street as mapped, not a straight chord between its ends.
        geom = data.get("geometry")
        if geom:
            pts = [(round(float(x), 2), round(float(y), 2)) for x, y in geom]
        else:
            pts = [a, b]
        wkt = "LINESTRING (" + ", ".join(f"{x} {y}" for x, y in pts) + ")"
        rows.append({
            "u": u, "v": v,
            "length_m": float(data.get("length_m", 0.0)),
            "width_m": float(data.get("width_m", 6.0)),
            "width_source": data.get("width_source", ""),
            "kind": data.get("kind", "street"),
            "name": data.get("name", ""),
            "lit": bool(data.get("lit", True)),
            "steps": bool(data.get("steps", False)),
            "core": bool(data.get("core", False)),
            "betweenness": (betweenness.get(u, 0.0) + betweenness.get(v, 0.0)) / 2,
            "closeness": (closeness.get(u, 0.0) + closeness.get(v, 0.0)) / 2,
            "degree_mean": (degree.get(u, 0) + degree.get(v, 0)) / 2,
            "u_x": None if a is None else round(float(a[0]), 2),
            "u_y": None if a is None else round(float(a[1]), 2),
            "v_x": None if b is None else round(float(b[0]), 2),
            "v_y": None if b is None else round(float(b[1]), 2),
            "geometry_wkt": wkt,
        })
    return pd.DataFrame(rows)


def run_scenario(key: str, seeds: list[int], trips: list[tuple[str, str]],
                 trajectory_stride: int) -> dict[str, list[pd.DataFrame]]:
    model_key = SCENARIO_ALIASES.get(key, key)
    if model_key not in SCENARIOS:
        raise SystemExit(f"Unknown scenario {key!r}. Known: {', '.join(SCENARIOS)}")
    scenario = SCENARIOS[model_key]
    out: dict[str, list[pd.DataFrame]] = {"trips": [], "timeseries": [], "edges": [],
                                           "trajectories": [], "headings": []}
    for seed in seeds:
        # A fresh network per seed: the model mutates edge attributes
        # (lighting, crowding, closures) during a run and seeds must not
        # inherit each other's state.
        network = fresh_network()
        apply_scenario(network, scenario)
        # Only the first run of the first scenario keeps trajectories: the
        # table repeats every sampled agent every tick and is opt-in.
        record = trajectory_stride > 0 and seed == seeds[0] and not out["trajectories"]
        model = KapanModel(
            network=network, trips=trips, profile_mix=scenario.mix(),
            rng=seed, record_trajectories=record,
            trajectory_stride=max(1, trajectory_stride),
        )
        model.run_until_clear(max_steps=720)
        run_id = f"{key}-seed{seed}"
        summary = model.summary() | {"run_id": run_id, "scenario_id": key, "seed": seed}
        out["trips"].append(
            model.trip_table().assign(run_id=run_id, scenario_id=key, seed=seed))
        out["timeseries"].append(
            model.timeseries().assign(run_id=run_id, scenario_id=key, seed=seed))
        out["edges"].append(
            model.edge_counts().assign(run_id=run_id, scenario_id=key, seed=seed,
                                       run_minutes=round(model.clock_min, 3)))
        out["headings"].append(
            model.heading_stats().assign(run_id=run_id, scenario_id=key, seed=seed))
        if record:
            out["trajectories"].append(
                model.trajectory_table().assign(run_id=run_id, scenario_id=key, seed=seed))
        out.setdefault("summary", []).append(summary)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seeds", type=int, default=8, help="matched seeds per scenario (default 8)")
    parser.add_argument("--trips", type=int, default=300, help="pedestrian trips per run (default 300)")
    parser.add_argument("--scenarios", default="midday,evening",
                        help="comma-separated scenario keys (default midday,evening)")
    parser.add_argument("--trajectories", type=int, default=0, metavar="STRIDE",
                        help="log every STRIDE-th agent per tick for the first run (0 = off)")
    parser.add_argument("--out-dir", type=Path, default=OUT_ROOT)
    parser.add_argument("--experiment-id", default=None)
    args = parser.parse_args(argv)

    exp_id = args.experiment_id or datetime.now().strftime("%Y%m%d-%H%M%S") + "_analysis"
    out = args.out_dir / exp_id
    for sub in ("raw", "processed"):
        (out / sub).mkdir(parents=True, exist_ok=True)

    scenarios = [s.strip() for s in args.scenarios.split(",") if s.strip()]
    seeds = list(range(args.seeds))
    nodes = load_node_table(NODE_CSV)
    trips = gravity_trips(
        nodes, np.random.default_rng(OD_SEED), args.trips,
        origin_mask=nodes["core"].astype(bool).to_numpy(),
    )

    frames = {"trips": [], "timeseries": [], "edges": [], "trajectories": [],
              "headings": [], "summary": []}
    for key in scenarios:
        result = run_scenario(key, seeds, trips, args.trajectories)
        for name in frames:
            frames[name].extend(result.get(name, []))
        print(f"  {key}: {len(seeds)} seeds done")

    written = []
    def write(name: str, frame: pd.DataFrame) -> None:
        if frame.empty:
            return
        path = out / name
        frame.to_csv(path, index=False)
        written.append(name)

    write("raw/trips.csv", pd.concat(frames["trips"], ignore_index=True))
    write("raw/timeseries.csv", pd.concat(frames["timeseries"], ignore_index=True))
    write("raw/edges_by_seed.csv", pd.concat(frames["edges"], ignore_index=True))
    if frames["trajectories"]:
        write("raw/trajectories.csv", pd.concat(frames["trajectories"], ignore_index=True))

    summary = pd.DataFrame(frames["summary"])
    write("processed/experiment_summary.csv", summary)

    # Per-segment mean across seeds; a segment unused by a seed contributes a
    # zero (the ensemble module's rule) so the mean is not biased upward.
    edges = pd.concat(frames["edges"], ignore_index=True)
    n_seeds = len(seeds)
    grouped = edges.groupby(["scenario_id", "u", "v"], as_index=False).agg(
        mean_count=("count", "mean"),
        sd_count=("count", "std"),
        min_count=("count", "min"),
        max_count=("count", "max"),
        n_seeds_with_traversal=("count", lambda c: int((c > 0).sum())),
        mean_pedestrian_minutes=("pedestrian_minutes", "mean"),
        mean_density_per_m2=("mean_density_per_m2", "mean"),
        peak_pedestrians=("peak_pedestrians", "max"),
        length_m=("length_m", "first"),
        width_m=("width_m", "first"),
        width_source=("width_source", "first"),
        kind=("kind", "first"),
        lit=("lit", "first"),
        core=("core", "first"),
    )
    grouped["sd_count"] = grouped["sd_count"].fillna(0.0)
    grouped["n_runs"] = n_seeds
    # A pedestrian entry is one walker crossing the lane: entries per metre
    # of lane per minute of run time is a flow rate comparable across lanes.
    mean_run_minutes = float(edges.groupby("run_id")["run_minutes"].first().mean())
    grouped["mean_flow_per_m_per_min"] = (
        grouped["mean_count"] / grouped["length_m"].clip(lower=1e-9) / max(mean_run_minutes, 1e-9)
    )
    write("processed/edges_mean.csv", grouped)

    attrs = street_attributes(nodes)
    write("processed/street_attributes.csv", attrs)

    # The four walking criteria (Wozniak & Dziecielski 2023, Journal of
    # Simulation 17(4)): incoherence (heading SD), coverage (share of the
    # network walked), completion (share arriving, and within 30 min) and
    # pace (mean speed). One row per run; the R pipeline averages by scenario.
    heads = pd.concat(frames["headings"], ignore_index=True) if frames["headings"] else pd.DataFrame()
    trips_all = pd.concat(frames["trips"], ignore_index=True)
    criteria = []
    for run_id, group in trips_all.groupby("run_id"):
        head = heads[heads["run_id"] == run_id] if not heads.empty else heads
        edges_run = edges[edges["run_id"] == run_id]
        times = group["travel_min"].dropna()
        criteria.append({
            "run_id": run_id,
            "scenario_id": group["scenario_id"].iloc[0],
            "seed": int(group["seed"].iloc[0]),
            "n_walkers": int(len(group)),
            "incoherence_deg": round(float(head["heading_sd_deg"].mean()), 3) if len(head) else None,
            "coverage_share": round(len(edges_run) / max(len(attrs), 1), 4),
            "completion_share": round(float(group["arrived"].mean()), 4),
            "completion_within_30min": round(float((times <= 30).mean()), 4) if len(times) else 0.0,
            "pace_m_per_min": round(float(
                (group["travelled_m"] / group["travel_min"].clip(lower=1e-9)).mean()), 3),
        })
    write("processed/evaluation_criteria.csv", pd.DataFrame(criteria))

    record = provenance.experiment_record(
        experiment_id=exp_id,
        kind="analysis_export",
        scenario=",".join(scenarios),
        seeds=seeds,
        parameters={
            "demand": "gravity, core origins, OD_SEED %d" % OD_SEED,
            "trips_per_run": args.trips,
            "scenario_keys": {k: SCENARIO_ALIASES.get(k, k) for k in scenarios},
            "trajectory_stride": args.trajectories,
            "model_settings": "published baseline (no lane/interaction mechanisms)",
        },
        n_agents=args.trips,
        max_steps=720,
        data_files=[EDGE_CSV, NODE_CSV],
        outputs=written,
    )
    record["coordinate_reference_systems"] = {
        "model_tables": "EPSG:32645 (UTM zone 45N, metres)",
        "viewer_geojson": "EPSG:4326 (WGS84, degrees)",
    }
    record["units"] = {
        "length": "m", "time": "min", "speed": "m/min",
        "density": "persons/m^2", "count": "pedestrian entries",
    }
    record["evidence"] = {
        "tables": "simulated output under documented priors - not observed data",
        "profiles": "expert-derived priors (author-defined)",
        "demand": "synthetic gravity model over mapped buildings",
        "calibration": "none - no parameter is fitted to Kapan field counts",
    }
    (out / "manifest.json").write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    print(f"written: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
