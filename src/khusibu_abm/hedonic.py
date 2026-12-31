"""A4: hedonic regression of log price per m2 (question 2).

Fits OLS with HC3 or block-clustered errors, reports VIF, residual
Moran's I (with a spatial-lag 2SLS refit when residuals cluster),
whole-block cross-validation against a median baseline, and refuses to
fit below 10 observations per predictor. One price type is fitted at a
time, or price type enters as a control; the mode is stated in every
output. Regression shows association, not cause.

Command line (SYNTHETIC demonstration data by default)::

    python -m khusibu_abm.hedonic --data data/khusibu/synthetic --out outputs/khusibu_hedonic
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.outliers_influence import variance_inflation_factor

from .synthetic import is_synthetic_dataset_dir

MIN_OBS_PER_PREDICTOR = 10

_BASE_PREDICTORS: list[tuple[str, str]] = [
    ("road_width_m", "road_width_m"),
    ("corner", "corner"),
    ("log_area_m2", "area_m2"),
    ("compactness", "compactness"),
    ("dist_river_m", "dist_river_m"),
    ("dist_services_m", "dist_services_m"),
    ("dist_open_space_m", "dist_open_space_m"),
    ("sun_hours", "sun_hours"),
]


class HedonicError(ValueError):
    """Raised when a hedonic fit must be refused and why."""


def _knn_weights(coords: np.ndarray, k: int = 5) -> np.ndarray:
    """Row-standardised k-nearest-neighbour weights (no self links)."""
    n = len(coords)
    if n < 3:
        return np.zeros((n, n))
    diff = coords[:, None, :] - coords[None, :, :]
    dist = np.sqrt((diff * diff).sum(axis=2))
    np.fill_diagonal(dist, np.inf)
    kk = max(1, min(k, n - 1))
    weights = np.zeros((n, n))
    idx = np.argpartition(dist, kk - 1, axis=1)[:, :kk]
    for i in range(n):
        weights[i, idx[i]] = 1.0
    sums = weights.sum(axis=1, keepdims=True)
    sums[sums == 0] = 1.0
    return weights / sums


def moran_i(
    residuals: np.ndarray | pd.Series,
    coords: np.ndarray | pd.DataFrame,
    *,
    permutations: int = 199,
    seed: int = 0,
) -> tuple[float, float]:
    """Moran's I for residuals at points, with a permutation p-value.

    Returns (statistic, two-sided permutation p-value). All-zero
    residuals return (0.0, 1.0).
    """
    e = np.asarray(residuals, dtype=float).ravel()
    xy = np.asarray(coords, dtype=float)
    n = len(e)
    denom = float(e @ e)
    if n < 3 or denom <= 0 or not math.isfinite(denom):
        return 0.0, 1.0
    w = _knn_weights(xy)
    total_w = float(w.sum())
    if total_w <= 0:
        return 0.0, 1.0
    observed = (n / total_w) * float(e @ w @ e) / denom
    rng = np.random.default_rng(seed)
    hits = 0
    for _ in range(permutations):
        perm = rng.permutation(e)
        value = (n / total_w) * float(perm @ w @ perm) / denom
        if abs(value) >= abs(observed):
            hits += 1
    p_value = (hits + 1) / (permutations + 1)
    return float(observed), float(p_value)


def _numeric(frame: pd.DataFrame, column: str) -> pd.Series:
    return pd.to_numeric(frame[column], errors="coerce")


@dataclass
class HedonicResult:
    coefficients: pd.DataFrame
    metrics: dict[str, Any]
    predictions: pd.DataFrame

    def to_files(self, out_dir: str | Path, *, label: str) -> dict[str, Path]:
        """Write coefficients/predictions CSVs and metrics JSON."""
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        coef = self.coefficients.copy()
        coef.insert(0, "label", label)
        pred = self.predictions.copy()
        pred.insert(0, "label", label)
        coef_path = out / "coefficients.csv"
        pred_path = out / "predictions.csv"
        coef.to_csv(coef_path, index=False)
        pred.to_csv(pred_path, index=False)
        metrics = dict(self.metrics)
        metrics["label"] = label
        metrics_path = out / "metrics.json"
        metrics_path.write_text(json.dumps(metrics, indent=2, default=str) + "\n",
                                encoding="utf-8")
        return {"coefficients": coef_path, "predictions": pred_path,
                "metrics": metrics_path}


def _prepare(frame: pd.DataFrame, *, price_type: str | None,
             include_price_type_control: bool):
    work = frame.copy()
    required = ["plot_id", "price_per_m2", "sale_year", "price_type"]
    missing_cols = [c for c in required if c not in work.columns]
    if missing_cols:
        raise HedonicError(f"missing required column(s): {', '.join(missing_cols)}")

    if price_type is not None and include_price_type_control:
        raise HedonicError(
            "price_type filter and price-type control cannot be combined; "
            "fit one price type, or fit all types with the control"
        )
    if price_type is not None:
        work = work[work["price_type"].astype(str) == str(price_type)]
        mode = f"single:{price_type}"
        control_terms: list[str] = []
    elif include_price_type_control:
        mode = "control"
        types = sorted(work["price_type"].dropna().astype(str).unique())
        control_terms = [f"price_type_{t}" for t in types[1:]]
    else:
        types = sorted(work["price_type"].dropna().astype(str).unique())
        if len(types) > 1:
            raise HedonicError(
                "multiple price_type values present "
                f"({', '.join(types)}); fit one price_type or set "
                "include_price_type_control=True"
            )
        mode = f"single:{types[0]}" if types else "single:"
        control_terms = []

    spec_cols = [src for _, src in _BASE_PREDICTORS]
    missing_spec = [c for c in spec_cols if c not in work.columns and c != "sun_hours"]
    if missing_spec:
        raise HedonicError(f"missing predictor column(s): {', '.join(missing_spec)}")

    work["log_price"] = np.log(_numeric(work, "price_per_m2"))
    work["log_area_m2"] = np.log(_numeric(work, "area_m2")) if "area_m2" in work else np.nan
    work["corner"] = _numeric(work, "corner") if "corner" in work else np.nan

    dropped: list[str] = []
    terms: list[str] = []
    for term, src in _BASE_PREDICTORS:
        col = "log_area_m2" if term == "log_area_m2" else src
        if col not in work.columns or _numeric(work, col).notna().sum() == 0:
            dropped.append(term)
            continue
        terms.append(term)

    years = sorted(work["sale_year"].dropna().astype(int).unique().tolist())
    year_terms = [f"year_{y}" for y in years[1:]]

    used_cols = ["log_price"] + [
        ("log_area_m2" if t == "log_area_m2" else t) for t in terms
    ]
    work = work.dropna(subset=used_cols)
    work = work[np.isfinite(work["log_price"])]

    design = pd.DataFrame(index=work.index)
    for term in terms:
        col = "log_area_m2" if term == "log_area_m2" else term
        design[term] = _numeric(work, col).astype(float)
    for y in years[1:]:
        design[f"year_{y}"] = (work["sale_year"].astype(int) == y).astype(float)
    if include_price_type_control:
        types_all = sorted(work["price_type"].astype(str).unique())
        # Natural reference category first: recorded_sale when present.
        if "recorded_sale" in types_all:
            types_all = ["recorded_sale"] + [t for t in types_all if t != "recorded_sale"]
        for t in types_all[1:]:
            design[f"price_type_{t}"] = (work["price_type"].astype(str) == t).astype(float)
    all_terms = list(design.columns)
    return work, design, all_terms, mode, dropped


def _hash_frame(frame: pd.DataFrame, columns: list[str]) -> str:
    parts = [c for c in columns if c in frame.columns]
    ordered = frame.sort_values("plot_id") if "plot_id" in parts else frame
    text = ordered[parts].to_csv(index=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _spatial_lag_2sls(y: np.ndarray, x_with_const: np.ndarray,
                        weights: np.ndarray):
    """Spatial lag via 2SLS: regressors [X, Wy], instruments [X, WX]."""
    wx = weights @ x_with_const[:, 1:]
    instruments = np.hstack([x_with_const, wx])
    wy = (weights @ y).reshape(-1, 1)
    regressors = np.hstack([x_with_const, wy])
    proj = instruments @ np.linalg.pinv(instruments)  # P_Z (n x n, small n)
    xhat = proj @ regressors
    xtx = xhat.T @ x_with_const
    # 2SLS: beta = (X'PzX)^-1 X'Pz y, with X = regressors.
    a_mat = regressors.T @ proj @ regressors
    b_vec = regressors.T @ proj @ y
    beta = np.linalg.pinv(a_mat) @ b_vec
    resid = y - regressors @ beta
    dof = max(len(y) - regressors.shape[1], 1)
    sigma2 = float(resid @ resid) / dof
    cov = sigma2 * np.linalg.pinv(a_mat)
    se = np.sqrt(np.clip(np.diag(cov), 0, None))
    return beta, se, resid


def fit_hedonic(
    frame: pd.DataFrame,
    *,
    price_type: str | None = "recorded_sale",
    include_price_type_control: bool = False,
    cluster_col: str | None = "block_id",
    min_obs_per_predictor: int = MIN_OBS_PER_PREDICTOR,
    label: str = "observed",
) -> HedonicResult:
    """Fit the hedonic model described in the module docstring."""
    work, design, terms, mode, dropped = _prepare(
        frame,
        price_type=price_type,
        include_price_type_control=include_price_type_control,
    )
    n = len(work)
    p = len(terms)
    if p == 0:
        raise HedonicError("no usable predictors remain after dropping missing columns")
    if n < min_obs_per_predictor * p:
        raise HedonicError(
            f"only {n} observations for {p} predictors; need at least "
            f"{min_obs_per_predictor * p} ({min_obs_per_predictor} per predictor)"
        )

    y = work["log_price"].astype(float).to_numpy()
    x_const = sm.add_constant(design, has_constant="add")
    x_names = list(x_const.columns)

    use_cluster = (
        cluster_col is not None
        and cluster_col in work.columns
        and work[cluster_col].nunique() >= 3
        and work[cluster_col].notna().all()
    )
    if use_cluster:
        ols = sm.OLS(y, x_const.to_numpy()).fit(
            cov_type="cluster", cov_kwds={"groups": work[cluster_col].to_numpy()})
        cov_mode = f"cluster:{cluster_col}"
    else:
        ols = sm.OLS(y, x_const.to_numpy()).fit(cov_type="HC3")
        cov_mode = "HC3"
    params = np.asarray(ols.params, dtype=float)
    bse = np.asarray(ols.bse, dtype=float)
    pvalues = np.asarray(ols.pvalues, dtype=float)
    resid = np.asarray(ols.resid, dtype=float)
    pred_log = y - resid
    r2 = float(ols.rsquared)
    adj_r2 = float(ols.rsquared_adj)
    model_type = "ols_cluster" if use_cluster else "ols_hc3"
    spatial_refit = False
    extra_row: tuple[str, float, float, float] | None = None

    # Moran's I on OLS residuals where centroids exist.
    moran_value = math.nan
    moran_p = math.nan
    weights = None
    if {"centroid_x_utm", "centroid_y_utm"} <= set(work.columns):
        coords = work[["centroid_x_utm", "centroid_y_utm"]].apply(
            pd.to_numeric, errors="coerce").to_numpy(dtype=float)
        if np.isfinite(coords).all() and n >= 10:
            moran_value, moran_p = moran_i(resid, coords)
            weights = _knn_weights(coords)

    if weights is not None and math.isfinite(moran_p) and moran_p < 0.05:
        beta, se, _resid_sar = _spatial_lag_2sls(y, x_const.to_numpy(dtype=float), weights)
        rho = float(beta[-1])
        params = beta[:-1]
        bse = se[:-1]
        # Approximate p from normal ratio using 2SLS standard errors.
        with np.errstate(divide="ignore", invalid="ignore"):
            from scipy import stats as _stats  # local, optional at runtime
            pvalues = 2 * _stats.norm.sf(np.abs(params / np.where(se[:-1] == 0, np.nan, se[:-1])))
        extra_row = ("spatial_lag_rho", rho, float(se[-1]),
                     float(2 * _stats.norm.sf(abs(rho / se[-1]))) if se[-1] > 0 else math.nan)
        pred_log = x_const.to_numpy(dtype=float) @ params
        resid = y - pred_log
        ss_res = float(resid @ resid)
        ss_tot = float(((y - y.mean()) ** 2).sum())
        r2 = 1 - ss_res / ss_tot if ss_tot > 0 else math.nan
        adj_r2 = math.nan
        model_type = "spatial_lag_2sls"
        spatial_refit = True

    # VIF on the non-constant design.
    vif_values: list[float] = []
    x_values = design.to_numpy(dtype=float)
    for j in range(x_values.shape[1]):
        try:
            vif_values.append(float(variance_inflation_factor(x_values, j)))
        except Exception:
            vif_values.append(math.nan)
    vif_map = dict(zip(terms, vif_values))

    rows = []
    for j, name in enumerate(x_names):
        coef = float(params[j])
        se_j = float(bse[j])
        crit = 1.959964
        rows.append({
            "term": name,
            "coef": coef,
            "se": se_j,
            "ci_low": coef - crit * se_j,
            "ci_high": coef + crit * se_j,
            "pvalue": float(pvalues[j]) if j < len(pvalues) else math.nan,
            "vif": vif_map.get(name, math.nan),
        })
    if extra_row is not None:
        name, coef, se_j, pv = extra_row
        rows.append({
            "term": name, "coef": coef, "se": se_j,
            "ci_low": coef - 1.959964 * se_j, "ci_high": coef + 1.959964 * se_j,
            "pvalue": pv, "vif": math.nan,
        })
    coefficients = pd.DataFrame(rows)

    observed_price = work["price_per_m2"].astype(float).to_numpy()
    predicted_price = np.exp(pred_log)
    rmse_log = float(np.sqrt(np.mean(resid ** 2)))
    mae_log = float(np.mean(np.abs(resid)))
    rmse_price = float(np.sqrt(np.mean((observed_price - predicted_price) ** 2)))
    baseline_log = float(np.median(y))
    baseline_rmse_log = float(np.sqrt(np.mean((y - baseline_log) ** 2)))
    baseline_rmse_price = float(np.sqrt(np.mean(
        (observed_price - float(np.median(observed_price))) ** 2)))

    # Whole-block cross-validation with plain OLS.
    cv_rmse_log = math.nan
    cv_baseline_rmse_log = math.nan
    cv_folds = 0
    if cluster_col is not None and cluster_col in work.columns:
        blocks = sorted(work[cluster_col].dropna().astype(str).unique())
        if len(blocks) >= 2:
            cv_folds = min(5, len(blocks))
            fold_of = {b: i % cv_folds for i, b in enumerate(blocks)}
            fold_id = work[cluster_col].astype(str).map(fold_of).to_numpy()
            sq_err: list[float] = []
            sq_base: list[float] = []
            x_all = x_const.to_numpy(dtype=float)
            for f in range(cv_folds):
                test_mask = fold_id == f
                train_mask = ~test_mask
                if test_mask.sum() == 0 or train_mask.sum() <= x_all.shape[1]:
                    continue
                beta_cv = np.linalg.pinv(x_all[train_mask].T @ x_all[train_mask]) @ (
                    x_all[train_mask].T @ y[train_mask])
                preds = x_all[test_mask] @ beta_cv
                sq_err.extend((y[test_mask] - preds) ** 2)
                sq_base.extend((y[test_mask] - float(np.median(y[train_mask]))) ** 2)
            if sq_err:
                cv_rmse_log = float(np.sqrt(np.mean(sq_err)))
                cv_baseline_rmse_log = float(np.sqrt(np.mean(sq_base)))

    hash_cols = ["plot_id", "price_per_m2", "sale_year", "price_type"] + terms + [
        c for c in (cluster_col or "",) if c in work.columns]
    metrics: dict[str, Any] = {
        "label": label,
        "model_type": model_type,
        "covariance": cov_mode,
        "price_type_mode": mode,
        "n": int(n),
        "n_predictors": int(p),
        "terms": terms,
        "dropped_predictors": dropped,
        "r2": r2,
        "adj_r2": adj_r2,
        "rmse_log": rmse_log,
        "mae_log": mae_log,
        "rmse_npr_m2": rmse_price,
        "baseline_rmse_log": baseline_rmse_log,
        "baseline_rmse_npr_m2": baseline_rmse_price,
        "cv_folds": int(cv_folds),
        "cv_rmse_log": cv_rmse_log,
        "cv_baseline_rmse_log": cv_baseline_rmse_log,
        "moran_i": float(moran_value) if math.isfinite(moran_value) else None,
        "moran_p_approx": float(moran_p) if math.isfinite(moran_p) else None,
        "spatial_refit": bool(spatial_refit),
        "data_hash": _hash_frame(work, hash_cols),
        "association_only": True,
    }
    if spatial_refit:
        metrics["prediction_basis"] = (
            "direct effects Xb only; spatial lag term excluded to avoid "
            "using held-out neighbour prices"
        )

    predictions = pd.DataFrame({
        "plot_id": work["plot_id"].astype(str).to_numpy(),
        "observed_price_per_m2": observed_price,
        "predicted_price_per_m2": predicted_price,
        "log_residual": resid,
    })
    return HedonicResult(coefficients=coefficients, metrics=metrics, predictions=predictions)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fit the A4 hedonic regression.")
    parser.add_argument("--data", type=Path, default=Path("data/khusibu/synthetic"))
    parser.add_argument("--out", type=Path, default=Path("outputs/khusibu_hedonic"))
    parser.add_argument("--price-type", default="recorded_sale")
    args = parser.parse_args(argv)

    from .features import build_features
    from .loader import load_inputs
    from .sunlight import supplied_sun_hours

    dataset = load_inputs(args.data)
    feats = build_features(dataset)
    tx = dataset.transactions.copy()
    frame = tx.merge(feats, on="plot_id", how="inner", suffixes=("", "_feat"))
    sun = supplied_sun_hours(dataset)
    if "sun_hours" not in frame.columns:
        frame["sun_hours"] = frame["plot_id"].map(sun)
    label = "SYNTHETIC" if is_synthetic_dataset_dir(args.data) else "observed"
    result = fit_hedonic(frame, price_type=args.price_type, label=label)
    paths = result.to_files(args.out, label=label)
    print(f"{label} hedonic fit: n={result.metrics['n']} "
          f"R2={result.metrics['r2']:.3f} CV_RMSE_log={result.metrics['cv_rmse_log']:.4f} "
          f"baseline_CV={result.metrics['cv_baseline_rmse_log']:.4f} "
          f"(see {paths['metrics']})")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
