"""Unit conversions for the Khusibu study (all values synthetic test numbers)."""

from __future__ import annotations

import math

import pytest

from khusibu_abm.units import (
    ALLOWED_UNITS,
    AANA_M2,
    DAM_M2,
    PAISA_M2,
    ROPANI_M2,
    SOURCE_UNITS,
    UNIT_TO_M2,
    UnitError,
    area_to_m2,
    compound_to_m2,
    normalize_unit,
    rate_to_npr_per_m2,
)


def test_ropani_relations_are_exact_standard_hill_units():
    assert ROPANI_M2 == pytest.approx(5476 * 0.3048**2)
    assert ROPANI_M2 == pytest.approx(508.73704704)
    assert AANA_M2 == pytest.approx(ROPANI_M2 / 16)
    assert PAISA_M2 == pytest.approx(ROPANI_M2 / 64)
    assert DAM_M2 == pytest.approx(ROPANI_M2 / 256)
    assert area_to_m2(1, "ropani") == pytest.approx(ROPANI_M2)
    assert area_to_m2(16, "aana") == pytest.approx(ROPANI_M2)
    assert area_to_m2(64, "paisa") == pytest.approx(ROPANI_M2)
    assert area_to_m2(256, "dam") == pytest.approx(ROPANI_M2)
    assert area_to_m2(100, "m2") == pytest.approx(100.0)
    assert set(UNIT_TO_M2) == {"ropani", "aana", "paisa", "dam", "m2"}
    assert ALLOWED_UNITS == tuple(UNIT_TO_M2)
    assert SOURCE_UNITS == ("ropani", "aana", "paisa", "dam")


def test_compound_ropani_aana_paisa_dam_figure():
    expected = 5 * AANA_M2 + 2 * PAISA_M2 + 1 * DAM_M2
    assert compound_to_m2(0, 5, 2, 1) == pytest.approx(expected)
    assert compound_to_m2(1, 0, 0, 0) == pytest.approx(ROPANI_M2)
    with pytest.raises(UnitError, match="non-negative"):
        compound_to_m2(0, -1, 0, 0)
    with pytest.raises(UnitError, match="greater than zero"):
        compound_to_m2(0, 0, 0, 0)


def test_unit_names_are_normalized_but_not_guessed():
    assert normalize_unit(" Ropani ") == "ropani"
    assert normalize_unit("M2") == "m2"
    with pytest.raises(UnitError) as excinfo:
        normalize_unit("kattha")
    message = str(excinfo.value)
    assert "kattha" in message
    for allowed in ALLOWED_UNITS:
        assert allowed in message
    with pytest.raises(UnitError, match="not text"):
        normalize_unit(5)
    with pytest.raises(UnitError, match="empty"):
        normalize_unit("  ")


@pytest.mark.parametrize("value", [0, -1, "-2.5", "", "abc", math.nan, math.inf, True])
def test_area_must_be_a_positive_finite_number(value):
    with pytest.raises(UnitError):
        area_to_m2(value, "aana")


@pytest.mark.parametrize("value", [0, -10, "0", "n/a", math.nan])
def test_rate_must_be_positive(value):
    with pytest.raises(UnitError):
        rate_to_npr_per_m2(value, "ropani")


def test_rate_conversion_is_per_source_unit():
    # 1 ropani's worth of NPR per ropani is NPR 1 per m2.
    assert rate_to_npr_per_m2(ROPANI_M2, "ropani") == pytest.approx(1.0)
    assert rate_to_npr_per_m2(AANA_M2, "aana") == pytest.approx(1.0)
    assert rate_to_npr_per_m2(PAISA_M2, "paisa") == pytest.approx(1.0)
    assert rate_to_npr_per_m2(DAM_M2, "dam") == pytest.approx(1.0)
    assert rate_to_npr_per_m2(1234, "m2") == pytest.approx(1234.0)


def test_number_strings_with_commas_are_read_as_numbers():
    assert area_to_m2("1,000", "m2") == pytest.approx(1000.0)
    assert rate_to_npr_per_m2("2,000,000", "ropani") == pytest.approx(
        2_000_000 / ROPANI_M2
    )


def test_zero_area_names_the_zero_cause():
    with pytest.raises(UnitError) as excinfo:
        area_to_m2(0, "ropani")
    message = str(excinfo.value)
    assert "greater than zero" in message
    assert "zero" in message
