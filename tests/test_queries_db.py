"""Testy zapytań aplikacji (wyszukiwanie, działki, budynki, stan danych) na próbkach w PostGIS; bez trwałych zmian.

Próbki w EPSG:2180: działka 1 to kwadrat wschód 508000–508020, północ 330000–330020 z budynkiem 1 w środku,
a w budynku leży adres "Testowa 1". Adres "Testowa 53/55" stoi na granicy działki 2/1, ok. 12 m od budynku 2.
"""

from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from spacerownik.config import get_settings
from spacerownik.db.bulk import replace_table
from spacerownik.db.tables import ADRES_PUNKT, BUDYNEK, DZIALKA, MIEJSCOWOSC
from spacerownik.importers.crs import AxisOrder
from spacerownik.importers.gml_features import read_features
from spacerownik.importers.layers import map_layer
from spacerownik.importers.report import ImportReport
from spacerownik.importers.sources import WfsLayer, WfsTarget
from spacerownik.queries.buildings import building, building_at, building_for_address
from spacerownik.queries.parcels import parcel_at, parcel_details
from spacerownik.queries.search import search
from spacerownik.queries.status import data_status
from spacerownik.queries.tiles import TileLayer, tile, tile_for

pytestmark = pytest.mark.db

DATA = Path(__file__).parent / "data"
POBRANO = datetime(2026, 11, 20, 8, 30, tzinfo=UTC)
ADRES_1 = "0a1b2c3d-0000-4000-8000-000000000001"
ADRES_53_55 = "0a1b2c3d-0000-4000-8000-000000000002"

LAYERS = [
    (DZIALKA, "wfs_dzialki.gml", WfsLayer(name="d", type_name="g:dzialki", target=WfsTarget.DZIALKA, sort_by="x")),
    (BUDYNEK, "wfs_budynki.gml", WfsLayer(name="b", type_name="g:budynki", target=WfsTarget.BUDYNEK, sort_by="x")),
    (
        ADRES_PUNKT,
        "wfs_punkty_adresowe.gml",
        WfsLayer(name="a", type_name="g:punkty_adresowe", target=WfsTarget.ADRES_PUNKT, sort_by="x"),
    ),
    (
        MIEJSCOWOSC,
        "wfs_miejscowosci.gml",
        WfsLayer(name="m", type_name="g:miejscowosci", target=WfsTarget.MIEJSCOWOSC, sort_by="x"),
    ),
]


@pytest.fixture
def conn(database):
    """Próbki w tabelach w otwartej transakcji wycofywanej po teście (dane zaimportowane lokalnie zostają).

    Strefa 1SU obejmuje zachodnią połowę działki 1 (200 m²), a regulacja 1OUZ – pas 5 m przy północnej granicy.
    """
    with psycopg.connect(get_settings().conninfo) as connection:
        # Trwająca transakcja: replace_table działa w punkcie zapisu, więc rollback cofa też TRUNCATE
        connection.execute("SELECT 1")
        for table, file_name, layer in LAYERS:
            rows = map_layer(read_features(DATA / file_name), layer, AxisOrder.NORTH_EAST, ImportReport())
            constants = {"pobrano": POBRANO} if "pobrano" in table.columns else None
            replace_table(connection, table, rows, constants)
        connection.execute("TRUNCATE public.akt_planowania CASCADE")
        akt_oid = connection.execute(
            "INSERT INTO public.akt_planowania (przestrzen_nazw, lokalny_id, tytul, dane_badawcze)"
            " VALUES ('PL.ZIPPZP.0000/246401-POG', '1POG', 'Plan testowy', true) RETURNING oid"
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO public.strefa_planistyczna (akt_planowania_oid, oznaczenie, lokalny_id, symbol, nazwa,"
            " maks_wysokosc_zabudowy, geom)"
            " VALUES (%s, '1SU', '1POG-1SU', 'SU', 'StrefaUslugowa', 24.0,"
            " ST_Multi(ST_MakeEnvelope(507990, 329990, 508010, 330030, 2180)))",
            (akt_oid,),
        )
        connection.execute(
            "INSERT INTO public.regulacja (akt_planowania_oid, rodzaj, oznaczenie, lokalny_id, symbol, geom)"
            " VALUES (%s, 'ObszarUzupelnieniaZabudowy', '1OUZ', '1POG-1OUZ', 'OUZ',"
            " ST_Multi(ST_MakeEnvelope(507990, 330015, 508030, 330040, 2180)))",
            (akt_oid,),
        )
        yield connection
        connection.rollback()


def _lonlat(conn: psycopg.Connection, east: float, north: float) -> tuple[float, float]:
    """Współrzędne WGS 84 punktu podanego w EPSG:2180 (jak kliknięcie na mapie)."""
    return conn.execute(
        "SELECT ST_X(p), ST_Y(p) FROM ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 2180), 4326) AS p",
        (east, north),
    ).fetchone()


def test_address_search_ignores_case_and_polish_characters(conn):
    results = search(conn, "TESTOWA 53/55")

    assert results[0].kind == "adres"
    assert results[0].label == "Testowa 53/55, Częstochowa"
    assert results[0].id == ADRES_53_55
    assert results[0].id_budynku == "246401_1.9999.2_BUD"


def test_address_search_puts_exact_house_number_first(conn):
    results = search(conn, "testowa 1")

    assert [result.label for result in results] == ["Testowa 1, Częstochowa", "Testowa 53/55, Częstochowa"]
    assert results[0].id_dzialki == "246401_1.9999.1"
    assert results[0].id_budynku == "246401_1.9999.1_BUD"
    assert 18 < results[0].lon < 20 and 50 < results[0].lat < 51


def test_parcel_search_by_identifier_prefix_and_by_number(conn):
    by_prefix = search(conn, "246401_1.9999.2")
    by_number = search(conn, "9999 2/1")

    assert [result.id for result in by_prefix] == ["246401_1.9999.2/1"]
    assert by_prefix[0].label == "Działka 2/1, obręb 9999 (246401_1.9999.2/1)"
    assert [result.id for result in by_number] == ["246401_1.9999.2/1"]


def test_unknown_and_too_short_queries_return_nothing(conn):
    assert search(conn, "nieistniejaca ulica 7") == []
    assert search(conn, "t") == []


def test_parcel_at_point_and_outside_parcels(conn):
    inside = parcel_at(conn, *_lonlat(conn, 508015, 330005))
    outside = parcel_at(conn, *_lonlat(conn, 508100, 330100))

    assert inside.id_dzialki == "246401_1.9999.1"
    assert inside.pole_m2 == pytest.approx(400.0)
    assert inside.geometry["type"] == "MultiPolygon"
    assert outside is None


def test_parcel_details_with_building_zone_part_and_regulation(conn):
    details = parcel_details(conn, "246401_1.9999.1")

    assert [b.id_budynku for b in details.buildings] == ["246401_1.9999.1_BUD"]
    assert details.buildings[0].pole_m2 == pytest.approx(100.0)
    [zone] = details.zones
    assert (zone.oznaczenie, zone.symbol, zone.nazwa) == ("1SU", "SU", "StrefaUslugowa")
    assert zone.pole_m2 == pytest.approx(200.0)
    assert zone.udzial == pytest.approx(0.5)
    assert float(zone.maks_wysokosc_zabudowy) == 24.0
    assert zone.dane_badawcze is True
    [regulation] = details.regulations
    assert regulation.oznaczenie == "1OUZ"
    assert regulation.pole_m2 == pytest.approx(100.0)  # pas 5 m × 20 m


def test_unknown_parcel_has_no_details(conn):
    assert parcel_details(conn, "246401_1.9999.999") is None


def test_building_at_point_lists_its_addresses(conn):
    found = building_at(conn, *_lonlat(conn, 508010, 330010))

    assert found.id_budynku == "246401_1.9999.1_BUD"
    assert found.adresy == ["Testowa 1"]
    assert building(conn, "246401_1.9999.2_BUD").adresy == []
    assert building_at(conn, *_lonlat(conn, 508100, 330100)) is None


def test_building_for_address_inside_outline_and_nearest(conn):
    assert building_for_address(conn, ADRES_1) == "246401_1.9999.1_BUD"
    # Punkt poza obrysami: najbliższa część budynku 2 jest ok. 12 m dalej
    assert building_for_address(conn, ADRES_53_55) == "246401_1.9999.2_BUD"


def test_data_status_counts_objects(conn):
    status = data_status(conn)

    assert (status.dzialki, status.budynki, status.adresy, status.miejscowosci) == (3, 3, 2, 1)
    assert (status.akty, status.strefy, status.regulacje) == (1, 1, 1)
    assert status.adresy_pobrano == POBRANO
    assert status.plan_dane_badawcze is True
    assert not status.empty


# --- kafelki wektorowe (próbki jak wyżej) ---


def _tile_with(conn: psycopg.Connection, layer: TileLayer, east: float, north: float, z: int) -> bytes:
    """Kafelek warstwy zawierający punkt podany w EPSG:2180."""
    return tile(conn, layer, z, *tile_for(*_lonlat(conn, east, north), z))


def test_parcel_and_building_tiles_contain_identifiers(conn):
    # Nazwy warstw i wartości tekstowe atrybutów leżą w MVT jako zwykłe napisy UTF-8
    parcels_tile = _tile_with(conn, TileLayer.DZIALKI, 508010, 330010, 16)
    buildings_tile = _tile_with(conn, TileLayer.BUDYNKI, 508010, 330010, 16)

    assert b"dzialki" in parcels_tile and b"246401_1.9999.1" in parcels_tile
    assert b"budynki" in buildings_tile and b"246401_1.9999.1_BUD" in buildings_tile


def test_zone_tile_contains_zone_with_research_flag(conn):
    zones_tile = _tile_with(conn, TileLayer.STREFY, 508010, 330010, 12)

    assert b"strefy" in zones_tile and b"1SU" in zones_tile
    assert b"dane_badawcze" in zones_tile


def test_tile_without_objects_and_below_minimum_zoom_is_empty(conn):
    # Kafelek ok. 10 km od próbek (daleko od Polski przeliczenie koperty do PL-1992 nie miałoby sensu)
    assert _tile_with(conn, TileLayer.DZIALKI, 518000, 340000, 16) == b""
    assert _tile_with(conn, TileLayer.DZIALKI, 508010, 330010, 13) == b""
