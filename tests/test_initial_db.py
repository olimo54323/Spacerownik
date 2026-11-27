"""Testy sprawdzenia pustej bazy i blokady zasilenia na prawdziwej bazie PostGIS; zmiany są wycofywane."""

import psycopg
import pytest

from spacerownik.config import get_settings
from spacerownik.importers.initial import is_database_empty, try_lock, unlock

pytestmark = pytest.mark.db


@pytest.fixture
def connection(database):
    """Połączenie z bazą; zmiany wprowadzone w teście są wycofywane."""
    with psycopg.connect(get_settings().conninfo) as conn:
        yield conn
        conn.rollback()


def _empty_tables(conn: psycopg.Connection) -> None:
    # W wycofywanej transakcji: dane zaimportowane lokalnie zostają; CASCADE, bo strefy wskazują akt
    conn.execute("TRUNCATE public.dzialka, public.budynek, spacerownik.adres_punkt, public.akt_planowania CASCADE")


def test_database_without_rows_is_empty(connection):
    _empty_tables(connection)

    assert is_database_empty(connection)


@pytest.mark.parametrize(
    "insert",
    [
        "INSERT INTO public.dzialka (id_dzialki) VALUES ('246401_1.9999.1')",
        "INSERT INTO public.akt_planowania (przestrzen_nazw, lokalny_id, tytul, dane_badawcze)"
        " VALUES ('PL.ZIPPZP.0000/246401-POG', '1POG', 'Akt', true)",
        "INSERT INTO spacerownik.adres_punkt (id_iip, numer_porzadkowy, pobrano, geom)"
        " VALUES (gen_random_uuid(), '1', now(), ST_SetSRID(ST_MakePoint(508000, 327000), 2180))",
    ],
)
def test_any_data_row_makes_database_not_empty(connection, insert):
    _empty_tables(connection)
    connection.execute(insert)

    assert not is_database_empty(connection)


def test_lock_is_exclusive_between_connections(database):
    conninfo = get_settings().conninfo
    with psycopg.connect(conninfo, autocommit=True) as first, psycopg.connect(conninfo, autocommit=True) as second:
        assert try_lock(first)
        try:
            assert not try_lock(second)
        finally:
            unlock(first)
        assert try_lock(second)
        unlock(second)
