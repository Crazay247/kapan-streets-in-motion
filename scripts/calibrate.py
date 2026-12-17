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


def count_metrics(observed_counts: list[float], simulated_counts: list[float]) -> dict:
    """Volume metrics in counted pedestrians, plus a total-scaled comparison.

    The simulated pedestrian volume is a model output with its own scale
    (trip count), so the honest comparison has two readings:

    * **raw** - as produced; MAE/RMSE in counted walkers tell you the volume
      error a reader would see without any adjustment;
    * **scaled** - the simulated counts multiplied by one factor
      ``sum(observed)/sum(simulated)`` so the totals match. This is a volume
      calibration, not a fitted parameter, and it isolates *where* the
      walking goes from *how much* there is. It must be reported with the
      factor.

    MAPE is computed only over segments with a positive observed count (it
    is undefined at zero and unstable at small counts) and reported with the
    number of segments it used.
    """
    if len(observed_counts) != len(simulated_counts):
        raise ValueError("Count vectors must align segment for segment.")
    n = len(observed_counts)
    if n == 0:
        return {"n": 0, "total_observed": 0.0, "total_simulated": 0.0, "scale": None,
                "mae_count": None, "rmse_count": None,
                "mae_count_scaled": None, "rmse_count_scaled": None,
                "mape": None, "n_mape": 0, "bias_count": None}
    obs_total = float(sum(observed_counts))
    sim_total = float(sum(simulated_counts))
    scale = (obs_total / sim_total) if sim_total > 0 else None
    diffs = [o - s for o, s in zip(observed_counts, simulated_counts)]
    scaled_diffs = (
        [o - s * scale for o, s in zip(observed_counts, simulated_counts)]
        if scale is not None else []
    )
    ape = [abs(o - s) / o for o, s in zip(observed_counts, simulated_counts) if o > 0]
    return {
        "n": n,
        "total_observed": round(obs_total, 6),
        "total_simulated": round(sim_total, 6),
        "scale": None if scale is None else round(scale, 6),
        "mae_count": round(sum(abs(d) for d in diffs) / n, 6),
        "rmse_count": round(math.sqrt(sum(d * d for d in diffs) / n), 6),
        "mae_count_scaled": (round(sum(abs(d) for d in scaled_diffs) / n, 6)
                             if scaled_diffs else None),
        "rmse_count_scaled": (round(math.sqrt(sum(d * d for d in scaled_diffs) / n), 6)
                              if scaled_diffs else None),
        "mape": round(sum(ape) / len(ape), 6) if ape else None,
        "n_mape": len(ape),
        "bias_count": round(sum(diffs) / n, 6),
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
        return {"n": 0, "rmse_share": None, "mae_share": None, "pearson": None,
                "spearman": None, "mae_count": None, "rmse_count": None,
                "mae_count_scaled": None, "rmse_count_scaled": None,
                "mape": None, "n_mape": 0}
    obs_total = sum(obs_counts[k] for k in keys)
    sim_total = sum(sim_counts[k] for k in keys)
    if obs_total <= 0 or sim_total <= 0:
        raise ValueError("Matched segment counts must sum to a positive total.")
    share = pair_metrics(
        [obs_counts[k] / obs_total for k in keys],
        [sim_counts[k] / sim_total for k in keys],
    )
    counts = count_metrics(
        [obs_counts[k] for k in keys],
        [sim_counts[k] for k in keys],
    )
    counts.pop("total_observed"), counts.pop("total_simulated")
    return share | counts


def segment_table(
    observed: pd.DataFrame,
    simulated: dict[tuple[str, str], float],
    *,
    train: list[tuple[str, str]] = (),
    holdout: list[tuple[str, str]] = (),
) -> pd.DataFrame:
    """Per-segment comparison: one row per observed segment.

    Keyed on the junction ids, so it joins straight onto
    ``kapan_block.geojson`` in QGIS, or into pandas for residual plots.
    """
    split = {tuple(k): "holdout" for k in holdout} | {tuple(k): "train" for k in train}
    obs = {(r.u, r.v): float(r.count) for r in observed.itertuples(index=False)}
    sim = {canonical_key(u, v): float(c) for (u, v), c in simulated.items()}
    obs_total = sum(obs.values())
    sim_total = sum(sim.values())
    rows = []
    for key in sorted(obs):
        o, s = obs[key], sim.get(key, 0.0)
        rows.append({
            "u": key[0], "v": key[1],
            "observed": o,
            "simulated": round(s, 6),
            "observed_share": round(o / obs_total, 8) if obs_total else None,
            "simulated_share": round(s / sim_total, 8) if sim_total else None,
            "residual_share": (round(o / obs_total - s / sim_total, 8)
                               if obs_total and sim_total else None),
            "split": split.get(key, ""),
        })
    return pd.DataFrame(rows)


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
    def fmt(v):  # noqa: B023 - inline formatting helper
        return "–" if v is None else f"{v:g}"

    lines = [
        "# Calibration comparison report",
        "",
        f"- Status: **{report['status']}** (calibrated: {report['calibrated']})",
        f"- Note: {report['note']}",
        f"- Split seed: {report['seed']}, hold-out fraction: {report['holdout_frac']}",
        f"- Matched segments: {report['n_observed_segments']} "
        f"(train {len(report['train_segments'])}, hold-out {len(report['holdout_segments'])})",
        "",
        "## Share agreement (where walking goes)",
        "",
        "| Subset | n | RMSE (share) | MAE (share) | Pearson | Spearman |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for name, m in report["metrics"].items():
        lines.append(
            f"| {name} | {m['n']} | {fmt(m['rmse_share'])} | {fmt(m['mae_share'])} "
            f"| {fmt(m['pearson'])} | {fmt(m['spearman'])} |"
        )
    lines += [
        "",
        "Shares are each side's count divided by its own matched-segment total,",
        "so this reading is about *where* walking goes, not the counted volume.",
        "",
        "## Volume error (counted pedestrians)",
        "",
        "| Subset | n | MAE | RMSE | scale | MAE (scaled) | RMSE (scaled) | MAPE (n) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, m in report["metrics"].items():
        lines.append(
            f"| {name} | {m['n']} | {fmt(m.get('mae_count'))} | {fmt(m.get('rmse_count'))} "
            f"| {fmt(m.get('scale'))} | {fmt(m.get('mae_count_scaled'))} "
            f"| {fmt(m.get('rmse_count_scaled'))} | {fmt(m.get('mape'))} ({m.get('n_mape', 0)}) |"
        )
    lines += [
        "",
        "Scaled metrics multiply the simulated counts by one factor",
        "(`sum(observed)/sum(simulated)`) so the totals match: a volume",
        "calibration, not a fitted parameter, and the factor is shown. MAPE uses",
        "only segments with a positive observed count (undefined at zero and",
        "unstable at small counts). The per-segment table is `segments.csv`.",
        "",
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

    observed = load_observed(args.observed)
    simulated = load_simulated(args.simulated)
    report = compare(observed, simulated, seed=args.seed, holdout_frac=args.holdout_frac)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.out_dir / "report.md").write_text(_report_md(report), encoding="utf-8")
    segment_table(
        observed, simulated,
        train=[tuple(s.split("|")) for s in report["train_segments"]],
        holdout=[tuple(s.split("|")) for s in report["holdout_segments"]],
    ).to_csv(args.out_dir / "segments.csv", index=False)
    print(f"status: {report['status']} (calibrated: {report['calibrated']})")
    print(f"wrote {args.out_dir / 'report.json'}, report.md and segments.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
