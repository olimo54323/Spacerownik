"""Testy parsera geometrii GML na krótkich fragmentach (GML 3.2, GML 2)."""

import math

import pytest
from lxml import etree
from shapely import MultiPolygon, Polygon

from spacerownik.importers.gml_geometry import is_geometry_element, parse_surface

GML32 = 'xmlns:gml="http://www.opengis.net/gml/3.2"'
GML2 = 'xmlns:gml="http://www.opengis.net/gml"'

# Kwadrat 10 × 10 m jako lista współrzędnych
SQUARE = "0 0 10 0 10 10 0 10 0 0"


def _parse(fragment: str):
    return parse_surface(etree.fromstring(fragment))


def _polygon(pos_list: str, namespace: str = GML32, attributes: str = "") -> str:
    return (
        f"<gml:Polygon {namespace} {attributes}><gml:exterior><gml:LinearRing>"
        f"<gml:posList>{pos_list}</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon>"
    )


def test_polygon_with_pos_list_and_srs_name():
    result = _parse(_polygon(SQUARE, attributes='srsName="urn:ogc:def:crs:EPSG::2180"'))

    assert isinstance(result.geometry, Polygon)
    assert result.geometry.area == pytest.approx(100.0)
    assert result.srs_name == "urn:ogc:def:crs:EPSG::2180"
    assert result.arc_count == 0


def test_polygon_with_hole():
    result = _parse(
        f"<gml:Polygon {GML32}>"
        f"<gml:exterior><gml:LinearRing><gml:posList>{SQUARE}</gml:posList></gml:LinearRing></gml:exterior>"
        "<gml:interior><gml:LinearRing><gml:posList>2 2 4 2 4 4 2 4 2 2</gml:posList></gml:LinearRing></gml:interior>"
        "</gml:Polygon>"
    )

    assert result.geometry.area == pytest.approx(96.0)
    assert len(result.geometry.interiors) == 1


def test_ring_from_pos_elements():
    positions = "".join(f"<gml:pos>{x} {y}</gml:pos>" for x, y in [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)])
    result = _parse(
        f"<gml:Polygon {GML32}><gml:exterior><gml:LinearRing>{positions}</gml:LinearRing></gml:exterior></gml:Polygon>"
    )

    assert result.geometry.area == pytest.approx(100.0)


def test_gml2_polygon_with_coordinates():
    result = _parse(
        f"<gml:Polygon {GML2}><gml:outerBoundaryIs><gml:LinearRing>"
        "<gml:coordinates>0,0 10,0 10,10 0,10 0,0</gml:coordinates>"
        "</gml:LinearRing></gml:outerBoundaryIs></gml:Polygon>"
    )

    assert result.geometry.area == pytest.approx(100.0)


def test_third_coordinate_is_dropped():
    result = _parse(_polygon("0 0 5 10 0 5 10 10 5 0 10 5 0 0 5", attributes='srsDimension="3"'))

    assert not result.geometry.has_z
    assert result.geometry.area == pytest.approx(100.0)


def test_unclosed_ring_is_closed():
    result = _parse(_polygon("0 0 10 0 10 10 0 10"))

    assert result.geometry.area == pytest.approx(100.0)


def test_surface_with_polygon_patch():
    result = _parse(
        f"<gml:Surface {GML32}><gml:patches><gml:PolygonPatch><gml:exterior><gml:LinearRing>"
        f"<gml:posList>{SQUARE}</gml:posList></gml:LinearRing></gml:exterior></gml:PolygonPatch></gml:patches>"
        "</gml:Surface>"
    )

    assert isinstance(result.geometry, Polygon)
    assert result.geometry.area == pytest.approx(100.0)


def test_multi_surface_with_surface_members():
    first = _polygon(SQUARE, namespace="")
    second = _polygon("20 0 30 0 30 10 20 10 20 0", namespace="")
    result = _parse(
        f"<gml:MultiSurface {GML32}><gml:surfaceMember>{first}</gml:surfaceMember>"
        f"<gml:surfaceMember>{second}</gml:surfaceMember></gml:MultiSurface>"
    )

    assert isinstance(result.geometry, MultiPolygon)
    assert len(result.geometry.geoms) == 2
    assert result.geometry.area == pytest.approx(200.0)


def test_multi_surface_with_surface_members_container():
    first = _polygon(SQUARE, namespace="")
    second = _polygon("20 0 30 0 30 10 20 10 20 0", namespace="")
    members = f"<gml:surfaceMembers>{first}{second}</gml:surfaceMembers>"
    result = _parse(f"<gml:MultiSurface {GML32}>{members}</gml:MultiSurface>")

    assert len(result.geometry.geoms) == 2


def _ring_with_segments(segments: str) -> str:
    return (
        f"<gml:Polygon {GML32}><gml:exterior><gml:Ring><gml:curveMember><gml:Curve><gml:segments>"
        f"{segments}</gml:segments></gml:Curve></gml:curveMember></gml:Ring></gml:exterior></gml:Polygon>"
    )


def test_ring_with_arc_is_linearized():
    # Półkole o promieniu 10 domknięte średnicą
    result = _parse(
        _ring_with_segments(
            "<gml:Arc><gml:posList>10 0 0 10 -10 0</gml:posList></gml:Arc>"
            "<gml:LineStringSegment><gml:posList>-10 0 10 0</gml:posList></gml:LineStringSegment>"
        )
    )

    assert result.arc_count == 1
    assert result.geometry.area == pytest.approx(math.pi * 100 / 2, rel=0.001)


def test_ring_with_circle_is_linearized():
    result = _parse(_ring_with_segments("<gml:Circle><gml:posList>10 0 0 10 -10 0</gml:posList></gml:Circle>"))

    assert result.arc_count == 1
    assert result.geometry.area == pytest.approx(math.pi * 100, rel=0.001)


def test_arc_with_even_number_of_points_is_rejected():
    with pytest.raises(ValueError, match="nieparzystej"):
        _parse(_ring_with_segments("<gml:Arc><gml:posList>10 0 0 10 -10 0 0 -10</gml:posList></gml:Arc>"))


def test_ring_with_too_few_points_is_rejected():
    with pytest.raises(ValueError, match="za mało punktów"):
        _parse(_polygon("0 0 10 0 0 0"))


def test_unsupported_geometry_type_is_rejected():
    with pytest.raises(ValueError, match="Point"):
        _parse(f"<gml:Point {GML32}><gml:pos>0 0</gml:pos></gml:Point>")


def test_geometry_element_is_recognized_in_gml_namespaces_only():
    assert is_geometry_element(etree.fromstring(_polygon(SQUARE)))
    assert is_geometry_element(etree.fromstring(f"<gml:Point {GML2}/>"))
    assert not is_geometry_element(etree.fromstring('<app:Polygon xmlns:app="urn:inny"/>'))
