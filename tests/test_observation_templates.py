"""The field-observation templates are formats, not data.

Every shipped example row is ``data_kind=template`` so it can never be
mistaken for a field observation, and each template keeps the columns the
framework document promises. The counts template stays compatible with the
calibration contract in ``scripts/calibrate.py``.
"""

from __future__ import annotations

import csv
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = REPO_ROOT / "data" / "observation_templates"

EXPECTED = {
    "speeds_template.csv": {
        "date", "u", "v", "direction", "start_time", "end_time", "walker_no",
        "seconds_10m", "speed_mps", "method", "observer", "weather", "data_kind",
    },
    "density_template.csv": {
        "date", "u", "v", "time", "photo_ref", "visible_length_m",
        "visible_width_m", "visible_area_m2", "n_people", "density_per_m2",
        "method", "observer", "weather", "data_kind",
    },
    "junction_turns_template.csv": {
        "date", "junction", "from_u", "from_v", "to_u", "to_v",
        "count_start", "count_end", "n_walkers", "method", "observer",
        "weather", "data_kind",
    },
    "lighting_template.csv": {
        "date", "u", "v", "time", "lit", "lamp_source", "notes", "observer",
        "data_kind",
    },
    "width_steps_template.csv": {
        "date", "u", "v", "measured_width_m", "steps", "step_flights",
        "surface", "photo_ref", "observer", "data_kind",
    },
}


def test_every_template_has_its_documented_columns():
    for name, columns in EXPECTED.items():
        path = TEMPLATES / name
        assert path.is_file(), name
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            assert set(reader.fieldnames or []) == columns, name
            assert list(reader), f"{name} should ship one example row"


def test_example_rows_are_never_real_data():
    for name in EXPECTED:
        with (TEMPLATES / name).open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                assert row["data_kind"] == "template", (name, row["data_kind"])


def test_counts_template_still_matches_the_calibration_contract():
    # The existing contract: calibrate.py requires these columns, and any
    # row that is not data_kind=real can never be labelled calibrated.
    path = REPO_ROOT / "data" / "observed_counts_template.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        header = set(reader.fieldnames or [])
        rows = list(reader)
    assert {"edge_u", "edge_v", "count", "data_kind"} <= header
    assert rows and all(row["data_kind"] == "template" for row in rows)


def test_framework_document_names_every_template():
    text = (REPO_ROOT / "docs" / "field_observation_framework.md").read_text(
        encoding="utf-8"
    )
    for name in EXPECTED:
        assert name in text, name
