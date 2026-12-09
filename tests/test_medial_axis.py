"""The axis heuristic."""

from __future__ import annotations

import pytest

from epy_dynamo._core._medial_axis import (
    AxisResult,
    demo_polygon,
    derive_axis,
    polygon_area,
    polyline_length,
)

RECTANGLE = [(0.0, 0.0), (100.0, 0.0), (100.0, 8.0), (0.0, 8.0)]


def test_polygon_area_and_length():
    assert polygon_area(RECTANGLE) == pytest.approx(800.0)
    assert polyline_length([(0, 0), (3, 4)]) == pytest.approx(5.0)
    assert polyline_length([]) == 0.0


def test_slices_keeps_the_axis_centered():
    result = derive_axis(RECTANGLE, method="slices", simplify=0.0)
    assert result.method == "slices"
    assert result.length > 80
    assert all(3.0 <= y <= 5.0 for _x, y in result.points)


def test_medial_axis_follows_the_demo_corridor():
    polygon = demo_polygon()
    result = derive_axis(
        polygon, method="medial_axis", smooth=3, simplify=0.05
    )
    assert result.method == "medial_axis"
    assert result.length > 90
    assert result.aspect > 3
    assert not result.warnings
    assert isinstance(result, AxisResult)
    assert result.as_list()[0] == list(result.points[0])


def test_pca_is_a_straight_line():
    result = derive_axis(RECTANGLE, method="pca", simplify=0.0)
    assert result.method == "pca"
    assert len(result.points) <= 4
    assert result.length > 90


def test_manual_points_are_kept():
    points = [[0.0, 4.0], [50.0, 5.0], [100.0, 4.0]]
    result = derive_axis(
        RECTANGLE, method="manual", manual_points=points, smooth=1
    )
    assert result.method == "manual"
    assert result.length > 90
    assert result.points[0] == (0.0, 4.0)


def test_manual_needs_two_points():
    with pytest.raises(ValueError):
        derive_axis(RECTANGLE, method="manual", manual_points=[[0, 0]])


def test_unknown_method_is_refused():
    with pytest.raises(ValueError):
        derive_axis(RECTANGLE, method="magic")


def test_short_polygon_is_refused():
    with pytest.raises(ValueError):
        derive_axis([(0, 0), (1, 1)])


def test_blob_warns_about_ambiguity():
    blob = [(0, 0), (20, 0), (20, 20), (0, 20)]
    result = derive_axis(blob, method="slices")
    assert any("ambiguo" in warning for warning in result.warnings)


def test_demo_polygon_is_a_closed_corridor():
    polygon = demo_polygon()
    assert len(polygon) == 82
    assert polygon_area(polygon) > 500
    xs = [point[0] for point in polygon]
    ys = [point[1] for point in polygon]
    assert min(xs) < 0.0
    assert max(xs) > 120.0
    assert max(ys) - min(ys) > 12.0
