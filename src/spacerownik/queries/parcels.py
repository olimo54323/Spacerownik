"""Działka w punkcie mapy i szczegóły działki: budynki, części według stref planu ogólnego i regulacje."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

import psycopg
from psycopg.rows import class_row

from spacerownik.queries import POINT_2180, geojson
from spacerownik.queries.buildings import HEIGHT_COLUMNS, HEIGHT_JOIN, KIND_COLUMN, KIND_JOIN
from spacerownik.queries.plan import zone_profiles

# Części działki mniejsze niż to pole (m²) to styki granic i niedokładności rysunku, nie fragment strefy
MIN_PART_AREA_M2 = 0.5


@dataclass(frozen=True)
class Parcel:
    id_dzialki: str
    numer_dzialki: str | None
    numer_obrebu: str | None
    nazwa_obrebu: str | None
    numer_jednostki: str | None
    nazwa_gminy: str | None
    data: datetime | None
    # Pole geometryczne (nie ewidencyjne – usługa 2464 go nie podaje); None dla działki bez geometrii
    pole_m2: float | None
    geometry: dict | None


@dataclass(frozen=True)
class ParcelBuilding:
    """Budynek, którego punkt wewnętrzny leży na działce."""

    id_budynku: str
    rodzaj: str | None
    kondygnacje_nadziemne: int | None
    pole_m2: float | None
    # Jak w Building: wysokość i źródło ("lod1", "domyslna"); None bez przeliczonej wysokości
    wysokosc_m: Decimal | None = None
    zrodlo_wysokosci: str | None = None
    # Jak w Building: nazwa rodzaju ze słownika KŚT
    rodzaj_nazwa: str | None = None


@dataclass(frozen=True)
class ZonePart:
    """Część działki w jednej strefie planu ogólnego z parametrami zabudowy strefy."""

    oznaczenie: str
    symbol: str
    nazwa: str
    pole_m2: float
    # Udział części w polu działki (0–1)
    udzial: float
    maks_nadziemna_intensywnosc_zabudowy: Decimal | None
    maks_udzial_powierzchni_zabudowy: Decimal | None
    maks_wysokosc_zabudowy: Decimal | None
    min_udzial_powierzchni_biologicznie_czynnej: Decimal | None
    akt_tytul: str
    # Plan nieobowiązujący, wyłącznie dane badawcze – interfejs musi to pokazać
    dane_badawcze: bool
    # Identyfikator lokalny strefy (panel strefy: /api/zone)
    lokalny_id: str | None = None
    # Nazwy profili funkcjonalnych strefy
    profile_podstawowe: list[str] = field(default_factory=list)
    profile_dodatkowe: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ParcelRegulation:
    """Regulacja planu ogólnego (OUZ, OZS) obejmująca część działki."""

    rodzaj: str
    oznaczenie: str
    nazwa: str | None
    pole_m2: float
    dane_badawcze: bool
    lokalny_id: str | None = None


@dataclass(frozen=True)
class ParcelDetails:
    parcel: Parcel
    buildings: list[ParcelBuilding]
    zones: list[ZonePart]
    regulations: list[ParcelRegulation]


_PARCEL_COLUMNS = f"""
    d.id_dzialki, d.numer_dzialki, d.numer_obrebu, d.nazwa_obrebu, d.numer_jednostki, d.nazwa_gminy, d.data,
    ST_Area(d.geom) AS pole_m2,
    {geojson("d.geom")} AS geometry
"""


def parcel_at(conn: psycopg.Connection, lon: float, lat: float) -> Parcel | None:
    """Działka zawierająca punkt (kliknięcie na mapie); None, gdy punkt leży poza działkami."""
    query = f"""
        SELECT {_PARCEL_COLUMNS}
        FROM public.dzialka d
        WHERE ST_Intersects(d.geom, {POINT_2180})
        ORDER BY d.id_dzialki
        LIMIT 1
    """
    with conn.cursor(row_factory=class_row(Parcel)) as cursor:
        return cursor.execute(query, {"lon": lon, "lat": lat}).fetchone()


def parcel_details(conn: psycopg.Connection, id_dzialki: str) -> ParcelDetails | None:
    """Działka z budynkami, częściami według stref planu ogólnego i regulacjami; None dla nieznanej działki."""
    params = {"id": id_dzialki, "min_area": MIN_PART_AREA_M2}
    with conn.cursor(row_factory=class_row(Parcel)) as cursor:
        parcel = cursor.execute(
            f"SELECT {_PARCEL_COLUMNS} FROM public.dzialka d WHERE d.id_dzialki = %(id)s", params
        ).fetchone()
    if parcel is None:
        return None
    if parcel.geometry is None:
        return ParcelDetails(parcel, [], [], [])

    with conn.cursor(row_factory=class_row(ParcelBuilding)) as cursor:
        buildings = cursor.execute(
            f"""
            SELECT b.id_budynku, b.rodzaj, b.kondygnacje_nadziemne, ST_Area(b.geom) AS pole_m2, {HEIGHT_COLUMNS},
                   {KIND_COLUMN}
            FROM public.dzialka d
            JOIN public.budynek b ON ST_Intersects(b.geom, d.geom) AND ST_Contains(d.geom, ST_PointOnSurface(b.geom))
            {HEIGHT_JOIN} {KIND_JOIN}
            WHERE d.id_dzialki = %(id)s
            ORDER BY b.id_budynku
            """,
            params,
        ).fetchall()

    with conn.cursor(row_factory=class_row(ZonePart)) as cursor:
        zones = cursor.execute(
            f"""
            SELECT s.oznaczenie, s.symbol, s.nazwa, part.pole_m2, part.pole_m2 / ST_Area(d.geom) AS udzial,
                   s.maks_nadziemna_intensywnosc_zabudowy, s.maks_udzial_powierzchni_zabudowy,
                   s.maks_wysokosc_zabudowy, s.min_udzial_powierzchni_biologicznie_czynnej,
                   a.tytul AS akt_tytul, a.dane_badawcze, s.lokalny_id,
                   {zone_profiles("s")}
            FROM public.dzialka d
            JOIN public.strefa_planistyczna s ON ST_Intersects(s.geom, d.geom)
            JOIN public.akt_planowania a ON a.oid = s.akt_planowania_oid
            CROSS JOIN LATERAL (SELECT ST_Area(ST_Intersection(s.geom, d.geom)) AS pole_m2) AS part
            WHERE d.id_dzialki = %(id)s AND part.pole_m2 >= %(min_area)s
            ORDER BY part.pole_m2 DESC, s.oznaczenie
            """,
            params,
        ).fetchall()

    with conn.cursor(row_factory=class_row(ParcelRegulation)) as cursor:
        regulations = cursor.execute(
            """
            SELECT r.rodzaj, r.oznaczenie, r.nazwa, part.pole_m2, a.dane_badawcze, r.lokalny_id
            FROM public.dzialka d
            JOIN public.regulacja r ON ST_Intersects(r.geom, d.geom)
            JOIN public.akt_planowania a ON a.oid = r.akt_planowania_oid
            CROSS JOIN LATERAL (SELECT ST_Area(ST_Intersection(r.geom, d.geom)) AS pole_m2) AS part
            WHERE d.id_dzialki = %(id)s AND part.pole_m2 >= %(min_area)s
            ORDER BY part.pole_m2 DESC, r.oznaczenie
            """,
            params,
        ).fetchall()

    return ParcelDetails(parcel, buildings, zones, regulations)
