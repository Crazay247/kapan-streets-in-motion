"""Calibration harness: simulated edge counts vs observed pedestrian counts.

This harness *compares*; it never tunes a weight. It exists so that, when
real field counts exist, the comparison is honest: a recorded train/hold-out
split of segments, scale-free share metrics (RMSE, Pearson, Spearman rank
agreement), and a hard refusal to use the word "calibrated" for anything
that did not run on real observed data.

Observed-count contract (also in ``data/README.md`` and
``data/observed_counts_template.csv``)::

    edge_u, edge_v, segment_name, count_start, count_end, count,
    method, date, counter, weather, data_kind

``edge_u``/``edge_v`` are junction ids from ``kapan_block.csv`` (either
order). ``data_kind`` is ``real``, ``synthetic`` or ``template``. Simulated
input is an ``edges.csv`` (``count``) or ensemble ``edges.csv``
(``mean_count``) from a model run - never a per-profile table.

Usage::

    uv run python scripts/calibrate.py --observed counts.csv \
        --simulated outputs/.../edges.csv --out-dir outputs/calibration/<stamp>
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REQUIRED_OBSERVED = {"edge_u", "edge_v", "count", "data_kind"}
ALLOWED_KINDS = {"real", "synthetic", "template"}


def canonical_key(u: object, v: object) -> tuple[str, str]:
    a, b = str(u).strip(), str(v).strip()
    return (a, b) if a <= b else (b, a)


def _ranks(values: list[float]) -> list[float]:
    """Average ranks (1 = smallest), ties shared."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        average = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = average
        i = j + 1
    return ranks


def _pearson(a: list[float], b: list[float]) -> float | None:
    if len(a) < 2:
        return None
    ma = sum(a) / len(a)
    mb = sum(b) / len(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den_a = sum((x - ma) ** 2 for x in a)
    den_b = sum((y - mb) ** 2 for y in b)
    if den_a <= 0 or den_b <= 0:
        return None
    return num / math.sqrt(den_a * den_b)


def pair_metrics(observed_shares: list[float], simulated_shares: list[float]) -> dict:
    """RMSE/MAE/Pearson/Spearman between two aligned share vectors."""
    if len(observed_shares) != len(simulated_shares):
        raise ValueError("Share vectors must align segment for segment.")
    n = len(observed_shares)
    if n == 0:
        return {"n": 0, "rmse_share": None, "mae_share": None, "pearson": None, "spearman": None}
    diffs = [o - s for o, s in zip(observed_shares, simulated_shares)]
    return {
        "n": n,
        "rmse_share": round(math.sqrt(sum(d * d for d in diffs) / n), 6),
        "mae_share": round(sum(abs(d) for d in diffs) / n, 6),
        "pearson": (None if (p := _pearson(observed_shares, simulated_shares)) is None
                    else round(p, 6)),
        "spearman": (None if (s := _pearson(_ranks(observed_shares), _ranks(simulated_shares))) is None
                     else round(s, 6)),
    }


def normalise_observed(frame: pd.DataFrame) -> pd.DataFrame:
    """Validate + canonicalise an observed-counts table to u/v/count/data_kind."""
    missing = REQUIRED_OBSERVED - set(frame.columns)
    if missing:
        raise ValueError(
            f"Observed counts are missing columns {sorted(missing)}; "
            "see data/observed_counts_template.csv for the contract."
        )
    out = pd.DataFrame({
        "u": frame["edge_u"].map(lambda x: str(x).strip()),
        "v": frame["edge_v"].map(lambda x: str(x).strip()),
        "count": pd.to_numeric(frame["count"], errors="raise").astype(float),
        "data_kind": frame["data_kind"].map(lambda x: str(x).strip().lower()),
    })
    bad = set(out["data_kind"]) - ALLOWED_KINDS
    if bad:
        raise ValueError(f"data_kind values {sorted(bad)} not in {sorted(ALLOWED_KINDS)}.")
    if (out["count"] < 0).any():
        raise ValueError("Observed counts cannot be negative.")
    keys = [canonical_key(u, v) for u, v in zip(out["u"], out["v"])]
    out["u"] = [k[0] for k in keys]
    out["v"] = [k[1] for k in keys]
    grouped = out.groupby(["u", "v"], as_index=False).agg(
        count=("count", "sum"), data_kind=("data_kind", "first")
    )
    # A segment counted twice under different kinds is a contract error.
    kinds = out.groupby(["u", "v"])["data_kind"].nunique()
    if (kinds > 1).any():
        raise ValueError("A segment appears with more than one data_kind; split the files.")
    return grouped.sort_values(["u", "v"]).reset_index(drop=True)


def load_observed(path: Path) -> pd.DataFrame:
    return normalise_observed(pd.read_csv(path))


def load_simulated(path: Path) -> dict[tuple[str, str], float]:
    frame = pd.read_csv(path)
    if "profile" in frame.columns:
        raise ValueError(
            "Per-profile edge tables cannot calibrate total counts; "
            "pass edges.csv (count) or ensemble edges.csv (mean_count)."
        )
    column = "count" if "count" in frame.columns else (
        "mean_count" if "mean_count" in frame.columns else None
    )
    if column is None or not {"u", "v"} <= set(frame.columns):
        raise ValueError(f"{path.name} needs u, v and a count (or mean_count) column.")
    totals: dict[tuple[str, str], float] = {}
    for _idx, row in frame.iterrows():
        key = canonical_key(row["u"], row["v"])
        totals[key] = totals.get(key, 0.0) + float(row[column])
    return totals


def _subset_metrics(keys, obs_counts, sim_counts) -> dict:
    if not keys:
        return {"n": 0, "rmse_share": None, "mae_share": None, "pearson": None, "spearman": None}
    obs_total = sum(obs_counts[k] for k in keys)
    sim_total = sum(sim_counts[k] for k in keys)
    if obs_total <= 0 or sim_total <= 0:
        raise ValueError("Matched segment counts must sum to a positive total.")
    return pair_metrics(
        [obs_counts[k] / obs_total for k in keys],
        [sim_counts[k] / sim_total for k in keys],
    )


def compare(
    observed: pd.DataFrame,
    simulated: dict[tuple[str, str], float],
    *,
    seed: int = 0,
    holdout_frac: float = 0.3,
) -> dict:
    """Compare observed vs simulated segment shares, with a recorded split."""
    if not (0.0 < holdout_frac < 1.0):
        raise ValueError(f"holdout_frac must be in (0, 1), got {holdout_frac}.")
    obs_counts = {(r.u, r.v): float(r.count) for r in observed.itertuples(index=False)}
    simulated = {
        canonical_key(u, v): float(total) for (u, v), total in simulated.items()
    }
    kinds = {str(k).lower() for k in observed["data_kind"]}
    unmatched = sorted(set(obs_counts) - set(simulated))
    if unmatched:
        pretty = ", ".join(f"{u}-{v}" for u, v in unmatched[:8])
        raise ValueError(
            f"{len(unmatched)} observed segment(s) are not in the simulated "
            f"network (first: {pretty}). Fix the junction ids before comparing."
        )
    keys = sorted(obs_counts)
    shuffled = random.Random(int(seed)).sample(keys, len(keys))
    n_holdout = int(round(holdout_frac * len(keys)))
    holdout = sorted(shuffled[:n_holdout])
    train = sorted(shuffled[n_holdout:])

    if kinds == {"real"}:
        status, calibrated = "calibrated_on_real_data", True
    elif kinds == {"synthetic"}:
        status, calibrated = "synthetic_test_only", False
    else:
        status, calibrated = "not_calibrated", False

    return {
        "status": status,
        "calibrated": calibrated,
        "note": (
            "Comparison only - this harness tunes no weights, so even a "
            "real-data run is a validation comparison, not a fitted calibration."
            if calibrated else
            "Refusing the label 'calibrated': observed data are not exclusively "
            "real field counts."
        ),
        "seed": int(seed),
        "holdout_frac": float(holdout_frac),
        "n_observed_segments": len(keys),
        "n_simulated_segments_total": len(simulated),
        "train_segments": [f"{u}|{v}" for u, v in train],
        "holdout_segments": [f"{u}|{v}" for u, v in holdout],
        "metrics": {
            "overall": _subset_metrics(keys, obs_counts, simulated),
            "train": _subset_metrics(train, obs_counts, simulated),
            "holdout": _subset_metrics(holdout, obs_counts, simulated),
        },
    }


def _report_md(report: dict) -> str:
    lines = [
        "# Calibration comparison report",
        "",
        f"- Status: **{report['status']}** (calibrated: {report['calibrated']})",
        f"- Note: {report['note']}",
        f"- Split seed: {report['seed']}, hold-out fraction: {report['holdout_frac']}",
        f"- Matched segments: {report['n_observed_segments']} "
        f"(train {len(report['train_segments'])}, hold-out {len(report['holdout_segments'])})",
        "",
        "| Subset | n | RMSE (share) | MAE (share) | Pearson | Spearman |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, m in report["metrics"].items():
        def fmt(v):  # noqa: B023 - inline formatting helper
            return "–" if v is None else f"{v:g}"
        lines.append(
            f"| {name} | {m['n']} | {fmt(m['rmse_share'])} | {fmt(m['mae_share'])} "
            f"| {fmt(m['pearson'])} | {fmt(m['spearman'])} |"
        )
    lines += [
        "",
        "Shares are each side's count divided by its own matched-segment total,",
        "so the comparison is about *where* walking goes, not the counted volume.",
        "Held-out segments were not available for any judgement made on the train set.",
        "",
        "## Hold-out segments",
        "",
        *[f"- `{s}`" for s in report["holdout_segments"]],
        "",
        "Demonstration model: behavioural weights are priors, not measured behaviour.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare simulated vs observed segment counts.")
    parser.add_argument("--observed", type=Path, required=True)
    parser.add_argument("--simulated", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--holdout-frac", type=float, default=0.3)
    args = parser.parse_args(argv)

    report = compare(
        load_observed(args.observed),
        load_simulated(args.simulated),
        seed=args.seed,
        holdout_frac=args.holdout_frac,
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.out_dir / "report.md").write_text(_report_md(report), encoding="utf-8")
    print(f"status: {report['status']} (calibrated: {report['calibrated']})")
    print(f"wrote {args.out_dir / 'report.json'} and report.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
