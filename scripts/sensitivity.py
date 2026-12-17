"""Sensitivity analysis for the behavioural weights.

Two designs, both paired on the same trips and seeds so a difference
between rows is the parameters' effect and nothing else:

* **one-at-a-time** (default): each parameter is swept over a documented
  range while every other weight stays at its registered prior. Output is
  a tidy CSV (parameter × value × seed), a tornado summary (range of the
  per-value medians) and a small SVG.
* **Latin hypercube** (``--design lhs``): the parameters are sampled
  jointly, each stratified so every interval of every parameter is used
  once. Effects are read as Spearman rank correlations plus the R² of a
  rank-linear model - monotone association only, no interaction indices
  (that would need a Sobol design and many more runs). With few samples
  this is an exploration, not a variance decomposition.

Neither design tunes anything.

Usage::

    uv run python scripts/sensitivity.py --scenario night_spine \
        --profile P1_female --seeds 10 --trips 1200 \
        --out-dir outputs/sensitivity/<stamp>
    uv run python scripts/sensitivity.py --design lhs --samples 24 \
        --out-dir outputs/sensitivity/lhs
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from kapan_abm.demand import gravity_trips, load_node_table  # noqa: E402
from kapan_abm.model import KapanModel  # noqa: E402
from kapan_abm.network import load_from_csv  # noqa: E402
from kapan_abm.profiles import PROFILES  # noqa: E402
from kapan_abm.route_choice import RoutePreferences  # noqa: E402
from kapan_abm.scenarios import SCENARIOS, apply_scenario  # noqa: E402

OD_SEED = 20261208  # the demonstration's fixed demand seed (see website/server.py)

#: Documented sweep ranges. Each brackets the registered priors of the
#: profiles that use the parameter, plus the zero (mechanism off) point.
DEFAULT_PARAMETERS: dict[str, list[float]] = {
    "w_unlit": [0.0, 0.55, 1.10, 2.0],
    "w_crowding": [-0.35, 0.0, 0.35],
    "w_uphill": [0.0, 0.8, 2.5],
    "step_penalty_m": [0.0, 45.0, 220.0],
}

METRICS = ["mean_travel_min", "share_unlit", "mean_climb_m", "arrived", "stranded"]


def paired_trips(nodes: pd.DataFrame, n_trips: int) -> list[tuple[str, str]]:
    """The demonstration's demand: gravity journeys, all starting in the core.

    Author decision 2026-12-16: the whole opening population starts inside
    the core study block (the old out-and-back pairing spawned half of it at
    destinations across the network at t=0).
    """
    core_mask = nodes["core"].astype(bool).to_numpy() if "core" in nodes else None
    return gravity_trips(
        nodes, np.random.default_rng(OD_SEED), n_trips, origin_mask=core_mask,
    )


def run_sensitivity(
    network,
    *,
    base_prefs: RoutePreferences,
    trips: list[tuple[str, str]],
    seeds: list[int],
    parameters: dict[str, list[float]] | None = None,
    max_steps: int = 720,
) -> pd.DataFrame:
    """Sweep each parameter independently; paired trips + seeds throughout."""
    parameters = parameters or DEFAULT_PARAMETERS
    rows: list[dict] = []
    for parameter, values in parameters.items():
        if not hasattr(base_prefs, parameter):
            raise ValueError(f"Unknown RoutePreferences field {parameter!r}.")
        for value in values:
            prefs = replace(base_prefs, **{parameter: float(value)})
            for seed in seeds:
                model = KapanModel(
                    network=network, trips=trips, prefs=prefs, rng=int(seed),
                )
                model.run_until_clear(max_steps=max_steps)
                summary = model.summary()
                row = {"parameter": parameter, "value": float(value), "seed": int(seed)}
                for metric in METRICS:
                    row[metric] = summary.get(metric)
                rows.append(row)
    return pd.DataFrame(rows)


def lhs_design(
    parameters: dict[str, tuple[float, float]],
    n_samples: int,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Latin-hypercube sample of ``parameters`` over their (low, high).

    Each parameter's range is split into ``n_samples`` equal strata, one
    uniform draw is taken per stratum, and the draws are shuffled - so every
    stratum is used exactly once per parameter while the parameters are
    combined in random order. The same ``rng`` reproduces the design.
    """
    if n_samples < 1:
        raise ValueError(f"n_samples must be >= 1, got {n_samples}.")
    columns: dict[str, np.ndarray] = {}
    for name, (low, high) in parameters.items():
        if high < low:
            raise ValueError(f"{name}: high ({high}) is below low ({low}).")
        strata = (np.arange(n_samples) + rng.random(n_samples)) / n_samples
        rng.shuffle(strata)
        columns[name] = low + strata * (high - low)
    return pd.DataFrame(columns)


def run_samples(
    network,
    *,
    base_prefs: RoutePreferences,
    trips: list[tuple[str, str]],
    seeds: list[int],
    samples: pd.DataFrame,
    max_steps: int = 720,
) -> pd.DataFrame:
    """Run every joint sample with the same trips and seeds.

    One row per sample: the sampled parameter values plus the median of each
    metric across seeds (the median, not the mean, because a closure sample
    can strand agents and skew a mean).
    """
    rows: list[dict] = []
    for sample_id, sample in samples.iterrows():
        prefs = replace(base_prefs, **{k: float(v) for k, v in sample.items()})
        collected: dict[str, list[float]] = {metric: [] for metric in METRICS}
        for seed in seeds:
            model = KapanModel(network=network, trips=trips, prefs=prefs, rng=int(seed))
            model.run_until_clear(max_steps=max_steps)
            summary = model.summary()
            for metric in METRICS:
                value = summary.get(metric)
                if value is not None:
                    collected[metric].append(float(value))
        row = {"sample_id": int(sample_id), **{k: float(v) for k, v in sample.items()}}
        for metric, values in collected.items():
            row[metric] = float(np.median(values)) if values else None
        rows.append(row)
    return pd.DataFrame(rows)


def rank_effects(
    frame: pd.DataFrame,
    parameters: list[str],
    *,
    metric: str = "share_unlit",
) -> pd.DataFrame:
    """Rank-based effect of each parameter on one metric.

    Spearman's rho (correlation of ranks) is the monotone association;
    ``std_beta`` is each parameter's standardised coefficient in a linear
    model of the metric's ranks on the parameters' ranks (relative
    importance, comparable across parameters), and ``r2_rank_linear`` is how
    much of the metric's rank variation that model explains. Ranks keep the
    reading robust to the heavy tails of travel time. No interactions are
    estimated, and R² is refused (missing) when there are barely more
    samples than parameters - an exact fit there is overfitting, not
    evidence.
    """
    if metric not in frame or frame[metric].isna().any():
        raise ValueError(f"{metric!r} is missing or has empty values in the frame.")
    y = frame[metric].rank().to_numpy(dtype=float)
    sd_y = float(y.std())
    design = [np.ones(len(y))]
    rows = []
    for name in parameters:
        x = frame[name].rank().to_numpy(dtype=float)
        sd_x = float(x.std())
        rho = (
            float(np.corrcoef(x, y)[0, 1])
            if sd_x > 0 and sd_y > 0 else 0.0
        )
        rows.append({"parameter": name, "spearman": round(rho, 6)})
        design.append(x)
    matrix = np.column_stack(design)
    beta, *_ = np.linalg.lstsq(matrix, y, rcond=None)
    predicted = matrix @ beta
    ss_res = float(((y - predicted) ** 2).sum())
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 0.0 if ss_tot == 0 else 1.0 - ss_res / ss_tot
    out = pd.DataFrame(rows)
    # Standardised coefficients: beta_j * sd(x_j) / sd(y); skip the intercept.
    std_beta = []
    for idx, name in enumerate(parameters, start=1):
        # Same ddof as sd_y (numpy's population std), so the ratio is exact.
        sd_x = float(frame[name].rank().to_numpy(dtype=float).std())
        std_beta.append(
            0.0 if sd_y == 0 else float(beta[idx]) * sd_x / sd_y
        )
    out["std_beta"] = [round(v, 6) for v in std_beta]
    # With n <= parameters + 2 the linear fit is barely constrained: an R² of
    # 1 there says nothing, so it is reported as missing instead.
    identifiable = len(frame) > len(parameters) + 2
    out["r2_rank_linear"] = round(r2, 6) if identifiable else None
    return out.sort_values("spearman", key=lambda s: s.abs(), ascending=False).reset_index(drop=True)


def tornado_summary(frame: pd.DataFrame, *, metric: str = "share_unlit") -> pd.DataFrame:
    """Per-parameter effect = range of per-value medians for ``metric``."""
    rows = []
    for parameter, group in frame.groupby("parameter"):
        medians = group.groupby("value")[metric].median()
        rows.append({
            "parameter": parameter,
            "metric": metric,
            "min_median": float(medians.min()),
            "max_median": float(medians.max()),
            "effect": float(medians.max() - medians.min()),
            "values_tested": ", ".join(f"{v:g}" for v in sorted(group["value"].unique())),
        })
    return pd.DataFrame(rows).sort_values("effect", ascending=False).reset_index(drop=True)


def write_tornado_svg(tornado: pd.DataFrame, *, metric: str, path: Path) -> None:
    """Minimal dependency-free horizontal bar chart (largest effect on top)."""
    width, row_h, pad = 640, 34, 12
    label_w = 150
    height = pad * 2 + max(len(tornado), 1) * row_h
    max_effect = float(tornado["effect"].max()) if len(tornado) else 0.0
    bar_max = width - label_w - (pad * 2) - 90
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="sans-serif">',
        f'<text x="{pad}" y="{pad + 14}" font-size="13" font-weight="bold">'
        f"Sensitivity of {metric} (median range, one-at-a-time)</text>",
    ]
    for i, (_idx, row) in enumerate(tornado.iterrows()):
        y = pad + 24 + i * row_h
        bar_w = 0.0 if max_effect <= 0 else bar_max * float(row["effect"]) / max_effect
        parts.append(
            f'<text x="{pad}" y="{y + 15}" font-size="12">{row["parameter"]}</text>'
            f'<rect x="{pad + label_w}" y="{y}" width="{bar_w:.1f}" height="18" fill="#171613"/>'
            f'<text x="{pad + label_w + bar_w + 6:.1f}" y="{y + 15}" font-size="12">'
            f'{float(row["effect"]):.3g} ({float(row["min_median"]):.3g} to {float(row["max_median"]):.3g})</text>'
        )
    parts.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One-at-a-time weight sensitivity sweep.")
    parser.add_argument("--network", type=Path, default=REPO_ROOT / "data/processed/kapan_block.csv")
    parser.add_argument("--nodes", type=Path, default=REPO_ROOT / "data/processed/kapan_nodes.csv")
    parser.add_argument("--scenario", default="night_spine", choices=sorted(SCENARIOS))
    # P1_female is the successor of the old night-avoidant default
    # (P3_evening_avoidant) after the 2026-12-15 profile redefinition.
    parser.add_argument("--profile", default="P1_female", choices=sorted(PROFILES))
    parser.add_argument("--seeds", type=int, default=5)
    parser.add_argument("--seed-start", type=int, default=0)
    parser.add_argument("--trips", type=int, default=1200)
    parser.add_argument("--metric", default="share_unlit", choices=METRICS)
    parser.add_argument("--design", default="oat", choices=("oat", "lhs"),
                        help="one-at-a-time sweep (default) or joint Latin hypercube")
    parser.add_argument("--samples", type=int, default=24, help="LHS samples (with --design lhs)")
    parser.add_argument("--design-seed", type=int, default=0, help="LHS design seed")
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    network = load_from_csv(args.network)
    apply_scenario(network, SCENARIOS[args.scenario])
    trips = paired_trips(load_node_table(args.nodes), args.trips)
    seeds = list(range(args.seed_start, args.seed_start + args.seeds))
    prefs = PROFILES[args.profile].prefs

    args.out_dir.mkdir(parents=True, exist_ok=True)
    if args.design == "lhs":
        ranges = {name: (min(values), max(values))
                  for name, values in DEFAULT_PARAMETERS.items()}
        samples = lhs_design(ranges, args.samples, np.random.default_rng(args.design_seed))
        frame = run_samples(
            network, base_prefs=prefs, trips=trips, seeds=seeds, samples=samples,
        )
        effects = rank_effects(frame, list(ranges), metric=args.metric)
        frame.to_csv(args.out_dir / "lhs_samples.csv", index=False)
        effects.to_csv(args.out_dir / "lhs_effects.csv", index=False)
        print(effects.to_string(index=False))
        print(f"wrote {args.out_dir}/lhs_samples.csv, lhs_effects.csv")
        return 0

    frame = run_sensitivity(network, base_prefs=prefs, trips=trips, seeds=seeds)
    tornado = tornado_summary(frame, metric=args.metric)
    frame.to_csv(args.out_dir / "sensitivity_rows.csv", index=False)
    tornado.to_csv(args.out_dir / "tornado.csv", index=False)
    write_tornado_svg(tornado, metric=args.metric, path=args.out_dir / "tornado.svg")
    print(tornado.to_string(index=False))
    print(f"wrote {args.out_dir}/sensitivity_rows.csv, tornado.csv, tornado.svg")
    return 0


if __name__ == "__main__":
    sys.exit(main())
