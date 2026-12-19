"""Four thesis analyses the R pipeline does not cover, plus the quake breakdown.

Everything produced here describes the **simulation under hand-set priors** -
not observed pedestrian behaviour in Kapan. Every table and figure carries
that label, and every interval is a statement about the model's internal
behaviour, never an inference about real walkers.

Baseline mode (default), on the demonstrated day scenario:

  A. Detour ratio / circuity per profile - ``travelled_m`` against the true
     shortest-path distance for the same OD pair on the same lanes the walker
     may use (same containment/knowledge filters), as an ECDF by profile and a
     1:1 scatter. The clearest evidence for the thesis's central claim (people
     trade distance for safety/lighting).
  B. Unlit-exposure distribution - ECDF of ``unlit_m / travelled_m`` by
     profile plus the share of trips with zero unlit exposure. C2 in R shows
     one bar; this shows the shape.
  C. Travel-time decomposition - ``travel_min ~ profile + travelled_m``, so
     "this profile is intrinsically slower" is separated from "this profile
     drew longer trips". Coefficients with 95% CIs, labelled as describing
     the simulation.
  D. Variation panel - ``lane_factor``, ``leader_gap_m`` and the accompanied
     share by profile: proof the heterogeneity layer produces per-agent
     variation, not per-profile constants.

Quake mode (``--quake``) advances the real earthquake case past both
aftershocks through the website API and writes:

    quake-export.zip            the standard run artefacts (incl. summary)
    quake_by_profile.csv        evacuation outcomes broken out by profile
    quake_by_profile.png        arrived / unfinished and travel-time spread

Usage::

    uv run python scripts/analysis_extras.py
    uv run python scripts/analysis_extras.py --quake
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
for extra in (REPO_ROOT / "src", REPO_ROOT / "scripts"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from scipy import stats  # noqa: E402

from kapan_abm.demand import gravity_trips, load_node_table  # noqa: E402
from kapan_abm.model import KapanModel  # noqa: E402
from kapan_abm.profiles import PROFILES  # noqa: E402
from kapan_abm.scenarios import SCENARIOS, apply_scenario  # noqa: E402
from export_analysis import OD_SEED, fresh_network  # noqa: E402

DATA = REPO_ROOT / "data" / "processed"
EDGE_CSV = DATA / "kapan_block.csv"
NODE_CSV = DATA / "kapan_nodes.csv"
OUT_ROOT = REPO_ROOT / "outputs" / "analysis_extras"

#: Okabe-Ito tones, the same six the web view assigns to the profiles.
PROFILE_TONE = {
    "P0_male": "#0072B2", "P1_female": "#009E73", "P2_child": "#E69F00",
    "P3_elderly": "#D55E00", "P4_pwd": "#CC79A7", "P5_sexual_minority": "#56B4E9",
}
PROFILE_ORDER = list(PROFILE_TONE)

#: Printed on every figure and in every table's manifest entry.
LABEL = "Simulated under demonstration priors - not observed pedestrian behaviour"

#: Cost weights zeroed to obtain the length-shortest path on the SAME lane set
#: a profile may use (route knowledge and containment are left untouched).
_ZERO_COST = dict(w_unlit=0.0, w_crowding=0.0, w_uphill=0.0, w_downhill=0.0,
                  step_penalty_m=0.0, w_surveillance=0.0, w_width=0.0,
                  w_visibility=0.0, w_fatigue=0.0)


# ---------------------------------------------------------------------------
# Pure computations (unit-tested without a model)
# ---------------------------------------------------------------------------
def detour_ratio(travelled_m, shortest_m) -> np.ndarray:
    """Walked distance over shortest-path distance; NaN where shortest is 0."""
    walked = np.asarray(travelled_m, dtype=float)
    shortest = np.asarray(shortest_m, dtype=float)
    out = np.full(walked.shape, np.nan)
    ok = shortest > 0
    out[ok] = walked[ok] / shortest[ok]
    return out


def ecdf(values) -> tuple[np.ndarray, np.ndarray]:
    """Sorted values and their cumulative share (for step plots)."""
    v = np.sort(np.asarray(values, dtype=float))
    v = v[np.isfinite(v)]
    if not len(v):
        return v, v
    return v, np.arange(1, len(v) + 1) / len(v)


def unlit_summary(shares, profiles) -> pd.DataFrame:
    """Per-profile unlit-share quantiles plus the zero-exposure share."""
    frame = pd.DataFrame({"profile": list(profiles), "share": np.asarray(shares, float)})
    rows = []
    for name in PROFILE_ORDER:
        s = frame.loc[frame["profile"] == name, "share"]
        rows.append({
            "profile": name, "n": int(len(s)),
            "zero_unlit_share": round(float((s <= 0).mean()), 4) if len(s) else np.nan,
            "median": round(float(s.median()), 4) if len(s) else np.nan,
            "p90": round(float(s.quantile(0.9)), 4) if len(s) else np.nan,
            "mean": round(float(s.mean()), 4) if len(s) else np.nan,
        })
    return pd.DataFrame(rows)


def ols_with_ci(y, X, names, alpha: float = 0.05) -> pd.DataFrame:
    """Classical OLS with two-sided t intervals (no inference about Kapan)."""
    y = np.asarray(y, dtype=float)
    X = np.asarray(X, dtype=float)
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    dof = len(y) - X.shape[1]
    sigma2 = float(resid @ resid) / dof
    cov = sigma2 * np.linalg.pinv(X.T @ X)
    se = np.sqrt(np.diag(cov))
    t = stats.t.ppf(1 - alpha / 2, dof)
    return pd.DataFrame({"term": names, "estimate": beta, "se": se,
                         "ci_low": beta - t * se, "ci_high": beta + t * se})


# ---------------------------------------------------------------------------
# Baseline run
# ---------------------------------------------------------------------------
def run_baseline(n_trips: int, seed: int, scenario: str = "day",
                 strict_accessibility: bool = False) -> KapanModel:
    network = fresh_network()
    apply_scenario(network, SCENARIOS[scenario])
    nodes = load_node_table(NODE_CSV)
    trips = gravity_trips(nodes, np.random.default_rng(OD_SEED), n_trips,
                          origin_mask=nodes["core"].astype(bool).to_numpy())
    model = KapanModel(network=network, trips=trips,
                       profile_mix=SCENARIOS[scenario].mix(), rng=seed,
                       strict_accessibility=strict_accessibility)
    model.run_until_clear(max_steps=720)
    return model


def shortest_lengths(model: KapanModel, pairs: pd.DataFrame) -> pd.Series:
    """Length-shortest path metres per (profile, origin, destination)."""
    out = {}
    for name in PROFILES:
        prefs = replace(PROFILES[name].prefs, **_ZERO_COST)
        subset = pairs[pairs["profile"] == name]
        for origin, destination in zip(subset["origin"], subset["destination"]):
            key = (name, origin, destination)
            if key in out:
                continue
            path = model.find_route(prefs, origin, destination)
            if not path:
                out[key] = np.nan
                continue
            out[key] = sum(float(model.graph[u][v]["length_m"])
                           for u, v in zip(path, path[1:]))
    return pd.Series(out, name="shortest_m")


def figure_label(fig) -> None:
    fig.text(0.99, 0.005, LABEL, ha="right", va="bottom",
             fontsize=6.5, color="#8a8478")


def analyse_baseline(out: Path, n_trips: int, seed: int, scenario: str = "day",
                     strict_accessibility: bool = False) -> dict:
    model = run_baseline(n_trips, seed, scenario, strict_accessibility)
    trips = model.trip_table()
    arrived = trips[trips["arrived"]].copy()
    arrived["unlit_share"] = arrived["unlit_m"] / arrived["travelled_m"].clip(lower=1e-9)

    # A - detour / circuity.
    shortest = shortest_lengths(model, arrived[["profile", "origin", "destination"]])
    arrived["shortest_m"] = [
        shortest.get((p, o, d), np.nan)
        for p, o, d in zip(arrived["profile"], arrived["origin"], arrived["destination"])
    ]
    arrived["detour_ratio"] = detour_ratio(arrived["travelled_m"], arrived["shortest_m"])
    arrived[["agent_id", "profile", "origin", "destination", "travelled_m",
             "shortest_m", "detour_ratio"]].to_csv(out / "A_detour_ratio.csv", index=False)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.2), gridspec_kw={"width_ratios": [1, 1.2]})
    for name in PROFILE_ORDER:
        s = arrived.loc[arrived["profile"] == name, "detour_ratio"].dropna()
        x, y = ecdf(s)
        ax1.step(x, y, where="post", color=PROFILE_TONE[name], lw=1.6,
                 label=f"{name} ({len(s)})")
    ax1.axvline(1.0, color="#8a8478", lw=0.8, ls="--")
    ax1.set_xlabel("detour ratio  (walked m / shortest-path m)")
    ax1.set_ylabel("cumulative share of trips")
    ax1.set_title("A1  Detour ratio by profile", loc="left", fontsize=10, fontweight="bold")
    ax1.legend(fontsize=6.5, frameon=False)
    for name in PROFILE_ORDER:
        s = arrived[arrived["profile"] == name].dropna(subset=["shortest_m"])
        ax2.scatter(s["shortest_m"], s["travelled_m"], s=5, alpha=0.5,
                    color=PROFILE_TONE[name], label=name)
    lim = [0, float(max(arrived["shortest_m"].max(), arrived["travelled_m"].max())) * 1.03]
    ax2.plot(lim, lim, color="#8a8478", lw=0.8, ls="--")
    ax2.set_xlim(lim); ax2.set_ylim(lim)
    ax2.set_xlabel("shortest-path m"); ax2.set_ylabel("walked m")
    ax2.set_title("A2  Walked vs shortest, 1:1 line", loc="left", fontsize=10, fontweight="bold")
    figure_label(fig)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(out / "A_detour_ratio.png", dpi=200)
    plt.close(fig)

    # B - unlit exposure distribution.
    summary_b = unlit_summary(arrived["unlit_share"], arrived["profile"])
    summary_b.to_csv(out / "B_unlit_exposure.csv", index=False)
    fig, ax = plt.subplots(figsize=(7.4, 4.2))
    for name in PROFILE_ORDER:
        s = arrived.loc[arrived["profile"] == name, "unlit_share"]
        x, y = ecdf(s)
        ax.step(x, y, where="post", color=PROFILE_TONE[name], lw=1.6, label=name)
    ax.set_xlabel("unlit share of the walked distance")
    ax.set_ylabel("cumulative share of trips")
    ax.set_title("B  Unlit exposure per trip by profile", loc="left", fontsize=10, fontweight="bold")
    ax.legend(fontsize=7, frameon=False)
    figure_label(fig)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(out / "B_unlit_exposure.png", dpi=200)
    plt.close(fig)

    # C - travel-time decomposition.
    dummies = pd.get_dummies(arrived["profile"]).astype(float)
    ref = "P0_male"
    terms = [f"{p} (vs {ref})" for p in PROFILE_ORDER[1:]]
    X = np.column_stack([np.ones(len(arrived)),
                         dummies[PROFILE_ORDER[1:]].to_numpy(),
                         arrived["travelled_m"].to_numpy()])
    coef = ols_with_ci(arrived["travel_min"], X, ["intercept", *terms, "travelled_m (per m)"])
    coef["note"] = LABEL
    coef.to_csv(out / "C_travel_time_decomposition.csv", index=False)
    fig, ax = plt.subplots(figsize=(7.4, 3.6))
    rows = coef.iloc[1:]
    ypos = np.arange(len(rows))[::-1]
    for y, (_, row) in zip(ypos, rows.iterrows()):
        color = PROFILE_TONE.get(row["term"].split(" ")[0], "#3a352c")
        ax.plot([row["ci_low"], row["ci_high"]], [y, y], color=color, lw=2.2)
        ax.plot(row["estimate"], y, "o", color=color, ms=6)
    ax.axvline(0, color="#8a8478", lw=0.8, ls="--")
    ax.set_yticks(ypos)
    ax.set_yticklabels(rows["term"], fontsize=8)
    ax.set_xlabel("effect on travel time, minutes (95% CI - describes the simulation, not Kapan)")
    ax.set_title("C  Travel-time decomposition: profile vs distance", loc="left",
                 fontsize=10, fontweight="bold")
    figure_label(fig)
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(out / "C_travel_time_decomposition.png", dpi=200)
    plt.close(fig)

    # D - variation panel.
    acc = (trips.groupby("profile")["accompanied"].mean()
           .reindex(PROFILE_ORDER).round(4).rename("accompanied_share"))
    acc.to_csv(out / "D_accompanied_share.csv")
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.4))
    for name in PROFILE_ORDER:
        s = trips.loc[trips["profile"] == name]
        axes[0].hist(s["lane_factor"], bins=24, histtype="step", lw=1.3,
                     color=PROFILE_TONE[name], label=name, density=True)
        axes[1].hist(s["leader_gap_m"], bins=24, histtype="step", lw=1.3,
                     color=PROFILE_TONE[name], density=True)
    axes[0].set_title("lane factor", fontsize=9)
    axes[1].set_title("leader gap (m)", fontsize=9)
    axes[2].bar(range(len(PROFILE_ORDER)), acc.to_numpy(),
                color=[PROFILE_TONE[p] for p in PROFILE_ORDER])
    axes[2].set_xticks(range(len(PROFILE_ORDER)))
    axes[2].set_xticklabels([p.split("_")[1] for p in PROFILE_ORDER], rotation=30, fontsize=7)
    axes[2].set_title("accompanied share", fontsize=9)
    axes[0].legend(fontsize=6, frameon=False)
    fig.suptitle("D  Per-agent variation by profile", x=0.01, ha="left",
                 fontsize=10, fontweight="bold")
    figure_label(fig)
    fig.tight_layout(rect=(0, 0.03, 1, 0.94))
    fig.savefig(out / "D_variation_panel.png", dpi=200)
    plt.close(fig)

    return {
        "trips": int(len(trips)),
        "arrived": int(trips["arrived"].sum()),
        "mean_detour_ratio": round(float(arrived["detour_ratio"].mean()), 4),
        "median_detour_ratio": round(float(arrived["detour_ratio"].median()), 4),
        "ols_slope_travelled_m": round(float(coef.loc[coef["term"] == "travelled_m (per m)", "estimate"].iloc[0]), 5),
    }


# ---------------------------------------------------------------------------
# Quake case through the website API
# ---------------------------------------------------------------------------
def export_quake(out: Path, n_trips: int = 1200, target_minute: int = 20) -> dict:
    website = REPO_ROOT / "website"
    if str(website) not in sys.path:
        sys.path.insert(0, str(website))
    import server  # noqa: E402  (FastAPI app; same path the page uses)
    from fastapi.testclient import TestClient  # noqa: E402

    client = TestClient(server.app)
    meta = client.get("/api/meta").json()
    quake = next(c for c in meta["cases"] if c["key"] == "earthquake")
    events = quake["events"]
    r = client.post("/api/reset", json={"scenario": "earthquake", "trips": n_trips, "seed": 0})
    r.raise_for_status()
    r = client.post("/api/step", json={
        "ticks": 0, "scenario": "earthquake", "seed": 0, "trips": n_trips,
        "minute": target_minute, "events": events,
    })
    r.raise_for_status()
    model = server.STATE.model
    payload = server._export_zip(model, {
        "scenario": "earthquake", "trips": n_trips, "w_unlit": None,
        "events": events, "lab": None,
    })
    (out / "quake-export.zip").write_bytes(payload)

    trips = model.trip_table()
    closed = {tuple(sorted((e["u"], e["v"]))) for e in events}

    def crossed(route) -> bool:
        if not isinstance(route, str):
            return False
        nodes = route.split(">")
        return any(tuple(sorted((u, v))) in closed for u, v in zip(nodes, nodes[1:]))

    trips["crossed_closed"] = trips["route"].map(crossed)
    rows = []
    for name, grp in trips.groupby("profile"):
        done = grp[grp["arrived"]]
        rows.append({
            "profile": name, "n": int(len(grp)),
            "arrived": int(grp["arrived"].sum()),
            "stranded": int(grp["stranded"].sum()),
            "unfinished_at_export": int((~grp["arrived"] & ~grp["stranded"]).sum()),
            "reroutes": int(grp["reroutes"].sum()),
            "crossed_closed_lane": int(grp["crossed_closed"].sum()),
            "mean_travel_min": round(float(done["travel_min"].mean() or 0), 2),
            "p90_travel_min": round(float(done["travel_min"].quantile(0.9) or 0), 2),
            "blockage_tolerance": PROFILES[name].prefs.blockage_tolerance,
        })
    by_profile = pd.DataFrame(rows).sort_values("profile")
    by_profile.to_csv(out / "quake_by_profile.csv", index=False)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.4, 3.8),
                                  gridspec_kw={"width_ratios": [1.15, 1]})
    x = np.arange(len(by_profile))
    ax1.bar(x - 0.2, by_profile["arrived"], width=0.38, label="arrived",
            color=[PROFILE_TONE[p] for p in by_profile["profile"]])
    ax1.bar(x + 0.2, by_profile["unfinished_at_export"], width=0.38,
            label=f"still walking at t+{target_minute}", color="#cfcabf")
    ax1.set_xticks(x)
    ax1.set_xticklabels([p.split("_")[1] for p in by_profile["profile"]], rotation=30, fontsize=7)
    ax1.set_title("Evacuation outcome by profile", fontsize=9, loc="left", fontweight="bold")
    ax1.legend(fontsize=7, frameon=False)
    for xi, (_, row) in zip(x, by_profile.iterrows()):
        ax2.plot([row["mean_travel_min"], row["p90_travel_min"]], [xi, xi],
                 color=PROFILE_TONE[row["profile"]], lw=2.4)
        ax2.plot(row["mean_travel_min"], xi, "o", color=PROFILE_TONE[row["profile"]], ms=5)
    ax2.set_yticks(x)
    ax2.set_yticklabels([p.split("_")[1] for p in by_profile["profile"]], fontsize=7)
    ax2.set_xlabel("minutes - dot mean, bar to p90")
    ax2.set_title("Evacuation time by profile", fontsize=9, loc="left", fontweight="bold")
    figure_label(fig)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(out / "quake_by_profile.png", dpi=200)
    plt.close(fig)

    return {
        "events": events,
        "zip_bytes": len(payload),
        "arrived": int(trips["arrived"].sum()),
        "stranded": int(trips["stranded"].sum()),
        "reroutes": int(trips["reroutes"].sum()),
        "by_profile": by_profile.to_dict(orient="records"),
    }


# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--quake", action="store_true",
                        help="export the earthquake case instead of the baseline analyses")
    parser.add_argument("--trips", type=int, default=1200)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--scenario", default="day",
                        help="baseline scenario key (day, night_spine, ...; default day)")
    parser.add_argument("--accessibility", choices=("soft", "strict"), default="soft",
                        help="soft = PWD pays a steep finite penalty on narrow lanes (default); "
                             "strict = those lanes are excluded (sensitivity, not the main claim)")
    parser.add_argument("--minute", type=int, default=20, help="quake: simulated minute to export")
    parser.add_argument("--out-dir", type=Path, default=OUT_ROOT)
    parser.add_argument("--experiment-id", default=None)
    args = parser.parse_args(argv)

    exp_id = args.experiment_id or datetime.now().strftime("%Y%m%d-%H%M%S") + (
        "_quake" if args.quake else "_extras")
    out = args.out_dir / exp_id
    out.mkdir(parents=True, exist_ok=True)

    if args.quake:
        result = export_quake(out, args.trips, args.minute)
    else:
        result = analyse_baseline(out, args.trips, args.seed, args.scenario,
                                  args.accessibility == "strict")

    manifest = {"experiment_id": exp_id, "label": LABEL,
                "scenario": "earthquake" if args.quake else args.scenario,
                "accessibility": args.accessibility,
                "seed": args.seed, "trips": args.trips, "result": result}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
