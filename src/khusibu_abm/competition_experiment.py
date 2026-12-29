"""EXPERIMENTAL SYNTHETIC competition comparisons. Excluded from web exports."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .loader import load_inputs
from .model import MarketScenario, simulate
from .synthetic import default_synthetic_dir, is_synthetic_dataset_dir


def compare(a, b, seed, comparison, competition, personas, bonus):
    a = a.set_index("plot_id")
    b = b.set_index("plot_id").reindex(a.index)
    bounds = (0, 75, 150, 250, np.inf)
    rows = []
    for lo, hi in list(zip(bounds[:-1], bounds[1:])) + [(0, np.inf)]:
        mask = (a.distance_m >= lo) & (a.distance_m < hi)
        x, y = a.loc[mask], b.loc[mask]
        paired = x.sold & y.sold
        change = 100 * (y.loc[paired, "price_npr_per_m2"] /
                        x.loc[paired, "price_npr_per_m2"] - 1)
        rows.append(dict(label="SYNTHETIC", comparison=comparison, seed=seed,
            competition=competition, personas=personas, bonus_pct=bonus,
            band="all" if lo == 0 and np.isinf(hi) else f"{lo:g}-{hi:g}",
            plots=len(x), sales_reference=int(x.sold.sum()),
            sales_alternative=int(y.sold.sum()), paired_sales=int(paired.sum()),
            median_change_pct=change.median()))
    return rows


def run(data, site, seeds=range(1000, 1100)):
    rows = []
    for seed in seeds:
        results = {}
        for competition in (False, True):
            for personas in (False, True):
                for bonus in (0, 20):
                    scenario = MarketScenario(*site, bonus=bonus / 100, fade_distance_m=250,
                        listing_rate=.25, price_learning=True, learning_speed=.25,
                        learning_radius_m=150, personas=personas, buyers_compete=competition)
                    results[competition, personas, bonus] = simulate(data, scenario, int(seed))
                rows.extend(compare(results[competition, personas, 0],
                                    results[competition, personas, 20], seed,
                                    "open_space", competition, personas, 20))
        for personas in (False, True):
            for bonus in (0, 20):
                rows.extend(compare(results[False, personas, bonus],
                                    results[True, personas, bonus], seed,
                                    "competition", True, personas, bonus))
    if not rows:
        raise ValueError("at least one seed is required")
    per_seed = pd.DataFrame(rows)
    summary = per_seed.groupby(["label", "comparison", "competition", "personas",
                                "bonus_pct", "band"], sort=False).agg(
        seeds=("seed", "count"), seeds_with_pairs=("median_change_pct", "count"),
        mean_sales_reference=("sales_reference", "mean"),
        mean_sales_alternative=("sales_alternative", "mean"),
        mean_paired_sales=("paired_sales", "mean"),
        median_change_pct=("median_change_pct", "median"),
        p10_change_pct=("median_change_pct", lambda x: x.quantile(.1)),
        p90_change_pct=("median_change_pct", lambda x: x.quantile(.9))).reset_index()
    return per_seed, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run SYNTHETIC buyer competition comparisons.")
    parser.add_argument("--data", type=Path, default=default_synthetic_dir())
    parser.add_argument("--out", type=Path, default=Path("outputs/khusibu_experimental"))
    parser.add_argument("--seeds", type=int, default=100)
    parser.add_argument("--seed-start", type=int, default=1000)
    args = parser.parse_args(argv)
    if args.seeds < 1 or args.seed_start < 0:
        parser.error("seeds must be positive and seed-start non-negative")
    if not is_synthetic_dataset_dir(args.data):
        parser.error("data must have a SYNTHETIC manifest")
    manifest = json.loads((args.data / "manifest.json").read_text(encoding="utf-8"))
    data = load_inputs(args.data)
    per_seed, summary = run(data, manifest["open_space_site_lonlat"],
                            range(args.seed_start, args.seed_start + args.seeds))
    args.out.mkdir(parents=True, exist_ok=True)
    per_seed.to_csv(args.out / "SYNTHETIC_competition_per_seed.csv", index=False)
    summary.to_csv(args.out / "SYNTHETIC_competition_summary.csv", index=False)
    metadata = dict(label="SYNTHETIC", status="EXPERIMENTAL", web_export=False,
        warning="Losing buyers do not retry in the same round, sharply reducing sales.", dataset_seed=manifest["seed"],
        seed_start=args.seed_start, seeds=args.seeds, bonus_pct=[0, 20], fade_m=250,
        listing_rate=.25, price_learning=True, learning_speed=.25, learning_radius_m=150,
        rounds=4, personas=[False, True], competition=[False, True],
        pricing="Highest buyer limit wins. A successful negotiated price is raised to "
                "the second-highest limit if higher, capped by the winner's limit.",
        method="open_space compares 20% to 0%; competition compares on to off at fixed bonus. "
               "Price changes use paired sales and medians of seed medians.")
    (args.out / "SYNTHETIC_competition_metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print("SYNTHETIC competition results saved to", args.out.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
