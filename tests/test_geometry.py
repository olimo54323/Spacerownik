"""Testy normalizacji geometrii i wspólnej drogi geometrii ze źródła do EPSG:2180."""

import pytest
from shapely import MultiPolygon, Point, Polygon, box

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.geometry import GeometryStatus, map_geometry, map_point, normalize
from spacerownik.importers.gml_geometry import SourceGeometry


def test_valid_polygon_becomes_multipolygon():
    result = normalize(box(0, 0, 10, 10))

    assert result.status is GeometryStatus.VALID
    assert isinstance(result.geometry, MultiPolygon)
    assert result.geometry.area == pytest.approx(100.0)
    assert result.reason is None


def test_bowtie_is_repaired_into_two_triangles():
    # Pierścień przecinający sam siebie w punkcie (5, 5) – „kokardka”
    bowtie = Polygon([(0, 0), (10, 10), (10, 0), (0, 10), (0, 0)])

    result = normalize(bowtie)

    assert result.status is GeometryStatus.REPAIRED
    assert "Self-intersection" in result.reason
    assert result.geometry.is_valid
    assert result.geometry.area == pytest.approx(50.0)


def test_overlapping_parts_are_merged():
    overlapping = MultiPolygon([box(0, 0, 10, 10), box(5, 0, 15, 10)])

    result = normalize(overlapping)

    assert result.status is GeometryStatus.REPAIRED
    assert result.geometry.is_valid
    assert result.geometry.area == pytest.approx(150.0)


def test_degenerate_polygon_is_rejected():
    # Wszystkie punkty na jednej prostej: po naprawie zostaje linia, a nie poligon
    result = normalize(Polygon([(0, 0), (5, 5), (10, 10), (0, 0)]))

    assert result.status is GeometryStatus.REJECTED
    assert result.geometry is None
    assert result.reason


@pytest.mark.parametrize("geometry", [None, Polygon()])
def test_missing_or_empty_geometry_is_rejected(geometry):
    result = normalize(geometry)

    assert result.status is GeometryStatus.REJECTED
    assert result.reason == "Brak geometrii."


def test_epsg2180_north_east_is_swapped():
    # Kwadrat 10 × 10 m zapisany jak w WFS EGiB: najpierw północ, potem wschód
    square = Polygon([(327900, 505590), (327900, 505600), (327910, 505600), (327910, 505590)])
    source = SourceGeometry(square, "urn:ogc:def:crs:EPSG::2180", arc_count=0)

    result = map_geometry(source, AxisOrder.NORTH_EAST)

    assert result.status is GeometryStatus.VALID
    assert result.geometry.bounds == pytest.approx((505590, 327900, 505600, 327910))


def test_plan_geometry_in_epsg2177_lands_in_czestochowa():
    # Kwadrat przy pierwszym punkcie pliku planu (EPSG:2177, kolejność północ, wschód)
    n, e = 5636280.0, 6579472.0
    square = Polygon([(n, e), (n, e + 10), (n + 10, e + 10), (n + 10, e)])
    source = SourceGeometry(square, "http://www.opengis.net/def/crs/EPSG/0/2177", arc_count=2)

    result = map_geometry(source, AxisOrder.NORTH_EAST)

    min_east, min_north, max_east, max_north = result.geometry.bounds
    assert 500_000 < min_east < max_east < 516_500
    assert 318_000 < min_north < max_north < 335_500
    # Pole niemal się nie zmienia: oba układy są wiernokątne, a skala różni się o ułamki promila
    assert result.geometry.area == pytest.approx(100.0, rel=0.002)
    assert result.arc_count == 2


def test_unknown_srs_name_rejects_geometry():
    source = SourceGeometry(box(0, 0, 1, 1), "urn:ogc:def:crs:OGC:1.3:CRS84", arc_count=0)

    result = map_geometry(source, AxisOrder.EAST_NORTH)

    assert result.status is GeometryStatus.REJECTED
    assert "CRS84" in result.reason


def test_missing_srs_name_rejects_geometry():
    source = SourceGeometry(box(0, 0, 1, 1), None, arc_count=0)

    result = map_geometry(source, AxisOrder.EAST_NORTH)

    assert result.status is GeometryStatus.REJECTED
    assert "srsName" in result.reason


# --- punkty (adresy EMUiA) ---


def test_point_north_east_is_swapped():
    # Punkt adresowy jak w WFS EMUiA: gml:pos "324683.461 507749.858" – najpierw północ
    source = SourceGeometry(Point(324683.461, 507749.858), "urn:ogc:def:crs:EPSG::2180", arc_count=0)

    result = map_point(source, AxisOrder.NORTH_EAST)

    assert result.status is GeometryStatus.VALID
    assert (result.geometry.x, result.geometry.y) == pytest.approx((507749.858, 324683.461))
    assert result.reason is None


def test_point_in_epsg2177_lands_in_czestochowa():
    source = SourceGeometry(Point(5628771.75, 6578263.8), "urn:ogc:def:crs:EPSG::2177", arc_count=0)

    result = map_point(source, AxisOrder.NORTH_EAST)

    assert 500_000 < result.geometry.x < 516_500
    assert 318_000 < result.geometry.y < 335_500


def test_point_without_srs_name_is_rejected():
    result = map_point(SourceGeometry(Point(1, 2), None, arc_count=0), AxisOrder.EAST_NORTH)

    assert result.status is GeometryStatus.REJECTED
    assert result.geometry is None
    assert "srsName" in result.reason


def test_map_point_rejects_surface():
    result = map_point(SourceGeometry(box(0, 0, 1, 1), "EPSG:2180", arc_count=0), AxisOrder.EAST_NORTH)

    assert result.status is GeometryStatus.REJECTED
    assert "Oczekiwano punktu" in result.reason
