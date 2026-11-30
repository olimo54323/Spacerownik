"""Testy zapytań aplikacji (wyszukiwanie, działki, budynki, stan danych) na próbkach w PostGIS; bez trwałych zmian.

Próbki w EPSG:2180: działka 1 to kwadrat wschód 508000–508020, północ 330000–330020 z budynkiem 1 w środku,
a w budynku leży adres "Testowa 1". Adres "Testowa 53/55" stoi na granicy działki 2/1, ok. 12 m od budynku 2.
"""

from datetime import UTC, datetime
from decimal import Decimal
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
from spacerownik.queries import filters
from spacerownik.queries.buildings import building, building_at, building_for_address
from spacerownik.queries.compliance import ComplianceStatus, Parameter, parcel_compliance
from spacerownik.queries.dictionaries import Dictionary, entries
from spacerownik.queries.envelope import parcel_envelope
from spacerownik.queries.filters import AddressFilter, BuildingFilter, ParcelFilter, PlanFilter, PlanObject
from spacerownik.queries.parcels import parcel_at, parcel_details
from spacerownik.queries.plan import regulation, zone
from spacerownik.queries.search import SearchKind, search, search_kind
from spacerownik.queries.status import data_status
from spacerownik.queries.tiles import LAYERS as TILE_LAYERS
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
            "INSERT INTO spacerownik.strefa_profil (akt_planowania_oid, strefa_lokalny_id, rodzaj, kod, nazwa)"
            " VALUES (%(akt)s, '1POG-1SU', 'podstawowy', 'KPT-MPZP-U', 'teren usług'),"
            " (%(akt)s, '1POG-1SU', 'dodatkowy', 'KPT-MPZP-ZP', 'teren zieleni urządzonej')",
            {"akt": akt_oid},
        )
        connection.execute(
            "INSERT INTO public.regulacja (akt_planowania_oid, rodzaj, oznaczenie, lokalny_id, symbol, geom)"
            " VALUES (%s, 'ObszarUzupelnieniaZabudowy', '1OUZ', '1POG-1OUZ', 'OUZ',"
            " ST_Multi(ST_MakeEnvelope(507990, 330015, 508030, 330040, 2180)))",
            (akt_oid,),
        )
        # Budynek 1 ma wysokość z bryły LoD1, budynek 2 – domyślną, a budynek 3 – żadnej (nieprzeliczona)
        connection.execute("TRUNCATE spacerownik.budynek_lod1, spacerownik.budynek_wysokosc")
        connection.execute(
            "INSERT INTO spacerownik.budynek_lod1 (id_lod1, wysokosc_m, geom)"
            " VALUES ('LOD1-A', 6.50, ST_Multi(ST_MakeEnvelope(508005, 330005, 508015, 330015, 2180)))"
        )
        connection.execute(
            "INSERT INTO spacerownik.budynek_wysokosc (id_budynku, wysokosc_m, zrodlo, id_lod1, pokrycie)"
            " VALUES ('246401_1.9999.1_BUD', 6.50, 'lod1', 'LOD1-A', 1.0),"
            " ('246401_1.9999.2_BUD', 4.85, 'domyslna', NULL, NULL)"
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
    # Adres poza obrysami należy do najbliższego budynku do 15 m, jak w wyszukiwaniu (budynek 2, ok. 12 m)
    assert building(conn, "246401_1.9999.2_BUD").adresy == ["Testowa 53/55"]
    assert building(conn, "246401_1.9999.3_BUD").adresy == []
    assert building_at(conn, *_lonlat(conn, 508100, 330100)) is None


def test_building_has_height_with_its_source(conn):
    from_lod1 = building(conn, "246401_1.9999.1_BUD")
    default = building_at(conn, *_lonlat(conn, 508035, 330005))
    without_height = building(conn, "246401_1.9999.3_BUD")

    assert (from_lod1.wysokosc_m, from_lod1.zrodlo_wysokosci) == (Decimal("6.50"), "lod1")
    assert (default.id_budynku, default.wysokosc_m, default.zrodlo_wysokosci) == (
        "246401_1.9999.2_BUD",
        Decimal("4.85"),
        "domyslna",
    )
    # Budynek bez przeliczonej wysokości i tak jest zwracany (LEFT JOIN)
    assert (without_height.wysokosc_m, without_height.zrodlo_wysokosci) == (None, None)


def test_building_kind_name_from_kst_dictionary(conn):
    # Próbki: budynek 1 – m, 2 – g, 3 – i; kod spoza słownika zostaje bez nazwy
    conn.execute("UPDATE public.budynek SET rodzaj = 'x' WHERE id_budynku = '246401_1.9999.3_BUD'")
    kinds = {
        number: (found.rodzaj, found.rodzaj_nazwa)
        for number in (1, 2, 3)
        if (found := building(conn, f"246401_1.9999.{number}_BUD"))
    }
    [on_parcel] = parcel_details(conn, "246401_1.9999.1").buildings

    assert kinds == {1: ("m", "mieszkalny"), 2: ("g", "produkcyjny, usługowy i gospodarczy"), 3: ("x", None)}
    assert (on_parcel.rodzaj, on_parcel.rodzaj_nazwa) == ("m", "mieszkalny")
    # Kod spoza słownika w liście wartości z samym kodem jako etykietą
    assert ("x", "x", 1) in [(e.value, e.label, e.count) for e in entries(conn, Dictionary.RODZAJE_BUDYNKOW)]


def test_building_filter_by_kst_kind(conn):
    assert [r.id for r in filters.buildings(conn, BuildingFilter(rodzaj="g"))] == ["246401_1.9999.2_BUD"]
    assert [r.id for r in filters.buildings(conn, BuildingFilter(rodzaj="m", obreb="9999"))] == ["246401_1.9999.1_BUD"]
    assert filters.buildings(conn, BuildingFilter(rodzaj="b")) == []


def test_parcel_buildings_have_height(conn):
    [found] = parcel_details(conn, "246401_1.9999.1").buildings

    assert (found.wysokosc_m, found.zrodlo_wysokosci) == (Decimal("6.50"), "lod1")


def _indicators(conn: psycopg.Connection) -> dict[Parameter, tuple]:
    """Wskaźniki jedynej części działki 1 (strefa 1SU) jako (limit, wartość, status, szacowana)."""
    [part] = parcel_compliance(conn, "246401_1.9999.1").strefy
    return {
        i.parametr: (i.limit, None if i.wartosc is None else round(i.wartosc, 4), i.status, i.szacowana)
        for i in part.wskazniki
    }


def test_parcel_part_in_zone_is_compliant_with_height_limit(conn):
    [part] = parcel_compliance(conn, "246401_1.9999.1").strefy

    # Zachodnia połowa działki (200 m²) w 1SU; budynek 1 przycięty do części: 5 m × 10 m
    assert (part.oznaczenie, part.lokalny_id, part.budynki, part.dane_badawcze) == ("1SU", "1POG-1SU", 1, True)
    assert part.pole_m2 == pytest.approx(200.0)
    assert _indicators(conn) == {
        Parameter.WYSOKOSC: (24.0, 6.5, ComplianceStatus.ZGODNY, False),
        Parameter.UDZIAL_ZABUDOWY: (None, 25.0, ComplianceStatus.BRAK_LIMITU, False),
        # Bez kondygnacji w EGiB: 6,5 m / 3 m → 2 kondygnacje, 50 m² × 2 / 200 m²
        Parameter.INTENSYWNOSC: (None, 0.5, ComplianceStatus.BRAK_LIMITU, True),
        Parameter.POWIERZCHNIA_BIOLOGICZNIE_CZYNNA: (None, None, ComplianceStatus.BRAK_LIMITU, False),
    }


def test_parcel_part_exceeding_coverage_and_intensity_limits(conn):
    conn.execute(
        "UPDATE public.strefa_planistyczna SET maks_udzial_powierzchni_zabudowy = 20,"
        " maks_nadziemna_intensywnosc_zabudowy = 0.4, min_udzial_powierzchni_biologicznie_czynnej = 30"
        " WHERE lokalny_id = '1POG-1SU'"
    )

    indicators = _indicators(conn)

    assert indicators[Parameter.UDZIAL_ZABUDOWY][2] is ComplianceStatus.PRZEKROCZONY
    assert indicators[Parameter.INTENSYWNOSC][2] is ComplianceStatus.PRZEKROCZONY
    assert indicators[Parameter.POWIERZCHNIA_BIOLOGICZNIE_CZYNNA] == (30.0, None, ComplianceStatus.NIE_OCENIANY, False)


def test_building_without_height_gives_lack_of_data_and_unknown_parcel_none(conn):
    conn.execute("DELETE FROM spacerownik.budynek_wysokosc WHERE id_budynku = '246401_1.9999.1_BUD'")

    indicators = _indicators(conn)

    assert indicators[Parameter.WYSOKOSC][1:3] == (None, ComplianceStatus.BRAK_DANYCH)
    # Bez wysokości nie da się oszacować kondygnacji, ale pokrycie nadal się liczy
    assert indicators[Parameter.INTENSYWNOSC][1] is None
    assert indicators[Parameter.UDZIAL_ZABUDOWY][1] == 25.0
    assert parcel_compliance(conn, "246401_1.9999.999") is None


def test_envelope_is_parcel_part_in_zone_with_zone_height_limit(conn):
    [part] = parcel_envelope(conn, "246401_1.9999.1")

    assert (part.oznaczenie, part.lokalny_id, part.dane_badawcze, part.wysokosc_m) == ("1SU", "1POG-1SU", True, 24.0)
    assert part.pole_m2 == pytest.approx(200.0)
    assert part.geometry["type"] == "MultiPolygon"
    # Strefa próbki nie określa udziałów ani intensywności
    assert part.maks_pole_zabudowy_m2 is None
    assert part.maks_powierzchnia_kondygnacji_m2 is None
    assert part.min_pole_biologicznie_czynne_m2 is None


def test_envelope_allowed_areas_from_zone_parameters_and_unknown_parcel(conn):
    conn.execute(
        "UPDATE public.strefa_planistyczna SET maks_udzial_powierzchni_zabudowy = 40,"
        " maks_nadziemna_intensywnosc_zabudowy = 1.2, min_udzial_powierzchni_biologicznie_czynnej = 30"
        " WHERE lokalny_id = '1POG-1SU'"
    )

    [part] = parcel_envelope(conn, "246401_1.9999.1")

    # Część 200 m²: 40% zabudowy, intensywność 1,2 i 30% powierzchni biologicznie czynnej
    assert part.maks_pole_zabudowy_m2 == pytest.approx(80.0)
    assert part.maks_powierzchnia_kondygnacji_m2 == pytest.approx(240.0)
    assert part.min_pole_biologicznie_czynne_m2 == pytest.approx(60.0)
    assert parcel_envelope(conn, "246401_1.9999.999") is None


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
    assert (status.budynki_lod1, status.wysokosci_lod1, status.wysokosci_domyslne) == (1, 1, 1)
    assert not status.empty


# --- zakładki wyszukiwarki, strefa i regulacja (próbki jak wyżej) ---


def test_parcel_tab_finds_number_in_any_precinct(conn):
    assert [r.id for r in search_kind(conn, SearchKind.DZIALKA, "2/1")] == ["246401_1.9999.2/1"]
    # Jeden znak: numer "1" pasuje tylko do działki 1, nie do 2/1
    assert [r.id for r in search_kind(conn, SearchKind.DZIALKA, "1")] == ["246401_1.9999.1"]
    assert search_kind(conn, SearchKind.DZIALKA, "testowa 1") == []


def test_address_tab_does_not_treat_text_as_parcel(conn):
    assert search_kind(conn, SearchKind.ADRES, "testowa 1")[0].label == "Testowa 1, Częstochowa"
    assert search_kind(conn, SearchKind.ADRES, "246401_1.9999.2") == []


def test_building_tab_by_identifier_and_by_address(conn):
    by_id = search_kind(conn, SearchKind.BUDYNEK, "246401_1.9999.1_")
    by_address = search_kind(conn, SearchKind.BUDYNEK, "testowa")

    assert [(r.kind, r.id, r.id_dzialki) for r in by_id] == [("budynek", "246401_1.9999.1_BUD", "246401_1.9999.1")]
    # Każdy budynek raz, z adresem; adres 53/55 leży poza obrysem, ale ok. 12 m od budynku 2
    assert sorted(r.id for r in by_address) == ["246401_1.9999.1_BUD", "246401_1.9999.2_BUD"]
    assert search_kind(conn, SearchKind.BUDYNEK, "testowa 53/55")[0].label == "Budynek: Testowa 53/55"


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("1su", [("strefa", "1POG-1SU", "SU")]),
        ("su", [("strefa", "1POG-1SU", "SU")]),
        ("strefa usługowa", [("strefa", "1POG-1SU", "SU")]),
        ("OUZ", [("regulacja", "1POG-1OUZ", "OUZ")]),
        ("uzupełnienia", [("regulacja", "1POG-1OUZ", "OUZ")]),
        ("mieszkaniowa", []),
    ],
)
def test_plan_tab_matches_designation_symbol_and_name(conn, q, expected):
    results = search_kind(conn, SearchKind.POG, q)

    assert [(r.kind, r.id, r.symbol) for r in results] == expected


def test_plan_tab_single_character_is_too_short(conn):
    assert search_kind(conn, SearchKind.POG, "1") == []
    assert search_kind(conn, SearchKind.POG, "s") == []


def test_zone_and_regulation_by_local_identifier(conn):
    found_zone = zone(conn, "1POG-1SU")
    found_regulation = regulation(conn, "1POG-1OUZ")

    assert (found_zone.oznaczenie, found_zone.nazwa, found_zone.akt_tytul) == ("1SU", "StrefaUslugowa", "Plan testowy")
    assert found_zone.pole_m2 == pytest.approx(800.0)  # 20 m × 40 m
    assert float(found_zone.maks_wysokosc_zabudowy) == 24.0
    assert found_zone.dane_badawcze is True
    assert found_zone.geometry["type"] == "MultiPolygon"
    assert found_regulation.rodzaj == "ObszarUzupelnieniaZabudowy"
    assert found_regulation.pole_m2 == pytest.approx(1000.0)  # 40 m × 25 m
    assert zone(conn, "1POG-9XX") is None
    assert regulation(conn, "1POG-1SU") is None


def test_parcel_details_link_zone_and_regulation(conn):
    details = parcel_details(conn, "246401_1.9999.1")

    assert details.zones[0].lokalny_id == "1POG-1SU"
    assert details.regulations[0].lokalny_id == "1POG-1OUZ"


# --- wyszukiwanie szczegółowe, listy wartości i profile stref (próbki jak wyżej) ---

MIEJSCOWOSC_ID = "0930868"


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        (AddressFilter(ulica="testowa"), ["Testowa 1, Częstochowa", "Testowa 53/55, Częstochowa"]),
        (AddressFilter(ulica="TESTÓWA", numer="53"), ["Testowa 53/55, Częstochowa"]),
        (AddressFilter(miejscowosc=MIEJSCOWOSC_ID, numer="1"), ["Testowa 1, Częstochowa"]),
        (AddressFilter(miejscowosc="0000000"), []),
        # Bez wypełnionych pól (także same spacje) formularz nie wypisuje całej bazy
        (AddressFilter(ulica="  "), []),
    ],
)
def test_address_filter(conn, where, expected):
    assert [r.label for r in filters.addresses(conn, where)] == expected


def test_address_filter_result_has_building_and_parcel(conn):
    [result] = filters.addresses(conn, AddressFilter(ulica="testowa", numer="1"))

    assert (result.id, result.id_budynku, result.id_dzialki) == (ADRES_1, "246401_1.9999.1_BUD", "246401_1.9999.1")


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        (ParcelFilter(jednostka="246401_1", obreb="9999", numer="2"), ["246401_1.9999.2/1"]),
        (ParcelFilter(numer="2/1"), ["246401_1.9999.2/1"]),
        # Numer bez ułamka nie łapie innych numerów zaczynających się tą cyfrą
        (ParcelFilter(numer="1"), ["246401_1.9999.1"]),
        (ParcelFilter(id="246401_1.9999.2"), ["246401_1.9999.2/1"]),
        (ParcelFilter(obreb="0001"), []),
        (ParcelFilter(), []),
    ],
)
def test_parcel_filter(conn, where, expected):
    assert [r.id for r in filters.parcels(conn, where)] == expected


def test_building_filter_by_identifier_parts_and_address(conn):
    by_parts = filters.buildings(conn, BuildingFilter(jednostka="246401_1", obreb="9999", numer="1"))
    by_address = filters.buildings(conn, BuildingFilter(ulica="testowa", numer_adresu="53"))

    assert [(r.id, r.label, r.id_dzialki) for r in by_parts] == [
        ("246401_1.9999.1_BUD", "Budynek 246401_1.9999.1_BUD: Testowa 1", "246401_1.9999.1")
    ]
    # Adres 53/55 leży poza obrysami, ok. 12 m od budynku 2 – i jest w etykiecie budynku jak w panelu
    expected = ("246401_1.9999.2_BUD", "Budynek 246401_1.9999.2_BUD: Testowa 53/55")
    assert [(r.id, r.label) for r in by_address] == [expected]
    assert filters.buildings(conn, BuildingFilter(obreb="9999", numer="999")) == []
    assert filters.buildings(conn, BuildingFilter()) == []


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        (PlanFilter(symbol="SU"), [("strefa", "1POG-1SU")]),
        (PlanFilter(oznaczenie="1s"), [("strefa", "1POG-1SU")]),
        (PlanFilter(profil_podstawowy="KPT-MPZP-U"), [("strefa", "1POG-1SU")]),
        (PlanFilter(profil_dodatkowy="KPT-MPZP-U"), []),
        (PlanFilter(wysokosc_od=20, wysokosc_do=24), [("strefa", "1POG-1SU")]),
        (PlanFilter(wysokosc_od=24.5), []),
        # Strefa bez wartości parametru nie spełnia zakresu
        (PlanFilter(pbc_od=0), []),
        (PlanFilter(obiekt=PlanObject.REGULACJA, rodzaj="ObszarUzupelnieniaZabudowy"), [("regulacja", "1POG-1OUZ")]),
        (PlanFilter(obiekt=PlanObject.REGULACJA, oznaczenie="1OUZ"), [("regulacja", "1POG-1OUZ")]),
        # Pola stref nie są warunkami dla regulacji
        (PlanFilter(obiekt=PlanObject.REGULACJA, symbol="SU"), []),
        (PlanFilter(), []),
    ],
)
def test_plan_filter(conn, where, expected):
    assert [(r.kind, r.id) for r in filters.plan_objects(conn, where)] == expected


@pytest.mark.parametrize(
    ("dictionary", "parent", "expected"),
    [
        (Dictionary.MIEJSCOWOSCI, None, [(MIEJSCOWOSC_ID, "Częstochowa", 2)]),
        (Dictionary.ULICE, MIEJSCOWOSC_ID, [("Testowa", "Testowa", 2)]),
        (Dictionary.ULICE, "0000000", []),
        (Dictionary.JEDNOSTKI, None, [("246401_1", "246401_1 m. Częstochowa", 3)]),
        # Nazwa obrębu równa numerowi nie jest powtarzana w etykiecie
        (Dictionary.OBREBY, "246401_1", [("9999", "9999", 3)]),
        (Dictionary.SYMBOLE_STREF, None, [("SU", "SU", 1)]),
        (Dictionary.PROFILE_PODSTAWOWE, None, [("KPT-MPZP-U", "teren usług", 1)]),
        (Dictionary.PROFILE_DODATKOWE, None, [("KPT-MPZP-ZP", "teren zieleni urządzonej", 1)]),
        (Dictionary.RODZAJE_REGULACJI, None, [("ObszarUzupelnieniaZabudowy", "ObszarUzupelnieniaZabudowy", 1)]),
        (
            Dictionary.RODZAJE_BUDYNKOW,
            None,
            [
                ("i", "budynek niemieszkalny (i)", 1),
                ("m", "mieszkalny (m)", 1),
                ("g", "produkcyjny, usługowy i gospodarczy (g)", 1),
            ],
        ),
    ],
)
def test_dictionary_entries_with_counts(conn, dictionary, parent, expected):
    assert [(e.value, e.label, e.count) for e in entries(conn, dictionary, parent)] == expected


def test_zone_and_parcel_zone_part_list_profiles(conn):
    found = zone(conn, "1POG-1SU")
    [part] = parcel_details(conn, "246401_1.9999.1").zones

    assert (found.profile_podstawowe, found.profile_dodatkowe) == (["teren usług"], ["teren zieleni urządzonej"])
    assert (part.profile_podstawowe, part.profile_dodatkowe) == (["teren usług"], ["teren zieleni urządzonej"])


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
    # Atrybuty wysokości dla widoku 3D: nazwy i źródło jako napisy, wysokość jako liczba
    assert b"wysokosc" in buildings_tile and b"zrodlo_wysokosci" in buildings_tile and b"lod1" in buildings_tile


def _building_tile_attributes(conn: psycopg.Connection) -> dict[str, tuple]:
    """Limit strefy i przekroczenie wysokości budynków: te same wyrażenia i złączenia co w kafelku budynków."""
    spec = TILE_LAYERS[TileLayer.BUDYNKI]
    cursor = conn.execute(f"SELECT {spec.attributes} FROM {spec.table} t {spec.join}")
    names = [column.name for column in cursor.description]
    rows = [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
    return {row["id_budynku"]: (row["maks_wysokosc_strefy"], row["przekroczona_wysokosc"]) for row in rows}


def _cover_buildings_1_and_3(conn: psycopg.Connection, limit: float) -> None:
    # Strefa obejmująca całe budynki 1 i 3 (w próbce budynek 1 leży na granicy strefy), budynek 2 poza strefą
    conn.execute(
        "UPDATE public.strefa_planistyczna SET maks_wysokosc_zabudowy = %s,"
        " geom = ST_Multi(ST_MakeEnvelope(507990, 329990, 508020, 330060, 2180))",
        (limit,),
    )


def test_building_tile_compares_height_with_zone_limit(conn):
    _cover_buildings_1_and_3(conn, 24.0)

    attributes = _building_tile_attributes(conn)
    buildings_tile = _tile_with(conn, TileLayer.BUDYNKI, 508010, 330010, 16)

    # Budynek 1: 6,5 m przy limicie 24 m; budynek 2 poza strefą; budynek 3 bez wysokości – bez oceny
    assert attributes["246401_1.9999.1_BUD"] == (24.0, False)
    assert attributes["246401_1.9999.2_BUD"] == (None, None)
    assert attributes["246401_1.9999.3_BUD"] == (24.0, None)
    assert b"maks_wysokosc_strefy" in buildings_tile and b"przekroczona_wysokosc" in buildings_tile


def test_building_height_equal_to_limit_after_rounding_is_not_exceeded(conn):
    _cover_buildings_1_and_3(conn, 6.50)
    assert _building_tile_attributes(conn)["246401_1.9999.1_BUD"] == (6.5, False)

    _cover_buildings_1_and_3(conn, 6.49)
    assert _building_tile_attributes(conn)["246401_1.9999.1_BUD"] == (6.49, True)


def test_zone_tile_contains_zone_with_research_flag(conn):
    zones_tile = _tile_with(conn, TileLayer.STREFY, 508010, 330010, 12)

    assert b"strefy" in zones_tile and b"1SU" in zones_tile
    assert b"dane_badawcze" in zones_tile


def test_tile_without_objects_and_below_minimum_zoom_is_empty(conn):
    # Kafelek ok. 10 km od próbek (daleko od Polski przeliczenie koperty do PL-1992 nie miałoby sensu)
    assert _tile_with(conn, TileLayer.DZIALKI, 518000, 340000, 16) == b""
    assert _tile_with(conn, TileLayer.DZIALKI, 508010, 330010, 13) == b""
