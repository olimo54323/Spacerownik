"""Zgodność zabudowy działki z parametrami strefy planu ogólnego: wskaźniki dla każdej części działki w strefie.

Działka w kilku strefach jest oceniana osobno w każdej części (część wspólna działki i strefy), a budynki są
przycinane do tej części. Wskaźniki:

- wysokość – najwyższy budynek części (spacerownik.budynek_wysokosc) wobec `maks_wysokosc_zabudowy` (m),
- udział powierzchni zabudowy – suma obrysów w części przez pole części, w % (`maks_udzial_powierzchni_zabudowy`),
- intensywność nadziemna – suma obrysów razy kondygnacje nadziemne przez pole części
  (`maks_nadziemna_intensywnosc_zabudowy`); bez kondygnacji w EGiB szacowane z wysokości (`FLOOR_HEIGHT_M`),
- powierzchnia biologicznie czynna – tylko wymagane minimum: bez danych o powierzchniach utwardzonych nieoceniana.

Plan Częstochowy jest nieobowiązujący, więc wynik to analiza na danych badawczych, a nie ocena stanu prawnego.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

import psycopg
from psycopg.rows import dict_row

from spacerownik.queries.parcels import MIN_PART_AREA_M2

# Wysokość kondygnacji przy szacowaniu liczby kondygnacji z wysokości budynku (EGiB Częstochowy ich nie podaje)
FLOOR_HEIGHT_M = 3.0
# Wartość i limit są porównywane po zaokrągleniu do tylu miejsc: wynik równy limitowi jest zgodny
PRECISION = 2


class ComplianceStatus(StrEnum):
    ZGODNY = "zgodny"
    PRZEKROCZONY = "przekroczony"
    # Strefa nie określa parametru
    BRAK_LIMITU = "brak_limitu"
    # Limit jest, ale nie da się policzyć wartości (np. budynek bez wysokości)
    BRAK_DANYCH = "brak_danych"
    # Wymaganie pokazywane bez oceny (powierzchnia biologicznie czynna)
    NIE_OCENIANY = "nie_oceniany"


class Parameter(StrEnum):
    """Parametr strefy; wartości to nazwy kolumn tabeli strefa_planistyczna."""

    WYSOKOSC = "maks_wysokosc_zabudowy"
    UDZIAL_ZABUDOWY = "maks_udzial_powierzchni_zabudowy"
    INTENSYWNOSC = "maks_nadziemna_intensywnosc_zabudowy"
    POWIERZCHNIA_BIOLOGICZNIE_CZYNNA = "min_udzial_powierzchni_biologicznie_czynnej"


@dataclass(frozen=True)
class Indicator:
    """Wskaźnik części działki: limit strefy, wartość z zabudowy i wynik porównania."""

    parametr: Parameter
    limit: float | None
    wartosc: float | None
    status: ComplianceStatus
    # Wartość z danych szacowanych: wysokość domyślna budynku albo kondygnacje policzone z wysokości
    szacowana: bool = False


@dataclass(frozen=True)
class ZoneCompliance:
    """Część działki w jednej strefie z wskaźnikami zgodności."""

    oznaczenie: str
    symbol: str
    lokalny_id: str | None
    pole_m2: float
    # Budynki, których część w tej części działki ma co najmniej MIN_PART_AREA_M2
    budynki: int
    dane_badawcze: bool
    wskazniki: list[Indicator] = field(default_factory=list)


@dataclass(frozen=True)
class ParcelCompliance:
    id_dzialki: str
    strefy: list[ZoneCompliance]


def evaluate(
    parametr: Parameter, limit: Decimal | float | None, wartosc: float | None, *, szacowana: bool = False
) -> Indicator:
    """Wskaźnik z limitu strefy i wartości z zabudowy; wartość równa limitowi (po zaokrągleniu) jest zgodna."""
    limit = None if limit is None else float(limit)
    if limit is None:
        status = ComplianceStatus.BRAK_LIMITU
    elif parametr is Parameter.POWIERZCHNIA_BIOLOGICZNIE_CZYNNA:
        status, wartosc, szacowana = ComplianceStatus.NIE_OCENIANY, None, False
    elif wartosc is None:
        status = ComplianceStatus.BRAK_DANYCH
    elif round(wartosc, PRECISION) <= round(limit, PRECISION):
        status = ComplianceStatus.ZGODNY
    else:
        status = ComplianceStatus.PRZEKROCZONY
    return Indicator(parametr, limit, wartosc, status, szacowana)


# Części działki w strefach z zabudową przyciętą do części. Budynek bez wiersza wysokości ma wysokość i (bez
# kondygnacji w EGiB) kondygnacje puste – liczniki bez_wysokosci i bez_kondygnacji dają wtedy brak danych
_COMPLIANCE = """
    WITH czesci AS (
        SELECT s.oznaczenie, s.symbol, s.lokalny_id, a.dane_badawcze,
               s.maks_wysokosc_zabudowy, s.maks_udzial_powierzchni_zabudowy,
               s.maks_nadziemna_intensywnosc_zabudowy, s.min_udzial_powierzchni_biologicznie_czynnej,
               ST_Intersection(s.geom, d.geom) AS geom
        FROM public.dzialka d
        JOIN public.strefa_planistyczna s ON ST_Intersects(s.geom, d.geom)
        JOIN public.akt_planowania a ON a.oid = s.akt_planowania_oid
        WHERE d.id_dzialki = %(id)s
    )
    SELECT c.oznaczenie, c.symbol, c.lokalny_id, c.dane_badawcze,
           c.maks_wysokosc_zabudowy, c.maks_udzial_powierzchni_zabudowy,
           c.maks_nadziemna_intensywnosc_zabudowy, c.min_udzial_powierzchni_biologicznie_czynnej,
           ST_Area(c.geom) AS pole_m2, z.*
    FROM czesci c
    CROSS JOIN LATERAL (
        SELECT count(*) AS budynki,
               coalesce(sum(b.pole_m2), 0) AS zabudowa_m2,
               coalesce(sum(b.pole_m2 * b.kondygnacje), 0) AS powierzchnia_kondygnacji_m2,
               coalesce(max(b.wysokosc_m), 0) AS wysokosc_m,
               count(*) FILTER (WHERE b.wysokosc_m IS NULL) AS bez_wysokosci,
               count(*) FILTER (WHERE b.kondygnacje IS NULL) AS bez_kondygnacji,
               coalesce(bool_or(b.zrodlo = 'domyslna'), false) AS wysokosc_szacowana,
               coalesce(bool_or(b.kondygnacje_szacowane), false) AS kondygnacje_szacowane
        FROM (
            SELECT czesc.pole_m2, w.wysokosc_m, w.zrodlo,
                   -- CASE, bo greatest pomija NULL: bez wysokości dałby 1 kondygnację zamiast braku danych
                   coalesce(
                       bu.kondygnacje_nadziemne,
                       CASE WHEN w.wysokosc_m IS NOT NULL
                            THEN greatest(1, round(w.wysokosc_m / %(floor)s::numeric)) END
                   ) AS kondygnacje,
                   bu.kondygnacje_nadziemne IS NULL AS kondygnacje_szacowane
            FROM public.budynek bu
            LEFT JOIN spacerownik.budynek_wysokosc w ON w.id_budynku = bu.id_budynku
            CROSS JOIN LATERAL (SELECT ST_Area(ST_Intersection(bu.geom, c.geom)) AS pole_m2) AS czesc
            WHERE ST_Intersects(bu.geom, c.geom) AND czesc.pole_m2 >= %(min_area)s
        ) AS b
    ) AS z
    WHERE ST_Area(c.geom) >= %(min_area)s
    ORDER BY pole_m2 DESC, c.oznaczenie
"""


def parcel_compliance(conn: psycopg.Connection, id_dzialki: str) -> ParcelCompliance | None:
    """Wskaźniki zgodności każdej części działki w strefie planu; None dla nieznanej działki."""
    if conn.execute("SELECT 1 FROM public.dzialka WHERE id_dzialki = %s", (id_dzialki,)).fetchone() is None:
        return None
    params = {"id": id_dzialki, "min_area": MIN_PART_AREA_M2, "floor": FLOOR_HEIGHT_M}
    with conn.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(_COMPLIANCE, params).fetchall()
    return ParcelCompliance(id_dzialki, [_zone_compliance(row) for row in rows])


def _zone_compliance(row: dict) -> ZoneCompliance:
    area = row["pole_m2"]
    height = None if row["bez_wysokosci"] else float(row["wysokosc_m"])
    coverage = float(row["zabudowa_m2"]) / area * 100
    intensity = None if row["bez_kondygnacji"] else float(row["powierzchnia_kondygnacji_m2"]) / area
    indicators = [
        evaluate(Parameter.WYSOKOSC, row[Parameter.WYSOKOSC], height, szacowana=row["wysokosc_szacowana"]),
        evaluate(Parameter.UDZIAL_ZABUDOWY, row[Parameter.UDZIAL_ZABUDOWY], coverage),
        evaluate(
            Parameter.INTENSYWNOSC,
            row[Parameter.INTENSYWNOSC],
            intensity,
            szacowana=row["kondygnacje_szacowane"] or row["wysokosc_szacowana"],
        ),
        evaluate(Parameter.POWIERZCHNIA_BIOLOGICZNIE_CZYNNA, row[Parameter.POWIERZCHNIA_BIOLOGICZNIE_CZYNNA], None),
    ]
    return ZoneCompliance(
        row["oznaczenie"],
        row["symbol"],
        row["lokalny_id"],
        area,
        row["budynki"],
        row["dane_badawcze"],
        indicators,
    )
