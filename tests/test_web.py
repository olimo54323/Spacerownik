"""Testy interfejsu mapy: serwowanie plików statycznych i spójność odwołań frontendu z API, bez bazy."""

import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from spacerownik.api import map as map_api
from spacerownik.api.app import app, mount_web
from spacerownik.db.heights import DEFAULT_HEIGHT_M
from spacerownik.queries.compliance import ComplianceStatus, Parameter
from spacerownik.queries.dictionaries import Dictionary
from spacerownik.queries.tiles import LAYERS, TileLayer

WEB = Path(__file__).parents[1] / "web"
VENDOR = WEB / "vendor" / "maplibre-gl"


@pytest.fixture
def web_app(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>Test</title>", encoding="utf-8")
    (tmp_path / "app.js").write_text("export {};", encoding="utf-8")
    (tmp_path / "lib.mjs").write_text("export {};", encoding="utf-8")
    test_app = FastAPI()

    @test_app.get("/api/ping")
    def ping():
        return {"ping": "pong"}

    assert mount_web(test_app, tmp_path)
    return TestClient(test_app)


def test_index_is_served_at_root(web_app):
    response = web_app.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "<title>Test</title>" in response.text


@pytest.mark.parametrize("path", ["/app.js", "/lib.mjs"])
def test_modules_are_served_as_javascript(web_app, path):
    # Przeglądarka odrzuca moduł ES z innym typem niż JavaScript
    response = web_app.get(path)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")


def test_api_routes_registered_before_mount_take_precedence(web_app):
    assert web_app.get("/api/ping").json() == {"ping": "pong"}
    assert web_app.get("/brak.js").status_code == 404


def test_missing_directory_is_not_mounted(tmp_path):
    test_app = FastAPI()

    assert not mount_web(test_app, tmp_path / "brak")
    assert TestClient(test_app).get("/").status_code == 404


def test_application_serves_interface_and_api():
    # Domyślny katalog web jest względny wobec katalogu roboczego, jak przy uruchomieniu z katalogu repozytorium
    if not Path("web").is_dir():
        pytest.skip("Testy uruchomione spoza katalogu repozytorium.")
    client = TestClient(app)

    assert 'src="app.js"' in client.get("/").text
    assert client.get("/openapi.json").json()["info"]["title"] == "Spacerownik API"


def test_interface_references_existing_files():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    # Pliki interfejsu (lokalne odwołania); linki zewnętrzne z zakładki O programie sprawdza test tej zakładki
    local = [href for href in re.findall(r'(?:href|src)="([^"]+)"', index) if not href.startswith("https://")]
    assert "app.js" in local
    for href in local:
        assert (WEB / href).is_file(), href
    [module] = re.findall(r'^import .* from "\./([^"]+)";$', script, flags=re.MULTILINE)
    assert (WEB / module).is_file()
    # MapLibre 6 ładuje worker z katalogu swojego modułu
    assert (VENDOR / "maplibre-gl-worker.mjs").is_file()
    assert (VENDOR / "LICENSE.txt").is_file()


def test_interface_uses_existing_api_endpoints():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    paths = set(TestClient(app).get("/openapi.json").json()["paths"])

    used = set(re.findall(r'"(/api/[a-z/]+)"', script))

    assert "/api/search" in used and "/api/parcel" in used
    for path in used:
        # Kafelki: w app.js jest tylko przedrostek, dalsza część ścieżki to szablon {layer}/{z}/{x}/{y}
        assert path in paths or any(p.startswith(f"{path}/") for p in paths), path


def test_building_panel_shows_height_fields_of_api_and_known_sources():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    fields = set(map_api.BuildingResponse.model_fields) & set(map_api.ParcelBuildingResponse.model_fields)

    for field in ("wysokosc_m", "zrodlo_wysokosci"):
        assert field in fields
        assert f"building.{field}" in script and f"b.{field}" in script
    # Źródła wysokości jak w ograniczeniu CHECK tabeli spacerownik.budynek_wysokosc
    assert re.search(r"lod1: \"", script) and re.search(r"domyslna: \"", script)


def test_building_kind_shown_with_kst_name_and_searchable_by_kind():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    fields = re.search(r"^  budynek: \[(.*?)^  \],", script, flags=re.DOTALL | re.MULTILINE).group(1)

    # Panel budynku i lista budynków działki: „mieszkalny (m)”, kod spoza słownika sam
    assert "rodzaj_nazwa" in map_api.BuildingResponse.model_fields
    assert "rodzaj_nazwa" in map_api.ParcelBuildingResponse.model_fields
    assert '["Rodzaj (kod KŚT)", building.rodzaj ? buildingKind(building) : null]' in script
    assert "b.rodzaj ? `, ${buildingKind(b)}`" in script
    # Pole rodzaju w wyszukiwaniu szczegółowym budynków to parametr API z listą wartości ze słownika
    names = set(re.findall(r'name: "(\w+)"', fields))
    assert "rodzaj" in names and names <= set(map_api.BuildingFilterQuery.model_fields)
    assert 'dictionary: "rodzaje_budynkow"' in fields
    # Każda lista wartości używana przez wyszukiwarkę istnieje w /api/dictionary
    for name in re.findall(r'dictionary: "(\w+)"', script):
        assert name in {d.value for d in Dictionary}, name


def _color_settings(script: str) -> dict[str, tuple[str, str]]:
    """Kolorystyka z COLOR_SETTINGS w app.js: nazwa → (rodzaj, wartość domyślna)."""
    block = re.search(r"const COLOR_SETTINGS = \{(.*?)\n\};", script, flags=re.DOTALL).group(1)
    pattern = r'(\w+): \{ label: "[^"]+", type: "(color|opacity)", value: ("#[0-9a-fA-F]+"|[\d.]+) \}'
    return {name: (kind, value.strip('"')) for name, kind, value in re.findall(pattern, block)}


def test_color_settings_defaults_are_valid_and_replace_fixed_colors():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    settings = _color_settings(script)

    assert len(settings) == script.split("const COLOR_SETTINGS = {")[1].split("\n};")[0].count(" label: ")
    for name, (kind, value) in settings.items():
        if kind == "color":
            assert re.fullmatch(r"#[0-9a-f]{6}", value), name
        else:
            assert 0 <= float(value) <= 1, name
    # Kolory budynków, wyboru i bryły pochodzą z ustawień, a nie ze stałych w stylu i legendzie
    for old in ("BUILDING_COLOR", "BUILDING_3D_COLORS", "SELECTED_COLOR", "ENVELOPE_COLOR", "EXCESS_COLORS"):
        assert old not in script, old
    used = set(re.findall(r"\bcolors\.(\w+)", script))
    assert used == set(settings)


def test_color_settings_tab_is_stored_and_applied_to_map_and_minimap():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    colors_tab = re.search(r'<section data-panel="kolorystyka"(.*?)</section>', index, flags=re.DOTALL).group(1)
    for element_id in ("settings-colors", "colors-reset"):
        assert f'id="{element_id}"' in colors_tab and f'$("{element_id}")' in script, element_id
    assert 'const COLOR_SETTINGS_KEY = "spacerownik.colorSettings";' in script
    assert "localStorage.setItem(COLOR_SETTINGS_KEY" in script and "storedObject(COLOR_SETTINGS_KEY)" in script
    # Zmiana działa od razu: warstwy przez setPaintProperty, budynki i legenda przez applyBuildingView, mini-mapa też
    apply = re.search(r"function applyColors\(\) \{(.*?)\n\}", script, flags=re.DOTALL).group(1)
    for layer in ("budynki-fill", "BUILDING_3D_LAYER", "bryla-3d", "bryla-line", "wybor-fill", "wybor-line"):
        assert re.search(rf'map\.setPaintProperty\("?{layer}"?,', apply), layer
    assert "applyBuildingView();" in apply
    assert 'minimap?.setPaintProperty("budynki-fill", "fill-color", colors.building)' in apply


def test_theme_setting_follows_system_and_darkens_basemap():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    themes = re.findall(r'"(\w+)"', re.search(r"^const THEMES = \[(.*?)\];", script, flags=re.MULTILINE).group(1))
    assert themes == ["system", "light", "dark"]
    assert re.search(r'^const GENERAL_SETTINGS = \{[^}]*theme: "system"', script, flags=re.MULTILINE)
    # Wybór motywu w zakładce Ogólne: jedna opcja na motyw
    general_tab = re.search(r'<section data-panel="ogolne"(.*?)</section>', index, flags=re.DOTALL).group(1)
    assert re.findall(r'name="theme" value="(\w+)"', general_tab) == themes
    # Motyw systemu z prefers-color-scheme, także po zmianie w trakcie; ciemny przez klasę dark na body
    assert 'window.matchMedia("(prefers-color-scheme: dark)")' in script
    assert 'DARK_SCHEME.addEventListener("change"' in script
    assert 'document.body.classList.toggle("dark", theme === "dark")' in script
    # Podkład i granice działek według motywu na mapie i mini-mapie (styl przy tworzeniu i zmiana w trakcie)
    assert script.count("paint: BASEMAP_PAINT[themeName()]") == 2
    assert script.count('"line-color": PARCEL_LINE_COLOR[themeName()]') == 2
    assert "for (const target of [map, minimap])" in script
    paints = re.search(r"^const BASEMAP_PAINT = \{(.*?)^\};", script, flags=re.DOTALL | re.MULTILINE).group(1)
    light, dark = (dict(re.findall(r'"([\w-]+)": (-?[\d.]+)', line)) for line in paints.strip().splitlines())
    assert light.keys() == dark.keys()
    assert float(dark["raster-brightness-max"]) < float(light["raster-brightness-max"])


def test_interface_colors_come_from_css_variables_with_dark_values():
    style = (WEB / "style.css").read_text(encoding="utf-8")
    blocks = {
        name: re.search(rf"^{re.escape(name)} \{{(.*?)^\}}", style, flags=re.DOTALL | re.MULTILINE).group(1)
        for name in (":root", "body.dark")
    }
    variables = {name: set(re.findall(r"(--[\w-]+):", block)) for name, block in blocks.items()}
    rest = style.replace(blocks[":root"], "").replace(blocks["body.dark"], "")

    # Poza blokami zmiennych nie ma kolorów wpisanych na sztywno – ciemny motyw podmienia tylko zmienne
    assert not re.findall(r"#[0-9a-fA-F]{3,6}\b|rgba?\(", rest)
    # Każda zmienna koloru jasnego motywu ma wartość ciemną (poza rozmiarami i kolorami wspólnymi)
    shared = {"--bar-height", "--panel-width", "--accent", "--on-accent"}
    assert variables[":root"] - shared == variables["body.dark"]
    assert "color-scheme: dark;" in blocks["body.dark"]


def test_import_banner_counts_heights_apart_from_objects():
    from spacerownik.api.app import ImportStepResponse
    from spacerownik.importers.initial import HEIGHTS_STEP

    script = (WEB / "app.js").read_text(encoding="utf-8")

    # Nazwa kroku wysokości jak w zasileniu – inaczej wysokości liczyłyby się drugi raz jako obiekty
    assert re.search(r'^const HEIGHTS_STEP = "([^"]+)";', script, flags=re.MULTILINE).group(1) == HEIGHTS_STEP
    assert {"name", "saved"} <= set(ImportStepResponse.model_fields)
    assert "state.results.filter((result) => result.name !== HEIGHTS_STEP)" in script
    assert "Baza zasilona: ${number(objects)} obiektów${heightsText}." in script


def test_3d_building_layer_reads_attributes_present_in_building_tiles():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    # Nazwa atrybutu to alias (… AS wysokosc) albo nazwa kolumny (t.rodzaj)
    attributes = {part.split()[-1].removeprefix("t.") for part in LAYERS[TileLayer.BUDYNKI].attributes.split(",")}

    # Bryła dopuszczalnej zabudowy czyta właściwości z /api/parcel/envelope, nie z kafelków
    envelope = set(map_api.EnvelopePropertiesResponse.model_fields)

    used = set(re.findall(r'\["get", "([a-z_]+)"\]', script))

    assert {"id_budynku", "wysokosc", "zrodlo_wysokosci"} <= used
    for name in used - {"symbol"} - envelope:  # symbol to atrybut warstwy stref
        assert name in attributes, name


def test_3d_view_toggle_and_height_legend_exist_with_fallback_height_as_in_database():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    for element_id in ("view-3d", "height-legend"):
        assert f'id="{element_id}"' in index
        assert f'$("{element_id}")' in script
    assert '"fill-extrusion"' in script
    # Bryła budynku bez wysokości ma tyle, ile przeliczenie daje bez danych LoD1
    assert re.search(r"const FALLBACK_HEIGHT_M = ([\d.]+);", script).group(1) == f"{DEFAULT_HEIGHT_M:g}"


def _walk_settings(script: str) -> dict[str, dict[str, float]]:
    """Ustawienia spaceru z WALK_SETTINGS w app.js: wartość domyślna, zakres i krok."""
    block = re.search(r"const WALK_SETTINGS = \{(.*?)\n\};", script, flags=re.DOTALL).group(1)
    pattern = (
        r'(\w+): \{ label: "[^"]+", unit: "[^"]*", '
        r"value: ([\d.]+), min: ([\d.]+), max: ([\d.]+), step: ([\d.]+) \}"
    )
    return {
        name: dict(zip(("value", "min", "max", "step"), map(float, numbers), strict=True))
        for name, *numbers in re.findall(pattern, block)
    }


def test_walk_settings_defaults_lie_in_their_ranges():
    settings = _walk_settings((WEB / "app.js").read_text(encoding="utf-8"))

    # Górny kąt wzroku nie jest ustawieniem (stała WALK_MAX_PITCH)
    assert set(settings) == {"walkSpeed", "runSpeed", "mouseSensitivity", "turnSpeed", "driveSpeed", "stopPause"}
    for name, setting in settings.items():
        assert setting["min"] <= setting["value"] <= setting["max"], name
        assert setting["step"] > 0, name
    # Prędkości z oceny prototypu; czułość w skali jak w grach (setna część to stopnie na piksel)
    assert (settings["walkSpeed"]["value"], settings["runSpeed"]["value"]) == (10, 30)
    assert (settings["mouseSensitivity"]["min"], settings["mouseSensitivity"]["max"]) == (5, 100)


def test_settings_dialog_with_tabs_and_storage_are_wired():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    for element_id in ("settings-open", "settings", "settings-walk", "settings-reset", "settings-close"):
        assert f'id="{element_id}"' in index, element_id
        assert f'$("{element_id}")' in script, element_id
    # Okno modalne otwierane przyciskiem w górnym pasku, obok wyszukiwania
    assert '<dialog id="settings"' in index and "dialog.showModal()" in script
    bar = re.search(r'<header class="bar">(.*?)</header>', index, flags=re.DOTALL).group(1)
    assert 'id="search-open"' in bar and 'id="settings-open"' in bar
    # Zakładki i ich panele w parach
    tabs = re.findall(r'data-tab="(\w+)"', index)
    assert tabs == ["ogolne", "ruch", "kolorystyka", "dane", "oprogramie"]
    assert re.findall(r'data-panel="(\w+)"', index) == tabs
    for key in ("spacerownik.walkSettings", "spacerownik.generalSettings", "spacerownik.settingsTab"):
        assert f'"{key}"' in script, key
    assert "storedObject(WALK_SETTINGS_KEY)" in script and "localStorage.setItem(WALK_SETTINGS_KEY" in script
    # Pętla spaceru czyta ustawienia, a nie stałe
    for name in ("walkSpeed", "runSpeed", "mouseSensitivity", "turnSpeed"):
        assert f"walkSettings.{name}" in script, name


def test_research_info_switch_defaults_to_shown_and_hides_banner_and_panel_warnings():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    style = (WEB / "style.css").read_text(encoding="utf-8")

    assert 'id="setting-showResearchInfo"' in index and '$("setting-showResearchInfo")' in script
    assert re.search(r"^const GENERAL_SETTINGS = \{ showResearchInfo: true[,} ]", script, flags=re.MULTILINE)
    assert 'document.body.classList.toggle("hide-research", !generalSettings.showResearchInfo)' in script
    # Każda ramka z ostrzeżeniem o danych badawczych i baner z nim mają klasę research
    warnings = re.findall(r'el\("div", \{ class: "([^"]+)" \}, RESEARCH_DATA_WARNING\)', script)
    assert warnings and all(css == "warning research" for css in warnings)
    assert "showBanner(RESEARCH_DATA_WARNING, { research: true })" in script
    assert "body.hide-research .banner.research" in style and "body.hide-research .warning.research" in style


def test_minimap_elements_and_switch_in_walk_tab_are_on_by_default():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    for element_id in ("minimap", "setting-showMinimap"):
        assert f'id="{element_id}"' in index, element_id
        assert f'$("{element_id}")' in script, element_id
    assert 'container: "minimap-map"' in script
    # Strzałka spacerowicza to znacznik MapLibre na mini-mapie (zostaje w jego miejscu po przesunięciu mapy)
    assert 'new maplibregl.Marker({ element: el("div", { class: "minimap-arrow" })' in script
    assert ".setRotation(walk.bearing)" in script
    # Przełącznik w zakładce Ruch, domyślnie włączony (zapis z ustawieniami ogólnymi, bo to wartość logiczna)
    walk_tab = re.search(r'<section data-panel="ruch"(.*?)</section>', index, flags=re.DOTALL).group(1)
    assert 'id="setting-showMinimap"' in walk_tab
    assert re.search(r"^const GENERAL_SETTINGS = \{[^}]*showMinimap: true", script, flags=re.MULTILINE)
    # Mini-mapa idzie za spacerowiczem przy każdym ustawieniu kamery spaceru
    camera = re.search(r"function placeWalkCamera\(\) \{(.*?)\n\}", script, flags=re.DOTALL).group(1)
    assert "updateMinimap();" in camera


def test_minimap_drags_without_rotation_and_reuses_versioned_tile_sources():
    script = (WEB / "app.js").read_text(encoding="utf-8")

    minimap = re.search(r"function createMinimap\(\) \{(.*?)\n\}", script, flags=re.DOTALL).group(1)
    # Przeciąganie i zoom; bez obrotu i pochylenia (północ u góry), klawiatury (WASD) i podwójnego kliknięcia
    for gesture in ("dragRotate", "pitchWithRotate", "touchPitch", "keyboard", "doubleClickZoom"):
        assert f"{gesture}: false," in minimap, gesture
    assert "interactive: false" not in minimap
    assert "created.touchZoomRotate.disableRotation();" in minimap
    # Przeciągnięcie wyłącza śledzenie, kliknięcie (bez przeciągania) przenosi spacerowicza
    assert 'created.on("dragstart", () => setMinimapFollow(false));' in minimap
    assert "startWalk(event.lngLat, walk.bearing)" in minimap
    assert 'dzialki: tileSource("dzialki")' in minimap and 'budynki: tileSource("budynki")' in minimap
    assert "osm: OSM_SOURCE" in minimap and "osm: OSM_SOURCE" in script.replace(minimap, "")


def test_minimap_buttons_resize_handle_and_stored_view_within_limits():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    style = (WEB / "style.css").read_text(encoding="utf-8")

    def constant(name: str) -> float:
        return float(re.search(rf"^const {name} = ([\d.]+);", script, flags=re.MULTILINE).group(1))

    # Przyciski z ikonami (SVG, bez tekstu) i uchwyt rozmiaru
    for element_id in ("minimap-zoom-in", "minimap-zoom-out", "minimap-center", "minimap-resize"):
        button = re.search(rf'<button id="{element_id}"[^>]*>(.*?)</button>', index, flags=re.DOTALL).group(1)
        assert "<svg" in button and not re.sub(r"<[^>]+>", "", button).strip(), element_id
        assert f'$("{element_id}")' in script, element_id
    # Rozmiar od podstawowego do dwukrotności w każdym wymiarze, podstawa z CSS
    assert constant("MINIMAP_MAX_SCALE") == 2
    assert "clamp((box.right - moved.clientX) / base, 1, MINIMAP_MAX_SCALE)" in script
    assert "clamp((box.bottom - moved.clientY) / base, 1, MINIMAP_MAX_SCALE)" in script
    assert '"--minimap-size"' in script and "--minimap-size: 200px;" in style
    # Zoom domyślny w zakresie; zoom i skala zapamiętane w przeglądarce
    assert constant("MINIMAP_ZOOM_MIN") <= constant("MINIMAP_ZOOM") <= constant("MINIMAP_ZOOM_MAX")
    assert 'const MINIMAP_KEY = "spacerownik.minimap";' in script
    assert "localStorage.setItem(MINIMAP_KEY" in script and "storedObject(MINIMAP_KEY)" in script


def test_walk_mode_elements_exist_with_eye_height():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    for element_id in ("walk-start", "walk-stop", "walk-bar", "walk-heading"):
        assert f'id="{element_id}"' in index, element_id
        assert f'$("{element_id}")' in script, element_id
    assert re.search(r"^const EYE_HEIGHT_M = 1\.7;", script, flags=re.MULTILINE)
    assert '"Spacer stąd"' in script


def test_walk_starts_before_building_from_panels_and_resumes_stored_place():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    # Panel budynku i panel działki wybranej po adresie startują przed budynkiem, działka – ze swojego środka
    assert script.count('"Spacer przed budynkiem"') == 2
    assert "walkBeforeBuilding(building.geometry)" in script
    assert "walkToAddress(addressPoint, addressBuilding)" in script
    # Wyszukiwarka przekazuje punkt adresowy i budynek pod adresem z wyniku /api/search
    assert "addressPoint: { lng: result.lon, lat: result.lat }" in script
    assert "addressBuilding: result.id_budynku" in script
    assert {"lon", "lat", "id_budynku"} <= set(map_api.SearchResultResponse.model_fields)
    # Zapamiętane miejsce spaceru i powrót do niego
    assert 'id="walk-resume"' in index and '$("walk-resume")' in script
    assert 'const WALK_PLACE_KEY = "spacerownik.walkPlace";' in script
    assert "localStorage.setItem(WALK_PLACE_KEY" in script and "storedObject(WALK_PLACE_KEY)" in script


def test_wall_collision_constants_fit_walk_start_and_fastest_step():
    script = (WEB / "app.js").read_text(encoding="utf-8")

    def constant(name: str) -> float:
        return float(re.search(rf"^const {name} = ([\d.]+);", script, flags=re.MULTILINE).group(1))

    # Start przed budynkiem i punkt adresowy odsunięty od ściany nie mogą być od razu zablokowane
    margin = constant("WALL_MARGIN_M")
    assert 0 < margin < constant("ADDRESS_MIN_OFFSET_M") < constant("WALK_START_DISTANCE_M")
    # Lista obrysów obejmuje drogę do odświeżenia i najdłuższy krok (największa prędkość biegu, klatka 0,1 s)
    longest_step = _walk_settings(script)["runSpeed"]["max"] * 0.1
    assert "Math.min((now - walk.last) / 1000, 0.1)" in script
    assert constant("COLLISION_RADIUS_M") > constant("COLLISION_REFRESH_M") + longest_step + margin


def test_wall_collision_switch_and_walk_step_use_building_tiles():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    walk_tab = re.search(r'<section data-panel="ruch"(.*?)</section>', index, flags=re.DOTALL).group(1)
    assert 'id="setting-walkCollision"' in walk_tab and '$("setting-walkCollision")' in script
    assert re.search(r"^const GENERAL_SETTINGS = \{[^}]*walkCollision: true", script, flags=re.MULTILINE)
    # Krok spaceru przechodzi przez kolizję, a obrysy pochodzą z kafelków budynków
    step = re.search(r"function stepWalk\(now\) \{(.*?)\n\}", script, flags=re.DOTALL).group(1)
    assert "moveWalker(" in step and "walk.lng +=" not in step
    move = re.search(r"function moveWalker\(dLng, dLat\) \{(.*?)\n\}", script, flags=re.DOTALL).group(1)
    assert "generalSettings.walkCollision" in move and "blockedByWall(" in move
    assert 'map.querySourceFeatures("budynki", { sourceLayer: "budynki" })' in script
    # Przeniesienie spacerowicza i nowe kafelki budynków odświeżają listę obrysów
    assert re.search(r"function startWalk\(.*\) \{\s+walls = null;", script)
    assert 'event.sourceId === "budynki" && event.tile) walls = null;' in script


def test_walk_start_constants_are_reasonable():
    script = (WEB / "app.js").read_text(encoding="utf-8")

    def constant(name: str) -> float:
        return float(re.search(rf"^const {name} = ([\d.]+);", script, flags=re.MULTILINE).group(1))

    # Wyjście za obrys co 1 m i 5 m odstępu od ściany; zapis miejsca spaceru co 2 s
    assert constant("WALK_EXIT_STEP_M") == 1
    assert constant("WALK_START_DISTANCE_M") == 5
    assert 0 < constant("ADDRESS_MIN_OFFSET_M") < constant("WALK_START_DISTANCE_M")
    assert constant("WALK_PLACE_SAVE_MS") == 2000


def test_walk_mode_restores_map_and_keeps_camera_below_horizontal():
    script = (WEB / "app.js").read_text(encoding="utf-8")

    # Te same gesty są wyłączane przy wejściu i włączane przy wyjściu (jedna lista)
    assert "for (const name of WALK_HANDLERS) map[name].disable();" in script
    assert "for (const name of WALK_HANDLERS) map[name].enable();" in script
    handlers = re.search(r"const WALK_HANDLERS = \[(.*?)\];", script, flags=re.DOTALL).group(1)
    assert {"dragPan", "dragRotate", "scrollZoom", "keyboard"} <= set(re.findall(r'"(\w+)"', handlers))
    # Od 89,25° MapLibre stawia środek 10 km przed kamerą – górny kąt wzroku na stałe poniżej
    low, start = map(int, re.search(r"const WALK_PITCH = \{ min: (\d+), start: (\d+) \};", script).groups())
    high = int(re.search(r"^const WALK_MAX_PITCH = (\d+);", script, flags=re.MULTILINE).group(1))
    assert low <= start <= high < 89.25
    # maxPitch mapy w spacerze to górny kąt wzroku z zapasem
    assert "map.setMaxPitch(WALK_MAX_PITCH + WALK_PITCH_MARGIN);" in script
    # Każde ustawienie kamery poprzedza zerowanie wysokości środka mapy
    assert re.search(
        r"map\.setCenterElevation\(0\);\s+map\.jumpTo\(\s+map\.calculateCameraOptionsFromCameraLngLatAltRotation",
        script,
    )
    # Ustawienia mapy sprzed spaceru wracają po wyjściu
    restored = ("setMaxPitch(saved.maxPitch)", "setMaxZoom(saved.maxZoom)", "setCenterClampedToGround(saved.clamped)")
    for setter in restored:
        assert setter in script, setter


def test_about_tab_links_user_guide_names_author_and_shows_version_from_health():
    from spacerownik.api.app import HealthResponse

    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    about = re.search(r'<section data-panel="oprogramie"(.*?)</section>', index, flags=re.DOTALL).group(1)
    assert re.findall(r"<h3>(.*?)</h3>", about) == ["Spacerownik", "Instrukcja", "O autorze", "Dane"]
    # Instrukcja i kod źródłowy w nowej karcie, bez dostępu strony docelowej do okna aplikacji
    links = re.findall(r'<a (?:id="[\w-]+" )?href="([^"]+)" target="_blank"\s+rel="noopener">', about)
    repository = "https://github.com/olimo54323/Spacerownik"
    guide = "https://olimo54323.github.io/Spacerownik/user-guide/"
    assert links == [repository, guide]
    assert "<p>Grzegorz Urbański</p>" in about
    # Wersja z /api/health (pole odpowiedzi), czytana przy pokazaniu zakładki
    assert 'health: "/api/health"' in script and "wersja" in HealthResponse.model_fields
    assert '$("about-version")' in script and 'id="about-version"' in about
    assert 'if (tab === "oprogramie") renderAboutVersion();' in script
    assert "target.textContent = body.wersja;" in script


def test_mode_buttons_in_bar_and_walk_menu_with_three_starts():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    # Tryby na środku paska między wyszukiwaniem a ustawieniami, nieaktywne do wczytania mapy
    bar = re.search(r'<header class="bar">(.*?)</header>', index, flags=re.DOTALL).group(1)
    buttons = re.findall(r'<button id="([\w-]+)" class="mode"', bar)
    assert buttons == ["mode-map", "walk-start", "route-start"]
    assert bar.index('id="search-open"') < bar.index('class="modes"') < bar.index('id="settings-open"')
    modes = re.search(r"^const MODE_BUTTONS = \[(.*?)\];", script, flags=re.MULTILINE).group(1)
    assert re.findall(r'"([\w-]+)"', modes) == buttons
    assert "for (const id of MODE_BUTTONS) $(id).disabled = false;" in script
    # Przyciski trybów nie zostały w okienku warstw
    layers = re.search(r'<section class="layers"(.*?)</section>', index, flags=re.DOTALL).group(1)
    assert not any(f'id="{button}"' in layers for button in buttons) and 'id="walk-resume"' not in layers
    # Dymek Spacer: ostatnie miejsce, wskazanie na mapie, środek widoku – każda opcja obsłużona
    menu = re.search(r'<div id="walk-menu"(.*?)</div>', index, flags=re.DOTALL).group(1)
    options = re.findall(r'<button id="([\w-]+)" type="button" role="menuitem">', menu)
    assert options == ["walk-resume", "walk-pick", "walk-center"]
    for option in options:
        assert f'$("{option}").addEventListener("click"' in script, option
    assert '$("walk-resume").disabled = !storedWalkPlace();' in script
    # Wskazanie: następne kliknięcie mapy zaczyna spacer (przed trybem trasy), Esc przerywa
    assert "if (walkPicking) return walkFromPoint(event);" in script
    assert script.index("if (walkPicking) return") < script.index("if (routeMode) return addRoutePoint")
    assert "else if (walkPicking) setWalkPicking(false);" in script
    # Kliknięty budynek: spacer przed nim od strony kliknięcia (jak od punktu adresowego)
    assert "walkBeforeBuilding(building.geometry, event.lngLat)" in script
    # Stan przycisków przy każdej zmianie trybu: spacer, jego koniec, tryb trasy, jazda
    for function in ("startWalk", "stopWalk", "setRouteMode", "startDrive"):
        body = re.search(rf"function {function}\(.*?\) \{{(.*?)\n\}}", script, flags=re.DOTALL).group(1)
        assert "updateModeButtons();" in body, function


def test_basemap_switch_hides_osm_on_map_and_minimap_over_theme_background():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    layers = re.search(r'<section class="layers"(.*?)</section>', index, flags=re.DOTALL).group(1)
    assert re.findall(r'data-layer="(\w+)"', layers)[0] == "podklad"
    assert 'const BASEMAP_KEY = "spacerownik.basemap";' in script
    assert 'localStorage.setItem(BASEMAP_KEY, on ? "1" : "0");' in script
    # Podkład na mapie i mini-mapie z widocznością ze stanu, nad tłem w kolorze motywu
    background = '{ id: "tlo", type: "background", paint: { "background-color": BACKGROUND_COLOR[themeName()] } }'
    basemap = '{ id: "osm", type: "raster", source: "osm", layout: basemapLayout(), paint: BASEMAP_PAINT[themeName()] }'
    assert script.count(f"{background},\n        {basemap},") == 2
    assert 'target?.setLayoutProperty("osm", "visibility", basemapLayout().visibility)' in script
    assert 'target.setPaintProperty("tlo", "background-color", BACKGROUND_COLOR[theme]);' in script
    colors = re.search(r"^const BACKGROUND_COLOR = \{(.*?)\};", script, flags=re.MULTILINE).group(1)
    assert set(re.findall(r"(\w+): \"#[0-9a-f]{6}\"", colors)) == {"light", "dark"}


def test_economy_graphics_setting_defaults_to_full_and_limits_rendering():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    def constant(name: str) -> float:
        return float(re.search(rf"^const {name} = ([\d.]+);", script, flags=re.MULTILINE).group(1))

    graphics = re.findall(r'"(\w+)"', re.search(r"^const GRAPHICS = \[(.*?)\];", script, flags=re.MULTILINE).group(1))
    assert graphics == ["full", "economy"]
    assert re.search(r'^const GENERAL_SETTINGS = \{[^}]*graphics: "full"', script, flags=re.MULTILINE)
    general_tab = re.search(r'<section data-panel="ogolne"(.*?)</section>', index, flags=re.DOTALL).group(1)
    assert re.findall(r'name="graphics" value="(\w+)"', general_tab) == graphics
    # Opis w zakładce Ogólne zgodny ze stałymi
    max_pitch = constant("ECONOMY_MAX_PITCH")
    assert f"górny kąt wzroku {max_pitch:.0f}°" in general_tab
    assert f"od zoomu {constant('ECONOMY_BUILDING_3D_MIN_ZOOM'):.0f}" in general_tab
    # Niższy kąt wzroku nadal od dolnego kąta i od kąta startu do górnego; spacer najwyżej ok. 30 klatek/s
    low = int(re.search(r"const WALK_PITCH = \{ min: (\d+), start: \d+ \};", script).group(1))
    assert low < max_pitch < constant("WALK_MAX_PITCH")
    assert 1000 / 34 <= constant("ECONOMY_FRAME_MS") <= 1000 / 30
    assert constant("ECONOMY_PIXEL_RATIO") == 1 and constant("ECONOMY_TILE_CACHE_ZOOM_LEVELS") >= 1
    # Pochylenie w spacerze i jeździe ograniczone kątem zależnym od grafiki, a nie stałą
    assert "WALK_PITCH.min, WALK_MAX_PITCH" not in script and "WALK_PITCH.min, walkMaxPitch()" in script
    assert '$("walk-max-pitch").textContent' in script and 'id="walk-max-pitch"' in index
    # Opcje konstruktora mapy i mini-mapy, zmiana w trakcie na obu mapach i zoom brył 3D
    assert script.count("...graphicsMapOptions(),") == 2
    assert "target?.setPixelRatio(economy ? ECONOMY_PIXEL_RATIO : null)" in script
    assert "map.setLayerZoomRange(BUILDING_3D_LAYER, economy ? ECONOMY_BUILDING_3D_MIN_ZOOM : 0" in script
    step = re.search(r"function stepWalk\(now\) \{(.*?)\n\}", script, flags=re.DOTALL).group(1)
    assert "economyGraphics() && now - walk.last < ECONOMY_FRAME_MS" in step
    assert 'if (name === "graphics") applyGraphics();' in script


def test_tile_addresses_carry_tile_version_against_stale_browser_cache():
    script = (WEB / "app.js").read_text(encoding="utf-8")

    # Kafelki są w pamięci przeglądarki (TILE_CACHE_CONTROL), więc adres musi się zmienić razem z atrybutami
    assert "max-age" in map_api.TILE_CACHE_CONTROL
    assert re.search(r"^const TILE_VERSION = \d+;", script, flags=re.MULTILINE)
    addresses = re.findall(r"`\$\{window\.location\.origin\}\$\{API\.tiles\}[^`]*`", script)
    assert len(addresses) == 2, addresses  # źródło warstwy i przeładowanie po zasileniu
    for address in addresses:
        assert "?v=${TILE_VERSION}" in address, address


def test_height_excess_toggle_colours_buildings_by_tile_attribute():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    attributes = LAYERS[TileLayer.BUDYNKI].attributes

    assert 'id="height-excess"' in index and '$("height-excess")' in script
    assert "AS przekroczona_wysokosc" in attributes
    assert '["get", "przekroczona_wysokosc"]' in script
    # Kolorowanie obejmuje budynki płaskie (2D) i bryły (3D)
    assert '"fill-color": buildingColor()' in script
    assert re.search(r"function buildingColor\(\) \{\s+return excessOn \? excessColor\(\)", script)
    assert re.search(r"excessOn\s+\? excessColor\(\)\s+: \[", script)


def test_compliance_section_knows_every_status_and_parameter_of_api():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    fields = set(map_api.IndicatorResponse.model_fields)

    # Status bez etykiety albo parametr bez nazwy pokazałby w panelu surową wartość z API
    for value in [*ComplianceStatus, *Parameter]:
        assert re.search(rf"^  {value.value}: \[", script, flags=re.MULTILINE), value
    for field in ("parametr", "limit", "wartosc", "status", "szacowana"):
        assert field in fields
        assert f"indicator.{field}" in script
    assert "wysokosc_kondygnacji_m" in map_api.ParcelComplianceResponse.model_fields
    assert "compliance?.wysokosc_kondygnacji_m" in script


def test_envelope_layer_and_toggle_read_existing_envelope_properties():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    properties = set(map_api.EnvelopePropertiesResponse.model_fields)

    assert 'id="envelope-3d"' in index and '$("envelope-3d")' in script
    used = set(re.findall(r"limits\.([a-z_0-9]+)", script)) | {"wysokosc_m", "lokalny_id", "oznaczenie"}
    assert {"maks_pole_zabudowy_m2", "maks_powierzchnia_kondygnacji_m2"} <= used
    for name in used:
        assert name in properties, name
    # Bryła wyciągnięta do limitu wysokości z właściwości obiektu
    assert '"fill-extrusion-height": ["get", "wysokosc_m"]' in script


def test_data_tab_lists_status_counts_and_uploads_files_of_known_datasets():
    from spacerownik.api.app import ImportStatusResponse
    from spacerownik.importers.initial import INITIAL_KIND, FileDataset

    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")

    assert 'id="data-sets"' in index and '$("data-sets")' in script
    sets = re.findall(r'\{ label: "[^"]+", count: "(\w+)"(?:, file: "(\w+)", accept: "([^"]+)")? \}', script)
    # Liczby z pól stanu danych, zbiory z pliku i rozszerzenia jak w API
    assert {count for count, _, _ in sets} <= set(map_api.DataStatusResponse.model_fields)
    files = {kind: accept for _, kind, accept in sets if kind}
    assert files == {dataset.value: ",".join(dataset.extensions) for dataset in FileDataset}
    assert re.search(r'^const INITIAL_KIND = "(\w+)";', script, flags=re.MULTILINE).group(1) == INITIAL_KIND
    assert "kind" in ImportStatusResponse.model_fields
    # Plik jako surowe ciało PUT z nazwą w parametrze; postęp wysyłania i importu na banerze
    assert 'request.open("PUT", url)' in script and 'url.searchParams.set("nazwa", file.name)' in script
    assert 'request.upload.addEventListener("progress"' in script
    assert "Zaimportowano ${title}: ${number(objects)} obiektów${heightsText}.${note}" in script


def _object_keys(script: str, name: str) -> set[str]:
    """Klucze obiektu `const NAME = { klucz: "tekst", ... };` z app.js."""
    block = script.split(f"const {name} = {{")[1].split("};")[0]
    return set(re.findall(r"(\w+): \"", block))


def test_route_panel_matches_route_api_and_draws_route_layer():
    from spacerownik.api.route import LegResponse, RouteRequest, RouteResponse
    from spacerownik.routing.search import Metric
    from spacerownik.routing.stops import MAX_STOPS, Ending, OrderMethod

    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    section = script.split("// --- trasa samochodowa ---")[1].split("// --- stan danych")[0]

    assert 'id="route-start"' in index and '$("route-start")' in script
    # Ciało żądania: pola modelu RouteRequest (koniec tylko przy stałym końcu trasy)
    body = section.split("const body = {")[1].split("};")[0]
    assert set(re.findall(r"^\s+(\w+):", body, flags=re.MULTILINE)) | {"koniec"} == set(RouteRequest.model_fields)
    assert "body.koniec = " in section
    # Opcje i limit jak w API, odczyt wyniku tylko z pól odpowiedzi
    assert _object_keys(script, "ROUTE_ENDINGS") == {ending.value for ending in Ending}
    assert _object_keys(script, "ROUTE_METRICS") == {metric.value for metric in Metric}
    assert _object_keys(script, "ROUTE_METHODS") == {method.value for method in OrderMethod}
    assert int(re.search(r"^const ROUTE_MAX_STOPS = (\d+);", script, flags=re.MULTILINE).group(1)) == MAX_STOPS
    assert set(re.findall(r"\b(?:result|routeResult)\.(\w+)", section)) <= set(RouteResponse.model_fields)
    assert set(re.findall(r"\bleg\.(\w+)", section)) <= set(LegResponse.model_fields)
    # Linia trasy na źródle GeoJSON w kolorze z ustawień; lista zapamiętana w przeglądarce
    assert 'trasa: { type: "geojson", data: EMPTY_COLLECTION, attribution: OSM_SOURCE.attribution }' in script
    assert 'id: "trasa-line"' in script and 'map.setPaintProperty("trasa-line", "line-color", colors.route)' in script
    assert 'const ROUTE_KEY = "spacerownik.route";' in script
    # Kliknięcie mapy i wynik wyszukiwania w trybie trasy dodają punkt
    assert "if (routeMode) return addRoutePoint(event.lngLat);" in script
    assert "addRoutePoint({ lng: result.lon, lat: result.lat }, resultLabel(result));" in script


def test_drive_mode_follows_route_result_with_its_own_keys_and_settings():
    from spacerownik.api.route import LegResponse, RouteResponse

    index = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    settings = _walk_settings(script)
    drive = script.split("// --- jazda trasą ---")[1].split("// --- stan danych")[0]

    # Pasek spaceru z elementami jazdy; przycisk jazdy w wyniku panelu Trasa
    bar = re.search(r'<div id="walk-bar"(.*?)</div>', index, flags=re.DOTALL).group(1)
    for element_id in ("drive-info", "drive-pause"):
        assert f'id="{element_id}"' in bar and f'$("{element_id}")' in script, element_id
    assert 'routeButton("Jedź trasą", () => startDrive(result))' in script
    # Prędkość i postój w ustawieniach ruchu, w zakresach, zmiana prędkości w ich granicach
    assert (settings["driveSpeed"]["value"], settings["stopPause"]["value"]) == (50, 3)
    assert 'setWalkSetting("driveSpeed", ' in drive
    for name in ("driveSpeed", "stopPause"):
        assert f"walkSettings.{name}" in drive, name
    # Jazda czyta tylko pola odpowiedzi /api/route
    assert set(re.findall(r"\bresult\.(\w+)", drive)) <= set(RouteResponse.model_fields)
    assert set(re.findall(r"\bleg\.(\w+)", drive)) <= set(LegResponse.model_fields)
    # Klawisze jazdy nie kolidują z klawiszami spaceru; strzałki spaceru służą w jeździe do rozglądania
    walk_keys = re.search(r"^const WALK_KEYS = \[(.*?)\];", script, flags=re.MULTILINE).group(1)
    drive_keys = re.search(r"^const DRIVE_KEYS = \{(.*?)\};", script, flags=re.MULTILINE).group(1)
    walk_keys, drive_keys = set(re.findall(r'"(\w+)"', walk_keys)), set(re.findall(r"(\w+): -?\d", drive_keys))
    assert drive_keys == {"Space", "Equal", "NumpadAdd", "Minus", "NumpadSubtract"}
    assert not drive_keys & walk_keys
    # Klatka spaceru oddaje jazdę stepDrive; oczy kierowcy niżej niż spacerowicza
    step = re.search(r"function stepWalk\(now\) \{(.*?)\n\}", script, flags=re.DOTALL).group(1)
    assert "if (walk.drive) {" in step and "stepDrive(dt);" in step
    eye = float(re.search(r"^const DRIVER_EYE_M = ([\d.]+);", script, flags=re.MULTILINE).group(1))
    assert 0 < eye < 1.7
