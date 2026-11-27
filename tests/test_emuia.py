"""Testy mappera WFS EMUiA (punkty adresowe i miejscowości) na syntetycznych próbkach."""

import uuid
from datetime import date, datetime
from pathlib import Path

import pytest

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.emuia import map_adres_punkt, map_miejscowosc
from spacerownik.importers.fields import FeatureMappingError
from spacerownik.importers.geometry import GeometryStatus
from spacerownik.importers.gml_features import FeatureProperty, FeatureRecord, read_features

DATA = Path(__file__).parent / "data"


def _addresses() -> list[FeatureRecord]:
    return list(read_features(DATA / "wfs_punkty_adresowe.gml"))


def test_address_point_fields_and_swapped_axes():
    mapped = map_adres_punkt(_addresses()[0], AxisOrder.NORTH_EAST)
    adres = mapped.entity

    assert adres.id_iip == uuid.UUID("0a1b2c3d-0000-4000-8000-000000000001")
    assert (adres.id_gminy, adres.id_miejscowosci, adres.id_ulicy) == ("2464011", "0930868", "99901")
    assert (adres.nazwa_ulicy, adres.numer_porzadkowy, adres.kod_pocztowy) == ("Testowa", "1", "42-200")
    assert adres.data is None
    assert adres.aktualnosc == datetime(2026, 11, 27, 1, 36, 52)
    # gml:pos "330010.5 508010.25" to (północ, wschód); w bazie (wschód, północ)
    assert (adres.geom.x, adres.geom.y) == (508010.25, 330010.5)
    assert mapped.geometry_status is GeometryStatus.VALID


def test_address_has_no_misspelled_locality_name():
    # Nazwa miejscowości ("Cęstochowa" w usłudze) nie trafia do adresu; poprawna jest w tabeli miejscowosc
    assert not hasattr(map_adres_punkt(_addresses()[0], AxisOrder.NORTH_EAST).entity, "nazwa_miejscowosci")


def test_address_with_multipoint_and_slash_number():
    adres = map_adres_punkt(_addresses()[1], AxisOrder.NORTH_EAST).entity

    assert adres.numer_porzadkowy == "53/55"
    assert adres.data == date(2020, 5, 4)
    assert (adres.geom.x, adres.geom.y) == (508040.0, 330030.0)


def test_address_without_number_is_rejected():
    with pytest.raises(FeatureMappingError, match="Brak pola NUMER_PORZADKOWY"):
        map_adres_punkt(_addresses()[2], AxisOrder.NORTH_EAST)


def test_address_without_location_is_rejected():
    record = FeatureRecord(
        "punkty_adresowe",
        None,
        [FeatureProperty("ID_IIP", "0a1b2c3d-0000-4000-8000-000000000009"), FeatureProperty("NUMER_PORZADKOWY", "7")],
    )

    with pytest.raises(FeatureMappingError, match="bez położenia: Brak geometrii"):
        map_adres_punkt(record, AxisOrder.NORTH_EAST)


def test_locality_has_correct_name_and_date_only_timestamp():
    record = next(read_features(DATA / "wfs_miejscowosci.gml"))

    mapped = map_miejscowosc(record, AxisOrder.NORTH_EAST)
    miejscowosc = mapped.entity

    assert (miejscowosc.id_miejscowosci, miejscowosc.nazwa_miejscowosci) == ("0930868", "Częstochowa")
    assert miejscowosc.id_gminy == "2464011"
    assert miejscowosc.aktualnosc == datetime(2026, 11, 27)
    assert (miejscowosc.geom.x, miejscowosc.geom.y) == (505590.22, 327906.34)


def test_locality_without_location_is_kept_with_rejected_geometry():
    record = FeatureRecord("miejscowosci", None, [FeatureProperty("ID_MIEJSCOWOSCI", "0930868")])

    mapped = map_miejscowosc(record, AxisOrder.NORTH_EAST)

    assert mapped.entity.geom is None
    assert mapped.geometry_status is GeometryStatus.REJECTED
