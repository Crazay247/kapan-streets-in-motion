"""A2: government-versus-market price gap for Khusibu (question 1).

Compares government assessed rates with market prices by year, period,
area group and price type. Medians are taken over individual observations
after converting every price to NPR per m2. Inflation adjustment deflates
each observation to a base year through ``price_index.csv``; years missing
from the index stay missing. Nothing is interpolated.

Periods use the pooling years in ``config/khusibu_study.json``:
``before`` (year < start), ``just_after`` (start <= year <= end) and
``today`` (year > end).

Command line (SYNTHETIC demonstration data by default)::

    python -m khusibu_abm.gap --data data/khusibu/synthetic --out outputs/khusibu_gap
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .loader import KhusibuDataset, StudyConfig, load_study_config
from .synthetic import is_synthetic_dataset_dir
from .units import AANA_M2

PERIOD_ORDER = ("before", "just_after", "today")
AREA_ORDER = ("khusibu", "other_pooled", "non_pooled")

_YEAR_COLUMNS = [
    "label", "area_group", "year", "period", "price_type",
    "n_market", "market_median_npr_m2", "market_median_npr_per_aana",
    "market_median_real_npr_m2",
    "n_govt", "govt_median_npr_m2", "govt_median_npr_per_aana",
    "govt_median_real_npr_m2",
    "gap_npr_m2", "gap_real_npr_m2", "ratio",
]
_PERIOD_COLUMNS = [
    "label", "area_group", "period", "price_type",
    "n_market", "market_median_npr_m2", "market_median_npr_per_aana",
    "market_median_real_npr_m2",
    "n_govt", "govt_median_npr_m2", "govt_median_npr_per_aana",
    "govt_median_real_npr_m2",
    "gap_npr_m2", "gap_real_npr_m2", "ratio",
]


def period_for_year(year: int, config: StudyConfig) -> str:
    """Map a calendar year to before / just_after / today."""
    if year < config.pooling_start_year:
        return "before"
    if year <= config.pooling_end_year:
        return "just_after"
    return "today"


def _label(dataset: KhusibuDataset) -> str:
    return "SYNTHETIC" if is_synthetic_dataset_dir(dataset.source_dir) else "observed"


def _area_groups(dataset: KhusibuDataset) -> dict[str, str]:
    groups: dict[str, str] = {}
    for plot in dataset.plots:
        value = plot.properties.get("area_group")
        if value is None:
            value = "khusibu" if plot.khusibu else "non_pooled"
        groups[plot.plot_id] = str(value)
    return groups


def _index_map(dataset: KhusibuDataset) -> dict[int, float]:
    frame = dataset.price_index
    if frame is None or len(frame) == 0 or "year" not in frame:
        return {}
    return {int(y): float(v) for y, v in zip(frame["year"], frame["index"])}


def _base_year(dataset: KhusibuDataset, base_year: int | None) -> int | None:
    mapping = _index_map(dataset)
    if not mapping:
        return None
    chosen = max(mapping) if base_year is None else int(base_year)
    if chosen not in mapping:
        raise ValueError(f"base year {chosen} is not in price_index.csv")
    return chosen


def _deflate(values: pd.Series, years: pd.Series, mapping: dict[int, float],
             base: int | None) -> pd.Series:
    """Convert nominal NPR/m2 values to base-year prices; missing stays NaN."""
    if base is None or base not in mapping:
        return pd.Series(np.nan, index=values.index, dtype=float)
    divisors = years.map(mapping)
    return values / divisors * mapping[base]


def _market_observations(dataset: KhusibuDataset, config: StudyConfig) -> pd.DataFrame:
    tx = dataset.transactions
    if tx is None or len(tx) == 0:
        return pd.DataFrame(columns=[
            "area_group", "year", "period", "price_type", "price_npr_m2"])
    groups = _area_groups(dataset)
    frame = pd.DataFrame({
        "area_group": tx["plot_id"].map(groups),
        "year": tx["sale_year"].astype(int),
        "price_type": tx["price_type"].astype(str),
        "price_npr_m2": tx["price_per_m2"].astype(float),
    })
    frame["period"] = frame["year"].map(lambda y: period_for_year(int(y), config))
    return frame


def _govt_observations(dataset: KhusibuDataset, config: StudyConfig) -> pd.DataFrame:
    rates = dataset.assessed_rates
    if rates is None or len(rates) == 0:
        return pd.DataFrame(columns=[
            "area_group", "year", "period", "price_npr_m2"])
    groups = _area_groups(dataset)
    frame = pd.DataFrame({
        "area_group": rates["plot_id"].map(groups),
        "year": rates["rate_year"].astype(int),
        "price_npr_m2": rates["assessed_rate_npr_per_m2"].astype(float),
    })
    frame["period"] = frame["year"].map(lambda y: period_for_year(int(y), config))
    return frame


def _with_real(frame: pd.DataFrame, dataset: KhusibuDataset, base: int | None) -> pd.DataFrame:
    mapping = _index_map(dataset)
    frame = frame.copy()
    frame["real_npr_m2"] = _deflate(frame["price_npr_m2"], frame["year"], mapping, base)
    return frame


def _finish(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=columns)
    frame["gap_npr_m2"] = frame["market_median_npr_m2"] - frame["govt_median_npr_m2"]
    frame["gap_real_npr_m2"] = (
        frame["market_median_real_npr_m2"] - frame["govt_median_real_npr_m2"]
    )
    govt = frame["govt_median_npr_m2"]
    frame["ratio"] = np.where(govt > 0, frame["market_median_npr_m2"] / govt, np.nan)
    return frame[columns]


def _sort_area_period(frame: pd.DataFrame, period_col: str = "period") -> pd.DataFrame:
    if frame.empty:
        return frame
    frame = frame.copy()
    frame["_area_rank"] = frame["area_group"].map(
        {name: i for i, name in enumerate(AREA_ORDER)}).fillna(len(AREA_ORDER))
    frame["_period_rank"] = frame[period_col].map(
        {name: i for i, name in enumerate(PERIOD_ORDER)}).fillna(len(PERIOD_ORDER))
    keys = ["_area_rank", "_period_rank"]
    if "year" in frame:
        keys.append("year")
    if "price_type" in frame:
        keys.append("price_type")
    frame = frame.sort_values(keys).drop(columns=["_area_rank", "_period_rank"])
    return frame.reset_index(drop=True)


def build_yearly_gap(
    dataset: KhusibuDataset,
    *,
    config: StudyConfig | None = None,
    base_year: int | None = None,
) -> pd.DataFrame:
    """Government-market gap by area group, year and price type."""
    cfg = config if config is not None else load_study_config()
    base = _base_year(dataset, base_year)
    market = _with_real(_market_observations(dataset, cfg), dataset, base)
    govt = _with_real(_govt_observations(dataset, cfg), dataset, base)
    if market.empty:
        return pd.DataFrame(columns=_YEAR_COLUMNS)

    m = market.groupby(["area_group", "year", "period", "price_type"], dropna=False).agg(
        n_market=("price_npr_m2", "size"),
        market_median_npr_m2=("price_npr_m2", "median"),
        market_median_real_npr_m2=("real_npr_m2", "median"),
    ).reset_index()
    if govt.empty:
        m["n_govt"] = 0
        m["govt_median_npr_m2"] = np.nan
        m["govt_median_real_npr_m2"] = np.nan
    else:
        g = govt.groupby(["area_group", "year"], dropna=False).agg(
            n_govt=("price_npr_m2", "size"),
            govt_median_npr_m2=("price_npr_m2", "median"),
            govt_median_real_npr_m2=("real_npr_m2", "median"),
        ).reset_index()
        m = m.merge(g, on=["area_group", "year"], how="left")
        m["n_govt"] = m["n_govt"].fillna(0).astype(int)
    m["label"] = _label(dataset)
    m["market_median_npr_per_aana"] = m["market_median_npr_m2"] * AANA_M2
    m["govt_median_npr_per_aana"] = m["govt_median_npr_m2"] * AANA_M2
    return _sort_area_period(_finish(m, _YEAR_COLUMNS), "period")


def build_period_gap(
    dataset: KhusibuDataset,
    *,
    config: StudyConfig | None = None,
    base_year: int | None = None,
) -> pd.DataFrame:
    """Government-market gap pooled by period, area group and price type."""
    cfg = config if config is not None else load_study_config()
    base = _base_year(dataset, base_year)
    market = _with_real(_market_observations(dataset, cfg), dataset, base)
    govt = _with_real(_govt_observations(dataset, cfg), dataset, base)
    if market.empty:
        return pd.DataFrame(columns=_PERIOD_COLUMNS)

    m = market.groupby(["area_group", "period", "price_type"], dropna=False).agg(
        n_market=("price_npr_m2", "size"),
        market_median_npr_m2=("price_npr_m2", "median"),
        market_median_real_npr_m2=("real_npr_m2", "median"),
    ).reset_index()
    if govt.empty:
        m["n_govt"] = 0
        m["govt_median_npr_m2"] = np.nan
        m["govt_median_real_npr_m2"] = np.nan
    else:
        g = govt.groupby(["area_group", "period"], dropna=False).agg(
            n_govt=("price_npr_m2", "size"),
            govt_median_npr_m2=("price_npr_m2", "median"),
            govt_median_real_npr_m2=("real_npr_m2", "median"),
        ).reset_index()
        m = m.merge(g, on=["area_group", "period"], how="left")
        m["n_govt"] = m["n_govt"].fillna(0).astype(int)
    m["label"] = _label(dataset)
    m["market_median_npr_per_aana"] = m["market_median_npr_m2"] * AANA_M2
    m["govt_median_npr_per_aana"] = m["govt_median_npr_m2"] * AANA_M2
    return _sort_area_period(_finish(m, _PERIOD_COLUMNS), "period")


def pooled_vs_nonpooled_change(
    period_df: pd.DataFrame,
    *,
    from_period: str = "before",
    to_period: str = "today",
) -> pd.DataFrame:
    """Change in the market/government ratio, pooled minus non-pooled.

    A comparison is reported only when both periods exist with usable
    ratios for both the khusibu and the non_pooled area groups. Otherwise
    the row reports ``no_data`` with the reason. Nothing is interpolated.
    """
    columns = [
        "price_type", "khusibu_ratio_before", "khusibu_ratio_today",
        "khusibu_change", "non_pooled_ratio_before", "non_pooled_ratio_today",
        "non_pooled_change", "difference_in_differences", "status", "reason",
    ]
    if period_df is None or len(period_df) == 0:
        return pd.DataFrame(columns=columns)

    def ratio(area: str, period: str, price_type: str) -> float:
        rows = period_df[
            (period_df["area_group"] == area)
            & (period_df["period"] == period)
            & (period_df["price_type"] == price_type)
        ]
        if len(rows) == 0:
            return np.nan
        value = rows.iloc[0].get("ratio", np.nan)
        return float(value) if pd.notna(value) else np.nan

    rows_out = []
    for price_type in sorted(period_df["price_type"].dropna().unique()):
        kh_b = ratio("khusibu", from_period, price_type)
        kh_t = ratio("khusibu", to_period, price_type)
        np_b = ratio("non_pooled", from_period, price_type)
        np_t = ratio("non_pooled", to_period, price_type)
        values = {
            "khusibu": (kh_b, kh_t),
            "non_pooled": (np_b, np_t),
        }
        missing = [
            f"{area} {period}"
            for area, pair in values.items()
            for period, value in zip((from_period, to_period), pair)
            if not np.isfinite(value)
        ]
        if missing:
            rows_out.append({
                "price_type": price_type,
                "khusibu_ratio_before": kh_b,
                "khusibu_ratio_today": kh_t,
                "khusibu_change": kh_t - kh_b,
                "non_pooled_ratio_before": np_b,
                "non_pooled_ratio_today": np_t,
                "non_pooled_change": np_t - np_b,
                "difference_in_differences": np.nan,
                "status": "no_data",
                "reason": "missing ratio for " + ", ".join(missing),
            })
        else:
            kh_change = kh_t - kh_b
            np_change = np_t - np_b
            rows_out.append({
                "price_type": price_type,
                "khusibu_ratio_before": kh_b,
                "khusibu_ratio_today": kh_t,
                "khusibu_change": kh_change,
                "non_pooled_ratio_before": np_b,
                "non_pooled_ratio_today": np_t,
                "non_pooled_change": np_change,
                "difference_in_differences": kh_change - np_change,
                "status": "ok",
                "reason": "",
            })
    return pd.DataFrame(rows_out, columns=columns)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compute the government-market land price gap (A2)."
    )
    parser.add_argument(
        "--data",
        type=Path,
        default=Path("data/khusibu/synthetic"),
        help="loaded with khusibu_abm.loader.load_inputs (default: SYNTHETIC dataset)",
    )
    parser.add_argument("--out", type=Path, default=Path("outputs/khusibu_gap"))
    parser.add_argument("--base-year", type=int, default=None,
                        help="inflation base year (default: latest index year)")
    args = parser.parse_args(argv)

    from .loader import load_inputs

    dataset = load_inputs(args.data)
    config = load_study_config()
    base = _base_year(dataset, args.base_year)
    yearly = build_yearly_gap(dataset, config=config, base_year=base)
    period = build_period_gap(dataset, config=config, base_year=base)
    comparison = pooled_vs_nonpooled_change(period)

    args.out.mkdir(parents=True, exist_ok=True)
    yearly.to_csv(args.out / "yearly_gap.csv", index=False)
    period.to_csv(args.out / "period_gap.csv", index=False)
    comparison.to_csv(args.out / "pooled_vs_nonpooled.csv", index=False)
    label = _label(dataset)
    metadata = {
        "label": label,
        "warning": (
            "SYNTHETIC demonstration outputs. Do not report as Khusibu findings."
            if label == "SYNTHETIC"
            else "Aggregates only. Check provenance in data/khusibu/README.md before use."
        ),
        "data_dir": str(args.data),
        "pooling_start_year": config.pooling_start_year,
        "pooling_end_year": config.pooling_end_year,
        "base_year": base,
        "periods": {
            "before": f"year < {config.pooling_start_year}",
            "just_after": f"{config.pooling_start_year} <= year <= {config.pooling_end_year}",
            "today": f"year > {config.pooling_end_year}",
        },
        "method": (
            "Medians of individual NPR/m2 observations by area group, year/period "
            "and price type. Real values deflate each observation to the base year; "
            "years missing from the index stay missing. No interpolation."
        ),
        "rows": {
            "yearly_gap": int(len(yearly)),
            "period_gap": int(len(period)),
            "pooled_vs_nonpooled": int(len(comparison)),
        },
    }
    (args.out / "metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    print(f"{label} price-gap outputs written to {args.out.resolve()}")
    print(period.to_string(index=False))
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
