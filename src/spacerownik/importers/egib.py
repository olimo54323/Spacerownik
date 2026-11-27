"""Zamiana obiektów WFS EGiB (działki, budynki) na wiersze tabel dzialka i budynek.

Usługi różnią się zapisem pól (wielkość liter, literówka POLE_EWIDENYJNE w usłudze zbiorczej), więc pola mają
aliasy. Geometria nie do naprawienia nie odrzuca obiektu: jest zapisywany bez geometrii, z ostrzeżeniem.
Przeniesienie `EgibMapper` i `GeometryMapping` z GeoBench.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from shapely import MultiPolygon

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.fields import decimal_value, integer_value, local_datetime, required, text
from spacerownik.importers.geometry import map_record_geometry
from spacerownik.importers.gml_features import FeatureRecord
from spacerownik.importers.report import MappedFeature

GEOMETRY_PROPERTY = "geom"


@dataclass
class Dzialka:
    """Wiersz tabeli dzialka (nazwy pól jak kolumny)."""

    id_dzialki: str
    numer_dzialki: str | None
    numer_obrebu: str | None
    nazwa_obrebu: str | None
    numer_jednostki: str | None
    nazwa_gminy: str | None
    # W hektarach; usługa powiatu 2464 tego pola nie podaje
    pole_ewidencyjne: Decimal | None
    klasouzytki_egib: str | None
    grupa_rejestrowa: str | None
    data: datetime | None
    geom: MultiPolygon | None


@dataclass
class Budynek:
    """Wiersz tabeli budynek (nazwy pól jak kolumny)."""

    id_budynku: str
    rodzaj: str | None
    kondygnacje_nadziemne: int | None
    kondygnacje_podziemne: int | None
    data: datetime | None
    geom: MultiPolygon | None


def map_dzialka(record: FeatureRecord, axis_order: AxisOrder) -> MappedFeature[Dzialka]:
    geometry = map_record_geometry(record, GEOMETRY_PROPERTY, axis_order)
    dzialka = Dzialka(
        id_dzialki=required(record, "ID_DZIALKI"),
        numer_dzialki=text(record, "NUMER_DZIALKI"),
        numer_obrebu=text(record, "NUMER_OBREBU"),
        nazwa_obrebu=text(record, "NAZWA_OBREBU"),
        numer_jednostki=text(record, "NUMER_JEDNOSTKI"),
        nazwa_gminy=text(record, "NAZWA_GMINY"),
        pole_ewidencyjne=decimal_value(record, "POLE_EWIDENCYJNE", "POLE_EWIDENYJNE"),
        klasouzytki_egib=text(record, "KLASOUZYTKI_EGIB"),
        grupa_rejestrowa=text(record, "GRUPA_REJESTROWA"),
        data=local_datetime(record, "DATA"),
        geom=geometry.geometry,
    )
    return MappedFeature(dzialka, geometry.status, geometry.reason, geometry.arc_count)


def map_budynek(record: FeatureRecord, axis_order: AxisOrder) -> MappedFeature[Budynek]:
    geometry = map_record_geometry(record, GEOMETRY_PROPERTY, axis_order)
    budynek = Budynek(
        id_budynku=required(record, "ID_BUDYNKU"),
        rodzaj=text(record, "RODZAJ"),
        kondygnacje_nadziemne=integer_value(record, "KONDYGNACJE_NADZIEMNE"),
        kondygnacje_podziemne=integer_value(record, "KONDYGNACJE_PODZIEMNE"),
        data=local_datetime(record, "DATA"),
        geom=geometry.geometry,
    )
    return MappedFeature(budynek, geometry.status, geometry.reason, geometry.arc_count)
