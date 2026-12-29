"""Paired SYNTHETIC experiments for listing rates and local price learning."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .loader import load_inputs
from .model import MarketScenario, simulate
from .synthetic import default_synthetic_dir, is_synthetic_dataset_dir


def compare(reference, alternative, seed, listing_rate, bonus, learning, comparison):
    """Compare matched sales and count all sales in each fixed distance band."""
    a = reference.set_index("plot_id")
    b = alternative.set_index("plot_id").reindex(a.index)
    rows = []
    bounds = (0, 75, 150, 250, np.inf)
    for lo, hi in list(zip(bounds[:-1], bounds[1:])) + [(0, np.inf)]:
        mask = (a.distance_m >= lo) & (a.distance_m < hi)
        x, y = a.loc[mask], b.loc[mask]
        paired = x.sold & y.sold
        changes = 100 * (y.loc[paired, "price_npr_per_m2"] /
                         x.loc[paired, "price_npr_per_m2"] - 1)
        band = "all" if lo == 0 and np.isinf(hi) else f"{lo:g}-{hi:g}"
        rows.append(dict(label="SYNTHETIC", comparison=comparison, seed=seed,
                         listing_rate=listing_rate, bonus_pct=round(bonus * 100),
                         learning=learning, band=band, plots=len(x),
                         sales_reference=int(x.sold.sum()), sales_alternative=int(y.sold.sum()),
                         paired_sales=int(paired.sum()), median_change_pct=changes.median()))
    return rows


def run(data, site, seeds=range(1000, 1100), speed=0.25, radius=150.0):
    rows = []
    for seed in seeds:
        for rate in (0.10, 0.25, 1.0):
            results = {}
            for learning in (False, True):
                for bonus in (0.0, 0.20):
                    scenario = MarketScenario(*site, bonus=bonus, fade_distance_m=250,
                        price_learning=learning, learning_speed=speed,
                        learning_radius_m=radius, listing_rate=rate)
                    results[learning, bonus] = simulate(data, scenario, int(seed))
                rows.extend(compare(results[learning, 0.0], results[learning, 0.20],
                                    seed, rate, 0.20, learning, "open_space"))
            for bonus in (0.0, 0.20):
                rows.extend(compare(results[False, bonus], results[True, bonus],
                                    seed, rate, bonus, True, "learning"))
    if not rows:
        raise ValueError("at least one seed is required")
    per_seed = pd.DataFrame(rows)
    summary = per_seed.groupby(["label", "comparison", "listing_rate", "bonus_pct",
                                "learning", "band"], sort=False).agg(
        seeds=("seed", "count"), seeds_with_pairs=("median_change_pct", "count"),
        mean_sales_reference=("sales_reference", "mean"),
        mean_sales_alternative=("sales_alternative", "mean"),
        mean_paired_sales=("paired_sales", "mean"),
        median_change_pct=("median_change_pct", "median"),
        p10_change_pct=("median_change_pct", lambda x: x.quantile(.1)),
        p90_change_pct=("median_change_pct", lambda x: x.quantile(.9))).reset_index()
    return per_seed, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run SYNTHETIC listing and learning comparisons.")
    parser.add_argument("--data", type=Path, default=default_synthetic_dir())
    parser.add_argument("--out", type=Path, default=Path("outputs/khusibu_synthetic"))
    parser.add_argument("--seed-start", type=int, default=1000)
    parser.add_argument("--seeds", type=int, default=100)
    parser.add_argument("--learning-speed", type=float, default=0.25)
    parser.add_argument("--learning-radius", type=float, default=150)
    args = parser.parse_args(argv)
    if args.seeds < 1 or args.seed_start < 0:
        parser.error("seeds must be positive and seed-start non-negative")
    if not is_synthetic_dataset_dir(args.data):
        parser.error("data must have a SYNTHETIC manifest")
    manifest = json.loads((args.data / "manifest.json").read_text(encoding="utf-8"))
    data = load_inputs(args.data)
    per_seed, summary = run(data, manifest["open_space_site_lonlat"],
                            range(args.seed_start, args.seed_start + args.seeds),
                            args.learning_speed, args.learning_radius)
    args.out.mkdir(parents=True, exist_ok=True)
    per_seed.to_csv(args.out / "SYNTHETIC_learning_per_seed.csv", index=False)
    summary.to_csv(args.out / "SYNTHETIC_learning_summary.csv", index=False)
    metadata = dict(label="SYNTHETIC", seed_start=args.seed_start, seeds=args.seeds,
        dataset_seed=manifest["seed"], site_lonlat=manifest["open_space_site_lonlat"],
        bonus_pct=[0, 20], fade_m=250, listing_rates=[0.1, 0.25, 1.0], rounds=4,
        learning_speed=args.learning_speed, learning_radius_m=args.learning_radius,
        method="Paired sold plots; median of seed medians. open_space compares 20% to 0%; "
               "learning compares on to off at fixed bonus. Sales are mean counts per run.")
    (args.out / "SYNTHETIC_learning_metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print("SYNTHETIC results saved to", args.out.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
