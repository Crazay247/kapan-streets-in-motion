"""How many seeds are enough? Running statistics over an ensemble.

A single run is an anecdote (README rule 1), but "40 seeds" is not a
justification by itself either. This script runs one ensemble and then
watches the estimators as seeds are added one at a time:

* running mean, median, p10/p90 per metric;
* the 95 % confidence half-width of the mean (normal approximation,
  ``1.96 * s / sqrt(n)``);
* the first ``n`` after which the relative half-width stays within a
  tolerance - a documented stopping heuristic, **not** a convergence
  proof (the series is not assumed independent of the scenario, and the
  normal approximation is weak for heavy-tailed metrics; the p10-p90
  range is reported beside it for that reason).

No model run is repeated: the ensemble is simulated once and the
statistics are cumulative over its per-seed rows, in seed order.

Usage::

    uv run python scripts/seed_convergence.py --scenario day --seeds 40 \
        --trips 1200 --out-dir outputs/convergence/day
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "src"))

from kapan_abm.demand import load_node_table  # noqa: E402
from kapan_abm.ensemble import run_ensemble  # noqa: E402
from kapan_abm.network import load_from_csv  # noqa: E402
from kapan_abm.scenarios import SCENARIOS, apply_scenario  # noqa: E402
from sensitivity import paired_trips  # noqa: E402

METRICS = ("mean_travel_min", "share_unlit", "arrived", "stranded")


def running_stats(values) -> pd.DataFrame:
    """Cumulative estimators after each added seed.

    The CI half-width is the textbook normal-approximation form
    ``1.96 * s / sqrt(n)`` with the sample standard deviation (ddof=1); it
    is undefined for n = 1 and reported as an empty value there.
    """
    rows = []
    for n in range(1, len(values) + 1):
        v = np.asarray(values[:n], dtype=float)
        half = None
        if n >= 2:
            half = 1.96 * float(v.std(ddof=1)) / math.sqrt(n)
        rows.append({
            "n": n,
            "mean": round(float(v.mean()), 6),
            "median": round(float(np.median(v)), 6),
            "p10": round(float(np.percentile(v, 10)), 6),
            "p90": round(float(np.percentile(v, 90)), 6),
            "ci95_halfwidth": None if half is None else round(half, 6),
        })
    return pd.DataFrame(rows)


def seeds_for_precision(stats: pd.DataFrame, tolerance: float = 0.05) -> int | None:
    """First n after which the relative half-width stays within tolerance.

    Relative half-width = half-width / max(|median|, |mean|, 1e-12). Returns
    the smallest n such that every row from n onward is within tolerance, or
    None when the ensemble never gets there. A heuristic for planning, not
    evidence of stationarity.
    """
    if not 0 < tolerance < 1:
        raise ValueError(f"tolerance must be in (0, 1), got {tolerance}.")
    first_ok: int | None = None
    for row in stats.itertuples(index=False):
        half = row.ci95_halfwidth
        if pd.isna(half):  # n = 1: no variance estimate yet
            first_ok = None
            continue
        denom = max(abs(row.median), abs(row.mean), 1e-12)
        if half / denom > tolerance:
            first_ok = None
        elif first_ok is None:
            first_ok = int(row.n)
    return first_ok


def write_convergence_svg(stats: pd.DataFrame, *, metric: str, path: Path) -> None:
    """Running mean with its 95 % CI band and the p10-p90 range, as SVG."""
    width, height, pad = 640, 300, 42
    xs = stats["n"].to_numpy(dtype=float)
    x_max = max(xs.max(), 1.0)

    values = stats[["mean", "p10", "p90"]].to_numpy(dtype=float)
    lo, hi = float(values.min()), float(values.max())
    span = max(hi - lo, 1e-9)

    def sx(n: float) -> float:
        return pad + (n - 1) / max(x_max - 1, 1) * (width - 2 * pad)

    def sy(v: float) -> float:
        return height - pad - (v - lo) / span * (height - 2 * pad)

    band = [(sx(n), sy(m + h)) for n, m, h in
            zip(xs, stats["mean"], stats["ci95_halfwidth"].fillna(0))
            if not math.isnan(h)]
    band += [(sx(n), sy(m - h)) for n, m, h in
             reversed(list(zip(xs, stats["mean"], stats["ci95_halfwidth"].fillna(0))))
             if not math.isnan(h)]
    mean_line = " ".join(f"{sx(n):.1f},{sy(m):.1f}" for n, m in zip(xs, stats["mean"]))
    p10_line = " ".join(f"{sx(n):.1f},{sy(v):.1f}" for n, v in zip(xs, stats["p10"]))
    p90_line = " ".join(f"{sx(n):.1f},{sy(v):.1f}" for n, v in zip(xs, stats["p90"]))
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="sans-serif">',
        f'<rect width="{width}" height="{height}" fill="#fffdf8"/>',
        f'<text x="{pad}" y="22" font-size="13" font-weight="bold">Seed convergence - {metric}</text>',
        f'<polygon points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in band)}" fill="#1b1712" opacity="0.10"/>',
        f'<polyline points="{p10_line}" fill="none" stroke="#b3402a" stroke-width="1" stroke-dasharray="4 3"/>',
        f'<polyline points="{p90_line}" fill="none" stroke="#b3402a" stroke-width="1" stroke-dasharray="4 3"/>',
        f'<polyline points="{mean_line}" fill="none" stroke="#1b1712" stroke-width="2"/>',
        f'<text x="{pad}" y="{height - 12}" font-size="11" fill="#5b564c">seeds 1-{int(x_max)} '
        f'| black: running mean with 95 % CI band | dashed: p10-p90 | min {lo:.4g}, max {hi:.4g}</text>',
        "</svg>",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed convergence of ensemble estimators.")
    parser.add_argument("--network", type=Path, default=REPO_ROOT / "data/processed/kapan_block.csv")
    parser.add_argument("--nodes", type=Path, default=REPO_ROOT / "data/processed/kapan_nodes.csv")
    parser.add_argument("--scenario", default="day", choices=sorted(SCENARIOS))
    parser.add_argument("--seeds", type=int, default=40)
    parser.add_argument("--seed-start", type=int, default=0)
    parser.add_argument("--trips", type=int, default=1200)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--tolerance", type=float, default=0.05,
                        help="relative CI half-width treated as precise enough (default 5 %)")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    network = load_from_csv(args.network)
    scenario = SCENARIOS[args.scenario]
    apply_scenario(network, scenario)
    trips = paired_trips(load_node_table(args.nodes), args.trips)
    seeds = list(range(args.seed_start, args.seed_start + args.seeds))
    result = run_ensemble(
        seeds=seeds, network=network, trips=trips,
        profile_mix=scenario.mix(), n_workers=args.workers,
        keep_trips=False, keep_timeseries=False,
    )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    summary = result["summary"].sort_values("seed").reset_index(drop=True)
    summary.to_csv(args.out_dir / "seeds.csv", index=False)
    report: dict[str, dict] = {}
    for metric in METRICS:
        if metric not in summary.columns:
            continue
        stats = running_stats(summary[metric].tolist())
        stats.to_csv(args.out_dir / f"running_{metric}.csv", index=False)
        needed = seeds_for_precision(stats, tolerance=args.tolerance)
        report[metric] = {
            "final_mean": float(stats["mean"].iloc[-1]),
            "final_median": float(stats["median"].iloc[-1]),
            "final_p10": float(stats["p10"].iloc[-1]),
            "final_p90": float(stats["p90"].iloc[-1]),
            "final_ci95_halfwidth": None if pd.isna(stats["ci95_halfwidth"].iloc[-1])
            else float(stats["ci95_halfwidth"].iloc[-1]),
            "seeds_for_precision": needed,
        }
    write_convergence_svg(
        running_stats(summary["mean_travel_min"].tolist()),
        metric="mean_travel_min",
        path=args.out_dir / "convergence.svg",
    )
    (args.out_dir / "convergence.json").write_text(json.dumps({
        "label": "demonstration results - expert priors, synthetic demand",
        "scenario": args.scenario,
        "seeds": seeds,
        "trips_per_seed": len(trips),
        "tolerance": args.tolerance,
        "metrics": report,
    }, indent=2), encoding="utf-8")

    for metric, row in report.items():
        half = row["final_ci95_halfwidth"]
        print(
            f"{metric}: median {row['final_median']:g} (p10 {row['final_p10']:g} - "
            f"p90 {row['final_p90']:g}), CI half-width "
            f"{'n/a' if half is None else format(half, '.4g')}, seeds for "
            f"{args.tolerance:.0%}: {row['seeds_for_precision']}"
        )
    print(f"wrote {args.out_dir}/seeds.csv, running_*.csv, convergence.json, convergence.svg")
    return 0


if __name__ == "__main__":
    sys.exit(main())
