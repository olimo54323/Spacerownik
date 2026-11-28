"""Testy zamiany budynków CityGML LoD1 na wiersze z obrysem i wysokością (próbka tests/data/citygml_lod1.gml)."""

import io
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from spacerownik.importers.citygml import BUILDING_TYPE_NAME, map_budynek_lod1
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.fields import FeatureMappingError
from spacerownik.importers.geometry import GeometryStatus, map_geometry
from spacerownik.importers.gml_features import read_features

DATA = Path(__file__).parent / "data"
# Kolejność osi plików GUGiK (sources.toml, sekcja [citygml])
AXIS_ORDER = AxisOrder.EAST_NORTH


def _records():
    return list(read_features(DATA / "citygml_lod1.gml"))


def _mapped():
    return [map_budynek_lod1(record, AXIS_ORDER) for record in _records()]


def test_sample_buildings_are_read_with_bdot10k_attributes():
    records = _records()
    a = _mapped()[0].entity

    assert [record.type_name for record in records] == [BUILDING_TYPE_NAME] * 4
    assert a.id_lod1 == "ID-2464-0000000A-0000-0000-0000-00000000000A"
    assert a.building_id == "0000000A-0000-0000-0000-00000000000A"
    assert a.przestrzen_nazw == "PL.PZGiK.238.BDOT10k"
    assert a.wersja_id == datetime(2023, 11, 2)
    assert a.zrodlo_dach == "ALS_II"
    assert a.rok == 2024


def test_height_is_measured_height_or_difference_of_z():
    heights = [mapped.entity.wysokosc_m for mapped in _mapped()]

    # D nie ma measuredHeight: 252,40 − 240,00 m
    assert heights == [Decimal("6.5"), Decimal("3.2"), Decimal("9.75"), Decimal("12.40")]


def test_footprints_are_valid_in_epsg2180_with_courtyard():
    mapped = _mapped()
    footprints = [result.entity.geom for result in mapped]

    assert all(result.geometry_status is GeometryStatus.VALID for result in mapped)
    assert [footprint.area for footprint in footprints] == pytest.approx([100.0, 36.0, 100.0, 800.0])
    assert footprints[0].bounds == (508005.0, 330005.0, 508015.0, 330015.0)
    assert len(footprints[3].geoms[0].interiors) == 1


def test_footprint_of_building_a_matches_egib_building_from_samples():
    egib = next(read_features(DATA / "wfs_budynki.gml"))
    egib_geometry = map_geometry(egib.geometry("geom"), AxisOrder.NORTH_EAST).geometry

    footprint = _mapped()[0].entity.geom

    assert egib.value("ID_BUDYNKU") == "246401_1.9999.1_BUD"
    assert footprint.equals(egib_geometry)


def _building(content: str, gml_id: str = 'gml:id="ID-X"') -> str:
    return f"""<CityModel xmlns="http://www.opengis.net/citygml/2.0" xmlns:gml="http://www.opengis.net/gml"
        xmlns:bldg="http://www.opengis.net/citygml/building/2.0">
      <cityObjectMember><bldg:Building {gml_id}>{content}</bldg:Building></cityObjectMember>
    </CityModel>"""


SOLID = (
    '<bldg:lod1Solid><gml:Solid srsName="urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651" srsDimension="3">'
    "<gml:exterior><gml:CompositeSurface><gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>"
    "<gml:posList>508000 330000 250 508010 330000 250 508010 330010 250 508000 330010 250 508000 330000 250"
    "</gml:posList></gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember></gml:CompositeSurface>"
    "</gml:exterior></gml:Solid></bldg:lod1Solid>"
)


def _map(document: str):
    [record] = read_features(io.BytesIO(document.encode("utf-8")))
    return map_budynek_lod1(record, AXIS_ORDER)


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (_building(f'<bldg:measuredHeight uom="meter">4</bldg:measuredHeight>{SOLID}', gml_id=""), "gml:id"),
        # Bryła płaska (jedna wysokość Z) i brak measuredHeight: wysokość 0
        (_building(SOLID), "nie jest dodatnia"),
        (_building(""), "Brak wysokości"),
        (_building('<bldg:measuredHeight uom="meter">wysoki</bldg:measuredHeight>'), "measuredHeight"),
    ],
)
def test_building_without_identifier_or_height_is_rejected(document, message):
    with pytest.raises(FeatureMappingError, match=message):
        _map(document)


def test_building_without_solid_is_kept_without_geometry():
    mapped = _map(_building('<bldg:measuredHeight uom="meter">4</bldg:measuredHeight>'))

    assert mapped.entity.wysokosc_m == Decimal("4")
    assert mapped.entity.geom is None
    assert mapped.geometry_status is GeometryStatus.REJECTED
