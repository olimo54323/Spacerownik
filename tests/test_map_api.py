"""Testy endpointów mapy bez bazy: pula połączeń jest atrapą, a funkcje zapytań są podmieniane."""

from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

from spacerownik.api import map as map_api
from spacerownik.api.app import app, get_pool
from spacerownik.queries.buildings import Building
from spacerownik.queries.compliance import (
    ComplianceStatus,
    Indicator,
    Parameter,
    ParcelCompliance,
    ZoneCompliance,
)
from spacerownik.queries.dictionaries import Dictionary, DictionaryEntry
from spacerownik.queries.envelope import EnvelopePart
from spacerownik.queries.filters import AddressFilter, BuildingFilter, ParcelFilter, PlanFilter, PlanObject
from spacerownik.queries.parcels import Parcel, ParcelBuilding, ParcelDetails, ParcelRegulation, ZonePart
from spacerownik.queries.plan import Regulation, Zone
from spacerownik.queries.search import SearchResult
from spacerownik.queries.status import DataStatus

CONNECTION = object()
SQUARE = {"type": "MultiPolygon", "coordinates": [[[[19.1, 50.8], [19.2, 50.8], [19.2, 50.9], [19.1, 50.8]]]]}
PARCEL = Parcel("246401_1.9999.1", "1", "9999", "9999", "246401_1", "Częstochowa", None, 400.0, SQUARE)
BUILDING = Building("246401_1.9999.1_BUD", "110", None, None, None, 100.0, ["Testowa 1"], SQUARE)


class FakePool:
    @contextmanager
    def connection(self, timeout=None):
        yield CONNECTION


class UnavailablePool:
    def connection(self, timeout=None):
        raise PoolTimeout("brak połączenia z bazą")


class BrokenPool:
    def connection(self, timeout=None):
        raise psycopg.OperationalError("server closed the connection unexpectedly")


@pytest.fixture
def client():
    def make(pool=None):
        app.dependency_overrides[get_pool] = lambda: pool or FakePool()
        return TestClient(app)

    yield make
    app.dependency_overrides.clear()


@pytest.fixture
def calls(monkeypatch):
    """Podmienia funkcje zapytań; zapisuje argumenty i zwraca wartość ustawioną w `calls.result`."""

    class Calls(list):
        result = None

    recorded = Calls()

    def fake(name):
        def query(conn, *args):
            assert conn is CONNECTION
            recorded.append((name, *args))
            return recorded.result

        return query

    monkeypatch.setattr(map_api.search, "search", fake("search"))
    monkeypatch.setattr(map_api.search, "search_kind", fake("search_kind"))
    monkeypatch.setattr(map_api.plan, "zone", fake("zone"))
    monkeypatch.setattr(map_api.plan, "regulation", fake("regulation"))
    for name in ("addresses", "parcels", "buildings", "plan_objects"):
        monkeypatch.setattr(map_api.filters, name, fake(name))
    monkeypatch.setattr(map_api.dictionaries, "entries", fake("entries"))
    monkeypatch.setattr(map_api.parcels, "parcel_at", fake("parcel_at"))
    monkeypatch.setattr(map_api.parcels, "parcel_details", fake("parcel_details"))
    monkeypatch.setattr(map_api.buildings, "building_at", fake("building_at"))
    monkeypatch.setattr(map_api.buildings, "building", fake("building"))
    monkeypatch.setattr(map_api.status, "data_status", fake("data_status"))
    monkeypatch.setattr(map_api.compliance, "parcel_compliance", fake("parcel_compliance"))
    monkeypatch.setattr(map_api.envelope, "parcel_envelope", fake("parcel_envelope"))
    return recorded


def test_search_passes_query_and_limit(client, calls):
    calls.result = [SearchResult("adres", "Testowa 1, Częstochowa", "0a1b", 19.1, 50.8, "246401_1.9999.1", "B1")]

    response = client().get("/api/search", params={"q": "testowa 1", "limit": 5})

    assert response.status_code == 200
    assert response.json() == [
        {
            "kind": "adres",
            "label": "Testowa 1, Częstochowa",
            "id": "0a1b",
            "lon": 19.1,
            "lat": 50.8,
            "id_dzialki": "246401_1.9999.1",
            "id_budynku": "B1",
            "symbol": None,
        }
    ]
    assert calls == [("search", "testowa 1", 5)]


@pytest.mark.parametrize("limit", [0, 51])
def test_search_limit_out_of_range_is_rejected(client, calls, limit):
    assert client().get("/api/search", params={"q": "testowa", "limit": limit}).status_code == 422
    assert calls == []


def test_parcel_at_returns_parcel_with_geojson(client, calls):
    calls.result = PARCEL

    response = client().get("/api/parcels/at", params={"lon": 19.15, "lat": 50.81})

    assert response.status_code == 200
    assert response.json()["id_dzialki"] == "246401_1.9999.1"
    assert response.json()["geometry"] == SQUARE
    assert calls == [("parcel_at", 19.15, 50.81)]


def test_point_without_parcel_or_building_is_404(client, calls):
    for path in ("/api/parcels/at", "/api/buildings/at"):
        response = client().get(path, params={"lon": 19.15, "lat": 50.81})
        assert response.status_code == 404
        assert response.json()["detail"].endswith("w tym punkcie.")


@pytest.mark.parametrize("params", [{"lon": 181, "lat": 50}, {"lon": 19, "lat": -91}, {"lon": "x", "lat": 50}])
def test_invalid_coordinates_are_rejected(client, calls, params):
    assert client().get("/api/parcels/at", params=params).status_code == 422
    assert calls == []


def test_parcel_details_serialize_zones_with_decimal_parameters(client, calls):
    zone = ZonePart(
        "1SU", "SU", "StrefaUslugowa", 200.0, 0.5, Decimal("1.5"), None, Decimal("24.00"), None, "Plan", True
    )
    regulation = ParcelRegulation("ObszarUzupelnieniaZabudowy", "1OUZ", None, 100.0, True)
    building = ParcelBuilding("246401_1.9999.1_BUD", "110", None, 100.0)
    calls.result = ParcelDetails(PARCEL, [building], [zone], [regulation])

    response = client().get("/api/parcel", params={"id": "246401_1.9999.1"})

    body = response.json()
    assert response.status_code == 200
    assert body["parcel"]["id_dzialki"] == "246401_1.9999.1"
    assert body["buildings"][0]["id_budynku"] == "246401_1.9999.1_BUD"
    assert body["zones"][0]["maks_wysokosc_zabudowy"] == 24.0
    assert body["zones"][0]["maks_nadziemna_intensywnosc_zabudowy"] == 1.5
    assert body["zones"][0]["dane_badawcze"] is True
    assert body["regulations"][0]["oznaczenie"] == "1OUZ"
    # Ukośnik w identyfikatorze działki przechodzi w parametrze zapytania
    assert calls == [("parcel_details", "246401_1.9999.1")]


def test_unknown_parcel_and_building_are_404(client, calls):
    assert client().get("/api/parcel", params={"id": "246401_1.9999.999"}).json() == {
        "detail": "Brak działki 246401_1.9999.999."
    }
    assert client().get("/api/building", params={"id": "X"}).status_code == 404


def test_building_at_returns_addresses(client, calls):
    calls.result = BUILDING

    body = client().get("/api/buildings/at", params={"lon": 19.15, "lat": 50.81}).json()

    assert body["id_budynku"] == "246401_1.9999.1_BUD"
    assert body["adresy"] == ["Testowa 1"]
    # Bez przeliczonej wysokości pola są puste
    assert (body["wysokosc_m"], body["zrodlo_wysokosci"]) == (None, None)


def test_data_status_reports_empty_database(client, calls):
    calls.result = DataStatus(0, 0, 0, 0, 0, 0, 0, None, None)

    body = client().get("/api/data/status").json()

    assert body["empty"] is True
    assert body["adresy_pobrano"] is None
    assert (body["budynki_lod1"], body["wysokosci_lod1"], body["wysokosci_domyslne"]) == (0, 0, 0)


def test_data_status_with_data(client, calls):
    calls.result = DataStatus(3, 3, 2, 1, 1, 2, 1, datetime(2026, 11, 20, 8, 30, tzinfo=UTC), True)

    body = client().get("/api/data/status").json()

    assert body["empty"] is False
    assert body["dzialki"] == 3
    assert body["plan_dane_badawcze"] is True
    assert body["adresy_pobrano"].startswith("2026-11-20T08:30:00")


@pytest.mark.parametrize("pool", [UnavailablePool(), BrokenPool()])
def test_unavailable_database_is_503(client, calls, pool):
    response = client(pool).get("/api/search", params={"q": "testowa"})

    assert response.status_code == 503
    assert response.json() == {"detail": "Baza danych nie odpowiada."}


def test_openapi_describes_map_endpoints(client):
    paths = client().get("/openapi.json").json()["paths"]

    for path in ("/api/search", "/api/parcels/at", "/api/parcel", "/api/buildings/at", "/api/building", "/api/zone"):
        assert "get" in paths[path]
    assert "get" in paths["/api/parcel/compliance"]
    assert "/api/data/status" in paths


def test_search_with_kind_uses_tab_search(client, calls):
    calls.result = [SearchResult("strefa", "Strefa 1SU", "1POG-1SU", 19.1, 50.8, symbol="SU")]

    response = client().get("/api/search", params={"q": "1su", "kind": "pog"})

    assert response.status_code == 200
    assert response.json()[0]["symbol"] == "SU"
    assert calls == [("search_kind", map_api.search.SearchKind.POG, "1su", 10)]


def test_search_with_unknown_kind_is_rejected(client, calls):
    assert client().get("/api/search", params={"q": "1su", "kind": "drogi"}).status_code == 422
    assert calls == []


def test_zone_and_regulation_by_local_identifier(client, calls):
    calls.result = Zone(
        lokalny_id="1POG-1SU",
        oznaczenie="1SU",
        symbol="SU",
        nazwa="StrefaUslugowa",
        nazwa_alternatywna=None,
        maks_nadziemna_intensywnosc_zabudowy=None,
        maks_udzial_powierzchni_zabudowy=Decimal("70.0"),
        maks_wysokosc_zabudowy=Decimal("24.00"),
        min_udzial_powierzchni_biologicznie_czynnej=Decimal("30.0"),
        status=None,
        obowiazuje_od=None,
        pole_m2=800.0,
        akt_tytul="Plan",
        dane_badawcze=True,
        geometry=SQUARE,
    )
    zone = client().get("/api/zone", params={"id": "1POG-1SU"}).json()
    calls.result = Regulation(
        "1POG-1OUZ", "ObszarUzupelnieniaZabudowy", "1OUZ", "OUZ", None, None, None, 1000.0, "Plan", True, SQUARE
    )
    regulation = client().get("/api/regulation", params={"id": "1POG-1OUZ"}).json()

    assert (zone["oznaczenie"], zone["maks_wysokosc_zabudowy"], zone["dane_badawcze"]) == ("1SU", 24.0, True)
    assert zone["geometry"] == SQUARE
    assert (regulation["oznaczenie"], regulation["pole_m2"]) == ("1OUZ", 1000.0)
    assert calls == [("zone", "1POG-1SU"), ("regulation", "1POG-1OUZ")]


def test_unknown_zone_and_regulation_are_404(client, calls):
    assert client().get("/api/zone", params={"id": "X"}).json() == {"detail": "Brak strefy X."}
    assert client().get("/api/regulation", params={"id": "X"}).json() == {"detail": "Brak regulacji X."}


# --- wyszukiwanie szczegółowe i listy wartości ---


def test_detail_search_passes_filled_fields_as_filter(client, calls):
    calls.result = [SearchResult("dzialka", "Działka 58/4", "246401_1.0095.58/4", 19.1, 50.8, "246401_1.0095.58/4")]

    response = client().get("/api/search/dzialka", params={"jednostka": "246401_1", "obreb": "0095", "numer": "58"})

    assert response.status_code == 200
    assert response.json()[0]["id"] == "246401_1.0095.58/4"
    assert calls == [("parcels", ParcelFilter(jednostka="246401_1", obreb="0095", numer="58"), 50)]


def test_detail_search_of_plan_with_ranges_and_regulations(client, calls):
    calls.result = []

    client().get("/api/search/pog", params={"symbol": "SU", "wysokosc_od": 12, "wysokosc_do": 24, "limit": 5})
    client().get("/api/search/pog", params={"obiekt": "regulacja", "rodzaj": "ObszarUzupelnieniaZabudowy"})

    assert calls == [
        ("plan_objects", PlanFilter(symbol="SU", wysokosc_od=12.0, wysokosc_do=24.0), 5),
        ("plan_objects", PlanFilter(obiekt=PlanObject.REGULACJA, rodzaj="ObszarUzupelnieniaZabudowy"), 50),
    ]


@pytest.mark.parametrize(
    ("path", "params"),
    [
        # Literówka w nazwie pola nie może po cichu pominąć warunku
        ("/api/search/adres", {"ulca": "Testowa"}),
        ("/api/search/pog", {"zabudowa_do": 120}),
        ("/api/search/pog", {"wysokosc_od": -1}),
        ("/api/search/pog", {"obiekt": "droga"}),
        ("/api/search/budynek", {"limit": 51}),
    ],
)
def test_detail_search_rejects_unknown_fields_and_values_out_of_range(client, calls, path, params):
    assert client().get(path, params=params).status_code == 422
    assert calls == []


def test_address_and_building_detail_search(client, calls):
    calls.result = []

    client().get("/api/search/adres", params={"miejscowosc": "0930868", "ulica": "Testowa"})
    client().get("/api/search/budynek", params={"ulica": "Testowa", "numer_adresu": "1"})

    assert calls == [
        ("addresses", AddressFilter(miejscowosc="0930868", ulica="Testowa"), 50),
        ("buildings", BuildingFilter(ulica="Testowa", numer_adresu="1"), 50),
    ]


def test_building_kind_filter_and_dictionary_of_kinds(client, calls):
    calls.result = []

    client().get("/api/search/budynek", params={"rodzaj": "m"})
    client().get("/api/dictionary/rodzaje_budynkow")

    assert calls == [
        ("buildings", BuildingFilter(rodzaj="m"), 50),
        ("entries", Dictionary.RODZAJE_BUDYNKOW, None),
    ]
    # Nazwa rodzaju ze słownika KŚT w panelu budynku i na liście budynków działki
    assert "rodzaj_nazwa" in map_api.BuildingResponse.model_fields
    assert "rodzaj_nazwa" in map_api.ParcelBuildingResponse.model_fields


def test_dictionary_with_parent(client, calls):
    calls.result = [DictionaryEntry("0095", "0095 Śródmieście", 1234)]

    response = client().get("/api/dictionary/obreby", params={"parent": "246401_1"})

    assert response.json() == [{"value": "0095", "label": "0095 Śródmieście", "count": 1234}]
    assert calls == [("entries", Dictionary.OBREBY, "246401_1")]
    assert client().get("/api/dictionary/drogi").status_code == 422


# --- kafelki wektorowe ---


def test_tile_is_returned_as_mvt_with_cache_header(client, calls, monkeypatch):
    def fake_tile(conn, layer, z, x, y):
        calls.append(("tile", layer, z, x, y))
        return b"\x1a\x07dzialki"

    monkeypatch.setattr(map_api.tiles, "tile", fake_tile)

    response = client().get("/api/tiles/dzialki/16/36250/21974.pbf")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/vnd.mapbox-vector-tile"
    assert response.headers["cache-control"] == "public, max-age=3600"
    assert response.content == b"\x1a\x07dzialki"
    assert calls == [("tile", map_api.tiles.TileLayer.DZIALKI, 16, 36250, 21974)]


def test_empty_tile_is_204(client, monkeypatch):
    monkeypatch.setattr(map_api.tiles, "tile", lambda conn, layer, z, x, y: b"")

    response = client().get("/api/tiles/strefy/10/566/343.pbf")

    assert response.status_code == 204
    assert response.content == b""


@pytest.mark.parametrize(
    "path",
    [
        "/api/tiles/drogi/16/36250/21974.pbf",  # nieznana warstwa
        "/api/tiles/dzialki/23/0/0.pbf",  # poziom powyżej 22
        "/api/tiles/dzialki/1/2/0.pbf",  # na poziomie 1 są kolumny 0 i 1
        "/api/tiles/dzialki/1/0/-1.pbf",
    ],
)
def test_invalid_tile_is_rejected(client, monkeypatch, path):
    monkeypatch.setattr(map_api.tiles, "tile", lambda *args: pytest.fail("Kafelek nie powinien być generowany."))

    assert client().get(path).status_code == 422


def test_building_and_parcel_buildings_serialize_height_as_number(client, calls):
    calls.result = Building("246401_1.9999.1_BUD", "m", 2, None, None, 100.0, [], SQUARE, Decimal("6.50"), "lod1")
    building = client().get("/api/building", params={"id": "246401_1.9999.1_BUD"}).json()
    calls.result = ParcelDetails(
        PARCEL, [ParcelBuilding("246401_1.9999.1_BUD", "m", 2, 100.0, Decimal("4.85"), "domyslna")], [], []
    )
    parcel = client().get("/api/parcel", params={"id": "246401_1.9999.1"}).json()

    assert (building["wysokosc_m"], building["zrodlo_wysokosci"]) == (6.5, "lod1")
    assert (parcel["buildings"][0]["wysokosc_m"], parcel["buildings"][0]["zrodlo_wysokosci"]) == (4.85, "domyslna")


def test_data_status_reports_lod1_and_heights(client, calls):
    calls.result = DataStatus(3, 3, 2, 1, 1, 2, 1, None, True, budynki_lod1=4, wysokosci_lod1=2, wysokosci_domyslne=1)

    body = client().get("/api/data/status").json()

    assert (body["budynki_lod1"], body["wysokosci_lod1"], body["wysokosci_domyslne"]) == (4, 2, 1)


def test_data_status_reports_road_network_without_affecting_empty(client, calls):
    calls.result = DataStatus(0, 0, 0, 0, 0, 0, 0, None, None, drogi_krawedzie=15076, drogi_zakazy=390)

    body = client().get("/api/data/status").json()

    assert (body["drogi_krawedzie"], body["drogi_zakazy"]) == (15076, 390)
    # Same drogi nie zmieniają oceny pustej bazy (zasilenie WFS nadal potrzebne)
    assert body["empty"] is True


def _compliance_parts() -> list[ZoneCompliance]:
    height = Indicator(Parameter.WYSOKOSC, 10.0, 5.2, ComplianceStatus.ZGODNY)
    coverage = Indicator(Parameter.UDZIAL_ZABUDOWY, 30.0, 31.5, ComplianceStatus.PRZEKROCZONY)
    intensity = Indicator(Parameter.INTENSYWNOSC, None, 0.59, ComplianceStatus.BRAK_LIMITU, szacowana=True)
    pbc = Indicator(Parameter.POWIERZCHNIA_BIOLOGICZNIE_CZYNNA, 30.0, None, ComplianceStatus.NIE_OCENIANY)
    return [
        ZoneCompliance("345SJ", "SJ", "1POG-345SJ", 553.5, 1, True, [height, coverage, intensity, pbc]),
        ZoneCompliance("12SN", "SN", "1POG-12SN", 20.0, 0, True, []),
    ]


def test_parcel_compliance_serializes_indicators_of_each_zone_part(client, calls):
    calls.result = ParcelCompliance("246401_1.0095.58/4", _compliance_parts())

    response = client().get("/api/parcel/compliance", params={"id": "246401_1.0095.58/4"})

    body = response.json()
    assert response.status_code == 200
    # Ukośnik w identyfikatorze działki przechodzi w parametrze zapytania
    assert calls == [("parcel_compliance", "246401_1.0095.58/4")]
    assert (body["id_dzialki"], body["wysokosc_kondygnacji_m"]) == ("246401_1.0095.58/4", 3.0)
    first, second = body["strefy"]
    assert (first["oznaczenie"], first["lokalny_id"], first["budynki"], first["dane_badawcze"]) == (
        "345SJ",
        "1POG-345SJ",
        1,
        True,
    )
    assert first["wskazniki"] == [
        {"parametr": "maks_wysokosc_zabudowy", "limit": 10.0, "wartosc": 5.2, "status": "zgodny", "szacowana": False},
        {
            "parametr": "maks_udzial_powierzchni_zabudowy",
            "limit": 30.0,
            "wartosc": 31.5,
            "status": "przekroczony",
            "szacowana": False,
        },
        {
            "parametr": "maks_nadziemna_intensywnosc_zabudowy",
            "limit": None,
            "wartosc": 0.59,
            "status": "brak_limitu",
            "szacowana": True,
        },
        {
            "parametr": "min_udzial_powierzchni_biologicznie_czynnej",
            "limit": 30.0,
            "wartosc": None,
            "status": "nie_oceniany",
            "szacowana": False,
        },
    ]
    assert (second["symbol"], second["wskazniki"]) == ("SN", [])


def test_parcel_compliance_of_unknown_parcel_is_404(client, calls):
    response = client().get("/api/parcel/compliance", params={"id": "246401_1.9999.999"})

    assert response.status_code == 404
    assert response.json() == {"detail": "Brak działki 246401_1.9999.999."}


def test_parcel_outside_plan_has_empty_zone_list(client, calls):
    calls.result = ParcelCompliance("246401_1.9999.3", [])

    body = client().get("/api/parcel/compliance", params={"id": "246401_1.9999.3"}).json()

    assert body == {"id_dzialki": "246401_1.9999.3", "strefy": [], "wysokosc_kondygnacji_m": 3.0}


def test_parcel_envelope_is_feature_collection_of_zone_parts(client, calls):
    calls.result = [
        EnvelopePart("345SJ", "SJ", "1POG-345SJ", True, 553.5, 10.0, 166.05, 332.1, 166.05, SQUARE),
        EnvelopePart("12SN", "SN", "1POG-12SN", True, 20.0, None, None, None, 6.0, SQUARE),
    ]

    response = client().get("/api/parcel/envelope", params={"id": "246401_1.0095.58/4"})

    body = response.json()
    assert response.status_code == 200
    assert calls == [("parcel_envelope", "246401_1.0095.58/4")]
    assert (body["type"], body["id_dzialki"]) == ("FeatureCollection", "246401_1.0095.58/4")
    first, second = body["features"]
    assert (first["type"], first["geometry"]) == ("Feature", SQUARE)
    assert first["properties"] == {
        "oznaczenie": "345SJ",
        "symbol": "SJ",
        "lokalny_id": "1POG-345SJ",
        "dane_badawcze": True,
        "pole_m2": 553.5,
        "wysokosc_m": 10.0,
        "maks_pole_zabudowy_m2": 166.05,
        "maks_powierzchnia_kondygnacji_m2": 332.1,
        "min_pole_biologicznie_czynne_m2": 166.05,
    }
    # Strefa bez limitu wysokości: część zwracana, ale bez wysokości bryły
    assert (second["properties"]["wysokosc_m"], second["properties"]["maks_pole_zabudowy_m2"]) == (None, None)


def test_parcel_envelope_of_unknown_parcel_is_404(client, calls):
    response = client().get("/api/parcel/envelope", params={"id": "246401_1.9999.999"})

    assert response.status_code == 404
    assert response.json() == {"detail": "Brak działki 246401_1.9999.999."}


def test_parcel_outside_plan_has_empty_envelope(client, calls):
    calls.result = []

    body = client().get("/api/parcel/envelope", params={"id": "246401_1.9999.3"}).json()

    assert body == {"type": "FeatureCollection", "id_dzialki": "246401_1.9999.3", "features": []}
