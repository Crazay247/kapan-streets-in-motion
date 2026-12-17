"""Tests for the study-network builder's width provenance.

The processed network is git-ignored, so the test does not read it: it pins
the decision function that writes ``width_m`` together with ``width_source``.
An OSM-tagged width must never be confused with a class fallback.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location(
    "kapan_build_study_network", REPO_ROOT / "scripts" / "build_study_network.py"
)
builder = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(builder)


def test_osm_width_is_kept_and_labelled():
    assert builder.width_for("4.5", "residential") == (4.5, "osm")
    # A numeric tag arrives as a string from XML; an already-parsed float is
    # accepted too (the function is the single decision point).
    assert builder.width_for(6, "tertiary") == (6.0, "osm")


def test_missing_or_invalid_width_falls_back_by_class():
    for raw in ("", None, "wide", "3,5 m"):
        width, source = builder.width_for(raw, "residential")
        assert source == "class_fallback", raw
        assert width == builder.WIDTH_BY_CLASS["residential"], raw


def test_unknown_class_uses_the_documented_default():
    width, source = builder.width_for("", "not_a_road_class")
    assert (width, source) == (4.0, "class_fallback")
