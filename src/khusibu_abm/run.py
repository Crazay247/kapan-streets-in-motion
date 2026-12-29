"""Run paired SYNTHETIC open-space experiments and summarize price changes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .loader import KhusibuDataset, load_inputs
from .model import MarketScenario, simulate
from .synthetic import default_synthetic_dir, is_synthetic_dataset_dir

LABEL = "SYNTHETIC"


def run_experiment(dataset: KhusibuDataset, site: tuple[float, float], *,
                   seeds=range(1000, 1100), bonus=0.20, fade_distance_m=250.0,
                   rounds=4) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compare prices on plots sold in both scenarios for each seed.

    Summaries describe the distribution of per-seed median percentage
    changes. Unsold plots and plots sold in only one scenario are excluded
    from price changes; counts are included to make selection visible.
    """
    baseline = MarketScenario(*site, bonus=0.0, fade_distance_m=fade_distance_m, rounds=rounds)
    treatment = MarketScenario(*site, bonus=bonus, fade_distance_m=fade_distance_m, rounds=rounds)
    bounds = np.array([0, 0.3, 0.6, 1.0, np.inf]) * fade_distance_m
    rows = []
    for seed in seeds:
        without = simulate(dataset, baseline, int(seed)).set_index("plot_id")
        with_space = simulate(dataset, treatment, int(seed)).set_index("plot_id")
        band_ids = np.searchsorted(bounds[1:-1], without["distance_m"].to_numpy(), side="right")
        for band in range(len(bounds) - 1):
            mask = band_ids == band
            a, b = without.loc[mask], with_space.loc[mask]
            paired = a["sold"] & b["sold"]
            changes = 100 * (b.loc[paired, "price_npr_per_m2"] /
                             a.loc[paired, "price_npr_per_m2"] - 1)
            rows.append({
                "label": LABEL, "seed": int(seed), "distance_from_m": bounds[band],
                "distance_to_m": bounds[band + 1], "plots": len(a),
                "sold_without": int(a["sold"].sum()), "sold_with": int(b["sold"].sum()),
                "paired_sales": int(paired.sum()),
                "median_change_pct": float(changes.median()) if len(changes) else np.nan,
            })
    if not rows:
        raise ValueError("at least one seed is required")
    per_seed = pd.DataFrame(rows)
    summary = []
    for (lo, hi), group in per_seed.groupby(["distance_from_m", "distance_to_m"], sort=True):
        changes = group["median_change_pct"].dropna()
        summary.append({
            "label": LABEL, "distance_from_m": lo, "distance_to_m": hi,
            "seeds": len(group), "seeds_with_pairs": len(changes),
            "paired_sales": int(group["paired_sales"].sum()),
            "mean_sold_without": group["sold_without"].mean(),
            "mean_sold_with": group["sold_with"].mean(),
            "median_change_pct": changes.median(),
            "p10_change_pct": changes.quantile(0.10),
            "p25_change_pct": changes.quantile(0.25),
            "p75_change_pct": changes.quantile(0.75),
            "p90_change_pct": changes.quantile(0.90),
        })
    return per_seed, pd.DataFrame(summary)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run a SYNTHETIC paired land-market experiment.")
    parser.add_argument("--data", type=Path, default=default_synthetic_dir())
    parser.add_argument("--out", type=Path, default=Path("outputs/khusibu_synthetic"))
    parser.add_argument("--seed-start", type=int, default=1000)
    parser.add_argument("--seeds", type=int, default=100)
    parser.add_argument("--bonus", type=float, default=0.20)
    parser.add_argument("--fade-distance", type=float, default=250.0)
    parser.add_argument("--rounds", type=int, default=4)
    args = parser.parse_args(argv)
    if args.seeds < 1:
        parser.error("--seeds must be positive")
    if not is_synthetic_dataset_dir(args.data):
        parser.error("--data must contain a SYNTHETIC manifest")
    manifest = json.loads((args.data / "manifest.json").read_text(encoding="utf-8"))
    site = tuple(manifest["open_space_site_lonlat"])
    data = load_inputs(args.data)
    per_seed, summary = run_experiment(
        data, site, seeds=range(args.seed_start, args.seed_start + args.seeds),
        bonus=args.bonus, fade_distance_m=args.fade_distance, rounds=args.rounds)
    args.out.mkdir(parents=True, exist_ok=True)
    per_seed.to_csv(args.out / "SYNTHETIC_per_seed.csv", index=False)
    summary.to_csv(args.out / "SYNTHETIC_summary.csv", index=False)
    metadata = {
        "label": LABEL, "warning": "Assumed demonstration parameters, not observed Khusibu results.",
        "dataset_seed": manifest["seed"], "seed_start": args.seed_start, "seeds": args.seeds,
        "site_lonlat": site, "bonus": args.bonus, "fade_distance_m": args.fade_distance,
        "rounds": args.rounds,
        "method": "Paired sold plots; percent change in NPR/m2. Summary quantiles across seed medians.",
        "distance_to_m": "inf denotes the unbounded final band",
    }
    (args.out / "SYNTHETIC_metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print("SYNTHETIC experiment: median and spread of paired price changes (%)")
    print(summary.to_string(index=False, float_format=lambda x: f"{x:.2f}"))
    print(f"SYNTHETIC results written to {args.out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
