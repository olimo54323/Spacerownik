"""Zamiana obiektów WFS EMUiA (punkty adresowe, miejscowości) na wiersze tabel w schemacie spacerownik.

Pola puste usługa pomija, więc poza identyfikatorem każde pole jest opcjonalne. Punkty adresowe nie mają nazwy
miejscowości: w usłudze jest w niej literówka („Cęstochowa”), a poprawną nazwę daje warstwa miejscowości,
łączona po kodzie TERYT (SIMC). Opis usługi: notatka wfs_emuia_api.md w katalogu dokumentów roboczych projektu.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from shapely import Point

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.fields import FeatureMappingError, date_value, local_datetime, required, text, uuid_value
from spacerownik.importers.geometry import map_record_point
from spacerownik.importers.gml_features import FeatureRecord
from spacerownik.importers.report import MappedFeature

POINT_PROPERTY = "geom_spa"


@dataclass
class AdresPunkt:
    """Wiersz tabeli spacerownik.adres_punkt (nazwy pól jak kolumny)."""

    id_iip: uuid.UUID
    id_gminy: str | None
    # Kod TERYT (SIMC); nazwa miejscowości jest w tabeli miejscowosc
    id_miejscowosci: str | None
    id_ulicy: str | None
    nazwa_ulicy: str | None
    # Tekst, nie liczba: bywa "53/55" albo "12A"
    numer_porzadkowy: str
    kod_pocztowy: str | None
    data: date | None
    # Czas wygenerowania danych przez usługę (eksport nocny)
    aktualnosc: datetime | None
    geom: Point


@dataclass
class Miejscowosc:
    """Wiersz tabeli spacerownik.miejscowosc (nazwy pól jak kolumny)."""

    id_miejscowosci: str
    nazwa_miejscowosci: str | None
    id_gminy: str | None
    aktualnosc: datetime | None
    geom: Point | None


def map_adres_punkt(record: FeatureRecord, axis_order: AxisOrder) -> MappedFeature[AdresPunkt]:
    """Punkt adresowy; bez numeru porządkowego albo bez położenia obiekt jest odrzucany, bo nie wskazuje adresu."""
    id_iip = uuid_value(record, "ID_IIP")
    numer_porzadkowy = required(record, "NUMER_PORZADKOWY")
    point = map_record_point(record, POINT_PROPERTY, axis_order)
    if point.geometry is None:
        raise FeatureMappingError(f"Punkt adresowy bez położenia: {point.reason}")
    adres = AdresPunkt(
        id_iip=id_iip,
        id_gminy=text(record, "ID_GMINY"),
        id_miejscowosci=text(record, "ID_MIEJSCOWOSCI"),
        id_ulicy=text(record, "ID_ULICY"),
        nazwa_ulicy=text(record, "NAZWA_ULICY"),
        numer_porzadkowy=numer_porzadkowy,
        kod_pocztowy=text(record, "KOD_POCZTOWY"),
        data=date_value(record, "DATA"),
        aktualnosc=local_datetime(record, "AKTUALNOSC"),
        geom=point.geometry,
    )
    return MappedFeature(adres, point.status, point.reason)


def map_miejscowosc(record: FeatureRecord, axis_order: AxisOrder) -> MappedFeature[Miejscowosc]:
    """Miejscowość; położenie jest tylko dodatkiem, więc jego brak daje zapis bez geometrii z ostrzeżeniem."""
    point = map_record_point(record, POINT_PROPERTY, axis_order)
    miejscowosc = Miejscowosc(
        id_miejscowosci=required(record, "ID_MIEJSCOWOSCI"),
        nazwa_miejscowosci=text(record, "NAZWA_MIEJSCOWOSCI"),
        id_gminy=text(record, "ID_GMINY"),
        # W tej warstwie usługa deklaruje samą datę; local_datetime przyjmuje oba zapisy
        aktualnosc=local_datetime(record, "AKTUALNOSC"),
        geom=point.geometry,
    )
    return MappedFeature(miejscowosc, point.status, point.reason)
