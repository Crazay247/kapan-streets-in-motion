"""Chart payloads built from the project's own analysis exports.

Three charts are drawn in the private research workspace:

- ``scenario`` - mean travel time per scenario, from ``scenario_summary.csv``;
- ``unlit`` - unlit-lane exposure per profile, from ``B_unlit_exposure.csv``;
- ``quake`` - earthquake-case travel time per profile, from
  ``quake_by_profile.csv``.

Every payload has the same shape::

    {"id", "title", "source", "available", "labels",
     "series": [{"name", "values"}], "markers": [...], "notes": [...],
     "reason": ""}

``series`` values are aligned with ``labels``; a blank or non-numeric cell is
``None``, never a fabricated zero. The first series is the bar height and any
later series (median, p90) are the reference values a view draws as markers
over it. ``markers`` is reserved for further annotations. ``notes`` restate
the real result in words (unlit share, stranded total, sample size), and
``available`` is ``False`` with a ``reason`` when a source is missing or
unusable - reading a chart never raises.
"""

from __future__ import annotations

import csv
import io
import logging
from dataclasses import dataclass

from .service import Library

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Source:
    """Identity of one chart and the export it is drawn from."""

    id: str
    title: str
    filename: str
    preferred: str = ""


_SCENARIO = _Source(
    "scenario", "Mean travel by scenario", "scenario_summary.csv", "demo/full"
)
_UNLIT = _Source(
    "unlit", "Unlit exposure by profile", "B_unlit_exposure.csv", "final_night"
)
_QUAKE = _Source(
    "quake", "Earthquake travel time by profile", "quake_by_profile.csv", "final_quake"
)


# -- payload helpers ------------------------------------------------------


def _payload(
    source: _Source,
    *,
    labels: list | None = None,
    series: list[dict] | None = None,
    markers: list | None = None,
    notes: list[str] | None = None,
    reason: str = "",
) -> dict:
    return {
        "id": source.id,
        "title": source.title,
        "source": source.filename,
        "available": not reason,
        "labels": list(labels or []),
        "series": list(series or []),
        "markers": list(markers or []),
        "notes": list(notes or []),
        "reason": reason,
    }


def _number(value: object) -> float | None:
    """A cell as a float, or ``None`` for blank / non-numeric text."""
    text = str(value).strip() if value is not None else ""
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _column(rows: list[dict], column: str) -> list[float | None]:
    return [_number(row.get(column)) for row in rows]


def _missing(rows: list[dict], columns: tuple[str, ...]) -> list[str]:
    """Columns absent from the header (nothing is missing for no rows)."""
    if not rows:
        return []
    present = set(rows[0].keys())
    return [column for column in columns if column not in present]


def _labelled(rows: list[dict], column: str) -> list[dict]:
    """Rows that carry a non-blank label, so labels and values stay aligned."""
    return [row for row in rows if str(row.get(column) or "").strip()]


def _labels(rows: list[dict], column: str) -> list[str]:
    return [str(row[column]).strip() for row in rows]


def _series(name: str, values: list[float | None]) -> dict:
    return {"name": name, "values": values}


# -- the three charts -----------------------------------------------------


def scenario_chart(rows: list[dict]) -> dict:
    """Mean travel time per scenario, with the unlit share and stranded total."""
    missing = _missing(rows, ("scenario", "mean_travel_min"))
    if missing:
        return _payload(
            _SCENARIO,
            reason=f"{_SCENARIO.filename} is missing the {', '.join(missing)} column.",
        )
    kept = _labelled(rows, "scenario")
    labels = _labels(kept, "scenario")
    means = _column(kept, "mean_travel_min")
    if not any(value is not None for value in means):
        return _payload(
            _SCENARIO,
            reason=f"{_SCENARIO.filename} has no usable mean travel values.",
        )
    notes: list[str] = []
    unlit = [
        (label, value)
        for label, value in zip(labels, _column(kept, "share_unlit"))
        if value is not None
    ]
    if unlit:
        low = min(unlit, key=lambda pair: pair[1])
        high = max(unlit, key=lambda pair: pair[1])
        notes.append(
            f"Unlit share of walking ranges from {low[1]:.1%} ({low[0]}) "
            f"to {high[1]:.1%} ({high[0]})."
        )
    stranded = [value for value in _column(kept, "stranded") if value is not None]
    arrived = [value for value in _column(kept, "arrived") if value is not None]
    if stranded:
        total = sum(stranded)
        notes.append(
            f"{total:.0f} walkers stranded out of {total + sum(arrived):.0f} "
            f"recorded trips across {len(labels)} scenarios."
        )
    return _payload(
        _SCENARIO,
        labels=labels,
        series=[_series("mean_travel_min", means)],
        notes=notes,
    )


def unlit_chart(rows: list[dict]) -> dict:
    """Unlit exposure per profile: mean bars with median and p90 references."""
    missing = _missing(rows, ("profile", "mean"))
    if missing:
        return _payload(
            _UNLIT,
            reason=f"{_UNLIT.filename} is missing the {', '.join(missing)} column.",
        )
    kept = _labelled(rows, "profile")
    labels = _labels(kept, "profile")
    means = _column(kept, "mean")
    if not any(value is not None for value in means):
        return _payload(
            _UNLIT, reason=f"{_UNLIT.filename} has no usable mean values."
        )
    series = [_series("mean", means)]
    for name in ("median", "p90"):
        values = _column(kept, name)
        if any(value is not None for value in values):
            series.append(_series(name, values))
    notes: list[str] = []
    sample = [value for value in _column(kept, "n") if value is not None]
    if sample:
        notes.append(f"Sample: {sum(sample):.0f} walks across {len(labels)} profiles.")
    return _payload(_UNLIT, labels=labels, series=series, notes=notes)


def quake_chart(rows: list[dict]) -> dict:
    """Earthquake-case travel time per profile, with the outcome in words."""
    missing = _missing(rows, ("profile", "mean_travel_min"))
    if missing:
        return _payload(
            _QUAKE,
            reason=f"{_QUAKE.filename} is missing the {', '.join(missing)} column.",
        )
    kept = _labelled(rows, "profile")
    labels = _labels(kept, "profile")
    means = _column(kept, "mean_travel_min")
    if not any(value is not None for value in means):
        return _payload(
            _QUAKE, reason=f"{_QUAKE.filename} has no usable mean travel values."
        )
    series = [_series("mean_travel_min", means)]
    p90 = _column(kept, "p90_travel_min")
    if any(value is not None for value in p90):
        series.append(_series("p90_travel_min", p90))
    notes: list[str] = []
    arrived = [value for value in _column(kept, "arrived") if value is not None]
    stranded = [value for value in _column(kept, "stranded") if value is not None]
    if arrived and stranded:
        total_stranded = sum(stranded)
        if total_stranded == 0:
            notes.append(f"All {sum(arrived):.0f} walkers arrived; 0 stranded.")
        else:
            notes.append(
                f"{sum(arrived):.0f} walkers arrived; {total_stranded:.0f} stranded."
            )
    reroutes = [value for value in _column(kept, "reroutes") if value is not None]
    if reroutes:
        notes.append(f"{sum(reroutes):.0f} reroutes around the closed lanes.")
    return _payload(_QUAKE, labels=labels, series=series, notes=notes)


# -- the payload the workspace asks for ------------------------------------

_CHARTS = (
    (_SCENARIO, scenario_chart),
    (_UNLIT, unlit_chart),
    (_QUAKE, quake_chart),
)


def _find_item(library: Library, source: _Source) -> dict | None:
    """The newest matching item, preferring the canonical export folder."""
    if source.preferred:
        item = library.item_by_filename(
            source.filename, source_contains=source.preferred
        )
        if item is not None:
            return item
    return library.item_by_filename(source.filename)


def _chart(library: Library, source: _Source, build) -> dict:
    try:
        item = _find_item(library, source)
    except Exception:  # noqa: BLE001 - a broken manifest must not fail the page
        log.exception("library manifest lookup failed for %s", source.filename)
        return _payload(
            source,
            reason=f"{source.filename} could not be looked up in the library.",
        )
    if item is None:
        return _payload(source, reason=f"{source.filename} has not been imported yet.")
    key = item.get("key")
    if not key:
        return _payload(source, reason=f"{source.filename} has no stored file key.")
    try:
        chunks, _info = library.storage.get(key)
        raw = b"".join(chunks)
    except KeyError:
        return _payload(
            source,
            reason=f"{source.filename} is listed in the library but its stored "
            "file is missing.",
        )
    except Exception:  # noqa: BLE001 - unreadable storage is an empty state
        log.exception("could not read %s from storage", source.filename)
        return _payload(
            source, reason=f"{source.filename} could not be read from storage."
        )
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _payload(source, reason=f"{source.filename} is not UTF-8 text.")
    return build(list(csv.DictReader(io.StringIO(text))))


def charts_payload(library: Library) -> list[dict]:
    """All three chart payloads, each honest about a missing source."""
    return [_chart(library, source, build) for source, build in _CHARTS]
