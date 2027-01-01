"""Phase 2 Khusibu input loader tests.

All values in ``synthetic_khusibu_fixture`` are SYNTHETIC test data: made-up
plot ids (SYN-01, SYN-02, SYN-03), made-up polygons, prices, rates and dates.
Nothing here is a real Khusibu plot, sale or assessed rate. The fixture exists
only to prove the loader accepts valid inputs and rejects broken ones loudly.
"""

from __future__ import annotations

import ast
import csv
import json
import math
import shutil
from pathlib import Path

import pytest

from khusibu_abm.loader import (
    ASSESSED_RATE_REQUIRED_COLUMNS,
    INPUT_FILES,
    PLOT_REQUIRED_PROPERTIES,
    TRANSACTION_OPTIONAL_COLUMNS,
    TRANSACTION_REQUIRED_COLUMNS,
    KhusibuInputError,
    load_inputs,
    main,
)
from khusibu_abm.units import AANA_M2, PAISA_M2, ROPANI_M2

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = REPO_ROOT / "data" / "khusibu" / "templates"

RING_A = [
    [85.31, 27.73],
    [85.3102, 27.73],
    [85.3102, 27.7302],
    [85.31, 27.7302],
    [85.31, 27.73],
]
RING_B = [
    [85.3103, 27.73],
    [85.3105, 27.73],
    [85.3105, 27.7302],
    [85.3103, 27.7302],
    [85.3103, 27.73],
]
RING_C = [
    [85.3106, 27.73],
    [85.3108, 27.73],
    [85.3108, 27.7302],
    [85.3106, 27.7302],
    [85.3106, 27.73],
]

TRANSACTION_HEADER = list(TRANSACTION_REQUIRED_COLUMNS) + list(
    TRANSACTION_OPTIONAL_COLUMNS
)
TRANSACTION_ROWS = [
    ["SYN-01", "2024-03-15", "0.5", "ropani", "4.0", "6000000", "recorded_sale", "malpot", "no", "1200", "450"],
    ["SYN-02", "2024-06-01", "2.5", "aana", "6.0", "4500000", "asking", "broker_interview", "yes", "900", "300"],
    ["SYN-03", "2025-01-20", "100", "m2", "3.5", "8500000", "recorded_sale", "malpot", "no", "1500", "700"],
]
ASSESSED_HEADER = list(ASSESSED_RATE_REQUIRED_COLUMNS)
ASSESSED_ROWS = [
    ["SYN-01", "3000000", "aana", "2024"],
    ["SYN-02", "800000", "ropani", "2024"],
    ["SYN-03", "45000", "m2", "2024"],
]
PRICE_INDEX_HEADER = ["year", "index", "source"]
PRICE_INDEX_ROWS = [
    ["2024", "100.0", "SYNTHETIC"],
    ["2025", "105.0", "SYNTHETIC"],
]


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def _plot_feature(
    plot_id: str,
    khusibu: str,
    ring: list[list[float]],
    area_group: str = "khusibu",
    block_id: str = "SYN-B1",
) -> dict:
    return {
        "type": "Feature",
        "properties": {
            "plot_id": plot_id,
            "khusibu": khusibu,
            "area_group": area_group,
            "block_id": block_id,
        },
        "geometry": {"type": "Polygon", "coordinates": [ring]},
    }


def _plots_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            _plot_feature("SYN-01", "yes", RING_A),
            _plot_feature("SYN-02", "yes", RING_B),
            _plot_feature("SYN-03", "no", RING_C, area_group="non_pooled", block_id="SYN-B2"),
        ],
    }


def _roads_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "Synthetic Road"},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[85.31, 27.73], [85.3109, 27.7301]],
                },
            }
        ],
    }


def _amenities_fc() -> dict:
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"name": "Synthetic Amenity", "category": "test"},
                "geometry": {"type": "Point", "coordinates": [85.3104, 27.7301]},
            }
        ],
    }


def _write_fixture(root: Path) -> Path:
    """Write the tiny synthetic fixture (not real data) and return its folder."""
    data_dir = root / "synthetic_khusibu_fixture"
    data_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(data_dir / "transactions.csv", TRANSACTION_HEADER, TRANSACTION_ROWS)
    _write_csv(data_dir / "assessed_rates.csv", ASSESSED_HEADER, ASSESSED_ROWS)
    _write_csv(data_dir / "price_index.csv", PRICE_INDEX_HEADER, PRICE_INDEX_ROWS)
    _write_json(data_dir / "plots.geojson", _plots_fc())
    _write_json(data_dir / "roads.geojson", _roads_fc())
    _write_json(data_dir / "amenities.geojson", _amenities_fc())
    return data_dir


def _error(data_dir: Path) -> KhusibuInputError:
    with pytest.raises(KhusibuInputError) as excinfo:
        load_inputs(data_dir)
    return excinfo.value


def _edit_csv(path: Path, mutate) -> None:
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    mutate(rows)
    with path.open("w", newline="", encoding="utf-8") as fh:
        csv.writer(fh, lineterminator="\n").writerows(rows)


def _edit_json(path: Path, mutate) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    mutate(data)
    path.write_text(json.dumps(data), encoding="utf-8")


# --------------------------------------------------------------------------
# Happy path on the synthetic fixture


def test_synthetic_fixture_loads_and_converts_units(tmp_path):
    data_dir = _write_fixture(tmp_path)
    dataset = load_inputs(data_dir)

    assert [plot.plot_id for plot in dataset.plots] == ["SYN-01", "SYN-02", "SYN-03"]
    assert [plot.khusibu for plot in dataset.plots] == [True, True, False]
    assert dataset.plots[0].geometry["type"] == "Polygon"

    ready = dataset.readiness
    assert (ready.plots, ready.khusibu_plots) == (3, 2)
    assert (ready.transactions, ready.khusibu_transactions) == (3, 2)
    assert ready.assessed_rates == 3
    assert (ready.roads, ready.amenities) == (1, 1)
    assert (ready.first_sale_year, ready.last_sale_year) == (2024, 2025)
    assert ready.optional_fields_present == {
        "corner": True,
        "dist_centre_m": True,
        "dist_river_m": True,
    }

    tx = dataset.transactions.set_index("plot_id")
    first = tx.loc["SYN-01"]
    assert first["sale_date"] == "2024-03-15"
    assert first["sale_year"] == 2024
    assert first["area_unit"] == "ropani"
    assert first["area"] == pytest.approx(0.5)
    assert first["area_m2"] == pytest.approx(0.5 * ROPANI_M2)
    assert first["price_npr"] == pytest.approx(6_000_000)
    assert first["price_per_m2"] == pytest.approx(6_000_000 / (0.5 * ROPANI_M2))
    assert first["road_width_m"] == pytest.approx(4.0)
    assert bool(first["corner"]) is False
    assert first["dist_centre_m"] == pytest.approx(1200)
    assert first["dist_river_m"] == pytest.approx(450)

    second = tx.loc["SYN-02"]
    assert second["area_unit"] == "aana"
    assert second["area_m2"] == pytest.approx(2.5 * AANA_M2)
    assert second["price_per_m2"] == pytest.approx(4_500_000 / (2.5 * AANA_M2))
    assert bool(second["corner"]) is True

    third = tx.loc["SYN-03"]
    assert third["area_unit"] == "m2"
    assert third["area_m2"] == pytest.approx(100.0)
    assert third["price_per_m2"] == pytest.approx(85_000.0)

    rates = dataset.assessed_rates.set_index("plot_id")
    assert rates.loc["SYN-01", "assessed_rate_npr_per_m2"] == pytest.approx(
        3_000_000 / AANA_M2
    )
    assert rates.loc["SYN-02", "assessed_rate_npr_per_m2"] == pytest.approx(
        800_000 / ROPANI_M2
    )
    assert rates.loc["SYN-03", "assessed_rate_npr_per_m2"] == pytest.approx(45_000.0)


def test_optional_regressor_columns_can_be_left_out(tmp_path):
    data_dir = _write_fixture(tmp_path)
    keep = len(TRANSACTION_REQUIRED_COLUMNS)

    def drop_optional(rows):
        for row in rows:
            del row[keep:]

    _edit_csv(data_dir / "transactions.csv", drop_optional)
    dataset = load_inputs(data_dir)
    assert list(dataset.transactions.columns) == [
        "plot_id",
        "sale_date",
        "sale_year",
        "area",
        "area_unit",
        "area_m2",
        "price_npr",
        "price_per_m2",
        "road_width_m",
        "price_type",
        "source_code",
    ]
    assert dataset.readiness.optional_fields_present == {
        "corner": False,
        "dist_centre_m": False,
        "dist_river_m": False,
    }
    assert dataset.readiness.transactions == 3


def test_extra_columns_are_kept_unchanged(tmp_path):
    data_dir = _write_fixture(tmp_path)

    def add_note(rows):
        rows[0].append("notes")
        for row in rows[1:]:
            row.append("synthetic note")

    _edit_csv(data_dir / "transactions.csv", add_note)
    dataset = load_inputs(data_dir)
    assert "notes" in dataset.transactions.columns
    assert list(dataset.transactions["notes"]) == ["synthetic note"] * 3


def test_summary_and_cli(tmp_path, capsys):
    data_dir = _write_fixture(tmp_path)
    dataset = load_inputs(data_dir)
    summary = dataset.summary()
    assert "Khusibu inputs OK" in summary
    assert "plots: 3 (2 marked Khusibu)" in summary
    assert "transactions: 3 (2 on Khusibu plots), sale years 2024-2025" in summary
    assert "corner=yes, dist_centre_m=yes, dist_river_m=yes" in summary

    assert main([str(data_dir)]) == 0
    captured = capsys.readouterr()
    assert "Khusibu inputs OK" in captured.out

    assert main([str(tmp_path / "does_not_exist")]) == 1
    captured = capsys.readouterr()
    assert "does not exist" in captured.err


# --------------------------------------------------------------------------
# Loud failures: files and columns


def test_missing_directory_and_missing_files_are_listed(tmp_path):
    error = _error(tmp_path / "no_such_folder")
    assert "does not exist" in str(error)

    empty = tmp_path / "empty_inputs"
    empty.mkdir()
    error = _error(empty)
    assert len(error.problems) == len(INPUT_FILES)
    for filename in INPUT_FILES.values():
        assert filename in str(error)

    data_dir = _write_fixture(tmp_path)
    (data_dir / "plots.geojson").unlink()
    error = _error(data_dir)
    assert "plots.geojson is missing" in str(error)


def test_missing_required_column_names_the_column(tmp_path):
    data_dir = _write_fixture(tmp_path)
    price_index = TRANSACTION_HEADER.index("price_npr")

    def drop_price(rows):
        for row in rows:
            row.pop(price_index)

    _edit_csv(data_dir / "transactions.csv", drop_price)
    error = _error(data_dir)
    assert "transactions.csv: missing required column(s): price_npr" in str(error)


def test_missing_assessed_rate_column_and_blank_template_rows(tmp_path):
    data_dir = _write_fixture(tmp_path)
    _edit_csv(
        data_dir / "assessed_rates.csv",
        lambda rows: [row.pop(2) for row in rows],
    )
    error = _error(data_dir)
    assert "assessed_rates.csv: missing required column(s): rate_unit" in str(error)

    data_dir = _write_fixture(tmp_path)
    shutil.copyfile(
        TEMPLATES / "transactions_template.csv", data_dir / "transactions.csv"
    )
    shutil.copyfile(
        TEMPLATES / "assessed_rates_template.csv", data_dir / "assessed_rates.csv"
    )
    shutil.copyfile(TEMPLATES / "plots_template.geojson", data_dir / "plots.geojson")
    shutil.copyfile(TEMPLATES / "roads_template.geojson", data_dir / "roads.geojson")
    shutil.copyfile(
        TEMPLATES / "amenities_template.geojson", data_dir / "amenities.geojson"
    )
    error = _error(data_dir)
    text = str(error)
    assert "has no transaction rows" in text
    assert "has no assessed-rate rows" in text
    assert "has no plot features" in text
    assert "has no road features" in text
    assert "has no amenity features" in text


def test_wrong_cell_count_and_duplicate_header_columns(tmp_path):
    data_dir = _write_fixture(tmp_path)
    _edit_csv(
        data_dir / "transactions.csv",
        lambda rows: rows[1].append("extra-cell"),
    )
    error = _error(data_dir)
    assert "transactions.csv row 2: has 12 cell(s), expected 11" in str(error)

    data_dir = _write_fixture(tmp_path)
    _edit_csv(
        data_dir / "assessed_rates.csv",
        lambda rows: rows[0].append("plot_id"),
    )
    error = _error(data_dir)
    assert "duplicate column name(s): plot_id" in str(error)


# --------------------------------------------------------------------------
# Loud failures: values, units, prices, dates


def test_bad_unit_names_row_and_allowed_units(tmp_path):
    data_dir = _write_fixture(tmp_path)

    def bad_unit(rows):
        rows[1][3] = "kattha"

    _edit_csv(data_dir / "transactions.csv", bad_unit)
    error = _error(data_dir)
    text = str(error)
    assert "transactions.csv row 2" in text
    assert "kattha" in text
    assert "ropani" in text
    assert len(error.problems) == 1


def test_zero_price_fails_loudly(tmp_path):
    data_dir = _write_fixture(tmp_path)

    def zero_price(rows):
        rows[1][5] = "0"

    _edit_csv(data_dir / "transactions.csv", zero_price)
    error = _error(data_dir)
    text = str(error)
    assert "transactions.csv row 2" in text
    assert "price_npr must be greater than zero" in text
    assert "zero values are not allowed" in text


def test_negative_area_and_empty_road_width_fail(tmp_path):
    data_dir = _write_fixture(tmp_path)

    def bad_values(rows):
        rows[1][2] = "-0.5"
        rows[1][4] = ""

    _edit_csv(data_dir / "transactions.csv", bad_values)
    error = _error(data_dir)
    text = str(error)
    assert "row 2" in text
    assert "area must be greater than zero" in text
    assert "negative values are not allowed" in text
    assert "road_width_m is empty" in text


@pytest.mark.parametrize(
    ("raw_date", "expected"),
    [
        ("2024-13-01", "not a real calendar date"),
        ("15/03/2024", "not an ISO date"),
        ("", "sale_date is empty"),
    ],
)
def test_bad_dates_are_rejected(tmp_path, raw_date, expected):
    data_dir = _write_fixture(tmp_path)

    def bad_date(rows):
        rows[1][1] = raw_date

    _edit_csv(data_dir / "transactions.csv", bad_date)
    error = _error(data_dir)
    assert "transactions.csv row 2" in str(error)
    assert expected in str(error)


def test_bad_corner_and_distance_values_are_rejected(tmp_path):
    data_dir = _write_fixture(tmp_path)

    def bad_optional(rows):
        rows[1][8] = "maybe"
        rows[2][9] = "0"

    _edit_csv(data_dir / "transactions.csv", bad_optional)
    error = _error(data_dir)
    text = str(error)
    assert "transactions.csv row 2: corner 'maybe' is not a yes/no value" in text
    assert "transactions.csv row 3: dist_centre_m must be greater than zero" in text


def test_duplicate_and_unknown_plot_ids_in_transactions(tmp_path):
    data_dir = _write_fixture(tmp_path)
    _edit_csv(data_dir / "transactions.csv", lambda rows: rows.append(list(rows[1])))
    error = _error(data_dir)
    assert "row 5: duplicate transaction for plot 'SYN-01' on 2024-03-15" in str(error)
    assert "first seen at row 2" in str(error)

    data_dir = _write_fixture(tmp_path)

    def unknown_plot(rows):
        rows[1][0] = "SYN-99"

    _edit_csv(data_dir / "transactions.csv", unknown_plot)
    error = _error(data_dir)
    assert "transactions.csv: plot_id(s) not present in plots.geojson: SYN-99" in str(
        error
    )


# --------------------------------------------------------------------------
# Loud failures: assessed rates


def test_assessed_rate_zero_duplicate_and_unknown_plot(tmp_path):
    data_dir = _write_fixture(tmp_path)

    def zero_rate(rows):
        rows[1][1] = "0"

    _edit_csv(data_dir / "assessed_rates.csv", zero_rate)
    error = _error(data_dir)
    assert "assessed_rates.csv row 2" in str(error)
    assert "rate must be greater than zero" in str(error)

    data_dir = _write_fixture(tmp_path)
    _edit_csv(
        data_dir / "assessed_rates.csv", lambda rows: rows.append(list(rows[1]))
    )
    error = _error(data_dir)
    assert "duplicate assessed rate for plot 'SYN-01'" in str(error)

    data_dir = _write_fixture(tmp_path)

    def unknown_plot(rows):
        rows[2][0] = "SYN-77"

    _edit_csv(data_dir / "assessed_rates.csv", unknown_plot)
    error = _error(data_dir)
    assert (
        "assessed_rates.csv: plot_id(s) not present in plots.geojson: SYN-77"
        in str(error)
    )


def test_assessed_rate_bad_unit_is_rejected(tmp_path):
    data_dir = _write_fixture(tmp_path)

    def bad_unit(rows):
        rows[1][2] = "sq_ft"

    _edit_csv(data_dir / "assessed_rates.csv", bad_unit)
    error = _error(data_dir)
    text = str(error)
    assert "assessed_rates.csv row 2" in text
    assert "sq_ft" in text
    assert "ropani" in text


# --------------------------------------------------------------------------
# Loud failures: geometries


def test_plot_geometry_checks(tmp_path):
    data_dir = _write_fixture(tmp_path)

    def wrong_type(data):
        data["features"][0]["geometry"] = {
            "type": "Point",
            "coordinates": [85.31, 27.73],
        }

    _edit_json(data_dir / "plots.geojson", wrong_type)
    error = _error(data_dir)
    assert "plots.geojson feature 1: geometry type 'Point' is not allowed" in str(error)

    data_dir = _write_fixture(tmp_path)

    def unclosed(data):
        data["features"][0]["geometry"]["coordinates"][0][-1] = [85.31, 27.731]

    _edit_json(data_dir / "plots.geojson", unclosed)
    error = _error(data_dir)
    assert "polygon ring must be closed" in str(error)

    data_dir = _write_fixture(tmp_path)

    def projected(data):
        ring = [[338060.0, 3069000.0]] * 5
        data["features"][0]["geometry"]["coordinates"] = [ring]

    _edit_json(data_dir / "plots.geojson", projected)
    error = _error(data_dir)
    assert "WGS84 longitude/latitude" in str(error)


def test_plot_properties_and_duplicate_plot_ids(tmp_path):
    data_dir = _write_fixture(tmp_path)

    def bad_flag(data):
        data["features"][0]["properties"]["khusibu"] = "maybe"

    _edit_json(data_dir / "plots.geojson", bad_flag)
    error = _error(data_dir)
    assert "property khusibu must be yes/no (got 'maybe')" in str(error)

    data_dir = _write_fixture(tmp_path)

    def missing_id(data):
        data["features"][0]["properties"].pop("plot_id")

    _edit_json(data_dir / "plots.geojson", missing_id)
    error = _error(data_dir)
    assert "required property plot_id is missing or empty" in str(error)

    data_dir = _write_fixture(tmp_path)

    def duplicate(data):
        data["features"][1]["properties"]["plot_id"] = "SYN-01"

    _edit_json(data_dir / "plots.geojson", duplicate)
    error = _error(data_dir)
    assert "duplicate plot_id 'SYN-01'" in str(error)


def test_layer_geometry_checks(tmp_path):
    data_dir = _write_fixture(tmp_path)

    def point_road(data):
        data["features"][0]["geometry"] = {
            "type": "Point",
            "coordinates": [85.31, 27.73],
        }

    _edit_json(data_dir / "roads.geojson", point_road)
    error = _error(data_dir)
    assert "roads.geojson feature 1: geometry type 'Point' is not allowed" in str(error)

    data_dir = _write_fixture(tmp_path)

    def empty_amenities(data):
        data["features"] = []

    _edit_json(data_dir / "amenities.geojson", empty_amenities)
    error = _error(data_dir)
    assert "amenities.geojson: has no amenity features" in str(error)


# --------------------------------------------------------------------------
# Templates, register and package boundary


def test_templates_are_empty_and_match_the_loader_schema():
    with (TEMPLATES / "transactions_template.csv").open(
        encoding="utf-8", newline=""
    ) as fh:
        rows = list(csv.reader(fh))
    assert len(rows) == 1
    assert tuple(rows[0]) == tuple(TRANSACTION_HEADER)

    with (TEMPLATES / "assessed_rates_template.csv").open(
        encoding="utf-8", newline=""
    ) as fh:
        rows = list(csv.reader(fh))
    assert len(rows) == 1
    assert tuple(rows[0]) == tuple(ASSESSED_RATE_REQUIRED_COLUMNS)

    plots = json.loads((TEMPLATES / "plots_template.geojson").read_text(encoding="utf-8"))
    assert plots["type"] == "FeatureCollection"
    assert plots["features"] == []
    assert tuple(plots["khusibu_template"]["required_properties"]) == tuple(
        PLOT_REQUIRED_PROPERTIES
    )

    for name in ("roads_template.geojson", "amenities_template.geojson"):
        layer = json.loads((TEMPLATES / name).read_text(encoding="utf-8"))
        assert layer["type"] == "FeatureCollection"
        assert layer["features"] == []


def test_register_readme_and_gitignore_are_in_place():
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "data/khusibu/raw/" in gitignore

    register = (REPO_ROOT / "data" / "README.md").read_text(encoding="utf-8")
    assert "khusibu/README.md" in register

    readme = (REPO_ROOT / "data" / "khusibu" / "README.md").read_text(encoding="utf-8")
    for filename in INPUT_FILES.values():
        assert filename in readme
    for column in TRANSACTION_REQUIRED_COLUMNS + TRANSACTION_OPTIONAL_COLUMNS:
        assert column in readme
    assert "no real khusibu data" in readme.lower()


def test_khusibu_package_does_not_import_kapan():
    package = REPO_ROOT / "src" / "khusibu_abm"
    modules = sorted(package.glob("*.py"))
    assert [module.name for module in modules] == ["__init__.py", "calibrate.py", "competition_experiment.py", "features.py", "figures.py", "gap.py", "hedonic.py", "learning_experiment.py", "loader.py", "market_config.py", "model.py", "persona_experiment.py", "rebuild.py", "run.py", "scenarios.py", "site.py", "spatial.py", "sunlight.py", "synthetic.py", "units.py"]
    for module in modules:
        tree = ast.parse(module.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] != "kapan_abm", module.name
            elif isinstance(node, ast.ImportFrom):
                root = (node.module or "").split(".")[0]
                assert root != "kapan_abm", module.name


def test_units_module_is_finite_math_only(tmp_path):
    # Guard against accidental NaN slipping through when a numeric field is a
    # literal "nan" string from a spreadsheet export.
    data_dir = _write_fixture(tmp_path)

    def nan_area(rows):
        rows[1][2] = "nan"

    _edit_csv(data_dir / "transactions.csv", nan_area)
    error = _error(data_dir)
    assert "not a number" in str(error) or "finite" in str(error)
    assert math.isfinite(0.0)
