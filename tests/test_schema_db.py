"""Testy schematu bazy (sql/schema.sql) na prawdziwej bazie PostGIS."""

import psycopg
import pytest

from spacerownik.config import get_settings

pytestmark = pytest.mark.db

# Tabele danych zgodne z GeoBench i ich kolumny geometrii
EXPECTED_GEOMETRY_COLUMNS = {
    ("akt_planowania", "zasieg"),
    ("budynek", "geom"),
    ("dzialka", "geom"),
    ("strefa_planistyczna", "geom"),
    ("regulacja", "geom"),
}

MISSING_SCHEMA_HINT = "Brak schematu w bazie (stary wolumen?). Odtwórz bazę: docker compose down -v, up -d"


@pytest.fixture
def connection(database):
    """Połączenie z bazą; zmiany wprowadzone w teście są wycofywane."""
    with psycopg.connect(get_settings().conninfo) as conn:
        yield conn
        conn.rollback()


def test_data_tables_have_multipolygon_geometry_in_epsg_2180(connection):
    # geometry_columns to widok PostGIS z opisem każdej kolumny geometrii: tabela, kolumna, typ i SRID
    rows = connection.execute(
        "SELECT f_table_name, f_geometry_column, type, srid FROM geometry_columns WHERE f_table_schema = 'public'"
    ).fetchall()

    assert {(table, column) for table, column, _, _ in rows} == EXPECTED_GEOMETRY_COLUMNS, MISSING_SCHEMA_HINT
    assert all(geometry_type == "MULTIPOLYGON" and srid == 2180 for _, _, geometry_type, srid in rows)


def test_own_schema_exists(connection):
    row = connection.execute("SELECT 1 FROM information_schema.schemata WHERE schema_name = 'spacerownik'").fetchone()

    assert row is not None, MISSING_SCHEMA_HINT


def test_own_tables_have_geometry_in_epsg_2180(connection):
    rows = connection.execute(
        "SELECT f_table_name, f_geometry_column, type, srid FROM geometry_columns WHERE f_table_schema = 'spacerownik'"
    ).fetchall()
    expected = {
        ("adres_punkt", "geom", "POINT", 2180),
        ("miejscowosc", "geom", "POINT", 2180),
        ("budynek_lod1", "geom", "MULTIPOLYGON", 2180),
        ("droga_wezel", "geom", "POINT", 2180),
        ("droga_krawedz", "geom", "LINESTRING", 2180),
    }

    assert set(rows) == expected, MISSING_SCHEMA_HINT


def test_parcel_identifier_is_unique(connection):
    insert = "INSERT INTO dzialka (id_dzialki) VALUES (%s)"
    connection.execute(insert, ("246401_1.0001.1",))

    with pytest.raises(psycopg.errors.UniqueViolation):
        connection.execute(insert, ("246401_1.0001.1",))


@pytest.mark.parametrize(
    ("wysokosc", "zrodlo"),
    [
        (0, "lod1"),  # wysokość musi być dodatnia
        (5, "osm"),  # źródło tylko z listy
    ],
)
def test_building_height_checks_value_and_source(connection, wysokosc, zrodlo):
    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "INSERT INTO spacerownik.budynek_wysokosc (id_budynku, wysokosc_m, zrodlo) VALUES ('B1', %s, %s)",
            (wysokosc, zrodlo),
        )


def test_building_kind_dictionary_has_all_kst_codes(connection):
    rows = dict(connection.execute("SELECT kod, nazwa_kst FROM spacerownik.rodzaj_budynku").fetchall())

    # Kody rodzajów budynków z WFS EGiB Częstochowy (wszystkie występują w danych)
    assert set(rows) == set("mgtkzbhpsi")
    assert (rows["m"], rows["i"]) == ("mieszkalny", "budynekNiemieszkalny")


_EDGE = (
    "INSERT INTO spacerownik.droga_krawedz (id_drogi, czesc, wezel_od, wezel_do, klasa, przod, tyl, predkosc_kmh,"
    " zrodlo_predkosci, przejazd, dlugosc_m, geom)"
    " VALUES (1, 0, 1, 2, 'residential', %s, %s, %s, %s, true, 10, ST_GeomFromText('LINESTRING(0 0, 10 0)', 2180))"
)


@pytest.mark.parametrize(
    ("przod", "tyl", "predkosc", "zrodlo"),
    [
        (False, False, 50, "klasa"),  # krawędź musi mieć co najmniej jeden kierunek
        (True, True, 0, "klasa"),  # prędkość musi być dodatnia
        (True, True, 50, "znak"),  # źródło prędkości tylko z listy
    ],
)
def test_road_edge_checks_direction_speed_and_speed_source(connection, przod, tyl, predkosc, zrodlo):
    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(_EDGE, (przod, tyl, predkosc, zrodlo))


@pytest.mark.parametrize(
    ("rodzaj", "via_wezel", "via_drogi"),
    [
        ("no_left_turn", None, None),  # via: węzeł albo drogi
        ("no_left_turn", 5, [7]),  # nie jedno i drugie naraz
        ("left_turn", 5, None),  # rodzaj no_* albo only_*
    ],
)
def test_turn_restriction_checks_via_and_kind(connection, rodzaj, via_wezel, via_drogi):
    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "INSERT INTO spacerownik.droga_zakaz (id_relacji, rodzaj, droga_od, via_wezel, via_drogi, droga_do)"
            " VALUES (1, %s, 2, %s, %s, 3)",
            (rodzaj, via_wezel, via_drogi),
        )
