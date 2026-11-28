"""Wysokość każdego budynku EGiB do widoku 3D: z dopasowanej bryły LoD1 albo wartość domyślna.

Budynki LoD1 (BDOT10k) nie mają identyfikatora EGiB, więc łączy je przecięcie obrysów: budynek EGiB dostaje
wysokość bryły o największym polu wspólnym, jeśli część wspólna to co najmniej `MIN_COVERAGE` pola budynku albo
bryły (drugi warunek obejmuje bryłę złożoną z kilku budynków EGiB, np. z przybudówką). Budynek bez dopasowania
dostaje medianę wysokości dopasowanych budynków tego samego rodzaju, a bez nich – wszystkich dopasowanych;
bez danych LoD1 – `DEFAULT_HEIGHT_M`. Tabela jest przeliczana od nowa, w jednej transakcji.
"""

from dataclasses import dataclass
from time import perf_counter

import psycopg

# Najmniejszy udział części wspólnej w polu budynku EGiB albo bryły LoD1, przy którym bryła daje wysokość budynku
MIN_COVERAGE = 0.5
# Wysokość budynku, gdy w bazie nie ma żadnej bryły LoD1 (np. przed importem modeli 3D)
DEFAULT_HEIGHT_M = 3.0

# Dopasowanie: dla każdego budynku EGiB jedna bryła o największym polu wspólnym (indeksy GiST obu tabel)
_MATCH_LOD1 = """
    INSERT INTO spacerownik.budynek_wysokosc (id_budynku, wysokosc_m, zrodlo, id_lod1, pokrycie)
    SELECT b.id_budynku, m.wysokosc_m, 'lod1', m.id_lod1, round((m.wspolne / ST_Area(b.geom))::numeric, 4)
    FROM public.budynek b
    CROSS JOIN LATERAL (
        SELECT l.id_lod1, l.wysokosc_m, ST_Area(ST_Intersection(b.geom, l.geom)) AS wspolne,
               ST_Area(l.geom) AS pole_lod1
        FROM spacerownik.budynek_lod1 l
        WHERE ST_Intersects(l.geom, b.geom)
        ORDER BY wspolne DESC, l.id_lod1
        LIMIT 1
    ) AS m
    WHERE ST_Area(b.geom) > 0
      AND (m.wspolne >= %(min_coverage)s * ST_Area(b.geom) OR m.wspolne >= %(min_coverage)s * m.pole_lod1)
"""

# Pozostałe budynki: mediana dopasowanych tego samego rodzaju, potem wszystkich dopasowanych, potem stała
_DEFAULT_HEIGHTS = """
    WITH wedlug_rodzaju AS (
        SELECT b.rodzaj, percentile_cont(0.5) WITHIN GROUP (ORDER BY w.wysokosc_m) AS mediana
        FROM spacerownik.budynek_wysokosc w
        JOIN public.budynek b USING (id_budynku)
        GROUP BY b.rodzaj
    ),
    wszystkie AS (
        SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY wysokosc_m) AS mediana
        FROM spacerownik.budynek_wysokosc
    )
    INSERT INTO spacerownik.budynek_wysokosc (id_budynku, wysokosc_m, zrodlo)
    SELECT b.id_budynku, round(coalesce(r.mediana, a.mediana, %(default_height)s)::numeric, 2), 'domyslna'
    FROM public.budynek b
    CROSS JOIN wszystkie a
    LEFT JOIN wedlug_rodzaju r ON r.rodzaj IS NOT DISTINCT FROM b.rodzaj
    WHERE NOT EXISTS (SELECT 1 FROM spacerownik.budynek_wysokosc w WHERE w.id_budynku = b.id_budynku)
"""


@dataclass(frozen=True)
class HeightSummary:
    """Wynik przeliczenia: liczba budynków z wysokością z LoD1 i z wysokością domyślną."""

    lod1: int
    domyslna: int
    duration_s: float

    def __str__(self) -> str:
        return f"z LoD1 {self.lod1}, domyślne {self.domyslna}; czas {self.duration_s:.1f} s"


def refresh_building_heights(conn: psycopg.Connection) -> HeightSummary:
    """Przelicza od nowa tabelę spacerownik.budynek_wysokosc z tabel budynek i spacerownik.budynek_lod1."""
    started = perf_counter()
    with conn.transaction():
        conn.execute("TRUNCATE TABLE spacerownik.budynek_wysokosc")
        lod1 = conn.execute(_MATCH_LOD1, {"min_coverage": MIN_COVERAGE}).rowcount
        domyslna = conn.execute(_DEFAULT_HEIGHTS, {"default_height": DEFAULT_HEIGHT_M}).rowcount
        conn.execute("ANALYZE spacerownik.budynek_wysokosc")
    return HeightSummary(lod1, domyslna, perf_counter() - started)
