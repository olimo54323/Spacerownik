"""Testy mappera WFS EGiB (działki i budynki)."""

from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from shapely import box

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.egib import map_budynek, map_dzialka
from spacerownik.importers.fields import FeatureMappingError
from spacerownik.importers.geometry import GeometryStatus
from spacerownik.importers.gml_features import FeatureProperty, FeatureRecord, read_features
from spacerownik.importers.gml_geometry import SourceGeometry

DATA = Path(__file__).parent / "data"


def _record(type_name: str, geometry: SourceGeometry | None = None, **values: str) -> FeatureRecord:
    record = FeatureRecord(type_name, None, [FeatureProperty(name, value) for name, value in values.items()])
    if geometry is not None:
        record.geometries["geom"] = geometry
    return record


def test_parcel_from_sample_has_all_fields():
    record = next(read_features(DATA / "wfs_dzialki.gml"))

    mapped = map_dzialka(record, AxisOrder.NORTH_EAST)
    dzialka = mapped.entity

    assert dzialka.id_dzialki == "246401_1.9999.1"
    assert dzialka.numer_dzialki == "1"
    assert (dzialka.numer_obrebu, dzialka.nazwa_obrebu) == ("9999", "9999")
    assert dzialka.numer_jednostki == "246401_1"
    assert dzialka.nazwa_gminy == "m. Częstochowa"
    assert dzialka.pole_ewidencyjne is None  # usługa powiatu 2464 nie podaje pola ewidencyjnego
    assert dzialka.data == datetime(2026, 11, 21, 1, 7, 26)
    assert mapped.geometry_status is GeometryStatus.VALID
    assert dzialka.geom.geom_type == "MultiPolygon"
    assert dzialka.geom.area == pytest.approx(400.0)


def test_parcel_area_is_read_also_from_misspelled_field():
    # Literówka POLE_EWIDENYJNE występuje w usłudze zbiorczej (jak w GeoBench)
    record = _record("dzialki", ID_DZIALKI="1", POLE_EWIDENYJNE="0.0512")

    assert map_dzialka(record, AxisOrder.NORTH_EAST).entity.pole_ewidencyjne == Decimal("0.0512")


def test_parcel_without_identifier_is_rejected():
    with pytest.raises(FeatureMappingError, match="Brak pola ID_DZIALKI"):
        map_dzialka(_record("dzialki", NUMER_DZIALKI="1"), AxisOrder.NORTH_EAST)


def test_parcel_without_geometry_is_kept_with_rejected_geometry():
    mapped = map_dzialka(_record("dzialki", ID_DZIALKI="1"), AxisOrder.NORTH_EAST)

    assert mapped.entity.geom is None
    assert mapped.geometry_status is GeometryStatus.REJECTED
    assert mapped.geometry_reason == "Brak geometrii."


def test_geometry_read_error_is_the_rejection_reason():
    record = _record("dzialki", ID_DZIALKI="1")
    record.geometry_errors["geom"] = "Nieobsługiwany typ geometrii GML: LineString."

    mapped = map_dzialka(record, AxisOrder.NORTH_EAST)

    assert mapped.geometry_reason == "Nieobsługiwany typ geometrii GML: LineString."


def test_building_from_sample():
    records = list(read_features(DATA / "wfs_budynki.gml"))

    budynki = [map_budynek(record, AxisOrder.NORTH_EAST).entity for record in records]

    assert [b.id_budynku for b in budynki] == ["246401_1.9999.1_BUD", "246401_1.9999.2_BUD", "246401_1.9999.3_BUD"]
    assert [b.rodzaj for b in budynki] == ["m", "g", "i"]
    assert budynki[0].kondygnacje_nadziemne is None  # usługa powiatu 2464 nie podaje kondygnacji
    assert len(budynki[1].geom.geoms) == 2


def test_building_storeys_accept_zero_fraction():
    geometry = SourceGeometry(box(330000, 508000, 330010, 508010), "urn:ogc:def:crs:EPSG::2180", 0)
    record = _record("budynki", geometry, ID_BUDYNKU="B1", KONDYGNACJE_NADZIEMNE="2.0", KONDYGNACJE_PODZIEMNE="1")

    budynek = map_budynek(record, AxisOrder.NORTH_EAST).entity

    assert (budynek.kondygnacje_nadziemne, budynek.kondygnacje_podziemne) == (2, 1)


def test_building_with_invalid_storeys_is_rejected():
    with pytest.raises(FeatureMappingError, match="KONDYGNACJE_NADZIEMNE"):
        map_budynek(_record("budynki", ID_BUDYNKU="B1", KONDYGNACJE_NADZIEMNE="dwie"), AxisOrder.NORTH_EAST)
