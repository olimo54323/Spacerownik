"""Zapis masowy wierszy importu do PostGIS przez COPY (przeniesienie cyklu importu tabeli z GeoBench).

Cykl tabeli: transakcja, usunięcie indeksu przestrzennego, TRUNCATE, COPY, utworzenie indeksu GiST, ANALYZE.
Indeks budowany raz na pełnych danych jest szybszy i lepiej zbalansowany niż aktualizowany przy każdym wierszu.
Wywołane w otwartej transakcji (np. w teście wycofującym zmiany) funkcje działają w punkcie zapisu (savepoint),
a DDL w PostgreSQL jest transakcyjny, więc wycofanie obejmuje też indeksy.
"""

from collections.abc import Iterable, Mapping
from typing import Any

import psycopg
import shapely
from psycopg import sql
from shapely.geometry.base import BaseGeometry

from spacerownik.db.tables import (
    AKT_PLANOWANIA,
    DROGA_KRAWEDZ,
    DROGA_WEZEL,
    DROGA_ZAKAZ,
    REGULACJA,
    STREFA_PLANISTYCZNA,
    STREFA_PROFIL,
    TableSpec,
)
from spacerownik.importers.crs import TARGET_EPSG
from spacerownik.importers.osm import RoadNetwork, RoadSummary
from spacerownik.importers.plan import PlanData


def copy_value(value: Any) -> Any:
    """Wartość pola w postaci przyjmowanej przez COPY; geometria jako EWKB hex z SRID układu bazy."""
    if isinstance(value, BaseGeometry):
        return shapely.to_wkb(shapely.set_srid(value, TARGET_EPSG), hex=True, include_srid=True)
    return value


def copy_row(row: Any, columns: Iterable[str], constants: Mapping[str, Any] | None = None) -> tuple:
    """Krotka wartości kolumn: z `constants` (np. akt_planowania_oid, pobrano), a pozostałe z pól wiersza."""
    constants = constants or {}
    return tuple(copy_value(constants[name] if name in constants else getattr(row, name)) for name in columns)


def copy_rows(
    conn: psycopg.Connection, table: TableSpec, rows: Iterable[Any], constants: Mapping[str, Any] | None = None
) -> int:
    """Dopisuje wiersze przez COPY i zwraca ich liczbę; `rows` może być generatorem (czytany raz, strumieniowo)."""
    query = sql.SQL("COPY {} ({}) FROM STDIN").format(
        table.identifier, sql.SQL(", ").join(sql.Identifier(name) for name in table.columns)
    )
    count = 0
    with conn.cursor() as cursor, cursor.copy(query) as copy:
        for row in rows:
            copy.write_row(copy_row(row, table.columns, constants))
            count += 1
    return count


def drop_spatial_index(conn: psycopg.Connection, table: TableSpec) -> None:
    conn.execute(sql.SQL("DROP INDEX IF EXISTS {}").format(table.spatial_index))


def create_spatial_index(conn: psycopg.Connection, table: TableSpec) -> None:
    """Indeks GiST geometrii i odświeżenie statystyk planisty zapytań."""
    # CREATE INDEX przyjmuje samą nazwę indeksu; indeks powstaje w schemacie tabeli
    index_name = sql.Identifier(f"ix_{table.name}_{table.geometry_column}")
    conn.execute(
        sql.SQL("CREATE INDEX {} ON {} USING GIST ({})").format(
            index_name, table.identifier, sql.Identifier(table.geometry_column)
        )
    )
    conn.execute(sql.SQL("ANALYZE {}").format(table.identifier))


def replace_table(
    conn: psycopg.Connection, table: TableSpec, rows: Iterable[Any], constants: Mapping[str, Any] | None = None
) -> int:
    """Zastępuje całą zawartość tabeli wierszami importu i zwraca liczbę zapisanych wierszy."""
    with conn.transaction():
        drop_spatial_index(conn, table)
        conn.execute(sql.SQL("TRUNCATE TABLE {} RESTART IDENTITY").format(table.identifier))
        count = copy_rows(conn, table, rows, constants)
        create_spatial_index(conn, table)
    return count


def replace_plan(conn: psycopg.Connection, plan: PlanData) -> int:
    """Zapisuje akt planowania ze strefami i regulacjami, zastępując ten sam akt z poprzedniego importu.

    Strefy, regulacje i profile stref poprzedniej wersji aktu usuwa kaskada klucza obcego; inne akty zostają.
    Zwraca liczbę zapisanych wierszy (akt, strefy i regulacje).
    """
    akt = plan.akt
    with conn.transaction():
        conn.execute(
            "DELETE FROM public.akt_planowania WHERE przestrzen_nazw = %s AND lokalny_id = %s",
            (akt.przestrzen_nazw, akt.lokalny_id),
        )
        columns = AKT_PLANOWANIA.columns
        insert = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING oid").format(
            AKT_PLANOWANIA.identifier,
            sql.SQL(", ").join(sql.Identifier(name) for name in columns),
            # Geometria przychodzi jako EWKB hex; jawne rzutowanie, bo parametr tekstowy nie ma typu geometry
            sql.SQL(", ").join(
                sql.SQL("%s::geometry" if name == AKT_PLANOWANIA.geometry_column else "%s") for name in columns
            ),
        )
        akt_oid = conn.execute(insert, copy_row(akt, columns)).fetchone()[0]

        constants = {"akt_planowania_oid": akt_oid}
        count = 1
        for table, rows in ((STREFA_PLANISTYCZNA, plan.strefy), (REGULACJA, plan.regulacje)):
            drop_spatial_index(conn, table)
            count += copy_rows(conn, table, rows, constants)
            create_spatial_index(conn, table)
        # Profile stref: wiersze pomocnicze, poza liczbą obiektów planu w raporcie
        copy_rows(conn, STREFA_PROFIL, plan.profile, constants)
    return count


def replace_road_network(conn: psycopg.Connection, network: RoadNetwork) -> RoadSummary:
    """Zastępuje całą sieć drogową (węzły, krawędzie i zakazy skrętu) w jednej transakcji."""
    with conn.transaction():
        conn.execute(
            sql.SQL("TRUNCATE TABLE {}, {}, {}").format(
                DROGA_ZAKAZ.identifier, DROGA_KRAWEDZ.identifier, DROGA_WEZEL.identifier
            )
        )
        counts = []
        for table, rows in ((DROGA_WEZEL, network.wezly), (DROGA_KRAWEDZ, network.krawedzie)):
            drop_spatial_index(conn, table)
            counts.append(copy_rows(conn, table, rows))
            create_spatial_index(conn, table)
        zakazy = copy_rows(conn, DROGA_ZAKAZ, network.zakazy)
        conn.execute(sql.SQL("ANALYZE {}").format(DROGA_ZAKAZ.identifier))
    return RoadSummary(counts[0], counts[1], zakazy)
