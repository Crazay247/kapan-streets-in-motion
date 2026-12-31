"""A6: calibration on some blocks, validation on held-out blocks.

One market parameter at a time is varied over candidate values on the
calibration blocks. Every candidate result is saved, including
unfavourable ones. The chosen value is then evaluated on held-out
blocks against two baselines: the regression reference prices alone
and a constant median price. Sensitivity runs vary each named
assumption multiplicatively. All outputs from synthetic inputs keep
their SYNTHETIC label.

Command line (SYNTHETIC demonstration data by default)::

    python -m khusibu_abm.calibrate --data data/khusibu/synthetic --out outputs/khusibu_calibration
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import math
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from .loader import KhusibuDataset, Readiness, load_inputs
from .market_config import load_market_config
from .model import MarketScenario, simulate
from .synthetic import is_synthetic_dataset_dir

SENSITIVITY_PARAMETERS = (
    "broker_noise_log_sd",
    "bargain_concession",
    "reservation_median",
)
SENSITIVITY_BOUNDS = {
    "reservation_median": (0.05, 0.99),
    "bargain_concession": (0.05, 0.95),
    "broker_noise_log_sd": (0.0, 2.0),
}


def split_blocks(
    block_ids, *, heldout_fraction: float = 0.25
) -> tuple[set[str], set[str]]:
    """Deterministic calibration/held-out block split (evenly spaced)."""
    blocks = sorted({str(b) for b in block_ids})
    if len(blocks) < 2:
        return set(blocks), set()
    n_held = max(1, int(round(heldout_fraction * len(blocks))))
    n_held = min(n_held, len(blocks) - 1)
    held_idx = {int(i * len(blocks) / n_held) for i in range(n_held)}
    held = {blocks[i] for i in sorted(held_idx)}
    return set(blocks) - held, held


def price_error(
    market_prices: Mapping[str, float], observed_prices: Mapping[str, float]
) -> dict[str, float]:
    """Log and level price errors over plots present in both mappings."""
    keys = sorted(set(market_prices) & set(observed_prices))
    if not keys:
        return {
            "n_common": 0, "mae_log": math.nan, "rmse_log": math.nan,
            "mae_npr_per_m2": math.nan, "rmse_npr_per_m2": math.nan,
        }
    market = np.array([float(market_prices[k]) for k in keys])
    observed = np.array([float(observed_prices[k]) for k in keys])
    log_err = np.log(market / observed)
    level_err = market - observed
    return {
        "n_common": int(len(keys)),
        "mae_log": float(np.mean(np.abs(log_err))),
        "rmse_log": float(np.sqrt(np.mean(log_err ** 2))),
        "mae_npr_per_m2": float(np.mean(np.abs(level_err))),
        "rmse_npr_per_m2": float(np.sqrt(np.mean(level_err ** 2))),
    }


def calibration_candidates(parameter: str, candidates) -> list[dict[str, Any]]:
    return [{"parameter": parameter, "value": float(v)} for v in candidates]


def subset_dataset(dataset: KhusibuDataset, plot_ids) -> KhusibuDataset:
    """A copy of ``dataset`` restricted to ``plot_ids`` (layers shared)."""
    keep = {str(p) for p in plot_ids}
    plots = [p for p in dataset.plots if p.plot_id in keep]
    tx = dataset.transactions[dataset.transactions["plot_id"].astype(str).isin(keep)]
    rates = dataset.assessed_rates[
        dataset.assessed_rates["plot_id"].astype(str).isin(keep)]
    old = dataset.readiness
    readiness = Readiness(
        plots=len(plots),
        khusibu_plots=sum(1 for p in plots if p.khusibu),
        transactions=int(len(tx)),
        khusibu_transactions=int(
            tx["plot_id"].isin({p.plot_id for p in plots if p.khusibu}).sum())
        if len(tx) else 0,
        assessed_rates=int(len(rates)),
        roads=old.roads,
        amenities=old.amenities,
        first_sale_year=old.first_sale_year,
        last_sale_year=old.last_sale_year,
        optional_fields_present=old.optional_fields_present,
        price_index_years=old.price_index_years,
        first_price_index_year=old.first_price_index_year,
        last_price_index_year=old.last_price_index_year,
    )
    return KhusibuDataset(
        source_dir=dataset.source_dir,
        plots=plots,
        transactions=tx.reset_index(drop=True),
        assessed_rates=rates.reset_index(drop=True),
        roads=dataset.roads,
        amenities=dataset.amenities,
        readiness=readiness,
        price_index=dataset.price_index,
    )


def _market_prices(
    dataset: KhusibuDataset,
    scenario: MarketScenario,
    *,
    seed: int,
    preset: str,
    reference_prices: Mapping[str, float],
    market_config=None,
    plot_ids=None,
) -> dict[str, float]:
    data = dataset if plot_ids is None else subset_dataset(dataset, plot_ids)
    refs = {str(k): float(v) for k, v in reference_prices.items()
            if plot_ids is None or str(k) in set(plot_ids)}
    result = simulate(data, scenario, seed, preset=preset,
                      reference_prices=refs, market_config=market_config)
    sold = result[result["sold"]]
    return {str(r.plot_id): float(r.price_npr_per_m2) for r in sold.itertuples()}


def _blocks_of(dataset: KhusibuDataset) -> dict[str, str]:
    return {p.plot_id: str(p.properties.get("block_id", "")) for p in dataset.plots}


def run_calibration(
    dataset: KhusibuDataset,
    scenario: MarketScenario,
    *,
    reference_prices: Mapping[str, float],
    observed_prices: Mapping[str, float],
    parameter: str = "broker_noise_log_sd",
    candidates=(0.0, 0.05, 0.10, 0.20, 0.40),
    seed: int = 7,
    heldout_fraction: float = 0.25,
    preset: str = "evidence",
) -> dict[str, Any]:
    """Calibrate one parameter on calibration blocks; validate held-out."""
    blocks = _blocks_of(dataset)
    cal_blocks, held_blocks = split_blocks(blocks.values(), heldout_fraction=heldout_fraction)
    cal_ids = [pid for pid, b in blocks.items() if b in cal_blocks]
    held_ids = [pid for pid, b in blocks.items() if b in held_blocks]
    base_params = load_market_config(preset=preset)

    rows = []
    for cand in calibration_candidates(parameter, candidates):
        value = float(cand["value"])
        params = dataclasses.replace(base_params, **{parameter: value})
        market = _market_prices(
            dataset, scenario, seed=seed, preset=preset,
            reference_prices=reference_prices, market_config=params,
            plot_ids=cal_ids,
        )
        err = price_error(market, {k: observed_prices[k] for k in cal_ids if k in observed_prices})
        rows.append({
            "parameter": parameter,
            "value": value,
            "n_sold": len(market),
            **err,
            "chosen": False,
        })
    finite = [r for r in rows if math.isfinite(r["rmse_log"])]
    chosen_value = None
    if finite:
        best = min(finite, key=lambda r: (r["rmse_log"], r["value"]))
        chosen_value = float(best["value"])
        best["chosen"] = True

    validation: dict[str, Any] = {
        "n_heldout_plots": len(held_ids),
        "chosen_value": chosen_value,
    }
    if chosen_value is not None and held_ids:
        params = dataclasses.replace(base_params, **{parameter: chosen_value})
        market_held = _market_prices(
            dataset, scenario, seed=seed, preset=preset,
            reference_prices=reference_prices, market_config=params,
            plot_ids=held_ids,
        )
        held_observed = {k: observed_prices[k] for k in held_ids if k in observed_prices}
        cal_observed = [observed_prices[k] for k in cal_ids if k in observed_prices]
        median_price = float(np.median(cal_observed)) if cal_observed else math.nan
        err_market = price_error(market_held, held_observed)
        err_regression = price_error(
            {k: float(reference_prices[k]) for k in held_ids if k in reference_prices},
            held_observed,
        )
        err_median = price_error(
            {k: median_price for k in held_observed}, held_observed)
        validation.update({
            "market_rmse_log": err_market["rmse_log"],
            "market_mae_log": err_market["mae_log"],
            "market_n_common": err_market["n_common"],
            "regression_rmse_log": err_regression["rmse_log"],
            "regression_mae_log": err_regression["mae_log"],
            "median_rmse_log": err_median["rmse_log"],
            "median_mae_log": err_median["mae_log"],
            "calibration_median_price_npr_m2": median_price,
        })
    return {
        "candidates": rows,
        "chosen_value": chosen_value,
        "calibration_blocks": cal_blocks,
        "heldout_blocks": held_blocks,
        "validation": validation,
    }


def sensitivity_runs(
    dataset: KhusibuDataset,
    scenario: MarketScenario,
    *,
    reference_prices: Mapping[str, float],
    observed_prices: Mapping[str, float],
    parameters=SENSITIVITY_PARAMETERS,
    factors=(0.8, 1.0, 1.25),
    seed: int = 7,
    preset: str = "evidence",
) -> pd.DataFrame:
    """Vary each assumption multiplicatively; report error and median price."""
    base_params = load_market_config(preset=preset)
    rows: list[dict[str, Any]] = []
    for parameter in parameters:
        base_value = float(getattr(base_params, parameter))
        lo, hi = SENSITIVITY_BOUNDS.get(parameter, (0.0, math.inf))
        for factor in factors:
            value = min(max(base_value * float(factor), lo), hi)
            params = dataclasses.replace(base_params, **{parameter: value})
            market = _market_prices(
                dataset, scenario, seed=seed, preset=preset,
                reference_prices=reference_prices, market_config=params,
            )
            err = price_error(market, observed_prices)
            rows.append({
                "parameter": parameter,
                "base_value": base_value,
                "factor": float(factor),
                "value": value,
                "n_sold": len(market),
                "median_price_npr_m2": (
                    float(np.median(list(market.values()))) if market else math.nan
                ),
                **err,
            })
    return pd.DataFrame(rows)


def _evidence_inputs(dataset: KhusibuDataset):
    """Hedonic reference prices and recorded-sale observed prices."""
    from .features import build_features
    from .hedonic import fit_hedonic
    from .sunlight import supplied_sun_hours

    feats = build_features(dataset)
    frame = dataset.transactions.merge(feats, on="plot_id", how="inner",
                                       suffixes=("", "_feat"))
    if "sun_hours" not in frame.columns:
        frame["sun_hours"] = frame["plot_id"].map(supplied_sun_hours(dataset))
    result = fit_hedonic(frame, price_type="recorded_sale")
    refs = {
        str(r.plot_id): float(r.predicted_price_per_m2)
        for r in result.predictions.itertuples()
    }
    # Plots without a recorded sale still need a reference price: use the
    # hedonic model on their features via a direct prediction pass.
    missing = [p.plot_id for p in dataset.plots if p.plot_id not in refs]
    if missing:
        coef = result.coefficients.set_index("term")["coef"]
        feat_index = feats.set_index("plot_id")
        for pid in missing:
            if pid not in feat_index.index:
                continue
            row = feat_index.loc[pid]
            total = float(coef.get("const", 0.0))
            total += float(coef.get("road_width_m", 0.0)) * float(row["road_width_m"]) \
                if pd.notna(row["road_width_m"]) else 0.0
            refs[pid] = float(np.exp(total)) if total else math.nan
        # Fallback above only covers the intercept+road part; plots still
        # missing a finite reference are filled with the median reference.
        finite_refs = [v for v in refs.values() if math.isfinite(v)]
        fill = float(np.median(finite_refs)) if finite_refs else math.nan
        for pid in missing:
            if pid not in refs or not math.isfinite(refs.get(pid, math.nan)):
                refs[pid] = fill
    tx = dataset.transactions[dataset.transactions["price_type"] == "recorded_sale"]
    observed = {
        str(k): float(v) for k, v in tx.groupby("plot_id")["price_per_m2"].median().items()
    }
    return refs, observed, result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run A6 calibration and sensitivity.")
    parser.add_argument("--data", type=Path, default=Path("data/khusibu/synthetic"))
    parser.add_argument("--out", type=Path, default=Path("outputs/khusibu_calibration"))
    parser.add_argument("--parameter", default="broker_noise_log_sd")
    parser.add_argument("--candidates", default="0.0,0.05,0.10,0.20,0.40")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)

    dataset = load_inputs(args.data)
    refs, observed, _hed = _evidence_inputs(dataset)

    manifest = json.loads((args.data / "manifest.json").read_text(encoding="utf-8")) \
        if (args.data / "manifest.json").exists() else {}
    site = manifest.get("open_space_site_lonlat", [85.3140, 27.7350])
    scenario = MarketScenario(float(site[0]), float(site[1]), bonus=0.0)
    candidates = tuple(float(v) for v in args.candidates.split(",") if v.strip())
    result = run_calibration(
        dataset, scenario,
        reference_prices=refs, observed_prices=observed,
        parameter=args.parameter, candidates=candidates, seed=args.seed,
    )
    sensitivity = sensitivity_runs(
        dataset, scenario,
        reference_prices=refs, observed_prices=observed, seed=args.seed,
    )
    args.out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(result["candidates"]).to_csv(
        args.out / "calibration_candidates.csv", index=False)
    sensitivity.to_csv(args.out / "sensitivity.csv", index=False)
    label = "SYNTHETIC" if is_synthetic_dataset_dir(args.data) else "observed"
    validation = {
        k: (sorted(v) if isinstance(v, set) else v)
        for k, v in result["validation"].items()
    }
    (args.out / "validation.json").write_text(
        json.dumps(validation, indent=2, default=str) + "\n", encoding="utf-8")
    metadata = {
        "label": label,
        "warning": (
            "SYNTHETIC demonstration outputs. Do not report as Khusibu findings."
            if label == "SYNTHETIC"
            else "Check provenance before use as findings."
        ),
        "parameter": args.parameter,
        "candidates": list(candidates),
        "chosen_value": result["chosen_value"],
        "calibration_blocks": sorted(result["calibration_blocks"]),
        "heldout_blocks": sorted(result["heldout_blocks"]),
        "seed": args.seed,
    }
    (args.out / "metadata.json").write_text(
        json.dumps(metadata, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"{label} calibration written to {args.out.resolve()}")
    print(pd.DataFrame(result["candidates"]).to_string(index=False))
    print(json.dumps(validation, indent=2, default=str))
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
