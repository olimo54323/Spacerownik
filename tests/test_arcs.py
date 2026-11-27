"""Testy zamiany łuków i okręgów na odcinki."""

import math

import pytest

from spacerownik.importers.arcs import DEFAULT_MAX_DEVIATION, linearize_arc, linearize_circle


def _assert_on_circle(points, center, radius, tolerance=1e-9):
    for x, y in points:
        assert math.hypot(x - center[0], y - center[1]) == pytest.approx(radius, abs=tolerance)


def test_semicircle_counterclockwise_keeps_ends_and_stays_on_circle():
    points = linearize_arc((1.0, 0.0), (0.0, 1.0), (-1.0, 0.0))

    assert points[0] == (1.0, 0.0)
    assert points[-1] == (-1.0, 0.0)
    _assert_on_circle(points, (0.0, 0.0), 1.0)
    assert all(y >= -1e-12 for _, y in points)  # łuk przez punkt środkowy (0, 1), czyli górą


def test_semicircle_clockwise_goes_through_middle_point_side():
    points = linearize_arc((1.0, 0.0), (0.0, -1.0), (-1.0, 0.0))

    assert all(y <= 1e-12 for _, y in points)  # łuk przez (0, -1), czyli dołem


def test_chord_deviation_does_not_exceed_limit():
    radius = 10.0
    points = linearize_arc((radius, 0.0), (0.0, radius), (-radius, 0.0))

    # Środek każdej cięciwy leży najdalej od łuku; jego odległość od okręgu to strzałka cięciwy
    for (x1, y1), (x2, y2) in zip(points, points[1:], strict=False):
        sagitta = radius - math.hypot((x1 + x2) / 2, (y1 + y2) / 2)
        assert sagitta <= DEFAULT_MAX_DEVIATION + 1e-12


def test_collinear_points_give_straight_segment():
    assert linearize_arc((0.0, 0.0), (1.0, 1.0), (2.0, 2.0)) == [(0.0, 0.0), (1.0, 1.0), (2.0, 2.0)]


def test_arc_with_large_coordinates_keeps_precision():
    # Współrzędne rzędu PL-2000 (miliony metrów), promień 10 m
    cx, cy = 6_579_472.0, 5_636_280.0
    points = linearize_arc((cx + 10, cy), (cx, cy + 10), (cx - 10, cy))

    _assert_on_circle(points, (cx, cy), 10.0, tolerance=1e-6)


def test_circle_is_closed_and_on_circle():
    points = linearize_circle((1.0, 0.0), (0.0, 1.0), (-1.0, 0.0))

    assert points[0] == points[-1] == (1.0, 0.0)
    _assert_on_circle(points, (0.0, 0.0), 1.0)


def test_circle_through_collinear_points_is_rejected():
    with pytest.raises(ValueError, match="współliniowe"):
        linearize_circle((0.0, 0.0), (1.0, 1.0), (2.0, 2.0))
