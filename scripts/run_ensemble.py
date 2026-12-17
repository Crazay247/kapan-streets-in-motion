"""Ensemble runner with interval reporting - never report a single run.

Runs the model over an explicit seed list for one scenario and writes, per
headline metric, the median with p10/p90/min/max across seeds, so every
number quoted from the demonstration carries its Monte-Carlo spread.

Usage::

    uv run python scripts/run_ensemble.py --scenario night_spine --seeds 40 \
        --trips 1200 --out-dir outputs/ensemble/<stamp>

Outputs are labelled demonstration results (priors, synthetic demand);
with the terrain network CSV they remain the no-terrain baseline when that
file is used, and terrain-on runs when `kapan_block_terrain.csv` is passed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "src"))

from kapan_abm import provenance  # noqa: E402
from kapan_abm.demand import load_node_table  # noqa: E402
from kapan_abm.ensemble import run_ensemble  # noqa: E402
from kapan_abm.network import load_from_csv  # noqa: E402
from kapan_abm.scenarios import SCENARIOS, apply_scenario  # noqa: E402
from sensitivity import paired_trips  # noqa: E402


def summarize_intervals(summary: pd.DataFrame) -> dict:
    """Median/p10/p90/min/max per numeric column (linear interpolation)."""
    intervals: dict[str, dict] = {}
    for column in summary.columns:
        values = pd.to_numeric(summary[column], errors="coerce").dropna().to_numpy(dtype=float)
        if len(values) == 0:
            continue
        intervals[column] = {
            "median": round(float(np.median(values)), 6),
            "p10": round(float(np.percentile(values, 10)), 6),
            "p90": round(float(np.percentile(values, 90)), 6),
            "min": round(float(values.min()), 6),
            "max": round(float(values.max()), 6),
            "n_seeds": int(len(values)),
        }
    return intervals


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ensemble run with interval reporting.")
    parser.add_argument("--network", type=Path, default=REPO_ROOT / "data/processed/kapan_block.csv")
    parser.add_argument("--nodes", type=Path, default=REPO_ROOT / "data/processed/kapan_nodes.csv")
    parser.add_argument("--scenario", default="day", choices=sorted(SCENARIOS))
    parser.add_argument("--seeds", type=int, default=40)
    parser.add_argument("--seed-start", type=int, default=0)
    parser.add_argument("--trips", type=int, default=1200)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    network = load_from_csv(args.network)
    scenario = SCENARIOS[args.scenario]
    applied = apply_scenario(network, scenario)
    trips = paired_trips(load_node_table(args.nodes), args.trips)
    seeds = list(range(args.seed_start, args.seed_start + args.seeds))

    result = run_ensemble(
        seeds=seeds,
        network=network,
        trips=trips,
        profile_mix=scenario.mix(),
        n_workers=args.workers,
        keep_trips=False,
        keep_timeseries=False,
    )
    intervals = summarize_intervals(result["summary"])

    args.out_dir.mkdir(parents=True, exist_ok=True)
    result["summary"].to_csv(args.out_dir / "summary.csv", index=False)
    result["edges"].to_csv(args.out_dir / "edges.csv", index=False)
    (args.out_dir / "intervals.json").write_text(
        json.dumps({
            "label": "demonstration results - expert priors, synthetic demand",
            "scenario": args.scenario,
            "seeds": seeds,
            "trips_per_seed": len(trips),
            "scenario_applied": applied,
            "intervals": intervals,
        }, indent=2),
        encoding="utf-8",
    )
    provenance.write_experiment_record(args.out_dir, provenance.experiment_record(
        experiment_id=args.out_dir.name,
        kind="ensemble",
        scenario=args.scenario,
        seeds=seeds,
        parameters={
            "trips_per_seed": len(trips),
            "scenario_applied": applied,
            "workers": args.workers,
            "demand": "gravity, origins in the core (OD_SEED fixed)",
        },
        n_agents=len(trips),
        metrics=intervals,
        data_files=[args.network, args.nodes],
        outputs=["summary.csv", "edges.csv", "intervals.json"],
    ))
    for metric in ("mean_travel_min", "share_unlit", "arrived", "stranded"):
        iv = intervals.get(metric)
        if iv:
            print(f"{metric}: median {iv['median']:g} (p10 {iv['p10']:g} - p90 {iv['p90']:g})")
    print(f"wrote {args.out_dir}/summary.csv, edges.csv, intervals.json, experiment.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
