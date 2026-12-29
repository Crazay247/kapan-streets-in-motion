"""Nepali land area units for the Khusibu study.

Every conversion from the source units (ropani, aana, paisa, dam) to square
metres happens in this module and nowhere else. Prices and assessed rates
given per source unit are converted here too.

Relations (standard hill-area units):

    1 ropani = 16 aana = 64 paisa = 256 dam = 5,476 sq ft
    1 ft = 0.3048 m exactly, so 1 sq ft = 0.09290304 m2

``m2`` is also accepted as a unit for records that already state square
metres, so the loader does not have to guess.
"""

from __future__ import annotations

import math

SQFT_TO_M2 = 0.3048**2
SQFT_PER_ROPANI = 5476.0
ROPANI_M2 = SQFT_PER_ROPANI * SQFT_TO_M2  # 508.73704704 m2
AANA_M2 = ROPANI_M2 / 16.0
PAISA_M2 = ROPANI_M2 / 64.0
DAM_M2 = ROPANI_M2 / 256.0

#: The single conversion table used by the loader.
UNIT_TO_M2: dict[str, float] = {
    "ropani": ROPANI_M2,
    "aana": AANA_M2,
    "paisa": PAISA_M2,
    "dam": DAM_M2,
    "m2": 1.0,
}

#: Source land units used in Malpot and assessed-rate records.
SOURCE_UNITS: tuple[str, ...] = ("ropani", "aana", "paisa", "dam")

#: Every unit string the loader accepts (canonical, lower case).
ALLOWED_UNITS: tuple[str, ...] = tuple(UNIT_TO_M2)


class UnitError(ValueError):
    """Raised when a unit is unknown or a value cannot be converted."""


def normalize_unit(unit: object) -> str:
    """Return the canonical lower-case unit name or raise :class:`UnitError`."""
    if not isinstance(unit, str):
        raise UnitError(
            f"unit {unit!r} is not text; expected one of: {', '.join(ALLOWED_UNITS)}"
        )
    key = unit.strip().lower()
    if not key:
        raise UnitError(f"unit is empty; expected one of: {', '.join(ALLOWED_UNITS)}")
    if key not in UNIT_TO_M2:
        raise UnitError(
            f"unknown area unit {unit!r}; expected one of: {', '.join(ALLOWED_UNITS)}"
        )
    return key


def _positive_number(value: object, label: str) -> float:
    if isinstance(value, bool):
        raise UnitError(f"{label} {value!r} is not a number")
    try:
        number = float(str(value).strip().replace(",", "")) if isinstance(value, str) else float(value)
    except (TypeError, ValueError) as exc:
        raise UnitError(f"{label} {value!r} is not a number") from exc
    if not math.isfinite(number):
        raise UnitError(f"{label} must be a finite number (got {value!r})")
    if number <= 0:
        kind = "zero" if number == 0 else "negative"
        raise UnitError(f"{label} must be greater than zero (got {number:g}; {kind} values are not allowed)")
    return number


def area_to_m2(value: object, unit: object) -> float:
    """Convert a land area in ropani/aana/paisa/dam/m2 to square metres."""
    key = normalize_unit(unit)
    number = _positive_number(value, "area")
    return number * UNIT_TO_M2[key]


def rate_to_npr_per_m2(rate: object, unit: object) -> float:
    """Convert a price or assessed rate given per source unit to NPR per m2."""
    key = normalize_unit(unit)
    number = _positive_number(rate, "rate")
    return number / UNIT_TO_M2[key]


def compound_to_m2(
    ropani: float = 0.0,
    aana: float = 0.0,
    paisa: float = 0.0,
    dam: float = 0.0,
) -> float:
    """Convert a compound ropani-aana-paisa-dam figure (e.g. 0-5-2-1) to m2.

    Each part must be non-negative; the total must be greater than zero.
    """
    parts = {"ropani": ropani, "aana": aana, "paisa": paisa, "dam": dam}
    total = 0.0
    for key, raw in parts.items():
        try:
            number = float(raw)
        except (TypeError, ValueError) as exc:
            raise UnitError(f"{key} {raw!r} is not a number") from exc
        if not math.isfinite(number) or number < 0:
            raise UnitError(f"{key} must be a finite, non-negative number (got {raw!r})")
        total += number * UNIT_TO_M2[key]
    if total <= 0:
        raise UnitError("compound area must be greater than zero")
    return total
