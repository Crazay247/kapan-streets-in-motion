"""Unit tests for arclength geometry on a polyline.

Hand-computed lengths: an L of 100 m + 50 m has length 150 m, so 125 m along
it is 25 m up the second leg.
"""

from __future__ import annotations

import pytest

from kapan_abm.geometry import Polyline


def l_shape() -> Polyline:
    return Polyline([(0.0, 0.0), (100.0, 0.0), (100.0, 50.0)])


def test_length_is_the_sum_of_legs():
    assert l_shape().length == pytest.approx(150.0)


def test_point_on_the_first_leg():
    line = l_shape()
    assert line.at(50.0) == pytest.approx((50.0, 0.0))
    assert line.heading(50.0) == pytest.approx((1.0, 0.0))


def test_point_on_the_second_leg():
    line = l_shape()
    assert line.at(125.0) == pytest.approx((100.0, 25.0))
    assert line.heading(125.0) == pytest.approx((0.0, 1.0))


def test_ends_are_exact_and_out_of_range_clamps():
    line = l_shape()
    assert line.at(0.0) == (0.0, 0.0)
    assert line.at(150.0) == (100.0, 50.0)
    assert line.at(-10.0) == (0.0, 0.0)
    assert line.at(500.0) == (100.0, 50.0)


def test_fraction_maps_onto_arclength():
    line = l_shape()
    point, heading = line.at_fraction(0.8)  # 120 m -> 20 m up the second leg
    assert point == pytest.approx((100.0, 20.0))
    assert heading == pytest.approx((0.0, 1.0))
    assert line.at_fraction(0.5)[0] == pytest.approx(line.at(75.0))


def test_reversed_walks_the_same_points_backwards():
    line = l_shape().reversed()
    assert line.length == pytest.approx(150.0)
    # 25 m from the far end = original 125 m, heading reversed.
    assert line.at(25.0) == pytest.approx((100.0, 25.0))
    assert line.heading(25.0) == pytest.approx((0.0, -1.0))
    assert line.at(0.0) == (100.0, 50.0)


def test_project_finds_arclength_of_the_nearest_point():
    line = l_shape()
    assert line.project(-10.0, 0.0) == pytest.approx(0.0)
    assert line.project(100.0, 60.0) == pytest.approx(150.0)
    assert line.project(95.0, 10.0) == pytest.approx(110.0)  # nearest is on leg 2
    assert line.project(40.0, -5.0) == pytest.approx(40.0)


def test_sub_keeps_the_arclength_window():
    line = l_shape()
    sub = line.sub(50.0, 125.0)
    assert sub.points[0] == pytest.approx((50.0, 0.0))
    assert sub.points[-1] == pytest.approx((100.0, 25.0))
    assert sub.length == pytest.approx(75.0)
    # A window wholly on one leg is that leg.
    assert line.sub(10.0, 30.0).points == ((10.0, 0.0), (30.0, 0.0))
    # Clamped and order-safe.
    assert line.sub(-5.0, 1e6).length == pytest.approx(line.length)


def test_duplicate_points_are_dropped():
    line = Polyline([(0.0, 0.0), (0.0, 0.0), (10.0, 0.0)])
    assert line.length == pytest.approx(10.0)
    assert line.points == ((0.0, 0.0), (10.0, 0.0))


def test_single_point_is_legal():
    line = Polyline([(5.0, 7.0)])
    assert line.length == 0.0
    assert line.at(3.0) == (5.0, 7.0)
    assert line.heading(3.0) == (1.0, 0.0)


def test_empty_is_rejected():
    with pytest.raises(ValueError):
        Polyline([])


def test_through_uses_geometry_or_junction_line():
    positions = {"a": (0.0, 0.0), "b": (12.0, 0.0)}
    straight = Polyline.through(positions, "a", "b", {})
    assert straight.length == pytest.approx(12.0)
    # The geometry stops 2 m short of b: the exact junction is appended.
    bent = Polyline.through(positions, "a", "b", {"geometry": [(0, 0), (5, 5), (10, 0)]})
    assert bent.points == ((0.0, 0.0), (5.0, 5.0), (10.0, 0.0), (12.0, 0.0))


def test_through_orients_reversed_geometry():
    positions = {"a": (0.0, 0.0), "b": (10.0, 0.0)}
    # Stored backwards (starts at b) and slightly beyond the junctions.
    line = Polyline.through(positions, "a", "b", {"geometry": [(12, 0), (6, 5), (-2, 0)]})
    assert line.points[0] == (0.0, 0.0)
    assert line.points[-1] == (10.0, 0.0)
    # Walking a->b goes towards +x, so the bump at x=6 is reached before b.
    xs = [line.at(s)[0] for s in range(0, int(line.length) + 1)]
    assert xs[0] < xs[len(xs) // 2] < xs[-1]
