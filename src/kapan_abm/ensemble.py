"""Monte-Carlo replication - the only defensible way to report an ABM result.

A stochastic ABM produces a *distribution* of outcomes, not an outcome. A
single run is an anecdote. Every number that reaches the thesis should come
from an ensemble of seeds, reported as median + interval, with the seed list
recorded so the figure can be regenerated.

Usage::

    from kapan_abm.ensemble import run_ensemble
    result = run_ensemble(seeds=range(100), n_pedestrians=200, network=net)
    result["summary"].head()

Parallel seeds
--------------
Seeds are independent model runs, so they parallelise embarrassingly well.
``n_workers > 1`` runs them in a process pool (standard-library
``concurrent.futures``; Mesa's own ``batch_run`` would also work but draws
its run seeds from a SeedSequence, which would change the per-seed streams
this project has already published results from - explicit seeds here keep
every stream bit-identical to the serial path). Serial and parallel results
are the same computation routed differently, and a test asserts they agree.
The default stays serial: it works everywhere, including inside notebooks
and test runners where spawning worker processes is awkward. Parallel mode
requires ``model_kwargs`` to be picklable (a StreetNetwork, trip list and
RoutePreferences all are) and the calling script to sit under an
``if __name__ == "__main__":`` guard, as multiprocessing requires.
"""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from typing import Any, Iterable

import pandas as pd

from kapan_abm.model import KapanModel


def _run_one_seed(task: tuple) -> dict[str, Any]:
    """Run one seed and return everything the aggregation needs.

    Top-level (not a closure) so process pools can pickle it. Both the serial
    and parallel paths call this, which is what makes their results the same
    computation rather than two implementations that merely should agree.
    """
    seed, model_kwargs, max_steps, keep_trips, keep_timeseries = task
    model = KapanModel(rng=int(seed), **model_kwargs)
    model.run_until_clear(max_steps=max_steps)

    row = model.summary()
    row["seed"] = int(seed)

    trips = None
    if keep_trips:
        trips = model.trip_table()
        trips["seed"] = int(seed)

    timeseries = None
    if keep_timeseries:
        timeseries = model.timeseries()
        timeseries["seed"] = int(seed)

    by_profile: dict[str, dict[tuple[str, str], int]] = {}
    for profile, counter in model.traversals_by_profile.items():
        by_profile[profile] = {
            ((u, v) if u <= v else (v, u)): int(count)
            for (u, v), count in counter.items()
        }

    return {
        "summary": row,
        "trips": trips,
        "timeseries": timeseries,
        "edges": model.edge_counts(),
        "by_profile": by_profile,
    }


def run_ensemble(
    *,
    seeds: Iterable[int] = range(50),
    max_steps: int = 720,
    keep_trips: bool = True,
    keep_timeseries: bool = True,
    n_workers: int = 1,
    **model_kwargs: Any,
) -> dict[str, pd.DataFrame]:
    """Run one model per seed and pool the results.

    Parameters
    ----------
    seeds:
        Explicit seed list. Record it in the run metadata - without it the
        ensemble cannot be reproduced.
    max_steps:
        Safety cap; a run that hits it has ``unfinished`` pedestrians and
        should be investigated rather than silently accepted.
    keep_trips:
        Whether to concatenate every trip table. For a 8-scenario x 40-seed
        demonstration that is a large frame; the per-segment and per-profile
        tables carry the analysis, so this can be turned off.
    n_workers:
        ``1`` (default) runs seeds serially in this process. Greater values
        fan the seeds out to a process pool, one model per worker; results
        are identical to the serial run because the seeds themselves are
        unchanged (per-seed RNG streams do not depend on execution order).
    **model_kwargs:
        Forwarded to :class:`~kapan_abm.model.KapanModel`.

    Returns
    -------
    dict with keys ``summary`` (one row per seed), ``trips`` (all trips),
    ``edges`` (per-segment mean count across seeds), ``edges_by_profile``
    (per-segment mean count per behavioural profile) and ``timeseries``
    (mean share-inside curve, aligned to a common minute grid).
    """
    if n_workers < 1:
        raise ValueError(f"n_workers must be >= 1, got {n_workers}.")

    seed_list = [int(seed) for seed in seeds]
    tasks = [(seed, model_kwargs, max_steps, keep_trips, keep_timeseries)
             for seed in seed_list]

    if n_workers == 1:
        results = [_run_one_seed(task) for task in tasks]
    else:
        with ProcessPoolExecutor(max_workers=n_workers) as pool:
            # map() preserves submission order, so aggregation below sees the
            # seeds in the same order as the serial path.
            results = list(pool.map(_run_one_seed, tasks))

    summaries: list[dict[str, Any]] = []
    trips: list[pd.DataFrame] = []
    timeseries: list[pd.DataFrame] = []
    edge_totals: dict[tuple[str, str], list[int]] = {}
    edge_uphill_totals: dict[tuple[str, str], list[int]] = {}
    edge_downhill_totals: dict[tuple[str, str], list[int]] = {}
    profile_totals: dict[str, dict[tuple[str, str], list[int]]] = {}

    for result in results:
        summaries.append(result["summary"])

        if result["trips"] is not None:
            trips.append(result["trips"])

        if result["timeseries"] is not None:
            timeseries.append(result["timeseries"])

        for _, edge in result["edges"].iterrows():
            key = (edge["u"], edge["v"])
            edge_totals.setdefault(key, []).append(int(edge["count"]))
            if "traversals_uphill" in edge:
                edge_uphill_totals.setdefault(key, []).append(int(edge["traversals_uphill"]))
                edge_downhill_totals.setdefault(key, []).append(int(edge["traversals_downhill"]))

        for profile, counter in result["by_profile"].items():
            bucket = profile_totals.setdefault(profile, {})
            for key, count in counter.items():
                bucket.setdefault(key, []).append(int(count))

    n_seeds = len(summaries)

    def summarise(totals: dict[tuple[str, str], list[int]],
                  extra: dict[tuple[str, str], dict[str, list[int]]] | None = None) -> pd.DataFrame:
        rows = []
        for (u, v), counts in totals.items():
            # Seeds in which a segment was never used contribute a zero to the
            # mean; without that padding the mean is taken over the seeds that
            # happened to use it and every count is biased upward.
            padded = counts + [0] * (n_seeds - len(counts))
            row = {
                "u": u, "v": v,
                "mean_count": sum(padded) / n_seeds,
                "min_count": min(padded),
                "max_count": max(padded),
                "n_seeds_with_traversal": sum(1 for c in padded if c > 0),
            }
            if extra is not None:
                for name, series in extra.get((u, v), {}).items():
                    padded_extra = series + [0] * (n_seeds - len(series))
                    row[name] = sum(padded_extra) / n_seeds
            rows.append(row)
        if not rows:
            return pd.DataFrame()
        return pd.DataFrame(rows).sort_values("mean_count", ascending=False, ignore_index=True)

    edges_by_profile = []
    for profile, totals in profile_totals.items():
        frame = summarise(totals)
        if not frame.empty:
            frame["profile"] = profile
            edges_by_profile.append(frame)

    # Align every seed's curve to a common minute grid before averaging. A
    # seed that finishes early has no row for the later minutes; leaving the
    # gap would compute the mean over the slow seeds only and make the curve
    # fall more slowly than the population actually clears.
    pooled_timeseries = pd.DataFrame()
    if timeseries:
        import numpy as np

        allts = pd.concat(timeseries, ignore_index=True)
        step = float(allts["minute"].diff().dropna().min() or 1.0)
        grid = np.arange(0.0, float(allts["minute"].max()) + step / 2, step)
        columns = [c for c in ("share_inside", "active", "arrived") if c in allts.columns]
        aligned = []
        for _seed, frame in allts.groupby("seed"):
            s = frame.set_index("minute")[columns].reindex(grid).ffill().fillna(0.0)
            aligned.append(s)
        pooled_timeseries = (
            pd.concat(aligned).groupby(level=0).mean()
            .rename_axis("minute").reset_index()
        )

    return {
        "summary": pd.DataFrame(summaries),
        "trips": pd.concat(trips, ignore_index=True) if trips else pd.DataFrame(),
        "edges": summarise(
            edge_totals,
            {
                key: {
                    "mean_uphill": edge_uphill_totals.get(key, []),
                    "mean_downhill": edge_downhill_totals.get(key, []),
                }
                for key in edge_totals
            } if edge_uphill_totals else None,
        ),
        "edges_by_profile": pd.concat(edges_by_profile, ignore_index=True)
        if edges_by_profile else pd.DataFrame(),
        "timeseries": pooled_timeseries,
    }
