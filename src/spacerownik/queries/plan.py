"""Strefa planistyczna i regulacja planu ogólnego gminy po identyfikatorze lokalnym (panel obiektu planu).

Obiekty są wskazywane przez `lokalny_id` z pliku GML planu, bo `oid` jest numerowany od nowa przy każdym imporcie.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

import psycopg
from psycopg.rows import class_row

from spacerownik.queries import geojson


@dataclass(frozen=True)
class Zone:
    lokalny_id: str
    oznaczenie: str
    symbol: str
    nazwa: str
    nazwa_alternatywna: str | None
    maks_nadziemna_intensywnosc_zabudowy: Decimal | None
    maks_udzial_powierzchni_zabudowy: Decimal | None
    maks_wysokosc_zabudowy: Decimal | None
    min_udzial_powierzchni_biologicznie_czynnej: Decimal | None
    status: str | None
    obowiazuje_od: date | None
    pole_m2: float | None
    akt_tytul: str
    # Plan nieobowiązujący, wyłącznie dane badawcze – interfejs musi to pokazać
    dane_badawcze: bool
    geometry: dict | None
    # Nazwy profili funkcjonalnych (spacerownik.strefa_profil), np. "teren usług"
    profile_podstawowe: list[str] = field(default_factory=list)
    profile_dodatkowe: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Regulation:
    lokalny_id: str
    rodzaj: str
    oznaczenie: str
    symbol: str
    nazwa: str | None
    status: str | None
    obowiazuje_od: date | None
    pole_m2: float | None
    akt_tytul: str
    dane_badawcze: bool
    geometry: dict | None


def zone(conn: psycopg.Connection, lokalny_id: str) -> Zone | None:
    """Strefa planistyczna z parametrami zabudowy, polem i aktem planowania; None dla nieznanego identyfikatora."""
    query = f"""
        SELECT s.lokalny_id, s.oznaczenie, s.symbol, s.nazwa, s.nazwa_alternatywna,
               s.maks_nadziemna_intensywnosc_zabudowy, s.maks_udzial_powierzchni_zabudowy,
               s.maks_wysokosc_zabudowy, s.min_udzial_powierzchni_biologicznie_czynnej,
               s.status, s.obowiazuje_od, ST_Area(s.geom) AS pole_m2,
               a.tytul AS akt_tytul, a.dane_badawcze, {geojson("s.geom")} AS geometry,
               {zone_profiles("s")}
        FROM public.strefa_planistyczna s
        JOIN public.akt_planowania a ON a.oid = s.akt_planowania_oid
        WHERE s.lokalny_id = %(id)s
        ORDER BY s.oid
        LIMIT 1
    """
    with conn.cursor(row_factory=class_row(Zone)) as cursor:
        return cursor.execute(query, {"id": lokalny_id}).fetchone()


def regulation(conn: psycopg.Connection, lokalny_id: str) -> Regulation | None:
    """Regulacja planu (np. obszar uzupełnienia zabudowy) z polem i aktem planowania; None dla nieznanej."""
    query = f"""
        SELECT r.lokalny_id, r.rodzaj, r.oznaczenie, r.symbol, r.nazwa, r.status, r.obowiazuje_od,
               ST_Area(r.geom) AS pole_m2, a.tytul AS akt_tytul, a.dane_badawcze, {geojson("r.geom")} AS geometry
        FROM public.regulacja r
        JOIN public.akt_planowania a ON a.oid = r.akt_planowania_oid
        WHERE r.lokalny_id = %(id)s
        ORDER BY r.oid
        LIMIT 1
    """
    with conn.cursor(row_factory=class_row(Regulation)) as cursor:
        return cursor.execute(query, {"id": lokalny_id}).fetchone()


def zone_profiles(alias: str) -> str:
    """Kolumny profile_podstawowe i profile_dodatkowe: nazwy profili strefy o aliasie `alias` (zapytania SQL)."""
    columns = []
    for rodzaj, name in (("podstawowy", "profile_podstawowe"), ("dodatkowy", "profile_dodatkowe")):
        columns.append(f"""ARRAY(
            SELECT coalesce(pr.nazwa, pr.kod) FROM spacerownik.strefa_profil pr
            WHERE pr.akt_planowania_oid = {alias}.akt_planowania_oid AND pr.strefa_lokalny_id = {alias}.lokalny_id
              AND pr.rodzaj = '{rodzaj}'
            ORDER BY 1
        ) AS {name}""")
    return ",\n".join(columns)
