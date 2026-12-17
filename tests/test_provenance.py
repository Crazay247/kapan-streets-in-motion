"""Experiment provenance: fingerprints and the run record.

The sha256 expectation is the published NIST FIPS 180-4 vector for the
one-block message "abc" - an externally verifiable value, not whatever
the code happens to print.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from kapan_abm import provenance

# FIPS 180-4 / NIST CAVP: SHA-256("abc") =
# ba7816bf 8f01cfea 414140de 5dae2223 b00361a3 96177a9c b410ff61 f20015ad
SHA256_ABC = "ba7816bf8f01cfea"


def _file(tmp_path: Path, name: str, content: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(content)
    return path


def test_fingerprint_is_the_content_digest(tmp_path):
    path = _file(tmp_path, "edges.csv", b"abc")
    assert provenance.fingerprint_files([path]) == {"edges.csv": SHA256_ABC}


def test_missing_file_is_reported_not_guessed(tmp_path):
    assert provenance.fingerprint_files([tmp_path / "nope.csv"]) == {"nope.csv": "missing"}


def test_dataset_version_is_order_independent_and_content_sensitive(tmp_path):
    a = _file(tmp_path, "a.csv", b"a")
    b = _file(tmp_path, "b.csv", b"b")
    first = provenance.dataset_version([a, b])
    assert provenance.dataset_version([b, a]) == first
    b.write_bytes(b"changed")
    assert provenance.dataset_version([a, b]) != first


def test_git_commit_env_override(monkeypatch):
    monkeypatch.setenv("KAPAN_GIT_COMMIT", "deadbeef")
    assert provenance.git_commit() == {
        "commit": "deadbeef", "dirty": None, "source": "KAPAN_GIT_COMMIT",
    }


def test_record_carries_the_required_identity(tmp_path, monkeypatch):
    # Fixed dependencies so the test asserts the format, not this machine.
    monkeypatch.setattr(provenance, "package_version", lambda: "9.9.9")
    monkeypatch.setattr(provenance, "git_commit", lambda _root=None: {
        "commit": "abc123", "dirty": False, "source": "git",
    })
    net = _file(tmp_path, "kapan_block.csv", b"u,v\n1,2\n")
    stamp = datetime(2026, 12, 17, 10, 30, tzinfo=timezone.utc)
    record = provenance.experiment_record(
        experiment_id="20261217-103000_kapan_block_seed7",
        kind="single",
        scenario="night_spine",
        seed=7,
        parameters={"trips": 1200, "w_unlit": 0.5},
        n_agents=1200,
        max_steps=720,
        ticks_used=31,
        metrics={"mean_travel_min": 6.9},
        data_files=[net],
        outputs=["summary.json", "edges.csv"],
        started_at=stamp,
    )
    assert record["experiment_id"].endswith("seed7")
    assert record["timestamp_utc"] == "2026-12-17T10:30:00+00:00"
    assert record["model"]["version"] == "9.9.9"
    assert record["model"]["git"]["commit"] == "abc123"
    assert record["dataset"]["files"] == {"kapan_block.csv": provenance.fingerprint_files([net])["kapan_block.csv"]}
    assert record["dataset"]["version"] == provenance.dataset_version([net])
    assert record["seed"] == 7 and record["seeds"] is None
    assert record["simulation"] == {"n_agents": 1200, "max_steps": 720, "ticks_used": 31}
    assert record["scenario"] == "night_spine"
    assert record["outputs"] == ["summary.json", "edges.csv"]
    # The record must survive the JSON round trip that writes it to disk.
    assert json.loads(json.dumps(record)) == record


def test_seeds_are_recorded_as_plain_ints():
    record = provenance.experiment_record(
        experiment_id="x", kind="ensemble", seeds=range(3, 6),
    )
    assert record["seeds"] == [3, 4, 5]
    assert record["seed"] is None


def test_write_experiment_record(tmp_path):
    record = provenance.experiment_record(experiment_id="x", kind="single")
    path = provenance.write_experiment_record(tmp_path, record)
    assert path == tmp_path / "experiment.json"
    assert json.loads(path.read_text(encoding="utf-8"))["experiment_id"] == "x"
