"""Experiment provenance: the identity of a run, written beside its numbers.

A run folder already records its parameters and seed (``summary.json``).
This module adds the parts that were missing for a thesis claim to be
traceable: which code produced it (package version + git commit), which
data it read (content fingerprints), and one uniform record format that
also names the scenario, the agent count, the duration and the metrics.

Nothing here guesses. Outside a git checkout - or when a dataset is
absent - the field says ``"unknown"`` rather than inventing a value, and
a dirty work tree is reported as dirty (a shared checkout usually is).
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

#: Repository root when the package runs from a checkout (src/kapan_abm/).
PACKAGE_ROOT = Path(__file__).resolve().parents[2]


def package_version() -> str:
    """Installed distribution version, or ``"unknown"`` when not installed."""
    try:
        from importlib.metadata import version

        return version("kapan-abm")
    except Exception:
        return "unknown"


def git_commit(start: Path | None = None) -> dict[str, Any]:
    """``{commit, dirty, source}`` for HEAD, or an explicit unknown.

    ``KAPAN_GIT_COMMIT`` wins when set (CI or a packaged copy without
    ``.git``); otherwise git is asked in ``start`` (default: the repo root).
    ``dirty`` is ``None`` when it cannot be determined, never assumed clean.
    """
    env = os.environ.get("KAPAN_GIT_COMMIT")
    if env:
        return {"commit": env, "dirty": None, "source": "KAPAN_GIT_COMMIT"}
    cwd = Path(start or PACKAGE_ROOT)
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True,
            text=True, timeout=10, check=True,
        ).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "status", "--porcelain"], cwd=cwd, capture_output=True,
            text=True, timeout=20, check=True,
        ).stdout.strip())
        return {"commit": commit, "dirty": dirty, "source": "git"}
    except Exception:
        return {"commit": "unknown", "dirty": None, "source": "unavailable"}


def fingerprint_files(paths: Iterable[Path | str]) -> dict[str, str]:
    """Short sha256 per file, keyed by file name.

    The digest is a content identity, not a security measure: it answers
    "was this run given the same network table?" without committing the
    data itself.
    """
    out: dict[str, str] = {}
    for raw in paths:
        path = Path(raw)
        if not path.is_file():
            out[path.name] = "missing"
            continue
        out[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    return out


def dataset_version(paths: Iterable[Path | str]) -> str:
    """One digest over all input files, independent of their order."""
    files = fingerprint_files(paths)
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(f"{name}:{files[name]};".encode("utf-8"))
    return digest.hexdigest()[:16]


def experiment_record(
    *,
    experiment_id: str,
    kind: str,
    scenario: str | None = None,
    seed: int | None = None,
    seeds: Iterable[int] | None = None,
    parameters: dict[str, Any] | None = None,
    n_agents: int | None = None,
    max_steps: int | None = None,
    ticks_used: int | None = None,
    metrics: dict[str, Any] | None = None,
    data_files: Iterable[Path | str] = (),
    outputs: Iterable[str] = (),
    started_at: datetime | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Build the record for one experiment (a single run or an ensemble).

    ``experiment_id`` should be the run-folder name so a reader can match
    the record to its files. ``metrics`` are the numbers already written to
    the run folder (summary for one run, intervals for an ensemble);
    ``outputs`` lists those files. ``started_at`` is injectable so tests are
    deterministic.
    """
    seed_list = [int(s) for s in seeds] if seeds is not None else None
    stamp = started_at or datetime.now(timezone.utc)
    data_paths = list(data_files)
    return {
        "experiment_id": experiment_id,
        "kind": kind,
        "timestamp_utc": stamp.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "model": {
            "package": "kapan-abm",
            "version": package_version(),
            "git": git_commit(repo_root),
            "python": sys.version.split()[0],
            "platform": platform.system(),
        },
        "dataset": {
            "version": dataset_version(data_paths),
            "files": fingerprint_files(data_paths),
        },
        "scenario": scenario,
        "seed": None if seed is None else int(seed),
        "seeds": seed_list,
        "parameters": parameters or {},
        "simulation": {
            "n_agents": None if n_agents is None else int(n_agents),
            "max_steps": None if max_steps is None else int(max_steps),
            "ticks_used": None if ticks_used is None else int(ticks_used),
        },
        "metrics": metrics or {},
        "outputs": list(outputs),
    }


def write_experiment_record(directory: Path | str, record: dict[str, Any]) -> Path:
    """Write ``experiment.json`` into a run folder and return its path."""
    path = Path(directory) / "experiment.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
    return path
