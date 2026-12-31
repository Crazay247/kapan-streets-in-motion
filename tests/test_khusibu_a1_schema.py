"""A1 schema tests: time-varying rates, price types, area groups, price index.

All fixture values are SYNTHETIC test data.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from khusibu_abm.loader import KhusibuInputError, load_inputs

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = REPO_ROOT / "data" / "khusibu" / "templates"

TX_HEADER = [
    "plot_id", "sale_date", "area", "area_unit", "road_width_m", "price_npr",
    "price_type", "source_code", "corner", "dist_centre_m", "dist_river_m", "source",
]
TX_ROWS = [
    ["SYN-01", "2024-03-15", "0.5", "ropani", "4.0", "6000000", "recorded_sale", "malpot", "no", "1200", "450", "SYNTHETIC"],
    ["SYN-02", "2024-06-01", "2.5", "aana", "6.0", "4500000", "asking", "broker_interview", "yes", "900", "300", "SYNTHETIC"],
]
AS_HEADER = ["plot_id", "assessed_rate", "rate_unit", "rate_year", "source"]
AS_ROWS = [
    ["SYN-01", "3000000", "aana", "2022", "SYNTHETIC"],
    ["SYN-01", "3300000", "aana", "2024", "SYNTHETIC"],
    ["SYN-02", "800000", "ropani", "2024", "SYNTHETIC"],
]
PI_HEADER = ["year", "index", "source"]
PI_ROWS = [
    ["2022", "100.0", "SYNTHETIC"],
    ["2024", "110.0", "SYNTHETIC"],
]


def _ring(x0):
    return [
        [x0, 27.73],
        [x0 + 0.0002, 27.73],
        [x0 + 0.0002, 27.7302],
        [x0, 27.7302],
        [x0, 27.73],
    ]


def _plot(plot_id, khusibu, area_group, block_id, x0):
    return {
        "type": "Feature",
        "properties": {
            "plot_id": plot_id,
            "khusibu": khusibu,
            "area_group": area_group,
            "block_id": block_id,
        },
        "geometry": {"type": "Polygon", "coordinates": [_ring(x0)]},
    }


def _write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def _write_fixture(root):
    d = root / "a1_fixture"
    d.mkdir(parents=True, exist_ok=True)
    _write_csv(d / "transactions.csv", TX_HEADER, [list(r) for r in TX_ROWS])
    _write_csv(d / "assessed_rates.csv", AS_HEADER, [list(r) for r in AS_ROWS])
    _write_csv(d / "price_index.csv", PI_HEADER, [list(r) for r in PI_ROWS])
    plots = {
        "type": "FeatureCollection",
        "features": [
            _plot("SYN-01", "yes", "khusibu", "SYN-B1", 85.31),
            _plot("SYN-02", "no", "other_pooled", "SYN-B2", 85.3103),
        ],
    }
    (d / "plots.geojson").write_text(json.dumps(plots), encoding="utf-8")
    roads = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"name": "SYNTHETIC Road", "road_width_m": 6.0},
            "geometry": {"type": "LineString", "coordinates": [[85.31, 27.73], [85.311, 27.7301]]},
        }],
    }
    (d / "roads.geojson").write_text(json.dumps(roads), encoding="utf-8")
    amenities = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"name": "SYNTHETIC Park", "category": "open_space"},
            "geometry": {"type": "Point", "coordinates": [85.3104, 27.7301]},
        }],
    }
    (d / "amenities.geojson").write_text(json.dumps(amenities), encoding="utf-8")
    return d


def _error(root):
    with pytest.raises(KhusibuInputError) as ei:
        load_inputs(_write_fixture(root))
    return ei.value


def _edit_csv(path, fn):
    rows = list(csv.reader(path.open(newline="", encoding="utf-8")))
    fn(rows)
    with path.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh, lineterminator="\n").writerows(rows)


def _edit_plots(path, fn):
    data = json.loads(path.read_text(encoding="utf-8"))
    fn(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_a1_schema_loads_and_preserves_new_fields(tmp_path):
    dataset = load_inputs(_write_fixture(tmp_path))
    tx = dataset.transactions.set_index("plot_id")
    assert tx.loc["SYN-01", "price_type"] == "recorded_sale"
    assert tx.loc["SYN-01", "source_code"] == "malpot"
    assert tx.loc["SYN-02", "price_type"] == "asking"
    rates = dataset.assessed_rates[dataset.assessed_rates["plot_id"] == "SYN-01"]
    assert sorted(rates["rate_year"].tolist()) == [2022, 2024]
    # Independent check: 3,300,000 NPR/aana over 31.79606544 m2/aana.
    rate_2024 = rates.set_index("rate_year").loc[2024, "assessed_rate_npr_per_m2"]
    assert rate_2024 == pytest.approx(3_300_000 / 31.79606544)
    plots = {p.plot_id: p for p in dataset.plots}
    assert plots["SYN-01"].properties["area_group"] == "khusibu"
    assert plots["SYN-01"].properties["block_id"] == "SYN-B1"
    assert plots["SYN-02"].properties["area_group"] == "other_pooled"
    assert dataset.price_index["year"].tolist() == [2022, 2024]
    assert dataset.readiness.price_index_years == 2
    assert dataset.readiness.first_price_index_year == 2022
    assert dataset.readiness.last_price_index_year == 2024


def test_bad_price_type_and_missing_source_code_are_listed_together(tmp_path):
    d = _write_fixture(tmp_path)

    def break_rows(rows):
        rows[1][6] = "rumour"
        rows[2][7] = ""

    _edit_csv(d / "transactions.csv", break_rows)
    with pytest.raises(KhusibuInputError) as ei:
        load_inputs(d)
    text = str(ei.value)
    assert "price_type" in text and "rumour" in text
    assert "source_code" in text
    assert "row 2" in text and "row 3" in text


def test_missing_price_type_column_is_named(tmp_path):
    d = _write_fixture(tmp_path)
    _edit_csv(d / "transactions.csv", lambda rows: [r.pop(6) for r in rows])
    with pytest.raises(KhusibuInputError) as ei:
        load_inputs(d)
    assert "missing required column(s): price_type" in str(ei.value)


def test_duplicate_plot_year_and_bad_rate_year_rejected(tmp_path):
    d = _write_fixture(tmp_path)
    _edit_csv(d / "assessed_rates.csv", lambda rows: rows.append(list(rows[1])))
    with pytest.raises(KhusibuInputError) as ei:
        load_inputs(d)
    assert "duplicate assessed rate for plot 'SYN-01' in 2022" in str(ei.value)

    d = _write_fixture(tmp_path / "second")
    _edit_csv(d / "assessed_rates.csv", lambda rows: rows[1].__setitem__(3, "abc"))
    with pytest.raises(KhusibuInputError) as ei:
        load_inputs(d)
    assert "rate_year" in str(ei.value)


def test_price_index_duplicate_year_and_zero_index_rejected(tmp_path):
    d = _write_fixture(tmp_path)
    _edit_csv(d / "price_index.csv", lambda rows: rows.append(list(rows[1])))
    with pytest.raises(KhusibuInputError) as ei:
        load_inputs(d)
    assert "duplicate year 2022" in str(ei.value)

    d = _write_fixture(tmp_path / "second")
    _edit_csv(d / "price_index.csv", lambda rows: rows[1].__setitem__(1, "0"))
    with pytest.raises(KhusibuInputError) as ei:
        load_inputs(d)
    assert "index must be greater than zero" in str(ei.value)


def test_area_group_must_match_khusibu_flag_and_block_required(tmp_path):
    d = _write_fixture(tmp_path)
    _edit_plots(d / "plots.geojson", lambda data: data["features"][0]["properties"].__setitem__("area_group", "other_pooled"))
    with pytest.raises(KhusibuInputError) as ei:
        load_inputs(d)
    assert "area_group" in str(ei.value) and "khusibu" in str(ei.value)

    d = _write_fixture(tmp_path / "second")
    _edit_plots(d / "plots.geojson", lambda data: data["features"][1]["properties"].pop("block_id"))
    with pytest.raises(KhusibuInputError) as ei:
        load_inputs(d)
    assert "block_id" in str(ei.value)


def test_missing_price_index_file_is_listed(tmp_path):
    d = _write_fixture(tmp_path)
    (d / "price_index.csv").unlink()
    with pytest.raises(KhusibuInputError) as ei:
        load_inputs(d)
    assert "price_index.csv is missing" in str(ei.value)


def test_templates_carry_a1_schema():
    tx_header = (TEMPLATES / "transactions_template.csv").read_text(encoding="utf-8").strip()
    assert "price_type" in tx_header and "source_code" in tx_header
    as_header = (TEMPLATES / "assessed_rates_template.csv").read_text(encoding="utf-8").strip()
    assert "rate_year" in as_header
    pi_header = (TEMPLATES / "price_index_template.csv").read_text(encoding="utf-8").strip()
    assert pi_header == "year,index,source"
    plots_template = json.loads((TEMPLATES / "plots_template.geojson").read_text(encoding="utf-8"))
    required = plots_template["khusibu_template"]["required_properties"]
    assert "area_group" in required and "block_id" in required


def test_study_config_records_pooling_years_with_sources():
    from khusibu_abm.loader import load_study_config

    config = load_study_config()
    assert config.pooling_start_year == 1995
    assert config.pooling_end_year == 2000
    text = " ".join(config.sources).lower()
    assert "faust" in text
    assert "1999" in " ".join(config.notes)
