"""Test e2e mapy: interfejs WWW, kafelki, wyszukiwarka i panel działki w aplikacji z Docker Compose.

Adres aplikacji podaje zmienna SPACEROWNIK_E2E_URL; bez niej moduł jest pomijany. Testy interfejsu nie
potrzebują danych. Testy API działają na próbkach z tests/data (zasilenie albo import w CI); przy bazie bez
próbek (pustej albo z prawdziwymi danymi) są pomijane.
"""

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

import pytest

from spacerownik.queries.compliance import ComplianceStatus, Parameter
from spacerownik.queries.tiles import tile_for

pytestmark = pytest.mark.e2e

BASE_URL = os.environ.get("SPACEROWNIK_E2E_URL", "").rstrip("/")
if not BASE_URL:
    pytest.skip(
        "Brak SPACEROWNIK_E2E_URL – test e2e wymaga aplikacji uruchomionej przez docker compose",
        allow_module_level=True,
    )

# Wartości z próbek tests/data: wfs_dzialki.gml, wfs_budynki.gml, wfs_punkty_adresowe.gml, plan_ogolny.gml
PARCEL_ID = "246401_1.9999.1"
BUILDING_ID = "246401_1.9999.1_BUD"
ZONE_ID = "1POG-1SU"
REGULATION_ID = "1POG-1OUZ"


def _get(path: str, **params: str) -> tuple[int, bytes, str]:
    """GET pod adresem aplikacji: kod HTTP, treść i typ treści (także dla odpowiedzi z kodem błędu)."""
    url = BASE_URL + path + ("?" + urllib.parse.urlencode(params) if params else "")
    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return response.status, response.read(), response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as error:
        # urlopen zgłasza wyjątek dla kodów 4xx/5xx; zwracamy je jak zwykłą odpowiedź
        return error.code, error.read(), error.headers.get("Content-Type", "")


def _json(path: str, **params: str):
    status, body, _ = _get(path, **params)
    assert status == 200, f"{path} {params}: {status} {body!r}"
    return json.loads(body)


@pytest.fixture(scope="module")
def samples() -> None:
    """Próbki w bazie: bez działki i strefy z próbek testy API są pomijane (pusta baza albo prawdziwe dane)."""
    parcel_status = _get("/api/parcel", id=PARCEL_ID)[0]
    zone_status = _get("/api/zone", id=ZONE_ID)[0]
    if (parcel_status, zone_status) != (200, 200):
        pytest.skip(
            f"Brak próbek w bazie (działka: {parcel_status}, strefa: {zone_status}) – testy wymagają bazy z próbek"
        )


# --- interfejs WWW (bez danych) ---


def test_index_page_loads_map_module():
    status, body, content_type = _get("/")

    assert status == 200
    assert content_type.startswith("text/html")
    page = body.decode("utf-8")
    assert '<script type="module" src="app.js">' in page
    assert 'id="map"' in page


@pytest.mark.parametrize(
    ("path", "expected_type"),
    [
        ("/app.js", "text/javascript"),
        ("/style.css", "text/css"),
        ("/vendor/maplibre-gl/maplibre-gl.css", "text/css"),
        # Moduły ES przeglądarka ładuje tylko z typem JavaScript, także worker MapLibre
        ("/vendor/maplibre-gl/maplibre-gl.mjs", "text/javascript"),
        ("/vendor/maplibre-gl/maplibre-gl-worker.mjs", "text/javascript"),
    ],
)
def test_interface_files_are_served_with_content_type(path, expected_type):
    status, body, content_type = _get(path)

    assert status == 200, path
    assert content_type.startswith(expected_type), f"{path}: {content_type}"
    assert body


def test_unknown_api_path_is_not_answered_with_page():
    status, _, content_type = _get("/api/brak-takiego-endpointu")

    assert status == 404
    assert not content_type.startswith("text/html")


def test_interface_has_3d_view_toggle_and_building_extrusion_layer():
    page = _get("/")[1].decode("utf-8")
    script = _get("/app.js")[1].decode("utf-8")

    assert 'id="view-3d"' in page and 'id="height-legend"' in page
    assert '"budynki-3d"' in script and '"fill-extrusion"' in script


def test_interface_has_envelope_and_height_excess_toggles_with_compliance_endpoints():
    page = _get("/")[1].decode("utf-8")
    script = _get("/app.js")[1].decode("utf-8")

    assert 'id="envelope-3d"' in page and 'id="height-excess"' in page
    assert '"bryla-3d"' in script and '"bryla-line"' in script
    assert '"/api/parcel/compliance"' in script and '"/api/parcel/envelope"' in script


def test_interface_has_walk_mode_with_settings_dialog_and_minimap():
    page = _get("/")[1].decode("utf-8")
    script = _get("/app.js")[1].decode("utf-8")

    # Tryby w pasku i dymek startu spaceru (ostatnie miejsce, wskazanie na mapie, środek widoku)
    walk = ("mode-map", "walk-start", "walk-menu", "walk-resume", "walk-pick", "walk-center", "walk-bar", "walk-stop")
    minimap = ("minimap", "minimap-zoom-in", "minimap-zoom-out", "minimap-center", "minimap-resize")
    switches = ("setting-showResearchInfo", "setting-showMinimap", "setting-walkCollision")
    for element_id in (*walk, "settings-open", *minimap, *switches):
        assert f'id="{element_id}"' in page, element_id
    assert '<dialog id="settings"' in page
    assert re.findall(r'data-tab="(\w+)"', page) == ["ogolne", "ruch", "kolorystyka", "dane", "oprogramie"]
    assert 'id="about-version"' in page and "https://olimo54323.github.io/Spacerownik/user-guide/" in page
    # Górny kąt wzroku na stałe poniżej 89,25° (od tego kąta MapLibre stawia środek mapy 10 km przed kamerą)
    assert re.search(r"^const WALK_MAX_PITCH = 89;", script, flags=re.MULTILINE)
    for key in ("walkSettings", "generalSettings", "walkPlace", "minimap", "basemap"):
        assert f'"spacerownik.{key}"' in script, key
    # Mini-mapa bez obrotu i klawiatury (WASD steruje spacerem), kolizja z obrysów z kafelków budynków
    assert "dragRotate: false," in script and "keyboard: false," in script
    assert 'map.querySourceFeatures("budynki", { sourceLayer: "budynki" })' in script


def test_interface_has_color_settings_dark_theme_and_import_banner():
    page = _get("/")[1].decode("utf-8")
    script = _get("/app.js")[1].decode("utf-8")
    style = _get("/style.css")[1].decode("utf-8")

    # Zakładka Kolorystyka i wybór motywu w zakładce Ogólne
    assert 'id="settings-colors"' in page and 'id="colors-reset"' in page
    assert re.findall(r'name="theme" value="(\w+)"', page) == ["system", "light", "dark"]
    assert '"spacerownik.colorSettings"' in script
    assert 'window.matchMedia("(prefers-color-scheme: dark)")' in script
    assert "body.dark {" in style and "color-scheme: dark;" in style
    # Baner zasilenia podaje wysokości budynków osobno od liczby obiektów
    assert 'const HEIGHTS_STEP = "wysokości budynków";' in script


# --- wyszukiwarka ---


def test_quick_search_finds_address(samples):
    results = _json("/api/search", q="testowa 1")

    addresses = [result for result in results if result["kind"] == "adres"]
    assert addresses, results
    assert 18 < addresses[0]["lon"] < 20 and 50 < addresses[0]["lat"] < 51


def test_quick_search_in_plan_tab_finds_zone_with_symbol(samples):
    results = _json("/api/search", q="1su", kind="pog")

    assert [(result["kind"], result["id"], result["symbol"]) for result in results] == [("strefa", ZONE_ID, "SU")]


def test_detail_search_finds_parcel_by_number(samples):
    results = _json("/api/search/dzialka", numer="1")

    assert [result["id"] for result in results] == [PARCEL_ID]


def test_detail_search_finds_building_by_identifier(samples):
    results = _json("/api/search/budynek", id=BUILDING_ID)

    assert [result["id"] for result in results] == [BUILDING_ID]


def test_detail_search_finds_zone_by_profile_from_plan_file(samples):
    # Drugi profil podstawowy strefy 1SU występuje tylko w pliku planu, więc sprawdza import profili
    results = _json("/api/search/pog", profil_podstawowy="KPT-MPZP-UHD")

    assert [result["id"] for result in results] == [ZONE_ID]


def test_detail_search_rejects_unknown_field(samples):
    status, _, _ = _get("/api/search/pog", profil="KPT-MPZP-U")

    assert status == 422


def test_building_kind_from_kst_dictionary_in_panel_list_and_search(samples):
    # Budynek 1 z próbek ma rodzaj m; słownik KŚT tworzy sql/schema.sql przy starcie bazy
    kinds = {entry["value"]: entry for entry in _json("/api/dictionary/rodzaje_budynkow")}
    found = _json("/api/search/budynek", rodzaj="m")

    assert kinds["m"]["label"] == "mieszkalny (m)" and kinds["m"]["count"] >= 1
    assert BUILDING_ID in [result["id"] for result in found]
    assert _json("/api/building", id=BUILDING_ID)["rodzaj_nazwa"] == "mieszkalny"
    [on_parcel] = [b for b in _json("/api/parcel", id=PARCEL_ID)["buildings"] if b["id_budynku"] == BUILDING_ID]
    assert (on_parcel["rodzaj"], on_parcel["rodzaj_nazwa"]) == ("m", "mieszkalny")


def test_dictionaries_list_symbols_and_profiles(samples):
    symbols = {entry["value"] for entry in _json("/api/dictionary/symbole_stref")}
    basic = {entry["value"]: entry["label"] for entry in _json("/api/dictionary/profile_podstawowe")}
    additional = {entry["value"] for entry in _json("/api/dictionary/profile_dodatkowe")}

    assert {"SU", "SK"} <= symbols
    assert basic["KPT-MPZP-UHD"] == "teren usług handlu detalicznego"
    assert "KPT-MPZP-ZP" in additional


# --- panel i obiekty planu ---


def test_parcel_details_and_parcel_at_point(samples):
    [found] = _json("/api/search/dzialka", id=PARCEL_ID)

    details = _json("/api/parcel", id=PARCEL_ID)
    at_point = _json("/api/parcels/at", lon=str(found["lon"]), lat=str(found["lat"]))

    assert details["parcel"]["id_dzialki"] == PARCEL_ID
    assert details["parcel"]["geometry"]["type"] in ("Polygon", "MultiPolygon")
    assert BUILDING_ID in [building["id_budynku"] for building in details["buildings"]]
    assert at_point["id_dzialki"] == PARCEL_ID


def test_zone_has_profiles_from_plan_file(samples):
    zone = _json("/api/zone", id=ZONE_ID)

    assert (zone["oznaczenie"], zone["symbol"]) == ("1SU", "SU")
    assert "teren usług handlu detalicznego" in zone["profile_podstawowe"]
    assert zone["profile_dodatkowe"] == ["teren zieleni urządzonej"]
    assert zone["geometry"]


def test_regulation_by_local_identifier(samples):
    regulation = _json("/api/regulation", id=REGULATION_ID)

    assert (regulation["oznaczenie"], regulation["rodzaj"]) == ("1OUZ", "ObszarUzupelnieniaZabudowy")


def test_building_heights_from_lod1_sample_in_panel_and_data_status(samples):
    # Bryły z tests/data/citygml_lod1.gml (zasilenie albo import citygml w CI): A ma obrys budynku 1
    building = _json("/api/building", id=BUILDING_ID)
    [on_parcel] = [b for b in _json("/api/parcel", id=PARCEL_ID)["buildings"] if b["id_budynku"] == BUILDING_ID]
    status = _json("/api/data/status")

    assert (building["wysokosc_m"], building["zrodlo_wysokosci"]) == (6.5, "lod1")
    assert (on_parcel["wysokosc_m"], on_parcel["zrodlo_wysokosci"]) == (6.5, "lod1")
    assert status["budynki_lod1"] == 4
    assert (status["wysokosci_lod1"], status["wysokosci_domyslne"]) == (2, 1)


# --- zgodność z planem i bryła dopuszczalnej zabudowy ---
# Strefy próbki planu mogą nie obejmować działek próbek, więc testy sprawdzają spójność z /api/parcel,
# a nie konkretne wartości (te sprawdzają testy z bazą w tests/test_queries_db.py)


def _parcel_zones() -> dict[tuple[str, str | None], dict]:
    """Strefy działki z próbek z panelu działki według (oznaczenie, lokalny_id)."""
    return {(zone["oznaczenie"], zone["lokalny_id"]): zone for zone in _json("/api/parcel", id=PARCEL_ID)["zones"]}


def test_parcel_compliance_covers_zones_of_parcel_details(samples):
    zones = _parcel_zones()

    compliance = _json("/api/parcel/compliance", id=PARCEL_ID)

    assert compliance["id_dzialki"] == PARCEL_ID
    assert compliance["wysokosc_kondygnacji_m"] == 3.0
    assert {(part["oznaczenie"], part["lokalny_id"]) for part in compliance["strefy"]} == set(zones)
    for part in compliance["strefy"]:
        assert {indicator["parametr"] for indicator in part["wskazniki"]} == {p.value for p in Parameter}
        assert {indicator["status"] for indicator in part["wskazniki"]} <= {s.value for s in ComplianceStatus}


def test_parcel_envelope_has_zone_height_limits_of_parcel_details(samples):
    zones = _parcel_zones()

    envelope = _json("/api/parcel/envelope", id=PARCEL_ID)

    assert (envelope["type"], envelope["id_dzialki"]) == ("FeatureCollection", PARCEL_ID)
    parts = {(f["properties"]["oznaczenie"], f["properties"]["lokalny_id"]): f for f in envelope["features"]}
    assert set(parts) == set(zones)
    for key, feature in parts.items():
        assert feature["type"] == "Feature"
        assert feature["properties"]["wysokosc_m"] == zones[key]["maks_wysokosc_zabudowy"]


@pytest.mark.parametrize("path", ["/api/parcel/compliance", "/api/parcel/envelope"])
def test_compliance_and_envelope_of_missing_parcel_are_not_found(samples, path):
    status, _, _ = _get(path, id="246401_1.9999.BRAK")

    assert status == 404


@pytest.mark.parametrize(("path", "detail"), [("/api/zone", "Brak strefy"), ("/api/regulation", "Brak regulacji")])
def test_missing_plan_object_is_not_found(samples, path, detail):
    status, body, _ = _get(path, id="1POG-BRAK")

    assert status == 404
    assert json.loads(body)["detail"].startswith(detail)


# --- kafelki ---


def test_tiles_over_samples_have_content(samples):
    [parcel] = _json("/api/search/dzialka", id=PARCEL_ID)
    [zone] = _json("/api/search", q="1su", kind="pog")

    for layer, result, z in (("dzialki", parcel, 16), ("budynki", parcel, 16), ("strefy", zone, 12)):
        x, y = tile_for(result["lon"], result["lat"], z)
        status, body, content_type = _get(f"/api/tiles/{layer}/{z}/{x}/{y}.pbf")

        assert status == 200, f"{layer} {z}/{x}/{y}: {status}"
        assert content_type.startswith("application/vnd.mapbox-vector-tile")
        assert body


def test_building_tile_has_height_attributes_for_3d_view(samples):
    [parcel] = _json("/api/search/dzialka", id=PARCEL_ID)
    x, y = tile_for(parcel["lon"], parcel["lat"], 16)

    status, body, _ = _get(f"/api/tiles/budynki/16/{x}/{y}.pbf")

    assert status == 200
    # Nazwy atrybutów i wartości tekstowe leżą w MVT jako zwykłe napisy UTF-8
    assert b"wysokosc" in body and b"zrodlo_wysokosci" in body and b"lod1" in body


def test_tile_without_objects_is_empty(samples):
    status, body, _ = _get("/api/tiles/dzialki/16/0/0.pbf")

    assert status == 204
    assert body == b""


def test_versioned_tile_url_returns_same_tile(samples):
    # Interfejs dopisuje do adresów kafelków ?v=TILE_VERSION (omija pamięć przeglądarki po zmianie atrybutów),
    # więc API musi ten parametr pomijać
    script = _get("/app.js")[1].decode("utf-8")
    version = re.search(r"^const TILE_VERSION = (\d+);", script, flags=re.MULTILINE).group(1)
    [parcel] = _json("/api/search/dzialka", id=PARCEL_ID)
    x, y = tile_for(parcel["lon"], parcel["lat"], 16)
    path = f"/api/tiles/budynki/16/{x}/{y}.pbf"

    plain_status, plain, _ = _get(path)
    versioned_status, versioned, _ = _get(path, v=version)

    assert (plain_status, versioned_status) == (200, 200)
    assert versioned == plain


# --- spacer ---


def test_building_and_address_give_walk_start_data(samples):
    # „Spacer przed budynkiem” liczy miejsce startu z obrysu z /api/building, a wynik adresowy daje punkt adresowy
    # i budynek pod adresem
    geometry = _json("/api/building", id=BUILDING_ID)["geometry"]
    [address, *_] = [result for result in _json("/api/search", q="testowa 1") if result["kind"] == "adres"]

    assert geometry["type"] in ("Polygon", "MultiPolygon")
    polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    for rings in polygons:
        outer = rings[0]
        assert len(outer) >= 4 and outer[0] == outer[-1], outer
    assert 18 < address["lon"] < 20 and 50 < address["lat"] < 51
    if address["id_budynku"] is not None:
        assert _get("/api/building", id=address["id_budynku"])[0] == 200
