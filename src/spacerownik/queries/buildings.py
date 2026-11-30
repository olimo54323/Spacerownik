"""Budynek w punkcie mapy i budynek dla punktu adresowego."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

import psycopg
from psycopg.rows import class_row

from spacerownik.queries import POINT_2180, geojson

# Punkt adresowy stoi zwykle w obrysie budynku; gdy nie, bierzemy najbliższy budynek w tej odległości (m)
NEAREST_BUILDING_M = 15.0

# Fragment LATERAL: budynek dla punktu {point} – zawierający go (odległość 0) albo najbliższy w NEAREST_BUILDING_M
BUILDING_FOR_POINT = f"""
    SELECT b.id_budynku
    FROM public.budynek b
    WHERE ST_DWithin(b.geom, {{point}}, {NEAREST_BUILDING_M})
    ORDER BY ST_Distance(b.geom, {{point}}), b.id_budynku
    LIMIT 1
"""

# Warunek: punkt adresowy a należy do budynku b według BUILDING_FOR_POINT (ta sama reguła co w wyszukiwaniu),
# więc budynek znaleziony po adresie ma ten adres na swojej liście; ST_DWithin zawęża punkty przez indeks
ADDRESS_OF_BUILDING = f"""
    ST_DWithin(b.geom, a.geom, {NEAREST_BUILDING_M})
    AND ({BUILDING_FOR_POINT.format(point="a.geom")}) = b.id_budynku
"""


@dataclass(frozen=True)
class Building:
    id_budynku: str
    rodzaj: str | None
    kondygnacje_nadziemne: int | None
    kondygnacje_podziemne: int | None
    data: datetime | None
    pole_m2: float | None
    # Adresy budynku według ADDRESS_OF_BUILDING (punkt w obrysie albo budynek najbliższy punktu), np. "Testowa 1"
    adresy: list[str]
    geometry: dict | None
    # Wysokość z tabeli spacerownik.budynek_wysokosc i jej źródło: "lod1" (bryła) albo "domyslna" (szacowana:
    # mediana rodzaju, mediana wszystkich dopasowanych albo DEFAULT_HEIGHT_M);
    # None, gdy wysokości nie przeliczono po imporcie budynków
    wysokosc_m: Decimal | None = None
    zrodlo_wysokosci: str | None = None
    # Nazwa rodzaju ze słownika KŚT (spacerownik.rodzaj_budynku), np. "mieszkalny"; None dla kodu spoza słownika
    rodzaj_nazwa: str | None = None


# Kolumny wysokości budynku b ze złączenia LEFT JOIN z tabelą spacerownik.budynek_wysokosc (alias w)
HEIGHT_COLUMNS = "w.wysokosc_m, w.zrodlo AS zrodlo_wysokosci"
HEIGHT_JOIN = "LEFT JOIN spacerownik.budynek_wysokosc w ON w.id_budynku = b.id_budynku"

# Nazwa rodzaju budynku b ze słownika KŚT (alias rk)
KIND_COLUMN = "rk.nazwa AS rodzaj_nazwa"
KIND_JOIN = "LEFT JOIN spacerownik.rodzaj_budynku rk ON rk.kod = b.rodzaj"

_BUILDING_COLUMNS = f"""
    b.id_budynku, b.rodzaj, b.kondygnacje_nadziemne, b.kondygnacje_podziemne, b.data,
    ST_Area(b.geom) AS pole_m2, {HEIGHT_COLUMNS}, {KIND_COLUMN},
    ARRAY(
        SELECT concat_ws(' ', a.nazwa_ulicy, a.numer_porzadkowy)
        FROM spacerownik.adres_punkt a
        WHERE {ADDRESS_OF_BUILDING}
        ORDER BY a.nazwa_ulicy, a.numer_porzadkowy
    ) AS adresy,
    {geojson("b.geom")} AS geometry
"""


def building_at(conn: psycopg.Connection, lon: float, lat: float) -> Building | None:
    """Budynek, którego obrys zawiera punkt (kliknięcie na mapie); None, gdy w punkcie nie ma budynku."""
    query = f"""
        SELECT {_BUILDING_COLUMNS}
        FROM public.budynek b {HEIGHT_JOIN} {KIND_JOIN}
        WHERE ST_Contains(b.geom, {POINT_2180})
        ORDER BY ST_Area(b.geom)
        LIMIT 1
    """
    with conn.cursor(row_factory=class_row(Building)) as cursor:
        return cursor.execute(query, {"lon": lon, "lat": lat}).fetchone()


def building(conn: psycopg.Connection, id_budynku: str) -> Building | None:
    """Budynek o podanym identyfikatorze EGiB."""
    query = f"SELECT {_BUILDING_COLUMNS} FROM public.budynek b {HEIGHT_JOIN} {KIND_JOIN} WHERE b.id_budynku = %(id)s"
    with conn.cursor(row_factory=class_row(Building)) as cursor:
        return cursor.execute(query, {"id": id_budynku}).fetchone()


def building_for_address(conn: psycopg.Connection, id_iip: str) -> str | None:
    """Identyfikator budynku dla punktu adresowego: w obrysie albo najbliższy do `NEAREST_BUILDING_M` metrów."""
    query = f"""
        SELECT nearest.id_budynku
        FROM spacerownik.adres_punkt a
        CROSS JOIN LATERAL ({BUILDING_FOR_POINT.format(point="a.geom")}) AS nearest
        WHERE a.id_iip = %(id)s
    """
    row = conn.execute(query, {"id": id_iip}).fetchone()
    return row[0] if row else None
