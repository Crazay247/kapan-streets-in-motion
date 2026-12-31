"""A7: paired price scenarios from hedonic coefficients (question 3).

Each scenario changes one benefit from the baseline and adjusts
reference prices per plot through the hedonic coefficients:
``adjusted = reference * exp(sum of coef x feature change)``.
Baseline and scenario markets run on the same seeds with the evidence
preset, so a zero-change scenario gives exactly zero difference.
Effect sizes come with their intervals; when an interval includes
zero the summary says so. Results are ranges across seeds, not
forecasts. Outputs from synthetic inputs keep their SYNTHETIC label.

Command line (SYNTHETIC demonstration data by default)::

    python -m khusibu_abm.scenarios --data data/khusibu/synthetic --out outputs/khusibu_scenarios --seeds 100
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from .features import project_lonlat
from .loader import KhusibuDataset
from .model import MarketScenario, simulate
from .synthetic import is_synthetic_dataset_dir

CoefTuple = tuple[float, float, float]


@dataclass(frozen=True)
class Scenario:
    """One change from baseline. Zero fields mean no change."""

    name: str
    road_width_delta_m: float = 0.0
    affected_min_road_width_m: float | None = None
    service_distance_reduction_m: float = 0.0
    open_space_site: tuple[float, float] | None = None
    river_distance_delta_m: float = 0.0
    sun_hours_delta: float = 0.0

    def __post_init__(self):
        for field_name in (
            "road_width_delta_m", "service_distance_reduction_m",
            "river_distance_delta_m", "sun_hours_delta",
        ):
            value = float(getattr(self, field_name))
            if not math.isfinite(value):
                raise ValueError(f"{field_name} must be finite")
        if self.affected_min_road_width_m is not None and (
            not math.isfinite(float(self.affected_min_road_width_m))
            or float(self.affected_min_road_width_m) < 0
        ):
            raise ValueError("affected_min_road_width_m must be finite and non-negative")
        if self.open_space_site is not None:
            lon, lat = self.open_space_site
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError("open_space_site must be WGS84 longitude/latitude")

    def terms_used(self) -> list[str]:
        terms: list[str] = []
        if self.road_width_delta_m:
            terms.append("road_width_m")
        if self.service_distance_reduction_m:
            terms.append("dist_services_m")
        if self.open_space_site is not None:
            terms.append("dist_open_space_m")
        if self.river_distance_delta_m:
            terms.append("dist_river_m")
        if self.sun_hours_delta:
            terms.append("sun_hours")
        return terms


BASELINE = Scenario(name="baseline")


def _coef_lookup(coefficients) -> dict[str, CoefTuple]:
    """Normalise mapping/DataFrame coefficient inputs to term -> (coef, lo, hi)."""
    out: dict[str, CoefTuple] = {}
    if isinstance(coefficients, pd.DataFrame):
        for row in coefficients.itertuples():
            term = str(row.term)
            out[term] = (float(row.coef), float(row.ci_low), float(row.ci_high))
        return out
    for term, value in dict(coefficients).items():
        if isinstance(value, Mapping):
            out[str(term)] = (
                float(value["coef"]), float(value["ci_low"]), float(value["ci_high"]))
        else:
            coef, lo, hi = value
            out[str(term)] = (float(coef), float(lo), float(hi))
    return out


def _finite(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return math.nan
    return number


def apply_scenario(
    reference_prices: Mapping[str, float],
    features: pd.DataFrame,
    scenario: Scenario,
    coefficients,
) -> tuple[dict[str, float], pd.DataFrame]:
    """Adjust reference prices (NPR/m2) for one scenario, plot by plot."""
    coefs = _coef_lookup(coefficients)
    feat = features.set_index("plot_id") if "plot_id" in features else features
    site_xy = (
        project_lonlat(*scenario.open_space_site)
        if scenario.open_space_site is not None else None
    )

    def coef(term: str) -> tuple[float, float]:
        # returns (value, missing flag as 0/1 via nan coef when absent)
        if term in coefs:
            return coefs[term][0], 0.0
        return 0.0, 1.0

    adjusted: dict[str, float] = {}
    rows: list[dict[str, Any]] = []
    for pid, base in reference_prices.items():
        base_f = float(base)
        row = feat.loc[pid] if pid in feat.index else None

        def fval(column: str) -> float:
            if row is None or column not in feat.columns:
                return math.nan
            return _finite(row[column])

        missing = 0.0
        road_c, miss = coef("road_width_m")
        missing += miss if scenario.road_width_delta_m else 0.0
        road_width = fval("road_width_m")
        road_affected = (
            bool(scenario.road_width_delta_m)
            and math.isfinite(road_width)
            and (
                scenario.affected_min_road_width_m is None
                or road_width >= float(scenario.affected_min_road_width_m)
            )
        )
        road_component = road_c * scenario.road_width_delta_m if road_affected else 0.0

        serv_c, miss = coef("dist_services_m")
        missing += miss if scenario.service_distance_reduction_m else 0.0
        dist_serv = fval("dist_services_m")
        if scenario.service_distance_reduction_m and math.isfinite(dist_serv):
            new_serv = max(0.0, dist_serv - scenario.service_distance_reduction_m)
            service_component = serv_c * (new_serv - dist_serv)
        else:
            service_component = 0.0

        open_c, miss = coef("dist_open_space_m")
        missing += miss if site_xy is not None else 0.0
        dist_open_old = fval("dist_open_space_m")
        dist_open_new = dist_open_old
        open_component = 0.0
        if site_xy is not None:
            cx, cy = fval("centroid_x_utm"), fval("centroid_y_utm")
            if math.isfinite(cx) and math.isfinite(cy):
                dist_open_new = math.hypot(cx - site_xy[0], cy - site_xy[1])
                if math.isfinite(dist_open_old):
                    open_component = open_c * (dist_open_new - dist_open_old)

        river_c, miss = coef("dist_river_m")
        missing += miss if scenario.river_distance_delta_m else 0.0
        river_component = river_c * scenario.river_distance_delta_m

        sun_c, miss = coef("sun_hours")
        missing += miss if scenario.sun_hours_delta else 0.0
        sun_old = fval("sun_hours")
        if scenario.sun_hours_delta and math.isfinite(sun_old):
            sun_component = sun_c * (max(0.0, sun_old + scenario.sun_hours_delta) - sun_old)
        else:
            sun_component = 0.0

        log_adjust = (
            road_component + service_component + open_component
            + river_component + sun_component
        )
        adjusted_value = base_f * math.exp(log_adjust)
        adjusted[str(pid)] = adjusted_value
        rows.append({
            "plot_id": str(pid),
            "base_ref_npr_m2": base_f,
            "adjusted_ref_npr_m2": adjusted_value,
            "log_adjust": log_adjust,
            "road_component": road_component,
            "service_component": service_component,
            "open_space_component": open_component,
            "river_component": river_component,
            "sun_component": sun_component,
            "dist_open_space_new_m": dist_open_new,
            "coefficient_missing": bool(missing),
        })
    return adjusted, pd.DataFrame(rows)


def _includes_zero(coefs: dict[str, CoefTuple], terms: list[str]) -> bool:
    return any(
        term in coefs and coefs[term][1] <= 0 <= coefs[term][2] for term in terms
    )


def run_scenario_pairs(
    dataset: KhusibuDataset,
    scenarios: list[Scenario],
    features: pd.DataFrame,
    reference_prices: Mapping[str, float],
    coefficients,
    *,
    market_site: tuple[float, float],
    seeds,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Paired baseline/scenario market runs on identical seeds."""
    coefs = _coef_lookup(coefficients)
    refs = {str(k): float(v) for k, v in reference_prices.items()}
    baseline_scenario = MarketScenario(
        float(market_site[0]), float(market_site[1]), bonus=0.0)
    per_seed_rows: list[dict[str, Any]] = []
    label = "SYNTHETIC" if is_synthetic_dataset_dir(dataset.source_dir) else "observed"

    for seed in seeds:
        base_result = simulate(
            dataset, baseline_scenario, int(seed),
            preset="evidence", reference_prices=refs,
        ).set_index("plot_id")
        for scenario in scenarios:
            adjusted, _report = apply_scenario(refs, features, scenario, coefs)
            scen_result = simulate(
                dataset, baseline_scenario, int(seed),
                preset="evidence", reference_prices=adjusted,
            ).set_index("plot_id")
            paired = base_result["sold"] & scen_result["sold"]
            changes = 100 * (
                scen_result.loc[paired, "price_npr_per_m2"]
                / base_result.loc[paired, "price_npr_per_m2"] - 1
            )
            per_seed_rows.append({
                "label": label,
                "scenario": scenario.name,
                "seed": int(seed),
                "plots": int(len(base_result)),
                "sold_baseline": int(base_result["sold"].sum()),
                "sold_scenario": int(scen_result["sold"].sum()),
                "paired_sales": int(paired.sum()),
                "median_change_pct": float(changes.median()) if len(changes) else np.nan,
                "mean_change_pct": float(changes.mean()) if len(changes) else np.nan,
            })

    per_seed_cols = [
        "label", "scenario", "seed", "plots", "sold_baseline",
        "sold_scenario", "paired_sales", "median_change_pct", "mean_change_pct",
    ]
    per_seed = pd.DataFrame(per_seed_rows, columns=per_seed_cols)
    summary_cols = [
        "label", "scenario", "seeds", "seeds_with_pairs", "paired_sales",
        "mean_sold_baseline", "mean_sold_scenario",
        "median_change_pct", "p10_change_pct", "p90_change_pct",
        "any_coef_interval_includes_zero", "terms_used",
    ]
    if per_seed.empty:
        return per_seed, pd.DataFrame(columns=summary_cols)

    term_map = {s.name: s.terms_used() for s in scenarios}
    summary_rows = []
    for name, group in per_seed.groupby("scenario", sort=True):
        changes = group["median_change_pct"].dropna()
        terms = term_map.get(name, [])
        summary_rows.append({
            "label": label,
            "scenario": name,
            "seeds": int(len(group)),
            "seeds_with_pairs": int(len(changes)),
            "paired_sales": int(group["paired_sales"].sum()),
            "mean_sold_baseline": float(group["sold_baseline"].mean()),
            "mean_sold_scenario": float(group["sold_scenario"].mean()),
            "median_change_pct": float(changes.median()) if len(changes) else np.nan,
            "p10_change_pct": float(changes.quantile(0.10)) if len(changes) else np.nan,
            "p90_change_pct": float(changes.quantile(0.90)) if len(changes) else np.nan,
            "any_coef_interval_includes_zero": bool(_includes_zero(coefs, terms)),
            "terms_used": ";".join(terms),
        })
    return per_seed, pd.DataFrame(summary_rows, columns=summary_cols)


def default_scenarios(site: tuple[float, float]) -> list[Scenario]:
    return [
        BASELINE,
        Scenario(name="wider_road", road_width_delta_m=2.0,
                 affected_min_road_width_m=6.0),
        Scenario(name="new_service", service_distance_reduction_m=100.0),
        Scenario(name="new_open_space", open_space_site=site),
        Scenario(name="river_improved", river_distance_delta_m=-50.0),
        Scenario(name="river_degraded", river_distance_delta_m=50.0),
        Scenario(name="reduced_sunlight", sun_hours_delta=-1.0),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run A7 paired scenarios.")
    parser.add_argument("--data", type=Path, default=Path("data/khusibu/synthetic"))
    parser.add_argument("--out", type=Path, default=Path("outputs/khusibu_scenarios"))
    parser.add_argument("--seed-start", type=int, default=2000)
    parser.add_argument("--seeds", type=int, default=100)
    args = parser.parse_args(argv)
    if args.seeds < 1:
        parser.error("--seeds must be positive")

    from .calibrate import _evidence_inputs
    from .features import build_features
    from .loader import load_inputs

    dataset = load_inputs(args.data)
    feats = build_features(dataset)
    refs, _observed, hedonic = _evidence_inputs(dataset)
    coefs = _coef_lookup(hedonic.coefficients)

    manifest_path = args.data / "manifest.json"
    site = (85.3140, 27.7350)
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        site = tuple(float(v) for v in manifest.get("open_space_site_lonlat", site))
    scenarios = default_scenarios(site)
    seeds = range(args.seed_start, args.seed_start + args.seeds)
    per_seed, summary = run_scenario_pairs(
        dataset, scenarios, feats, refs, coefs, market_site=site, seeds=seeds)

    args.out.mkdir(parents=True, exist_ok=True)
    per_seed.to_csv(args.out / "scenario_per_seed.csv", index=False)
    summary.to_csv(args.out / "scenario_summary.csv", index=False)
    label = "SYNTHETIC" if is_synthetic_dataset_dir(args.data) else "observed"
    metadata = {
        "label": label,
        "warning": (
            "SYNTHETIC demonstration outputs. Ranges under stated rules, not forecasts."
            if label == "SYNTHETIC"
            else "Ranges under stated rules, not forecasts. Check provenance before use."
        ),
        "scenarios": [s.name for s in scenarios],
        "seed_start": args.seed_start,
        "seeds": list(seeds),
        "site_lonlat": list(site),
        "hedonic_model_type": hedonic.metrics.get("model_type"),
        "hedonic_cv_rmse_log": hedonic.metrics.get("cv_rmse_log"),
    }
    (args.out / "metadata.json").write_text(
        json.dumps(metadata, indent=2, default=str) + "\n", encoding="utf-8")
    print(f"{label} scenario outputs written to {args.out.resolve()}")
    print(summary.to_string(index=False))
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
