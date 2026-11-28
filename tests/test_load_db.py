"""Testy importu próbek (cache WFS, plik planu, modele LoD1) do prawdziwej bazy PostGIS; zmiany są wycofywane."""

import shutil
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from spacerownik.config import get_settings
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.load import load_citygml, load_plan, load_wfs_layer
from spacerownik.importers.sources import WfsLayer, WfsSource, WfsTarget
from spacerownik.importers.wfs_cache import WfsCache, WfsManifest

pytestmark = pytest.mark.db

DATA = Path(__file__).parent / "data"
PLAN = DATA / "plan_ogolny.gml"
# Przestrzeń nazw aktu z próbki; zapytania o nią nie widzą aktów zaimportowanych z prawdziwych danych
PRZESTRZEN_NAZW = "PL.ZIPPZP.0000/246401-POG"
CREATED = datetime(2026, 11, 20, 8, 30, tzinfo=UTC)

DZIALKI = WfsLayer(name="dzialki", type_name="gmgml:dzialki", target=WfsTarget.DZIALKA, sort_by="ID_DZIALKI")
BUDYNKI = WfsLayer(name="budynki", type_name="gmgml:budynki", target=WfsTarget.BUDYNEK, sort_by="ID_BUDYNKU")
ADRESY = WfsLayer(
    name="punkty_adresowe", type_name="gmgml:punkty_adresowe", target=WfsTarget.ADRES_PUNKT, sort_by="ID_IIP"
)
MIEJSCOWOSCI = WfsLayer(
    name="miejscowosci", type_name="gmgml:miejscowosci", target=WfsTarget.MIEJSCOWOSC, sort_by="ID_MIEJSCOWOSCI"
)
SOURCE = WfsSource(
    name="test",
    url="https://example.com/wfs",
    axis_order=AxisOrder.NORTH_EAST,
    layers=(DZIALKI, BUDYNKI, ADRESY, MIEJSCOWOSCI),
)
# Próbka każdej warstwy jako jedyna strona w cache i liczba jej obiektów (numberMatched)
SAMPLES = {
    "dzialki": ("wfs_dzialki.gml", 3),
    "budynki": ("wfs_budynki.gml", 3),
    "punkty_adresowe": ("wfs_punkty_adresowe.gml", 4),
    "miejscowosci": ("wfs_miejscowosci.gml", 1),
}


@pytest.fixture
def connection(database):
    """Połączenie z otwartą transakcją wycofywaną po teście.

    Transakcja musi już trwać: wtedy `conn.transaction()` w imporcie tworzy punkt zapisu zamiast własnej
    transakcji zatwierdzanej na końcu bloku, więc test nie zmienia danych w bazie.
    """
    with psycopg.connect(get_settings().conninfo) as conn:
        conn.execute("SELECT 1")
        yield conn
        conn.rollback()


@pytest.fixture
def cache(tmp_path) -> WfsCache:
    cache = WfsCache(tmp_path)
    for layer in SOURCE.layers:
        file_name, count = SAMPLES[layer.name]
        cache.write_manifest(
            SOURCE,
            layer,
            WfsManifest(
                source=SOURCE.name,
                layer=layer.name,
                type_name=layer.type_name,
                srs_name=SOURCE.srs_name,
                sort_by=layer.sort_by,
                number_matched=count,
                page_size=SOURCE.page_size,
                created_utc=CREATED,
            ),
        )
        shutil.copyfile(DATA / file_name, cache.page_path(SOURCE, layer, 0))
    return cache


def _spatial_index(conn: psycopg.Connection, schema: str, table: str, column: str) -> str | None:
    row = conn.execute(
        "SELECT indexdef FROM pg_indexes WHERE schemaname = %s AND tablename = %s AND indexname = %s",
        (schema, table, f"ix_{table}_{column}"),
    ).fetchone()
    return row[0] if row else None


def test_parcels_replace_table_content_and_get_spatial_index(connection, cache):
    connection.execute("INSERT INTO dzialka (id_dzialki) VALUES ('246401_1.0001.999')")

    report = load_wfs_layer(connection, cache, SOURCE, DZIALKI)

    rows = connection.execute("SELECT id_dzialki, ST_SRID(geom), ST_IsValid(geom) FROM dzialka ORDER BY 1").fetchall()
    assert [row[0] for row in rows] == ["246401_1.9999.1", "246401_1.9999.2/1", "246401_1.9999.3"]
    assert all(srid == 2180 and valid for _, srid, valid in rows)
    assert report.saved == 3
    assert "USING gist (geom)" in _spatial_index(connection, "public", "dzialka", "geom")


def test_repeated_import_gives_the_same_rows(connection, cache):
    load_wfs_layer(connection, cache, SOURCE, BUDYNKI)
    first = connection.execute("SELECT oid, id_budynku FROM budynek ORDER BY oid").fetchall()

    report = load_wfs_layer(connection, cache, SOURCE, BUDYNKI)

    # TRUNCATE … RESTART IDENTITY: także klucze techniczne numerowane od nowa
    assert connection.execute("SELECT oid, id_budynku FROM budynek ORDER BY oid").fetchall() == first
    assert report.saved == 3


def test_addresses_are_points_with_download_time_and_lie_in_building(connection, cache):
    load_wfs_layer(connection, cache, SOURCE, BUDYNKI)
    load_wfs_layer(connection, cache, SOURCE, MIEJSCOWOSCI)

    report = load_wfs_layer(connection, cache, SOURCE, ADRESY)

    rows = connection.execute(
        "SELECT numer_porzadkowy, pobrano, GeometryType(geom), ST_SRID(geom)"
        " FROM spacerownik.adres_punkt ORDER BY numer_porzadkowy"
    ).fetchall()
    assert rows == [("1", CREATED, "POINT", 2180), ("53/55", CREATED, "POINT", 2180)]
    assert (report.saved, report.duplicates, len(report.rejected)) == (2, 1, 1)
    # Wyszukanie budynku po adresie: punkt 1 leży w budynku 1 próbki
    in_building = connection.execute(
        "SELECT count(*) FROM spacerownik.adres_punkt a JOIN budynek b ON ST_Contains(b.geom, a.geom)"
    ).fetchone()[0]
    assert in_building >= 1
    assert connection.execute("SELECT pobrano FROM spacerownik.miejscowosc").fetchall() == [(CREATED,)]
    assert _spatial_index(connection, "spacerownik", "adres_punkt", "geom") is not None


def test_plan_is_saved_with_zones_and_regulations(connection):
    report = load_plan(connection, PLAN, AxisOrder.NORTH_EAST, dane_badawcze=True)

    akt_oid, dane_badawcze = connection.execute(
        "SELECT oid, dane_badawcze FROM akt_planowania WHERE przestrzen_nazw = %s AND lokalny_id = '1POG'",
        (PRZESTRZEN_NAZW,),
    ).fetchone()
    strefy = connection.execute(
        "SELECT oznaczenie, nazwa FROM strefa_planistyczna WHERE akt_planowania_oid = %s ORDER BY oznaczenie",
        (akt_oid,),
    ).fetchall()
    regulacje = connection.execute(
        "SELECT rodzaj, oznaczenie FROM regulacja WHERE akt_planowania_oid = %s", (akt_oid,)
    ).fetchall()
    assert dane_badawcze is True
    assert strefy == [("1SK", "StrefaKomunikacyjna"), ("1SU", "StrefaUslugowa")]
    assert regulacje == [("ObszarUzupelnieniaZabudowy", "1OUZ")]
    assert report.saved == 4
    assert _spatial_index(connection, "public", "strefa_planistyczna", "geom") is not None
    assert _spatial_index(connection, "public", "regulacja", "geom") is not None


def test_plan_reimport_replaces_the_same_act_and_keeps_other_acts(connection):
    connection.execute(
        "INSERT INTO akt_planowania (przestrzen_nazw, lokalny_id, tytul, dane_badawcze)"
        " VALUES (%s, '2POG', 'Inny akt', false)",
        (PRZESTRZEN_NAZW,),
    )
    load_plan(connection, PLAN, AxisOrder.NORTH_EAST, dane_badawcze=True)

    load_plan(connection, PLAN, AxisOrder.NORTH_EAST, dane_badawcze=False)

    akty = connection.execute(
        "SELECT oid, lokalny_id, dane_badawcze FROM akt_planowania WHERE przestrzen_nazw = %s ORDER BY lokalny_id",
        (PRZESTRZEN_NAZW,),
    ).fetchall()
    assert [(lokalny_id, dane_badawcze) for _, lokalny_id, dane_badawcze in akty] == [
        ("1POG", False),
        ("2POG", False),
    ]
    # Strefy poprzedniej wersji aktu usunęła kaskada; w bazie zostały tylko strefy nowej
    oids = [oid for oid, _, _ in akty]
    count = "SELECT count(*) FROM {} WHERE akt_planowania_oid = ANY(%s)"
    assert connection.execute(count.format("strefa_planistyczna"), (oids,)).fetchone() == (2,)
    assert connection.execute(count.format("regulacja"), (oids,)).fetchone() == (1,)


def test_plan_zone_profiles_are_saved_and_replaced_with_the_act(connection):
    load_plan(connection, PLAN, AxisOrder.NORTH_EAST, dane_badawcze=True)
    # Ponowny import usuwa akt z profilami (kaskada) i zapisuje je od nowa, bez powtórzeń
    load_plan(connection, PLAN, AxisOrder.NORTH_EAST, dane_badawcze=True)

    profiles = connection.execute(
        "SELECT p.strefa_lokalny_id, p.rodzaj, p.kod, p.nazwa FROM spacerownik.strefa_profil p"
        " JOIN akt_planowania a ON a.oid = p.akt_planowania_oid"
        " WHERE a.przestrzen_nazw = %s AND a.lokalny_id = '1POG'"
        " ORDER BY p.strefa_lokalny_id, p.rodzaj DESC, p.kod",
        (PRZESTRZEN_NAZW,),
    ).fetchall()
    assert profiles == [
        ("1POG-1SK", "podstawowy", "KPT-MPZP-KDG", "teren drogi głównej"),
        ("1POG-1SU", "podstawowy", "KPT-MPZP-U", "teren zabudowy usługowej"),
        ("1POG-1SU", "podstawowy", "KPT-MPZP-UHD", "teren usług handlu detalicznego"),
        ("1POG-1SU", "dodatkowy", "KPT-MPZP-ZP", "teren zieleni urządzonej"),
    ]


CITYGML = DATA / "citygml_lod1.gml"


def test_citygml_buildings_replace_table_with_heights_and_spatial_index(connection):
    connection.execute("INSERT INTO spacerownik.budynek_lod1 (id_lod1, wysokosc_m) VALUES ('ID-STARY', 3)")

    report = load_citygml(connection, CITYGML, AxisOrder.EAST_NORTH)

    rows = connection.execute(
        "SELECT id_lod1, wysokosc_m, rok, ST_SRID(geom), ST_IsValid(geom), ST_Area(geom)"
        " FROM spacerownik.budynek_lod1 ORDER BY id_lod1"
    ).fetchall()
    assert report.saved == 4
    assert [(row[0][-1], float(row[1])) for row in rows] == [("A", 6.5), ("B", 3.2), ("C", 9.75), ("D", 12.4)]
    assert all(rok == 2024 and srid == 2180 and valid for _, _, rok, srid, valid, _ in rows)
    assert [row[5] for row in rows] == pytest.approx([100.0, 36.0, 100.0, 800.0])
    assert "USING gist (geom)" in _spatial_index(connection, "spacerownik", "budynek_lod1", "geom")


def test_citygml_building_a_covers_egib_building_of_samples(connection, cache):
    load_wfs_layer(connection, cache, SOURCE, BUDYNKI)
    load_citygml(connection, CITYGML, AxisOrder.EAST_NORTH)

    covered = connection.execute(
        "SELECT b.id_budynku FROM public.budynek b JOIN spacerownik.budynek_lod1 l ON ST_Equals(b.geom, l.geom)"
    ).fetchall()

    assert covered == [("246401_1.9999.1_BUD",)]
