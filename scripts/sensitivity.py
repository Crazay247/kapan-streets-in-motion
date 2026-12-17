"""One-at-a-time sensitivity analysis for the behavioural weights.

Each parameter is swept over a documented range while every other weight
stays at its registered prior, on the *same* paired trips and seeds, so a
difference between rows is the parameter's effect and nothing else. Output
is a tidy CSV (one row per parameter × value × seed), a tornado summary
(range of the per-value medians, per parameter), and a small SVG tornado
figure. This feeds the proposal's sensitivity-analysis section; it does
not tune anything.

Usage::

    uv run python scripts/sensitivity.py --scenario night_spine \
        --profile P3_evening_avoidant --seeds 10 --trips 1200 \
        --out-dir outputs/sensitivity/<stamp>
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
    parser.add_argument("--profile", default="P3_evening_avoidant", choices=sorted(PROFILES))
    parser.add_argument("--seeds", type=int, default=5)
    parser.add_argument("--seed-start", type=int, default=0)
    parser.add_argument("--trips", type=int, default=1200)
    parser.add_argument("--metric", default="share_unlit", choices=METRICS)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)

    network = load_from_csv(args.network)
    apply_scenario(network, SCENARIOS[args.scenario])
    trips = paired_trips(load_node_table(args.nodes), args.trips)
    seeds = list(range(args.seed_start, args.seed_start + args.seeds))
    frame = run_sensitivity(
        network, base_prefs=PROFILES[args.profile].prefs, trips=trips, seeds=seeds,
    )
    tornado = tornado_summary(frame, metric=args.metric)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    frame.to_csv(args.out_dir / "sensitivity_rows.csv", index=False)
    tornado.to_csv(args.out_dir / "tornado.csv", index=False)
    write_tornado_svg(tornado, metric=args.metric, path=args.out_dir / "tornado.svg")
    print(tornado.to_string(index=False))
    print(f"wrote {args.out_dir}/sensitivity_rows.csv, tornado.csv, tornado.svg")
    return 0


if __name__ == "__main__":
    sys.exit(main())
