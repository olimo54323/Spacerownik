"""Zamiana budynków CityGML LoD1 (modele 3D budynków GUGiK) na wiersze z obrysem i wysokością.

Budynki LoD1 to obiekty BDOT10k bez identyfikatora EGiB: z budynkami tabeli budynek łączy je dopiero dopasowanie
przestrzenne obrysów. Obrys to rzut bryły `lod1Solid` (podstawa i dach płaski), wysokość to `measuredHeight`
(mediana ALS minus najniższy punkt przyziemia), a gdy jej brak – różnica wysokości Z bryły. Współrzędne Z są
bezwzględne (m n.p.m.), więc poza tą różnicą nie są używane. Atrybuty BDOT10k są atrybutami generycznymi
(gen:stringAttribute). Opis źródła: notatka E0_rozpoznanie_zrodel.md w katalogu dokumentów roboczych projektu.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from shapely import MultiPolygon

from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.fields import FeatureMappingError, decimal_value, integer_value, local_datetime, text
from spacerownik.importers.geometry import map_record_geometry
from spacerownik.importers.gml_features import FeatureRecord
from spacerownik.importers.report import MappedFeature

# Typ obiektu (bldg:Building) i właściwość z bryłą LoD1
BUILDING_TYPE_NAME = "Building"
GEOMETRY_PROPERTY = "lod1Solid"


@dataclass
class BudynekLod1:
    """Budynek z modelu 3D LoD1: obrys w EPSG:2180, wysokość i atrybuty BDOT10k (nazwy pól jak kolumny)."""

    # gml:id obiektu, np. ID-2464-30F9FB22-…
    id_lod1: str
    # Identyfikator budynku BDOT10k (GUID)
    building_id: str | None
    przestrzen_nazw: str | None
    wersja_id: datetime | None
    # Źródło wysokości dachu, np. ALS_II
    zrodlo_dach: str | None
    # Rok danych źródłowych (aktZrodla)
    rok: int | None
    # Wysokość budynku nad terenem (m)
    wysokosc_m: Decimal
    geom: MultiPolygon | None


def map_budynek_lod1(record: FeatureRecord, axis_order: AxisOrder) -> MappedFeature[BudynekLod1]:
    """Budynek LoD1; bez gml:id albo bez wysokości obiekt jest odrzucany, bo nie da się go wskazać ani wyciągnąć."""
    if not record.gml_id:
        raise FeatureMappingError("Brak identyfikatora gml:id budynku.")
    geometry = map_record_geometry(record, GEOMETRY_PROPERTY, axis_order)
    budynek = BudynekLod1(
        id_lod1=record.gml_id,
        building_id=text(record, "buildingId"),
        przestrzen_nazw=text(record, "przestNazw"),
        wersja_id=local_datetime(record, "wersjaId"),
        zrodlo_dach=text(record, "zrodloDach"),
        rok=integer_value(record, "aktZrodla"),
        wysokosc_m=_height(record),
        geom=geometry.geometry,
    )
    return MappedFeature(budynek, geometry.status, geometry.reason, geometry.arc_count)


def _height(record: FeatureRecord) -> Decimal:
    """`measuredHeight`, a bez niego różnica Z bryły (do centymetra); wysokość musi być dodatnia."""
    height = decimal_value(record, "measuredHeight")
    if height is None:
        solid = record.geometry(GEOMETRY_PROPERTY)
        if solid is None or solid.z_min is None or solid.z_max is None:
            raise FeatureMappingError("Brak wysokości budynku (measuredHeight ani współrzędnych Z bryły).")
        height = round(Decimal(str(solid.z_max)) - Decimal(str(solid.z_min)), 2)
    if height <= 0:
        raise FeatureMappingError(f"Wysokość budynku nie jest dodatnia: {height}.")
    return height
