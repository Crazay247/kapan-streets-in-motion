"""Command-line entry point: ``python -m kapan_abm``.

Writes a self-describing run folder under ``outputs/runs/``:

    <timestamp>_<network>_seed<seed>/
        summary.json     headline numbers + the exact parameters used
        trips.csv        one row per pedestrian (route, times, distance)
        edges.csv        per-segment traversal counts
        timeseries.csv   active / arrived / mean travel time per minute

Nothing is written into ``data/`` and nothing is overwritten: each run gets
its own folder, so a figure in the thesis can always be traced to the exact
inputs that produced it.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from kapan_abm import provenance
from kapan_abm.ensemble import run_ensemble
from kapan_abm.model import KapanModel
from kapan_abm.network import build_toy_network, load_from_csv
from kapan_abm.route_choice import RoutePreferences

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_DIR = PACKAGE_ROOT / "outputs" / "runs"


def parse_edge(spec: str) -> tuple[str, str]:
    if "," not in spec:
        raise argparse.ArgumentTypeError(f"Expected 'u,v' but got {spec!r}")
    u, v = (part.strip() for part in spec.split(",", 1))
    return u, v


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m kapan_abm",
        description="Kapan pedestrian ABM - stage 1 prototype.",
    )
    parser.add_argument("--pedestrians", type=int, default=40, help="number of trips (default 40)")
    parser.add_argument("--seed", type=int, default=42, help="RNG seed (default 42)")
    parser.add_argument(
        "--replications",
        type=int,
        default=0,
        help="run this many seeds (seed..seed+N-1) instead of a single run",
    )
    parser.add_argument("--steps", type=int, default=720, help="max ticks before giving up (default 720)")
    parser.add_argument("--csv", type=Path, default=None, help="edge CSV for the real study network")
    parser.add_argument(
        "--close",
        type=parse_edge,
        action="append",
        default=None,
        metavar="U,V",
        help="make segment U-V impassable (repeatable); useful for the earthquake scenario",
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT_DIR, help="output root")
    parser.add_argument("--figure", action="store_true", help="also write a segment-load PNG")
    parser.add_argument(
        "--trajectories",
        action="store_true",
        help="also write per-tick agent positions (trajectories.csv); off by default",
    )
    parser.add_argument(
        "--trajectory-stride",
        type=int,
        default=1,
        metavar="N",
        help="with --trajectories, log every Nth agent (default 1 = all)",
    )
    parser.add_argument("--quiet", action="store_true", help="suppress the printed table")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    network = load_from_csv(args.csv) if args.csv else build_toy_network()
    prefs = RoutePreferences()

    if args.close:
        for u, v in args.close:
            if not network.graph.has_edge(u, v):
                raise SystemExit(f"Cannot close {u!r}-{v!r}: segment not in {network.name}.")
            network.graph[u][v]["passable"] = False

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = args.out / f"{stamp}_{network.name}_seed{args.seed}"
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.replications > 0:
        seeds = range(args.seed, args.seed + args.replications)
        result = run_ensemble(
            seeds=seeds,
            n_pedestrians=args.pedestrians,
            network=network,
            prefs=prefs,
            max_steps=args.steps,
        )
        result["summary"].to_csv(out_dir / "ensemble_summary.csv", index=False)
        result["edges"].to_csv(out_dir / "ensemble_edges.csv", index=False)
        meta = {
            "kind": "ensemble",
            "network": network.name,
            "seeds": list(seeds),
            "n_pedestrians": args.pedestrians,
            "profile": prefs.label,
            "closed_edges": args.close or [],
        }
        (out_dir / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        # Experiment identity beside the numbers: code + data version, the
        # exact configuration, and the per-metric median (the full spread is
        # in ensemble_summary.csv).
        provenance.write_experiment_record(out_dir, provenance.experiment_record(
            experiment_id=out_dir.name,
            kind="ensemble",
            seeds=seeds,
            parameters={
                "network": network.name,
                "n_pedestrians_per_seed": args.pedestrians,
                "profile": prefs.describe(),
                "closed_edges": args.close or [],
            },
            n_agents=args.pedestrians,
            max_steps=args.steps,
            metrics={
                column: float(result["summary"][column].median())
                for column in ("arrived", "stranded", "mean_travel_min", "mean_travelled_m")
                if column in result["summary"]
            },
            data_files=[args.csv] if args.csv else [],
            outputs=["ensemble_summary.csv", "ensemble_edges.csv", "run.json"],
        ))
        if not args.quiet:
            summary = result["summary"]
            print(f"ensemble: {len(summary)} seeds, {args.pedestrians} trips each")
            print(
                summary[["arrived", "stranded", "mean_travel_min", "mean_travelled_m"]]
                .describe()
                .round(2)
                .to_string()
            )
            print(f"\nwritten: {out_dir}")
        return 0

    model = KapanModel(
        network=network,
        n_pedestrians=args.pedestrians,
        prefs=prefs,
        rng=args.seed,
        record_trajectories=args.trajectories,
        trajectory_stride=args.trajectory_stride,
    )
    ticks = model.run_until_clear(max_steps=args.steps)

    model.trip_table().to_csv(out_dir / "trips.csv", index=False)
    model.edge_counts().to_csv(out_dir / "edges.csv", index=False)
    model.timeseries().to_csv(out_dir / "timeseries.csv", index=False)
    written = ["summary.json", "trips.csv", "edges.csv", "timeseries.csv"]
    if args.trajectories:
        model.trajectory_table().to_csv(out_dir / "trajectories.csv", index=False)
        written.append("trajectories.csv")

    summary = model.summary() | {"ticks_used": ticks, "closed_edges": args.close or []}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    provenance.write_experiment_record(out_dir, provenance.experiment_record(
        experiment_id=out_dir.name,
        kind="single",
        seed=args.seed,
        parameters={
            "network": network.name,
            "pedestrians": args.pedestrians,
            "profile": prefs.describe(),
            "closed_edges": args.close or [],
        },
        n_agents=args.pedestrians,
        max_steps=args.steps,
        ticks_used=ticks,
        metrics=summary,
        data_files=[args.csv] if args.csv else [],
        outputs=written,
    ))

    if args.figure:
        from kapan_abm.viz import plot_network_loads

        plot_network_loads(model, out_dir / "segment_loads.png")

    if not args.quiet:
        print(f"network : {network.name} ({len(network.graph)} junctions, "
              f"{network.graph.number_of_edges()} segments, {network.total_length_m():.0f} m)")
        print(f"profile : {prefs.label}  ({prefs.source})")
        for key, value in summary.items():
            print(f"  {key:22} {value}")
        print(f"\ntop segments by traversal count:")
        top = model.edge_counts().head(5)
        print(top[["u", "v", "count", "length_m", "name"]].to_string(index=False))
        print(f"\nwritten: {out_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
