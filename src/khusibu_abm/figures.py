"""A8: publication-style figures from saved A2-A7 outputs.

Every figure carries its data label in the title (SYNTHETIC for the
demonstration dataset), a source line with sample size, and axis
units. Figures are rebuilt by ``khusibu_abm.rebuild``; they are never
drawn from raw records directly.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from matplotlib.colors import LogNorm  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from .features import projected_rings  # noqa: E402
from .loader import KhusibuDataset  # noqa: E402


def _finish(fig, ax, out: Path, *, title: str, label: str, source_note: str) -> Path:
    prefix = f"{label} — " if label == "SYNTHETIC" else ""
    fig.suptitle(f"{prefix}{title}", fontsize=11)
    fig.text(0.01, 0.005, source_note, fontsize=7, ha="left", va="bottom")
    fig.tight_layout(rect=[0, 0.05, 1, 0.94])
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=150)
    plt.close(fig)
    return out


def fig_price_over_time(
    yearly: pd.DataFrame, out: str | Path, *, label: str = "observed",
    source_note: str = "", area_group: str = "khusibu",
    price_type: str = "recorded_sale",
) -> Path:
    data = yearly[
        (yearly["area_group"] == area_group)
        & (yearly["price_type"] == price_type)
    ].sort_values("year")
    fig, ax = plt.subplots(figsize=(8, 4.5))
    if len(data):
        ax.plot(data["year"], data["market_median_npr_m2"], marker="o",
                label="Market median")
        ax.plot(data["year"], data["govt_median_npr_m2"], marker="s",
                label="Government median")
    ax.set_xlabel("Year")
    ax.set_ylabel("NPR per m2 (median)")
    ax.set_title("Market and government median land prices")
    ax.legend(frameon=False)
    ax.grid(True, alpha=0.25)
    return _finish(fig, ax, out, title="Market and government median land prices",
                   label=label, source_note=source_note)


def fig_price_gap_map(
    dataset: KhusibuDataset, out: str | Path, *, label: str = "observed",
    source_note: str = "",
) -> Path:
    """Plot polygons coloured by latest market/government price ratio."""
    rates = dataset.assessed_rates
    if rates is not None and len(rates) and "rate_year" in rates:
        latest = rates.sort_values("rate_year").groupby("plot_id")[
            "assessed_rate_npr_per_m2"].last()
    elif rates is not None and len(rates):
        latest = rates.groupby("plot_id")["assessed_rate_npr_per_m2"].last()
    else:
        latest = pd.Series(dtype=float)
    tx = dataset.transactions
    if tx is not None and len(tx) and "price_type" in tx:
        recorded = tx[tx["price_type"] == "recorded_sale"]
        market = recorded.groupby("plot_id")["price_per_m2"].median() if len(recorded) else pd.Series(dtype=float)
    else:
        market = pd.Series(dtype=float)

    patches: list[np.ndarray] = []
    colors: list[float] = []
    unpriced: list[np.ndarray] = []
    for plot in sorted(dataset.plots, key=lambda p: p.plot_id):
        for ring in projected_rings(plot.geometry):
            poly = np.asarray(ring)
            govt = float(latest[plot.plot_id]) if plot.plot_id in latest.index else math.nan
            mkt = float(market[plot.plot_id]) if plot.plot_id in market.index else math.nan
            if math.isfinite(govt) and govt > 0 and math.isfinite(mkt):
                patches.append(poly)
                colors.append(mkt / govt)
            else:
                unpriced.append(poly)

    fig, ax = plt.subplots(figsize=(8, 6))
    if patches:
        coll = PolyCollection(
            patches, cmap="viridis", norm=LogNorm(vmin=0.5, vmax=4.0),
            edgecolor="white", linewidth=0.3)
        coll.set_array(np.array(colors))
        ax.add_collection(coll)
        fig.colorbar(coll, ax=ax, label="Market / government ratio (log scale)")
    if unpriced:
        grey = PolyCollection(unpriced, facecolor="#cccccc", hatch="///",
                              edgecolor="white", linewidth=0.3)
        ax.add_collection(grey)
    ax.autoscale_view()
    ax.set_aspect("equal")
    ax.set_xlabel("UTM 45N east (m)")
    ax.set_ylabel("UTM 45N north (m)")
    ax.set_title("Price gap by plot (grey hatched = unpriced)")
    ax.annotate("N", xy=(0.97, 0.92), xycoords="axes fraction",
                ha="center", va="center", fontsize=11, fontweight="bold")
    ax.annotate("", xy=(0.97, 0.90), xytext=(0.97, 0.82),
                xycoords="axes fraction",
                arrowprops=dict(arrowstyle="->", lw=1.2))
    ax.ticklabel_format(useOffset=False)
    return _finish(fig, ax, out, title="Price gap by plot", label=label,
                   source_note=source_note)


def fig_price_vs_river(
    frame: pd.DataFrame, out: str | Path, *, label: str = "observed",
    source_note: str = "",
) -> Path:
    data = frame.dropna(subset=["dist_river_m", "price_per_m2"])
    fig, ax = plt.subplots(figsize=(8, 4.5))
    if len(data):
        ax.scatter(data["dist_river_m"], data["price_per_m2"], s=18, alpha=0.7)
    ax.set_yscale("log")
    ax.set_xlabel("Distance to river (m)")
    ax.set_ylabel("Price (NPR per m2, log scale)")
    ax.set_title("Price against distance to river")
    ax.grid(True, alpha=0.25, which="both")
    return _finish(fig, ax, out, title="Price against distance to river",
                   label=label, source_note=source_note)


def fig_coefficient_plot(
    coefficients: pd.DataFrame, out: str | Path, *, label: str = "observed",
    source_note: str = "",
) -> Path:
    data = coefficients.copy()
    # Drop the intercept and spatial-lag rows from the display.
    data = data[~data["term"].astype(str).isin(["const", "spatial_lag_rho"])]
    data = data.sort_values("coef")
    fig, ax = plt.subplots(figsize=(8, max(3.0, 0.45 * len(data) + 1.5)))
    if len(data):
        y = np.arange(len(data))
        xerr = np.vstack([
            data["coef"] - data["ci_low"],
            data["ci_high"] - data["coef"],
        ])
        ax.errorbar(data["coef"], y, xerr=xerr, fmt="o", capsize=3)
        ax.set_yticks(y)
        ax.set_yticklabels(data["term"].astype(str))
    ax.axvline(0, color="black", lw=0.8)
    ax.set_xlabel("Coefficient (log price per m2)")
    ax.set_title("Hedonic coefficients with 95% intervals")
    ax.grid(True, axis="x", alpha=0.25)
    return _finish(fig, ax, out, title="Hedonic coefficients with 95% intervals",
                   label=label, source_note=source_note)


def fig_predicted_vs_observed(
    predictions: pd.DataFrame, out: str | Path, *, label: str = "observed",
    source_note: str = "",
) -> Path:
    fig, ax = plt.subplots(figsize=(8, 4.5))
    if len(predictions):
        ax.scatter(predictions["observed_price_per_m2"],
                   predictions["predicted_price_per_m2"], s=18, alpha=0.7)
        lo = min(predictions["observed_price_per_m2"].min(),
                 predictions["predicted_price_per_m2"].min())
        hi = max(predictions["observed_price_per_m2"].max(),
                 predictions["predicted_price_per_m2"].max())
        ax.plot([lo, hi], [lo, hi], color="black", lw=0.8)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Observed price (NPR per m2, log scale)")
    ax.set_ylabel("Predicted price (NPR per m2, log scale)")
    ax.set_title("Predicted against observed prices")
    ax.grid(True, alpha=0.25, which="both")
    return _finish(fig, ax, out, title="Predicted against observed prices",
                   label=label, source_note=source_note)


def fig_scenario_ranges(
    summary: pd.DataFrame, out: str | Path, *, label: str = "observed",
    source_note: str = "",
) -> Path:
    data = summary.sort_values("median_change_pct")
    fig, ax = plt.subplots(figsize=(8, max(3.0, 0.5 * len(data) + 1.5)))
    if len(data):
        y = np.arange(len(data))
        xerr = np.vstack([
            data["median_change_pct"] - data["p10_change_pct"],
            data["p90_change_pct"] - data["median_change_pct"],
        ])
        ax.errorbar(data["median_change_pct"], y, xerr=xerr, fmt="o", capsize=3)
        ax.set_yticks(y)
        ax.set_yticklabels(data["scenario"].astype(str))
    ax.axvline(0, color="black", lw=0.8)
    ax.set_xlabel("Median paired price change (%) — p10 to p90 across seeds")
    ax.set_title("Scenario price changes across seeds")
    ax.grid(True, axis="x", alpha=0.25)
    return _finish(fig, ax, out, title="Scenario price changes across seeds",
                   label=label, source_note=source_note)
