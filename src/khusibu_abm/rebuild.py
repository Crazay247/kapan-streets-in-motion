"""A8: rebuild every Khusibu output with one command.

Pipeline: price gap (A2) -> GIS features (A3) -> hedonic regression
(A4) -> calibration and sensitivity (A6) -> scenarios (A7) ->
figures (A8). Every output keeps the SYNTHETIC label when the input
dataset is the synthetic demonstration dataset. Nothing here writes
to the input data folder.

Command line::

    python -m khusibu_abm.rebuild --data data/khusibu/synthetic --out outputs/khusibu_rebuild --seeds 100
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pandas as pd

from .calibrate import run_calibration, sensitivity_runs
from .features import build_features
from .gap import build_period_gap, build_yearly_gap, pooled_vs_nonpooled_change
from .loader import load_inputs, load_study_config
from .model import MarketScenario
from .scenarios import default_scenarios, run_scenario_pairs
from .synthetic import is_synthetic_dataset_dir
from . import figures as fig


def rebuild_all(
    data_dir: str | Path,
    out_dir: str | Path,
    *,
    seeds: int = 100,
    seed_start: int = 2000,
    calibration_candidates=(0.0, 0.05, 0.10, 0.20, 0.40),
    calibration_parameter: str = "broker_noise_log_sd",
    sensitivity_factors=(0.8, 1.0, 1.25),
    base_year: int | None = None,
) -> dict[str, Any]:
    """Run A2-A8 and write every output under ``out_dir``."""
    data_path = Path(data_dir)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    dataset = load_inputs(data_path)
    config = load_study_config()
    label = "SYNTHETIC" if is_synthetic_dataset_dir(data_path) else "observed"
    synthetic_warning = label == "SYNTHETIC"

    files: list[str] = []

    def record(path: Path) -> Path:
        files.append(str(path.relative_to(out)))
        return path

    # A2 gap outputs.
    gap_dir = out / "gap"
    gap_dir.mkdir(parents=True, exist_ok=True)
    yearly = build_yearly_gap(dataset, config=config, base_year=base_year)
    period = build_period_gap(dataset, config=config, base_year=base_year)
    comparison = pooled_vs_nonpooled_change(period)
    yearly.to_csv(record(gap_dir / "yearly_gap.csv"), index=False)
    period.to_csv(record(gap_dir / "period_gap.csv"), index=False)
    comparison.to_csv(record(gap_dir / "pooled_vs_nonpooled.csv"), index=False)

    # A3 features.
    feats = build_features(dataset)
    feats.to_csv(record(out / "features.csv"), index=False)

    # A4 hedonic (refs/observed come from the same fit).
    from .calibrate import _evidence_inputs

    refs, observed, hedonic = _evidence_inputs(dataset)
    hed_paths = hedonic.to_files(out / "hedonic", label=label)
    for p in hed_paths.values():
        record(p)

    # Site for market scenarios.
    site = (85.3140, 27.7350)
    manifest_path = data_path / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if "open_space_site_lonlat" in manifest:
            site = tuple(float(v) for v in manifest["open_space_site_lonlat"])
    scenario = MarketScenario(float(site[0]), float(site[1]), bonus=0.0)

    # A6 calibration + sensitivity.
    cal = run_calibration(
        dataset, scenario,
        reference_prices=refs, observed_prices=observed,
        parameter=calibration_parameter,
        candidates=tuple(calibration_candidates),
        seed=7,
    )
    sens = sensitivity_runs(
        dataset, scenario,
        reference_prices=refs, observed_prices=observed,
        factors=tuple(sensitivity_factors), seed=7,
    )
    cal_dir = out / "calibration"
    cal_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(cal["candidates"]).to_csv(
        record(cal_dir / "calibration_candidates.csv"), index=False)
    sens.to_csv(record(cal_dir / "sensitivity.csv"), index=False)
    validation = {
        k: (sorted(v) if isinstance(v, set) else v)
        for k, v in cal["validation"].items()
    }
    (cal_dir / "validation.json").write_text(
        json.dumps(validation, indent=2, default=str) + "\n", encoding="utf-8")
    record(cal_dir / "validation.json")

    # A7 scenarios on identical seeds.
    seed_range = range(seed_start, seed_start + int(seeds))
    per_seed, summary = run_scenario_pairs(
        dataset, default_scenarios(site), feats, refs,
        hedonic.coefficients, market_site=site, seeds=seed_range)
    scen_dir = out / "scenarios"
    scen_dir.mkdir(parents=True, exist_ok=True)
    per_seed.to_csv(record(scen_dir / "scenario_per_seed.csv"), index=False)
    summary.to_csv(record(scen_dir / "scenario_summary.csv"), index=False)

    # A8 figures.
    fig_dir = out / "figures"
    n_market = int(yearly["n_market"].sum()) if len(yearly) and "n_market" in yearly else 0
    n_govt = int(yearly["n_govt"].sum()) if len(yearly) and "n_govt" in yearly else 0
    record(fig.fig_price_over_time(
        yearly, fig_dir / "price_over_time.png", label=label,
        source_note=f"Source: gap yearly_gap.csv (market n={n_market}, government n={n_govt})"))
    record(fig.fig_price_gap_map(
        dataset, fig_dir / "price_gap_map.png", label=label,
        source_note=f"Source: plots, assessed rates, recorded sales (plots n={len(dataset.plots)})"))
    tx = dataset.transactions
    river_frame = tx.merge(feats, on="plot_id", how="inner", suffixes=("", "_feat"))
    if "price_type" in river_frame:
        river_frame = river_frame[river_frame["price_type"] == "recorded_sale"]
    record(fig.fig_price_vs_river(
        river_frame, fig_dir / "price_vs_river.png", label=label,
        source_note=f"Source: features + recorded sales (n={len(river_frame)})"))
    record(fig.fig_coefficient_plot(
        hedonic.coefficients, fig_dir / "coefficients.png", label=label,
        source_note=f"Source: hedonic fit (n={hedonic.metrics['n']})"))
    record(fig.fig_predicted_vs_observed(
        hedonic.predictions, fig_dir / "predicted_vs_observed.png", label=label,
        source_note=f"Source: hedonic fit (n={hedonic.metrics['n']})"))
    record(fig.fig_scenario_ranges(
        summary, fig_dir / "scenario_ranges.png", label=label,
        source_note=f"Source: scenario_summary.csv (seeds={int(seeds)})"))

    metadata: dict[str, Any] = {
        "label": label,
        "warning": (
            "SYNTHETIC demonstration outputs. Do not report as Khusibu findings."
            if synthetic_warning
            else "Check provenance in data/khusibu/README.md before use as findings."
        ),
        "data_dir": str(data_path),
        "seeds": int(seeds),
        "seed_start": int(seed_start),
        "seed_list": [int(s) for s in seed_range],
        "pooling_start_year": config.pooling_start_year,
        "pooling_end_year": config.pooling_end_year,
        "hedonic": {
            "model_type": hedonic.metrics.get("model_type"),
            "n": hedonic.metrics.get("n"),
            "r2": hedonic.metrics.get("r2"),
            "cv_rmse_log": hedonic.metrics.get("cv_rmse_log"),
            "cv_baseline_rmse_log": hedonic.metrics.get("cv_baseline_rmse_log"),
            "data_hash": hedonic.metrics.get("data_hash"),
        },
        "calibration_chosen_value": cal["chosen_value"],
        "scenarios": [s.name for s in default_scenarios(site)],
        "files": sorted(files),
    }
    (out / "metadata.json").write_text(
        json.dumps(metadata, indent=2, default=str) + "\n", encoding="utf-8")
    return metadata


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rebuild all Khusibu outputs (A2-A8) with one command.")
    parser.add_argument("--data", type=Path, default=Path("data/khusibu/synthetic"))
    parser.add_argument("--out", type=Path, default=Path("outputs/khusibu_rebuild"))
    parser.add_argument("--seeds", type=int, default=100,
                        help="scenario seeds per pair (default 100)")
    parser.add_argument("--seed-start", type=int, default=2000)
    args = parser.parse_args(argv)
    if args.seeds < 1:
        parser.error("--seeds must be positive")
    meta = rebuild_all(args.data, args.out, seeds=args.seeds, seed_start=args.seed_start)
    print(f"{meta['label']} rebuild written to {args.out.resolve()} "
          f"({len(meta['files'])} files, seeds={meta['seeds']})")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
