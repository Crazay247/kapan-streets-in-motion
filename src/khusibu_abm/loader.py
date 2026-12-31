"""Load and validate the Khusibu land-price inputs.

The contract is documented in ``data/khusibu/README.md``. Nothing here invents
data: every value comes from the five input files, every area/rate conversion
goes through :mod:`khusibu_abm.units`, and every problem found (missing file,
missing column, bad unit, bad date, non-positive price/area/width, bad
geometry) is collected and raised together in one :class:`KhusibuInputError`
so the check fails loudly in a single pass.

Inputs live in a data directory (by default ``data/khusibu/raw``, which is
git-ignored because real Malpot records may carry names):

    plots.geojson           Polygon/MultiPolygon plots, properties plot_id,
                            khusibu, area_group, block_id
    transactions.csv        Malpot sales: plot_id, sale_date, area, area_unit,
                            road_width_m, price_npr, price_type, source_code
                            (+ optional corner, dist_centre_m, dist_river_m)
    assessed_rates.csv      plot_id, assessed_rate, rate_unit, rate_year
    price_index.csv         year, index, source (inflation adjustment)
    roads.geojson           LineString/MultiLineString road layers
    amenities.geojson       Point/line/polygon amenity layers

Command line check::

    python -m khusibu_abm.loader data/khusibu/raw
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from .units import UnitError, area_to_m2, normalize_unit, rate_to_npr_per_m2

#: The six files the study reads, keyed by logical name.
INPUT_FILES: dict[str, str] = {
    "plots": "plots.geojson",
    "transactions": "transactions.csv",
    "assessed_rates": "assessed_rates.csv",
    "price_index": "price_index.csv",
    "roads": "roads.geojson",
    "amenities": "amenities.geojson",
}

#: Required properties on every plot feature in ``plots.geojson``.
PLOT_REQUIRED_PROPERTIES: tuple[str, ...] = (
    "plot_id",
    "khusibu",
    "area_group",
    "block_id",
)

#: Allowed ``area_group`` values on plots. ``khusibu`` must match the flag.
AREA_GROUPS: tuple[str, ...] = ("khusibu", "other_pooled", "non_pooled")

#: Required columns in ``transactions.csv``.
TRANSACTION_REQUIRED_COLUMNS: tuple[str, ...] = (
    "plot_id",
    "sale_date",
    "area",
    "area_unit",
    "road_width_m",
    "price_npr",
    "price_type",
    "source_code",
)

#: Allowed ``price_type`` values. Price types are never mixed unlabelled.
PRICE_TYPES: tuple[str, ...] = (
    "recorded_sale",
    "asking",
    "valuation",
    "recalled",
)

#: Optional columns in ``transactions.csv`` (Phase 3 regressors, validated if
#: the column is present).
TRANSACTION_OPTIONAL_COLUMNS: tuple[str, ...] = (
    "corner",
    "dist_centre_m",
    "dist_river_m",
)

#: Required columns in ``assessed_rates.csv``. Rates are time-varying:
#: one row per (plot_id, rate_year).
ASSESSED_RATE_REQUIRED_COLUMNS: tuple[str, ...] = (
    "plot_id",
    "assessed_rate",
    "rate_unit",
    "rate_year",
)

#: Required columns in ``price_index.csv`` (inflation adjustment series).
PRICE_INDEX_REQUIRED_COLUMNS: tuple[str, ...] = ("year", "index", "source")

_TRUE_VALUES = {"true", "yes", "y", "1"}
_FALSE_VALUES = {"false", "no", "n", "0"}
_PLOT_GEOMETRY_TYPES = {"Polygon", "MultiPolygon"}
_ROAD_GEOMETRY_TYPES = {"LineString", "MultiLineString"}
_AMENITY_GEOMETRY_TYPES = {
    "Point",
    "MultiPoint",
    "LineString",
    "MultiLineString",
    "Polygon",
    "MultiPolygon",
}


class KhusibuInputError(ValueError):
    """Raised when Khusibu inputs break the schema.

    ``problems`` holds every individual problem found, in plain language, with
    the file and (for CSV rows) line number.
    """

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        lines = "\n".join(f"  - {problem}" for problem in self.problems)
        super().__init__(
            f"Khusibu input check failed with {len(self.problems)} problem(s):\n{lines}"
        )


@dataclass(frozen=True)
class Plot:
    """One plot polygon from ``plots.geojson``."""

    plot_id: str
    khusibu: bool
    geometry: dict[str, Any]
    properties: dict[str, Any]


@dataclass(frozen=True)
class Readiness:
    """What the loaded inputs contain, for the CLI summary and Phase 3."""

    plots: int
    khusibu_plots: int
    transactions: int
    khusibu_transactions: int
    assessed_rates: int
    roads: int
    amenities: int
    first_sale_year: int | None
    last_sale_year: int | None
    optional_fields_present: dict[str, bool] = field(default_factory=dict)
    price_index_years: int = 0
    first_price_index_year: int | None = None
    last_price_index_year: int | None = None


@dataclass(frozen=True)
class StudyConfig:
    """Project-level dates from ``config/khusibu_study.json``."""

    pooling_start_year: int
    pooling_end_year: int
    sources: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


def default_study_config_path() -> Path:
    """Default study config: ``<repo>/config/khusibu_study.json``."""
    return Path(__file__).resolve().parents[2] / "config" / "khusibu_study.json"


def load_study_config(path: str | Path | None = None) -> StudyConfig:
    """Read pooling start/end years with their recorded sources."""
    target = Path(path) if path is not None else default_study_config_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise KhusibuInputError([f"study config {target} cannot be read ({exc})"]) from exc
    if not isinstance(data, dict):
        raise KhusibuInputError([f"study config {target} must be a JSON object"])
    problems: list[str] = []
    years: dict[str, int] = {}
    for key in ("pooling_start_year", "pooling_end_year"):
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            problems.append(f"study config: {key} must be an integer year (got {value!r})")
        else:
            years[key] = value
    if problems:
        raise KhusibuInputError(problems)
    if years["pooling_end_year"] < years["pooling_start_year"]:
        raise KhusibuInputError(
            ["study config: pooling_end_year is before pooling_start_year"]
        )
    return StudyConfig(
        pooling_start_year=years["pooling_start_year"],
        pooling_end_year=years["pooling_end_year"],
        sources=tuple(str(s) for s in data.get("sources", [])),
        notes=tuple(str(s) for s in data.get("notes", [])),
    )


@dataclass
class KhusibuDataset:
    """Validated Khusibu inputs ready for analysis."""

    source_dir: Path
    plots: list[Plot]
    transactions: pd.DataFrame
    assessed_rates: pd.DataFrame
    roads: list[dict[str, Any]]
    amenities: list[dict[str, Any]]
    readiness: Readiness
    price_index: pd.DataFrame = field(default_factory=pd.DataFrame)

    def summary(self) -> str:
        ready = self.readiness
        years = (
            f"{ready.first_sale_year}-{ready.last_sale_year}"
            if ready.first_sale_year is not None
            else "no sales"
        )
        optional = ", ".join(
            f"{name}={'yes' if present else 'no'}"
            for name, present in ready.optional_fields_present.items()
        )
        return "\n".join(
            [
                f"Khusibu inputs OK from {self.source_dir}",
                f"  plots: {ready.plots} ({ready.khusibu_plots} marked Khusibu)",
                (
                    f"  transactions: {ready.transactions} "
                    f"({ready.khusibu_transactions} on Khusibu plots), "
                    f"sale years {years}"
                ),
                f"  assessed rates: {ready.assessed_rates} plot(s)",
                (
                    f"  price index: {ready.price_index_years} year(s) "
                    f"({ready.first_price_index_year}-{ready.last_price_index_year})"
                ),
                f"  roads: {ready.roads} feature(s); amenities: {ready.amenities} feature(s)",
                f"  Phase 3 optional regressors: {optional}",
            ]
        )


def _parse_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value == 1:
            return True
        if value == 0:
            return False
        return None
    if isinstance(value, str):
        key = value.strip().lower()
        if key in _TRUE_VALUES:
            return True
        if key in _FALSE_VALUES:
            return False
    return None


def _parse_positive(value: Any, label: str) -> tuple[float | None, str | None]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, f"{label} is empty"
    if isinstance(value, bool):
        return None, f"{label} {value!r} is not a number"
    try:
        number = (
            float(str(value).strip().replace(",", ""))
            if isinstance(value, str)
            else float(value)
        )
    except (TypeError, ValueError):
        return None, f"{label} {value!r} is not a number"
    if not math.isfinite(number):
        return None, f"{label} must be finite (got {value!r})"
    if number <= 0:
        kind = "zero" if number == 0 else "negative"
        return (
            None,
            f"{label} must be greater than zero (got {number:g}; {kind} values are not allowed)",
        )
    return number, None


def _parse_year(value: Any, label: str) -> tuple[int | None, str | None]:
    """Parse a four-digit year; ranges beyond 1900-2100 are rejected."""
    text = "" if value is None else str(value).strip()
    if not text:
        return None, f"{label} is empty"
    if len(text) != 4 or not text.isdigit():
        return None, f"{label} {value!r} is not a four-digit year"
    year = int(text)
    if not 1900 <= year <= 2100:
        return None, f"{label} {year} is outside the allowed range 1900-2100"
    return year, None


def _read_csv(
    path: Path, problems: list[str]
) -> tuple[list[str] | None, list[tuple[int, dict[str, str]]]]:
    """Read a CSV with its header; collect structural problems."""
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            raw_rows = list(csv.reader(fh))
    except (OSError, UnicodeDecodeError) as exc:
        problems.append(f"{path.name}: cannot be read ({exc})")
        return None, []
    if not raw_rows:
        problems.append(f"{path.name}: file is empty (expected a header row)")
        return None, []
    header = [cell.strip() for cell in raw_rows[0]]
    if not any(header):
        problems.append(f"{path.name}: header row is empty")
        return None, []
    if any(not cell for cell in header):
        bad_column = header.index("") + 1
        problems.append(f"{path.name}: header has an empty column name at column {bad_column}")
    duplicates = sorted({cell for cell in header if cell and header.count(cell) > 1})
    if duplicates:
        problems.append(
            f"{path.name}: duplicate column name(s): {', '.join(duplicates)}"
        )
    if any(not cell for cell in header) or duplicates:
        return header, []

    rows: list[tuple[int, dict[str, str]]] = []
    for line_no, cells in enumerate(raw_rows[1:], start=2):
        if not any(cell.strip() for cell in cells):
            continue
        if len(cells) != len(header):
            problems.append(
                f"{path.name} row {line_no}: has {len(cells)} cell(s), expected {len(header)}"
            )
            continue
        rows.append((line_no, {key: value.strip() for key, value in zip(header, cells)}))
    return header, rows


def _text(value: str | None) -> str:
    return (value or "").strip()


def _load_transactions(
    path: Path, problems: list[str]
) -> pd.DataFrame | None:
    header, rows = _read_csv(path, problems)
    if header is None:
        return None
    missing = [col for col in TRANSACTION_REQUIRED_COLUMNS if col not in header]
    if missing:
        problems.append(
            f"{path.name}: missing required column(s): {', '.join(missing)} "
            f"(required: {', '.join(TRANSACTION_REQUIRED_COLUMNS)})"
        )
        return None
    if not rows:
        problems.append(
            f"{path.name}: has no transaction rows (a header alone is a template, not data)"
        )
        return None

    extra_columns = [
        col
        for col in header
        if col not in TRANSACTION_REQUIRED_COLUMNS
        and col not in TRANSACTION_OPTIONAL_COLUMNS
    ]
    seen: dict[tuple[str, str], int] = {}
    records: list[dict[str, Any]] = []
    for line_no, raw in rows:
        prefix = f"{path.name} row {line_no}"
        before = len(problems)

        plot_id = _text(raw.get("plot_id"))
        if not plot_id:
            problems.append(f"{prefix}: plot_id is empty")

        sale_text = _text(raw.get("sale_date"))
        sale_date: date | None = None
        if not sale_text:
            problems.append(f"{prefix}: sale_date is empty")
        elif not (
            len(sale_text) == 10
            and sale_text[4] == "-"
            and sale_text[7] == "-"
        ):
            problems.append(
                f"{prefix}: sale_date {sale_text!r} is not an ISO date (expected YYYY-MM-DD)"
            )
        else:
            try:
                sale_date = date.fromisoformat(sale_text)
            except ValueError:
                problems.append(
                    f"{prefix}: sale_date {sale_text!r} is not a real calendar date (expected YYYY-MM-DD)"
                )

        area_m2: float | None = None
        try:
            area_m2 = area_to_m2(_text(raw.get("area")), _text(raw.get("area_unit")))
        except UnitError as exc:
            problems.append(f"{prefix}: {exc}")

        road_width_m, width_error = _parse_positive(
            _text(raw.get("road_width_m")), "road_width_m"
        )
        if width_error:
            problems.append(f"{prefix}: {width_error}")

        price_npr, price_error = _parse_positive(
            _text(raw.get("price_npr")), "price_npr"
        )
        if price_error:
            problems.append(f"{prefix}: {price_error}")

        price_type = _text(raw.get("price_type")).lower()
        if price_type not in PRICE_TYPES:
            problems.append(
                f"{prefix}: price_type {raw.get('price_type')!r} is not allowed "
                f"(use one of: {', '.join(PRICE_TYPES)})"
            )
        source_code = _text(raw.get("source_code"))
        if not source_code:
            problems.append(f"{prefix}: source_code is empty")

        corner: bool | None = None
        if "corner" in header:
            corner = _parse_bool(raw.get("corner"))
            if corner is None:
                problems.append(
                    f"{prefix}: corner {raw.get('corner')!r} is not a yes/no value "
                    "(use yes or no, or drop the column)"
                )

        distances: dict[str, float] = {}
        for col in ("dist_centre_m", "dist_river_m"):
            if col in header:
                number, error = _parse_positive(raw.get(col), col)
                if error:
                    problems.append(f"{prefix}: {error}")
                elif number is not None:
                    distances[col] = number

        if len(problems) != before:
            continue

        assert plot_id and sale_date is not None and area_m2 is not None
        assert road_width_m is not None and price_npr is not None
        key = (plot_id, sale_text)
        if key in seen:
            problems.append(
                f"{prefix}: duplicate transaction for plot {plot_id!r} on {sale_text} "
                f"(first seen at row {seen[key]})"
            )
            continue
        seen[key] = line_no

        record: dict[str, Any] = {
            "plot_id": plot_id,
            "sale_date": sale_text,
            "sale_year": sale_date.year,
            "area": float(_text(raw.get("area")).replace(",", "")),
            "area_unit": normalize_unit(_text(raw.get("area_unit"))),
            "area_m2": area_m2,
            "price_npr": price_npr,
            "price_per_m2": price_npr / area_m2,
            "road_width_m": road_width_m,
            "price_type": price_type,
            "source_code": source_code,
        }
        if "corner" in header:
            record["corner"] = corner
        for col in ("dist_centre_m", "dist_river_m"):
            if col in header:
                record[col] = distances[col]
        for col in extra_columns:
            record[col] = raw.get(col, "")
        records.append(record)

    if not records:
        return None
    return pd.DataFrame.from_records(records)


def _load_assessed_rates(
    path: Path, problems: list[str]
) -> pd.DataFrame | None:
    header, rows = _read_csv(path, problems)
    if header is None:
        return None
    missing = [col for col in ASSESSED_RATE_REQUIRED_COLUMNS if col not in header]
    if missing:
        problems.append(
            f"{path.name}: missing required column(s): {', '.join(missing)} "
            f"(required: {', '.join(ASSESSED_RATE_REQUIRED_COLUMNS)})"
        )
        return None
    if not rows:
        problems.append(
            f"{path.name}: has no assessed-rate rows (a header alone is a template, not data)"
        )
        return None

    extra_columns = [col for col in header if col not in ASSESSED_RATE_REQUIRED_COLUMNS]
    seen: dict[tuple[str, int], int] = {}
    records: list[dict[str, Any]] = []
    for line_no, raw in rows:
        prefix = f"{path.name} row {line_no}"
        before = len(problems)

        plot_id = _text(raw.get("plot_id"))
        if not plot_id:
            problems.append(f"{prefix}: plot_id is empty")

        assessed_rate: float | None = None
        try:
            assessed_rate = rate_to_npr_per_m2(
                _text(raw.get("assessed_rate")), _text(raw.get("rate_unit"))
            )
        except UnitError as exc:
            problems.append(f"{prefix}: {exc}")

        rate_year, year_error = _parse_year(raw.get("rate_year"), "rate_year")
        if year_error:
            problems.append(f"{prefix}: {year_error}")

        if len(problems) != before:
            continue

        assert plot_id and assessed_rate is not None and rate_year is not None
        key = (plot_id, rate_year)
        if key in seen:
            problems.append(
                f"{prefix}: duplicate assessed rate for plot {plot_id!r} in {rate_year} "
                f"(first seen at row {seen[key]})"
            )
            continue
        seen[key] = line_no

        record: dict[str, Any] = {
            "plot_id": plot_id,
            "assessed_rate": float(_text(raw.get("assessed_rate")).replace(",", "")),
            "rate_unit": normalize_unit(_text(raw.get("rate_unit"))),
            "rate_year": rate_year,
            "assessed_rate_npr_per_m2": assessed_rate,
        }
        for col in extra_columns:
            record[col] = raw.get(col, "")
        records.append(record)

    if not records:
        return None
    return pd.DataFrame.from_records(records)


def _load_price_index(
    path: Path, problems: list[str]
) -> pd.DataFrame | None:
    """Load the annual price index used for inflation adjustment."""
    header, rows = _read_csv(path, problems)
    if header is None:
        return None
    missing = [col for col in PRICE_INDEX_REQUIRED_COLUMNS if col not in header]
    if missing:
        problems.append(
            f"{path.name}: missing required column(s): {', '.join(missing)} "
            f"(required: {', '.join(PRICE_INDEX_REQUIRED_COLUMNS)})"
        )
        return None
    if not rows:
        problems.append(
            f"{path.name}: has no price-index rows (a header alone is a template, not data)"
        )
        return None

    extra_columns = [
        col for col in header if col not in PRICE_INDEX_REQUIRED_COLUMNS
    ]
    seen: dict[int, int] = {}
    records: list[dict[str, Any]] = []
    for line_no, raw in rows:
        prefix = f"{path.name} row {line_no}"
        before = len(problems)
        year, year_error = _parse_year(raw.get("year"), "year")
        if year_error:
            problems.append(f"{prefix}: {year_error}")
        index_value, index_error = _parse_positive(raw.get("index"), "index")
        if index_error:
            problems.append(f"{prefix}: {index_error}")
        source = _text(raw.get("source"))
        if not source:
            problems.append(f"{prefix}: source is empty")
        if len(problems) != before:
            continue
        assert year is not None and index_value is not None
        if year in seen:
            problems.append(
                f"{prefix}: duplicate year {year} in {path.name} "
                f"(first seen at row {seen[year]})"
            )
            continue
        seen[year] = line_no
        record: dict[str, Any] = {
            "year": year,
            "index": index_value,
            "source": source,
        }
        for col in extra_columns:
            record[col] = raw.get(col, "")
        records.append(record)

    if not records:
        return None
    frame = pd.DataFrame.from_records(records)
    return frame.sort_values("year", ignore_index=True)


def _load_feature_collection(
    path: Path, problems: list[str]
) -> list[dict[str, Any]] | None:
    try:
        with path.open("r", encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        problems.append(f"{path.name}: cannot be read as GeoJSON ({exc})")
        return None
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        problems.append(f"{path.name}: top level must be a GeoJSON FeatureCollection")
        return None
    features = data.get("features")
    if not isinstance(features, list):
        problems.append(f"{path.name}: 'features' must be a list of features")
        return None
    return features


def _position_problem(value: Any) -> str | None:
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return "a position must be [longitude, latitude]"
    for coordinate in value[:2]:
        if isinstance(coordinate, bool) or not isinstance(coordinate, (int, float)):
            return "longitude/latitude must be numbers"
        if not math.isfinite(float(coordinate)):
            return "longitude/latitude must be finite"
    lon, lat = float(value[0]), float(value[1])
    if not -180.0 <= lon <= 180.0 or not -90.0 <= lat <= 90.0:
        return (
            "coordinates must be WGS84 longitude/latitude (EPSG:4326); "
            "projected or swapped coordinates are not accepted"
        )
    return None


def _line_problem(coords: Any, *, ring: bool) -> str | None:
    if not isinstance(coords, list):
        return "coordinates must be a list of positions"
    minimum = 4 if ring else 2
    if len(coords) < minimum:
        kind = "closed ring" if ring else "line"
        return f"a {kind} needs at least {minimum} positions"
    for position in coords:
        problem = _position_problem(position)
        if problem:
            return problem
    if ring and list(coords[0][:2]) != list(coords[-1][:2]):
        return "a polygon ring must be closed (first position equals last position)"
    return None


def _polygon_problem(coords: Any) -> str | None:
    if not isinstance(coords, list) or not coords:
        return "polygon coordinates must be a non-empty list of rings"
    for ring in coords:
        problem = _line_problem(ring, ring=True)
        if problem:
            return problem
    return None


def _geometry_problem(
    geometry: Any, allowed_types: set[str]
) -> str | None:
    if not isinstance(geometry, dict):
        return "geometry must be a GeoJSON geometry object"
    geom_type = geometry.get("type")
    if geom_type not in allowed_types:
        return (
            f"geometry type {geom_type!r} is not allowed here; "
            f"expected one of: {', '.join(sorted(allowed_types))}"
        )
    coords = geometry.get("coordinates")
    if geom_type == "Polygon":
        return _polygon_problem(coords)
    if geom_type == "MultiPolygon":
        if not isinstance(coords, list) or not coords:
            return "MultiPolygon coordinates must be a non-empty list of polygons"
        for polygon in coords:
            problem = _polygon_problem(polygon)
            if problem:
                return problem
        return None
    if geom_type == "Point":
        return _position_problem(coords)
    if geom_type == "MultiPoint":
        if not isinstance(coords, list) or not coords:
            return "MultiPoint coordinates must be a non-empty list of positions"
        for position in coords:
            problem = _position_problem(position)
            if problem:
                return problem
        return None
    if geom_type == "LineString":
        return _line_problem(coords, ring=False)
    if geom_type == "MultiLineString":
        if not isinstance(coords, list) or not coords:
            return "MultiLineString coordinates must be a non-empty list of lines"
        for line in coords:
            problem = _line_problem(line, ring=False)
            if problem:
                return problem
        return None
    return None


def _load_plots(
    path: Path, problems: list[str]
) -> list[Plot] | None:
    features = _load_feature_collection(path, problems)
    if features is None:
        return None
    if not features:
        problems.append(
            f"{path.name}: has no plot features (an empty FeatureCollection is a template, not data)"
        )
        return None

    plots: list[Plot] = []
    seen: dict[str, int] = {}
    for index, feature in enumerate(features, start=1):
        prefix = f"{path.name} feature {index}"
        before = len(problems)
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            problems.append(f"{prefix}: must be a GeoJSON Feature object")
            continue
        geometry = feature.get("geometry")
        problem = _geometry_problem(geometry, _PLOT_GEOMETRY_TYPES)
        if problem:
            problems.append(f"{prefix}: {problem}")
        properties = feature.get("properties")
        if not isinstance(properties, dict):
            problems.append(
                f"{prefix}: properties must be an object with plot_id and khusibu"
            )
            properties = {}
        plot_id_value = properties.get("plot_id")
        plot_id = (
            ""
            if plot_id_value is None
            else str(plot_id_value).strip()
        )
        if not plot_id:
            problems.append(f"{prefix}: required property plot_id is missing or empty")
        khusibu = _parse_bool(properties.get("khusibu"))
        if khusibu is None:
            problems.append(
                f"{prefix}: property khusibu must be yes/no (got {properties.get('khusibu')!r})"
            )
        area_group_raw = properties.get("area_group")
        area_group = (
            ""
            if area_group_raw is None
            else str(area_group_raw).strip().lower()
        )
        if not area_group:
            problems.append(f"{prefix}: required property area_group is missing or empty")
        elif area_group not in AREA_GROUPS:
            problems.append(
                f"{prefix}: property area_group {area_group_raw!r} is not allowed "
                f"(use one of: {', '.join(AREA_GROUPS)})"
            )
        block_value = properties.get("block_id")
        block_id = "" if block_value is None else str(block_value).strip()
        if not block_id:
            problems.append(f"{prefix}: required property block_id is missing or empty")
        if (
            khusibu is not None
            and area_group in AREA_GROUPS
            and (area_group == "khusibu") != khusibu
        ):
            problems.append(
                f"{prefix}: property area_group {area_group!r} is inconsistent with "
                f"khusibu={properties.get('khusibu')!r} (khusibu=yes plots must use "
                "area_group 'khusibu'; all other plots must not)"
            )
        if len(problems) != before:
            continue
        assert plot_id and khusibu is not None
        if plot_id in seen:
            problems.append(
                f"{prefix}: duplicate plot_id {plot_id!r} (first seen at feature {seen[plot_id]})"
            )
            continue
        seen[plot_id] = index
        plots.append(
            Plot(
                plot_id=plot_id,
                khusibu=khusibu,
                geometry=geometry,
                properties=dict(properties),
            )
        )
    return plots if plots else None


def _load_layer(
    path: Path,
    problems: list[str],
    allowed_types: set[str],
    label: str,
) -> list[dict[str, Any]] | None:
    features = _load_feature_collection(path, problems)
    if features is None:
        return None
    if not features:
        problems.append(
            f"{path.name}: has no {label} features (an empty FeatureCollection is a template, not data)"
        )
        return None
    clean: list[dict[str, Any]] = []
    for index, feature in enumerate(features, start=1):
        prefix = f"{path.name} feature {index}"
        before = len(problems)
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            problems.append(f"{prefix}: must be a GeoJSON Feature object")
            continue
        problem = _geometry_problem(feature.get("geometry"), allowed_types)
        if problem:
            problems.append(f"{prefix}: {problem}")
        properties = feature.get("properties")
        if properties is None:
            properties = {}
        elif not isinstance(properties, dict):
            problems.append(f"{prefix}: properties must be an object or null")
        if len(problems) != before:
            continue
        clean.append(
            {
                "type": "Feature",
                "geometry": feature["geometry"],
                "properties": dict(properties),
            }
        )
    return clean if clean else None


def _check_plot_references(
    plots: list[Plot] | None,
    transactions: pd.DataFrame | None,
    assessed_rates: pd.DataFrame | None,
    problems: list[str],
) -> None:
    if plots is None:
        return
    known = {plot.plot_id for plot in plots}
    if transactions is not None and "plot_id" in transactions:
        unknown = sorted(set(transactions["plot_id"]) - known)
        if unknown:
            problems.append(
                "transactions.csv: plot_id(s) not present in plots.geojson: "
                + ", ".join(unknown)
            )
    if assessed_rates is not None and "plot_id" in assessed_rates:
        unknown = sorted(set(assessed_rates["plot_id"]) - known)
        if unknown:
            problems.append(
                "assessed_rates.csv: plot_id(s) not present in plots.geojson: "
                + ", ".join(unknown)
            )


def load_inputs(data_dir: str | Path) -> KhusibuDataset:
    """Read and validate the five Khusibu input files in ``data_dir``.

    Raises :class:`KhusibuInputError` listing every problem when any file is
    missing, any column is missing, or any value breaks the schema.
    """
    source = Path(data_dir)
    if not source.exists():
        raise KhusibuInputError([f"data directory does not exist: {source}"])
    if not source.is_dir():
        raise KhusibuInputError([f"data path is not a directory: {source}"])

    paths = {key: source / name for key, name in INPUT_FILES.items()}
    missing_files = [
        f"{path.name} is missing from {source}"
        for path in paths.values()
        if not path.is_file()
    ]
    if missing_files:
        raise KhusibuInputError(missing_files)

    problems: list[str] = []
    plots = _load_plots(paths["plots"], problems)
    transactions = _load_transactions(paths["transactions"], problems)
    assessed_rates = _load_assessed_rates(paths["assessed_rates"], problems)
    price_index = _load_price_index(paths["price_index"], problems)
    roads = _load_layer(paths["roads"], problems, _ROAD_GEOMETRY_TYPES, "road")
    amenities = _load_layer(
        paths["amenities"], problems, _AMENITY_GEOMETRY_TYPES, "amenity"
    )
    _check_plot_references(plots, transactions, assessed_rates, problems)

    if problems:
        raise KhusibuInputError(problems)
    assert plots is not None
    assert transactions is not None
    assert assessed_rates is not None
    assert price_index is not None
    assert roads is not None
    assert amenities is not None

    khusibu_ids = {plot.plot_id for plot in plots if plot.khusibu}
    optional_fields_present = {
        name: name in transactions.columns
        for name in TRANSACTION_OPTIONAL_COLUMNS
    }
    readiness = Readiness(
        plots=len(plots),
        khusibu_plots=len(khusibu_ids),
        transactions=int(len(transactions)),
        khusibu_transactions=int(
            transactions["plot_id"].isin(khusibu_ids).sum()
        ),
        assessed_rates=int(len(assessed_rates)),
        roads=len(roads),
        amenities=len(amenities),
        first_sale_year=(
            int(transactions["sale_year"].min())
            if len(transactions)
            else None
        ),
        last_sale_year=(
            int(transactions["sale_year"].max())
            if len(transactions)
            else None
        ),
        optional_fields_present=optional_fields_present,
        price_index_years=int(len(price_index)),
        first_price_index_year=(
            int(price_index["year"].min()) if len(price_index) else None
        ),
        last_price_index_year=(
            int(price_index["year"].max()) if len(price_index) else None
        ),
    )
    return KhusibuDataset(
        source_dir=source,
        plots=plots,
        transactions=transactions,
        assessed_rates=assessed_rates,
        roads=roads,
        amenities=amenities,
        readiness=readiness,
        price_index=price_index,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Check the Khusibu input files against the schema in data/khusibu/README.md."
        )
    )
    parser.add_argument(
        "data_dir",
        nargs="?",
        default="data/khusibu/raw",
        help="folder containing the five input files (default: data/khusibu/raw)",
    )
    args = parser.parse_args(argv)
    try:
        dataset = load_inputs(args.data_dir)
    except KhusibuInputError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(dataset.summary())
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through the CLI test
    raise SystemExit(main())
