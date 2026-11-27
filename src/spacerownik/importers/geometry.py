"""Wspólna droga geometrii ze źródła do bazy: układ z srsName, przeliczenie do EPSG:2180, naprawa do MultiPolygon.

Przeniesienie `GeometryNormalizer` i `GeometryMapping` z GeoBench. Błąd układu lub geometrii nie przerywa importu:
odrzucana jest tylko geometria obiektu (w bazie NULL), a powód trafia do raportu importu.
"""

from dataclasses import dataclass
from enum import Enum

import shapely
from pyproj.exceptions import CRSError
from shapely import GeometryCollection, MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from spacerownik.importers.crs import AxisOrder, parse_srs_name, to_epsg2180
from spacerownik.importers.gml_geometry import SourceGeometry


class GeometryStatus(Enum):
    """Wynik normalizacji: geometria poprawna od razu, naprawiona albo odrzucona."""

    VALID = "valid"
    REPAIRED = "repaired"
    REJECTED = "rejected"


@dataclass(frozen=True)
class NormalizedGeometry:
    """Geometria do zapisu (None przy odrzuceniu), status i powód naprawy lub odrzucenia."""

    geometry: MultiPolygon | None
    status: GeometryStatus
    reason: str | None = None


@dataclass(frozen=True)
class MappedGeometry:
    """Geometria gotowa do zapisu w bazie: MultiPolygon w EPSG:2180 albo None z powodem."""

    geometry: MultiPolygon | None
    status: GeometryStatus
    reason: str | None
    arc_count: int


def normalize(geometry: BaseGeometry | None) -> NormalizedGeometry:
    """Doprowadza geometrię do postaci zapisywanej w bazie: MultiPolygon poprawny według OGC.

    Niepoprawną geometrię naprawia `make_valid` (ta sama metoda co domyślna w PostGIS ST_MakeValid);
    z wyniku zostają tylko poligony, bo naprawa może zwrócić kolekcję z liniami i punktami.
    """
    if geometry is None or geometry.is_empty:
        return NormalizedGeometry(None, GeometryStatus.REJECTED, "Brak geometrii.")

    status = GeometryStatus.VALID
    reason = None
    if not geometry.is_valid:
        reason = shapely.is_valid_reason(geometry)  # np. "Self-intersection[5 5]"
        geometry = shapely.make_valid(geometry)
        status = GeometryStatus.REPAIRED

    result = _to_multipolygon(geometry)
    if result is not None and not result.is_valid:
        # Poligony wydobyte z kolekcji mogą na siebie nachodzić; ponowna naprawa je scala
        result = _to_multipolygon(shapely.make_valid(result))
        status = GeometryStatus.REPAIRED

    if result is None or not result.is_valid:
        reason = reason or "Geometria nie zawiera poprawnych poligonów."
        return NormalizedGeometry(None, GeometryStatus.REJECTED, reason)
    return NormalizedGeometry(result, status, reason)


def map_geometry(source: SourceGeometry, axis_order: AxisOrder) -> MappedGeometry:
    """Geometria z parsera GML przeliczona do EPSG:2180 i znormalizowana.

    `axis_order` to zadeklarowana kolejność osi źródła (patrz `crs.AxisOrder`).
    """
    if source.srs_name is None:
        return MappedGeometry(None, GeometryStatus.REJECTED, "Geometria nie ma atrybutu srsName.", source.arc_count)
    try:
        epsg = parse_srs_name(source.srs_name)
        # interleaved=False: funkcja dostaje osobno tablice pierwszych i drugich współrzędnych wszystkich punktów
        transformed = shapely.transform(
            source.geometry,
            lambda first, second: to_epsg2180(first, second, epsg, axis_order),
            interleaved=False,
        )
    except (ValueError, CRSError) as error:
        return MappedGeometry(None, GeometryStatus.REJECTED, str(error), source.arc_count)

    normalized = normalize(transformed)
    return MappedGeometry(normalized.geometry, normalized.status, normalized.reason, source.arc_count)


def _to_multipolygon(geometry: BaseGeometry) -> MultiPolygon | None:
    polygons = [polygon for polygon in _polygons(geometry) if not polygon.is_empty]
    return MultiPolygon(polygons) if polygons else None


def _polygons(geometry: BaseGeometry) -> list[Polygon]:
    """Wszystkie poligony z geometrii, także z zagnieżdżonych kolekcji."""
    if isinstance(geometry, Polygon):
        return [geometry]
    if isinstance(geometry, MultiPolygon | GeometryCollection):
        return [polygon for part in geometry.geoms for polygon in _polygons(part)]
    return []
