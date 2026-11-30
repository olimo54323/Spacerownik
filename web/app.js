// Interfejs mapy Spacerownika (2D i widok 3D budynków): warstwy wektorowe z /api/tiles, wyszukiwarka i panel działki lub budynku.
// Zwykły moduł ES bez budowania; MapLibre 6 (tylko ES) leży w vendor/ i sam ładuje swój worker obok siebie.
import * as maplibregl from "./vendor/maplibre-gl/maplibre-gl.mjs";

const API = {
  search: "/api/search",
  parcelAt: "/api/parcels/at",
  parcel: "/api/parcel",
  parcelCompliance: "/api/parcel/compliance",
  parcelEnvelope: "/api/parcel/envelope",
  building: "/api/building",
  zone: "/api/zone",
  regulation: "/api/regulation",
  dictionary: "/api/dictionary",
  dataStatus: "/api/data/status",
  importInitial: "/api/import/initial",
  importStatus: "/api/import/status",
  importFile: "/api/import/file",
  route: "/api/route",
  tiles: "/api/tiles",
  health: "/api/health",
};

const CENTER = [19.12, 50.81]; // Częstochowa
const START_ZOOM = 13;
// Kafelki API powyżej poziomu 16 są nadpróbkowywane z 16: precyzja ok. 10 cm wystarcza, a kafelków jest mniej
const TILE_MAX_ZOOM = 16;
const SEARCH_DELAY_MS = 250;
const IMPORT_POLL_MS = 2000;
// Krok zasilenia z wysokościami budynków (HEIGHTS_STEP w spacerownik.importers.initial): jego wiersze to wysokości
// budynków już policzonych w kroku warstw, więc baner podaje je osobno, a nie w liczbie obiektów
const HEIGHTS_STEP = "wysokości budynków";
// Rodzaj przebiegu zasilenia pustej bazy (INITIAL_KIND w spacerownik.importers.initial); inne to zbiory z pliku
const INITIAL_KIND = "initial";
// Zbiory w zakładce Dane: pole liczby w /api/data/status, a dla zbiorów z pliku rodzaj w PUT /api/import/file/{zbior}
// (FileDataset w spacerownik.importers.initial) i dozwolone rozszerzenia
const DATA_SETS = [
  { label: "Działki (WFS EGiB)", count: "dzialki" },
  { label: "Budynki (WFS EGiB)", count: "budynki" },
  { label: "Punkty adresowe (WFS EMUiA)", count: "adresy" },
  { label: "Plan ogólny (plik GML)", count: "akty", file: "plan", accept: ".gml" },
  { label: "Bryły LoD1 (paczka ZIP albo GML)", count: "budynki_lod1", file: "citygml", accept: ".zip,.gml" },
  { label: "Drogi OSM (JSON z Overpass)", count: "drogi_krawedzie", file: "osm", accept: ".json" },
];
const FILE_DATASET_TITLES = { plan: "plan ogólny", citygml: "bryły LoD1", osm: "drogi OSM" };

// Poziom minimalny warstwy jak w spacerownik.queries.tiles – poniżej API zwraca pusty kafelek
const TILE_LAYERS = { strefy: 10, regulacje: 12, dzialki: 14, budynki: 14 };
// Wersja kafelków w adresie: kafelki są w pamięci przeglądarki przez godzinę (Cache-Control), więc po zmianie
// atrybutów warstwy w spacerownik.queries.tiles stare kafelki mieszałyby się z nowymi – wtedy podbić wersję
const TILE_VERSION = 2;

// Widok 3D: bryły budynków o wysokości z kafelka (atrybuty wysokosc i zrodlo_wysokosci) na mapie pochylonej o PITCH_3D
const BUILDING_3D_LAYER = "budynki-3d";
const PITCH_3D = 55;
// Wysokość budynku bez przeliczonej wysokości, jak DEFAULT_HEIGHT_M w spacerownik.db.heights
const FALLBACK_HEIGHT_M = 3;
const VIEW_3D_KEY = "spacerownik.view3d";

// Kolorystyka (okno Ustawienia, zakładka Kolorystyka): kolory (#rrggbb) i krycie (0–1) budynków, wyboru i bryły
// dopuszczalnej zabudowy; wartość domyślna, zapamiętywane w przeglądarce. Przekroczenia w fiolecie, żeby nie mylić
// ich z kolorem wyboru
const COLOR_SETTINGS = {
  building: { label: "Budynki 2D", type: "color", value: "#9c7b62" },
  buildingOpacity: { label: "Budynki 2D – krycie", type: "opacity", value: 0.6 },
  lod1: { label: "Bryły 3D – wysokość z LoD1", type: "color", value: "#9c7b62" },
  domyslna: { label: "Bryły 3D – wysokość szacowana", type: "color", value: "#e08a3c" },
  noHeight: { label: "Bryły 3D – brak wysokości", type: "color", value: "#a0a0a0" },
  building3dOpacity: { label: "Bryły 3D – krycie", type: "opacity", value: 0.85 },
  excess: { label: "Przekroczenia – ponad limit", type: "color", value: "#8e44ad" },
  withinLimit: { label: "Przekroczenia – w limicie", type: "color", value: "#5b9b6b" },
  notAssessed: { label: "Przekroczenia – bez oceny", type: "color", value: "#bdbdbd" },
  selected: { label: "Wybrany obiekt", type: "color", value: "#d1495b" },
  envelope: { label: "Bryła dopuszczalnej zabudowy", type: "color", value: "#2f7dd1" },
  envelopeOpacity: { label: "Bryła dopuszczalnej zabudowy – krycie", type: "opacity", value: 0.25 },
  route: { label: "Trasa samochodowa", type: "color", value: "#1f6feb" },
};
const COLOR_SETTINGS_KEY = "spacerownik.colorSettings";
const HEX_COLOR = /^#[0-9a-f]{6}$/i;

// Bryła dopuszczalnej zabudowy (/api/parcel/envelope): części wybranej działki w strefach wyciągnięte do limitu
// wysokości strefy; tylko w widoku 3D, gdy włączony przełącznik
const ENVELOPE_LAYERS = ["bryla-3d", "bryla-line"];
const ENVELOPE_KEY = "spacerownik.envelope";
const EMPTY_COLLECTION = { type: "FeatureCollection", features: [] };

// Przekroczenia wysokości: budynki w 2D i 3D w kolorze stanu z atrybutu kafelka przekroczona_wysokosc
// (wysokość budynku wobec limitu strefy w jego punkcie wewnętrznym); kolory w COLOR_SETTINGS
const EXCESS_KEY = "spacerownik.heightExcess";

// Tryb spaceru: kamera na wysokości oczu nad punktem, ruch klawiszami i obrót myszą (rozpoznanie E7.0).
// Podłożem jest podkład OSM i płaskie warstwy mapy, budynki są bryłami jak w widoku 3D
const EYE_HEIGHT_M = 1.7;
// Ustawienia ruchu w spacerze (okno Ustawienia, zakładka Ruch): wartość domyślna i zakres suwaka; zapamiętywane
// w przeglądarce. Prędkości to przemieszczanie się po mieście, a nie symulacja kroku pieszego (ok. 1,4 m/s)
const WALK_SETTINGS = {
  walkSpeed: { label: "Prędkość chodu", unit: "m/s", value: 10, min: 1, max: 50, step: 1 },
  runSpeed: { label: "Prędkość z Shift", unit: "m/s", value: 30, min: 2, max: 100, step: 1 },
  // Skala jak w grach; setna część to stopnie obrotu na piksel ruchu myszy (20 → 0,2°/px)
  mouseSensitivity: { label: "Czułość myszy", unit: "", value: 20, min: 5, max: 100, step: 1 },
  turnSpeed: { label: "Obrót strzałkami", unit: "°/s", value: 60, min: 15, max: 180, step: 5 },
  // Jazda trasą z panelu Trasa: jedna prędkość na całej trasie i postój na każdym przystanku
  driveSpeed: { label: "Prędkość jazdy", unit: "km/h", value: 50, min: 10, max: 300, step: 10 },
  stopPause: { label: "Postój na przystanku", unit: "s", value: 3, min: 0, max: 30, step: 1 },
};
const WALK_SETTINGS_KEY = "spacerownik.walkSettings";
// Ustawienia ogólne (zakładka Ogólne) i ostatnio otwarta zakładka okna ustawień
// showMinimap i walkCollision są w zakładce Ruch, ale jako przełączniki (wartości logiczne) zapisują się
// z ustawieniami ogólnymi; theme to motyw interfejsu z listy THEMES ("system" – według ustawień systemu),
// graphics – grafika z listy GRAPHICS ("economy" – oszczędna dla słabszych komputerów)
const THEMES = ["system", "light", "dark"];
const GRAPHICS = ["full", "economy"];
const GENERAL_SETTINGS = { showResearchInfo: true, showMinimap: true, walkCollision: true, theme: "system", graphics: "full" };
// Ciemny motyw: podkład OSM przyciemniony i odbarwiony (ten sam podkład, bez innego dostawcy kafelków), granice
// działek rozjaśnione, żeby były widoczne na ciemnym tle; kolory budynków są w Kolorystyce
const BASEMAP_PAINT = {
  light: { "raster-saturation": -0.6, "raster-brightness-max": 1, "raster-contrast": 0 },
  dark: { "raster-saturation": -0.8, "raster-brightness-max": 0.55, "raster-contrast": 0.1 },
};
const PARCEL_LINE_COLOR = { light: "#4a4a4a", dark: "#b8c0c8" };
const DARK_SCHEME = window.matchMedia("(prefers-color-scheme: dark)");
const GENERAL_SETTINGS_KEY = "spacerownik.generalSettings";
const SETTINGS_TAB_KEY = "spacerownik.settingsTab";
const PITCH_DEG_S = 30;
// Dolny kąt wzroku i pochylenie na starcie spaceru
const WALK_PITCH = { min: 60, start: 85 };
// Górny kąt wzroku na stałe: od 89,25° MapLibre stawia środek mapy 10 km przed kamerą (E7.0), a test
// w przeglądarce pokazał, że powyżej 89° widok się rozpada
const WALK_MAX_PITCH = 89;
// Kamera 1,7 m nad ziemią to zoom ok. 21,5 (więcej na dużym ekranie); przy maxZoom 20 MapLibre podniósłby kamerę
const WALK_MAX_ZOOM = 24;
// Zapas maxPitch mapy ponad górny kąt wzroku, żeby MapLibre nie przycinał kamery
const WALK_PITCH_MARGIN = 5;
// Grafika oszczędna (zakładka Ogólne): piksel mapy równy pikselowi CSS (na ekranie o gęstości 2 czterokrotnie mniej
// pikseli do narysowania), w spacerze i jeździe ok. 30 klatek/s, niższy górny kąt wzroku (mniej kafelków przy
// horyzoncie), bryły budynków dopiero od zoomu 15 i kafelki spoza widoku tylko z jednego poziomu zoomu (domyślnie
// w MapLibre 5; ustawiane przy tworzeniu mapy, więc działa po odświeżeniu strony)
const ECONOMY_PIXEL_RATIO = 1;
// Klatki spaceru po krótszym odstępie są pomijane; 30 ms, a nie 33 ms, bo przy 60 Hz klatki są co 16,7 ms
const ECONOMY_FRAME_MS = 30;
const ECONOMY_MAX_PITCH = 80;
const ECONOMY_BUILDING_3D_MIN_ZOOM = 15;
const ECONOMY_TILE_CACHE_ZOOM_LEVELS = 1;
const METERS_PER_DEGREE = 111320;
// Start „przed budynkiem”: wyjście za obrys krokami co 1 m i odstęp od ściany
const WALK_EXIT_STEP_M = 1;
const WALK_START_DISTANCE_M = 5;
// Punkt adresowy bliżej środka obrysu niż tyle nie wskazuje strony ulicy
const ADDRESS_MIN_OFFSET_M = 1;
// Ostatnie miejsce spaceru (położenie, kierunek, pochylenie) zapisywane co tyle w trakcie spaceru i przy wyjściu
const WALK_PLACE_KEY = "spacerownik.walkPlace";
const WALK_PLACE_SAVE_MS = 2000;
// Mini-mapa w spacerze: północ u góry, środek w miejscu spacerowicza (ok. 300 m szerokości przy 200 px)
// Kolizja ze ścianami: odstęp oka od ściany, promień listy obrysów wokół spacerowicza i droga, po której lista
// jest odświeżana (promień musi objąć drogę do odświeżenia i najdłuższy krok jednej klatki)
const WALL_MARGIN_M = 0.4;
const COLLISION_RADIUS_M = 60;
const COLLISION_REFRESH_M = 20;
const MINIMAP_ZOOM = 17;
const MINIMAP_ZOOM_MIN = 13;
const MINIMAP_ZOOM_MAX = 19;
// Rozmiar mini-mapy: od podstawowego (--minimap-size w style.css) do dwukrotności w każdym wymiarze
const MINIMAP_MAX_SCALE = 2;
// Odstęp powiększonej mini-mapy od lewej i górnej krawędzi mapy
const MINIMAP_MARGIN_PX = 12;
// Zapamiętany zoom i skala mini-mapy
const MINIMAP_KEY = "spacerownik.minimap";
// Podkład OpenStreetMap głównej mapy i mini-mapy
const OSM_SOURCE = {
  type: "raster",
  tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
  tileSize: 256,
  maxzoom: 19,
  attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
};
// Podkład OSM wyłączany na liście warstw (zapamiętane w przeglądarce); pod nim jednolite tło w kolorze motywu
const BASEMAP_KEY = "spacerownik.basemap";
const BACKGROUND_COLOR = { light: "#efece6", dark: "#22272d" };
// Gesty mapy wyłączane na czas spaceru (klawiatura mapy koliduje z WASD i strzałkami) i włączane po wyjściu
const WALK_HANDLERS = [
  "dragPan",
  "dragRotate",
  "scrollZoom",
  "keyboard",
  "doubleClickZoom",
  "touchZoomRotate",
  "touchPitch",
  "boxZoom",
];
const WALK_KEYS = ["KeyW", "KeyS", "KeyA", "KeyD", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "ShiftLeft", "ShiftRight"];
const COMPASS = ["płn.", "płn.-wsch.", "wsch.", "płd.-wsch.", "płd.", "płd.-zach.", "zach.", "płn.-zach."];
// Niebo nad horyzontem; poza spacerem (pochylenie do 60°) horyzontu nie widać
const SKY = { "sky-color": "#88c6fc", "horizon-color": "#ffffff", "sky-horizon-blend": 0.5 };

// Wskaźniki zgodności z /api/parcel/compliance: nazwa parametru i zapis wartości (limitu i stanu)
const COMPLIANCE_PARAMETERS = {
  maks_wysokosc_zabudowy: ["Wysokość zabudowy", (value) => `${number(value, 1)} m`],
  maks_udzial_powierzchni_zabudowy: ["Udział powierzchni zabudowy", (value) => `${number(value, 1)}%`],
  maks_nadziemna_intensywnosc_zabudowy: ["Nadziemna intensywność zabudowy", (value) => number(value, 2)],
  min_udzial_powierzchni_biologicznie_czynnej: ["Powierzchnia biologicznie czynna", (value) => `${number(value, 0)}%`],
};
// Parametr z limitem dolnym (wymagane minimum); pozostałe to limity górne
const COMPLIANCE_MINIMUM = "min_udzial_powierzchni_biologicznie_czynnej";
// Statusy wskaźnika: etykieta i klasa koloru
const COMPLIANCE_STATUSES = {
  zgodny: ["zgodny", "status-zgodny"],
  przekroczony: ["przekroczony", "status-przekroczony"],
  brak_limitu: ["brak limitu", "status-szary"],
  brak_danych: ["brak danych", "status-szary"],
  nie_oceniany: ["nie oceniany", "status-szary"],
};

// Symbole stref planu ogólnego (rozporządzenie w sprawie planu ogólnego gminy)
const ZONES = {
  SW: ["Strefa wielofunkcyjna z zabudową mieszkaniową wielorodzinną", "#c2523c"],
  SJ: ["Strefa wielofunkcyjna z zabudową mieszkaniową jednorodzinną", "#f2b134"],
  SZ: ["Strefa wielofunkcyjna z zabudową zagrodową", "#c9a26b"],
  SU: ["Strefa usługowa", "#d6457a"],
  SH: ["Strefa handlu wielkopowierzchniowego", "#8e3b8e"],
  SP: ["Strefa gospodarcza", "#7d6fb0"],
  SR: ["Strefa produkcji rolniczej", "#b4c96a"],
  SI: ["Strefa infrastrukturalna", "#8a8a8a"],
  SN: ["Strefa zieleni i rekreacji", "#4caf50"],
  SC: ["Strefa cmentarzy", "#2f6b3a"],
  SG: ["Strefa górnictwa", "#6b4f3a"],
  SO: ["Strefa otwarta", "#a8d5a2"],
  SK: ["Strefa komunikacyjna", "#bdbdbd"],
};
const ZONE_DEFAULT_COLOR = "#cccccc";

// Źródła wysokości budynku jak w spacerownik.budynek_wysokosc (kolumna zrodlo)
const HEIGHT_SOURCES = {
  lod1: "model 3D LoD1 (GUGiK)",
  // Łańcuch jak w spacerownik.db.heights: mediana rodzaju, mediana wszystkich dopasowanych, DEFAULT_HEIGHT_M
  domyslna: "szacowana (mediana podobnych budynków albo 3 m)",
};

const RESEARCH_DATA_WARNING =
  "Plan ogólny w bazie jest nieobowiązujący (dane badawcze) – nie jest stanem prawnym.";

// Warstwy stylu należące do przełączników w panelu „Warstwy”
const LAYER_GROUPS = {
  strefy: ["strefy-fill", "strefy-line"],
  regulacje: ["regulacje-line"],
  dzialki: ["dzialki-line"],
  budynki: ["budynki-fill", "budynki-line"],
};

const $ = (id) => document.getElementById(id);

// --- pomocnicze ---

/** Element DOM z atrybutami i dziećmi; tekst zawsze przez textContent, więc dane z API nie są interpretowane jako HTML. */
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (name === "class") node.className = value;
    else if (name === "style") node.style.cssText = value;
    else if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else node.setAttribute(name, value === true ? "" : value);
  }
  node.append(...nodes(children));
  return node;
}

/** Spłaszcza dowolnie zagnieżdżone listy, pomija puste wartości (null, undefined, false), tekst zamienia na węzły. */
function nodes(content) {
  return [content]
    .flat(Infinity)
    .filter((child) => child !== undefined && child !== null && child !== false)
    .map((child) => (child instanceof Node ? child : document.createTextNode(String(child))));
}

class ApiError extends Error {
  constructor(status, detail) {
    super(detail);
    this.status = status;
  }
}

async function api(path, params = {}, options = {}) {
  const url = new URL(path, window.location.origin);
  for (const [name, value] of Object.entries(params)) url.searchParams.set(name, value);
  const response = await fetch(url, options);
  if (!response.ok) {
    let detail = `Błąd ${response.status}`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // treść bez JSON – zostaje sam kod
    }
    throw new ApiError(response.status, detail);
  }
  return response.json();
}

const number = (value, digits = 0) =>
  value === null || value === undefined
    ? "—"
    : value.toLocaleString("pl-PL", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const area = (value) => (value === null || value === undefined ? "—" : `${number(value, value < 100 ? 1 : 0)} m²`);
const height = (value) => (value === null || value === undefined ? "—" : `${number(value, 2)} m`);
const heightSource = (value) => HEIGHT_SOURCES[value] ?? "—";
// Rodzaj budynku ze słownika KŚT z kodem, np. "mieszkalny (m)"; kod spoza słownika sam
const buildingKind = (building) => (building.rodzaj_nazwa ? `${building.rodzaj_nazwa} (${building.rodzaj})` : building.rodzaj);
const percent = (value) => `${number(value * 100, 1)}%`;
const date = (value) => (value ? new Date(value).toLocaleDateString("pl-PL") : "—");
// Nazwy z list kodowych planu (np. ObszarUzupelnieniaZabudowy) rozdzielone na słowa
const words = (value) => (value ? value.replace(/([a-ząćęłńóśźż])([A-ZĄĆĘŁŃÓŚŹŻ])/g, "$1 $2") : "—");
const zoneName = (symbol, fallback) => (ZONES[symbol] ? ZONES[symbol][0] : words(fallback));
const zoneColor = (symbol) => (ZONES[symbol] ? ZONES[symbol][1] : ZONE_DEFAULT_COLOR);

function rows(entries) {
  return el(
    "table",
    {},
    el("tbody", {}, entries.filter(([, value]) => value !== undefined).map(([label, value]) =>
      el("tr", {}, el("th", {}, label), el("td", {}, value ?? "—")),
    )),
  );
}

// --- mapa ---

function tileSource(layer) {
  // Pełny adres: MapLibre nie rozwija względnych szablonów kafelków; nawiasy {z}/{x}/{y} muszą zostać dosłownie
  return {
    type: "vector",
    tiles: [`${window.location.origin}${API.tiles}/${layer}/{z}/{x}/{y}.pbf?v=${TILE_VERSION}`],
    minzoom: TILE_LAYERS[layer],
    maxzoom: TILE_MAX_ZOOM,
  };
}

function zoneColorExpression() {
  const expression = ["match", ["get", "symbol"]];
  for (const [symbol, [, color]] of Object.entries(ZONES)) expression.push(symbol, color);
  expression.push(ZONE_DEFAULT_COLOR);
  return expression;
}

/** Kolor budynku według przekroczenia wysokości; bez oceny (brak strefy, limitu albo wysokości) – szary. */
function excessColor() {
  return [
    "case",
    ["==", ["get", "przekroczona_wysokosc"], true],
    colors.excess,
    ["==", ["get", "przekroczona_wysokosc"], false],
    colors.withinLimit,
    colors.notAssessed,
  ];
}

/** Kolor płaskiego budynku: z ustawień albo według przekroczenia wysokości. */
function buildingColor() {
  return excessOn ? excessColor() : colors.building;
}

/** Kolor bryły według źródła wysokości albo przekroczenia; wybrany budynek (panel) w kolorze podświetlenia. */
function building3dColor(selectedId) {
  return [
    "case",
    ["==", ["get", "id_budynku"], selectedId ?? ""],
    colors.selected,
    excessOn
      ? excessColor()
      : ["match", ["get", "zrodlo_wysokosci"], "lod1", colors.lod1, "domyslna", colors.domyslna, colors.noHeight],
  ];
}

function createMap() {
  return new maplibregl.Map({
    container: "map",
    center: CENTER,
    zoom: START_ZOOM,
    pitch: view3d ? PITCH_3D : 0,
    maxZoom: 20,
    ...graphicsMapOptions(),
    style: {
      version: 8,
      sky: SKY,
      sources: {
        osm: OSM_SOURCE,
        strefy: tileSource("strefy"),
        regulacje: tileSource("regulacje"),
        dzialki: tileSource("dzialki"),
        budynki: tileSource("budynki"),
        wybor: { type: "geojson", data: { type: "FeatureCollection", features: [] } },
        bryla: { type: "geojson", data: EMPTY_COLLECTION },
        // Drogi trasy pochodzą z OSM: atrybucja zostaje także przy wyłączonym podkładzie
        trasa: { type: "geojson", data: EMPTY_COLLECTION, attribution: OSM_SOURCE.attribution },
      },
      layers: [
        { id: "tlo", type: "background", paint: { "background-color": BACKGROUND_COLOR[themeName()] } },
        { id: "osm", type: "raster", source: "osm", layout: basemapLayout(), paint: BASEMAP_PAINT[themeName()] },
        {
          id: "strefy-fill",
          type: "fill",
          source: "strefy",
          "source-layer": "strefy",
          paint: { "fill-color": zoneColorExpression(), "fill-opacity": 0.35 },
        },
        {
          id: "strefy-line",
          type: "line",
          source: "strefy",
          "source-layer": "strefy",
          paint: { "line-color": zoneColorExpression(), "line-width": 1.2 },
        },
        {
          id: "regulacje-line",
          type: "line",
          source: "regulacje",
          "source-layer": "regulacje",
          paint: { "line-color": "#3d3d8f", "line-width": 1.5, "line-dasharray": [3, 2] },
        },
        {
          id: "dzialki-line",
          type: "line",
          source: "dzialki",
          "source-layer": "dzialki",
          paint: {
            "line-color": PARCEL_LINE_COLOR[themeName()],
            "line-width": ["interpolate", ["linear"], ["zoom"], 14, 0.3, 18, 1.2],
          },
        },
        {
          id: "budynki-fill",
          type: "fill",
          source: "budynki",
          "source-layer": "budynki",
          paint: { "fill-color": buildingColor(), "fill-opacity": colors.buildingOpacity },
        },
        {
          id: "budynki-line",
          type: "line",
          source: "budynki",
          "source-layer": "budynki",
          paint: { "line-color": "#5e4636", "line-width": 0.6 },
        },
        {
          // Widoczna zamiast budynki-fill i budynki-line w widoku 3D (applyBuildingView); podstawa na poziomie 0
          id: BUILDING_3D_LAYER,
          type: "fill-extrusion",
          source: "budynki",
          "source-layer": "budynki",
          layout: { visibility: "none" },
          paint: {
            "fill-extrusion-color": building3dColor(null),
            "fill-extrusion-height": ["coalesce", ["get", "wysokosc"], FALLBACK_HEIGHT_M],
            "fill-extrusion-base": 0,
            "fill-extrusion-opacity": colors.building3dOpacity,
          },
        },
        {
          // Części działki bez limitu wysokości strefy nie mają bryły (tylko obrys na ziemi)
          id: "bryla-3d",
          type: "fill-extrusion",
          source: "bryla",
          filter: ["==", ["typeof", ["get", "wysokosc_m"]], "number"],
          layout: { visibility: "none" },
          paint: {
            "fill-extrusion-color": colors.envelope,
            "fill-extrusion-height": ["get", "wysokosc_m"],
            "fill-extrusion-base": 0,
            "fill-extrusion-opacity": colors.envelopeOpacity,
          },
        },
        {
          id: "bryla-line",
          type: "line",
          source: "bryla",
          layout: { visibility: "none" },
          paint: { "line-color": colors.envelope, "line-width": 2, "line-dasharray": [2, 1] },
        },
        {
          id: "wybor-fill",
          type: "fill",
          source: "wybor",
          paint: { "fill-color": colors.selected, "fill-opacity": 0.15 },
        },
        {
          id: "wybor-line",
          type: "line",
          source: "wybor",
          paint: { "line-color": colors.selected, "line-width": 3 },
        },
        // Trasa samochodowa: biała obwódka pod linią, żeby była widoczna na każdym podkładzie i strefie
        {
          id: "trasa-casing",
          type: "line",
          source: "trasa",
          layout: { "line-join": "round", "line-cap": "round" },
          paint: { "line-color": "#ffffff", "line-width": 8 },
        },
        {
          id: "trasa-line",
          type: "line",
          source: "trasa",
          layout: { "line-join": "round", "line-cap": "round" },
          paint: { "line-color": colors.route, "line-width": 5 },
        },
      ],
    },
  });
}

let map;
// Widok 3D budynków (zapamiętany między wizytami)
let view3d = localStorage.getItem(VIEW_3D_KEY) === "1";
// Bryła dopuszczalnej zabudowy w widoku 3D (domyślnie włączona, zapamiętana między wizytami)
let envelopeOn = localStorage.getItem(ENVELOPE_KEY) !== "0";
// Kolorowanie budynków według przekroczenia wysokości (domyślnie wyłączone, zapamiętane między wizytami)
let excessOn = localStorage.getItem(EXCESS_KEY) === "1";
// Budynek wybrany w panelu – zachowuje kolor wyboru przy zmianie kolorowania brył
let selectedBuildingId = null;
// Podkład OSM (domyślnie włączony, zapamiętany między wizytami)
let basemapOn = localStorage.getItem(BASEMAP_KEY) !== "0";

/** Widoczność podkładu OSM w stylu mapy i mini-mapy; ukryta warstwa rastrowa nie pobiera kafelków. */
const basemapLayout = () => ({ visibility: basemapOn ? "visible" : "none" });

/** Włącza albo wyłącza podkład OSM na mapie i mini-mapie; bez podkładu widać tło w kolorze motywu. */
function setBasemap(on) {
  basemapOn = on;
  localStorage.setItem(BASEMAP_KEY, on ? "1" : "0");
  for (const target of [map, minimap]) target?.setLayoutProperty("osm", "visibility", basemapLayout().visibility);
}

/** Podświetla obiekty (geometrie GeoJSON z API); każdy nowy wybór czyści wybrany budynek i bryłę działki w 3D. */
function highlight(...geometries) {
  const features = geometries.filter(Boolean).map((geometry) => ({ type: "Feature", geometry, properties: {} }));
  map.getSource("wybor").setData({ type: "FeatureCollection", features });
  map.getSource("bryla").setData(EMPTY_COLLECTION);
  selectBuilding(null);
}

/** Bryła dopuszczalnej zabudowy wybranej działki (FeatureCollection z /api/parcel/envelope). */
function showEnvelope(envelope) {
  map.getSource("bryla").setData(envelope ?? EMPTY_COLLECTION);
}

/** Wybrany budynek w widoku 3D: płaskie podświetlenie chowa się pod bryłami, więc bryła dostaje kolor wyboru. */
function selectBuilding(id) {
  selectedBuildingId = id;
  if (map.getLayer(BUILDING_3D_LAYER)) map.setPaintProperty(BUILDING_3D_LAYER, "fill-extrusion-color", building3dColor(id));
}

function bounds(geometry) {
  const box = new maplibregl.LngLatBounds();
  const visit = (coordinates) =>
    typeof coordinates[0] === "number" ? box.extend(coordinates) : coordinates.forEach(visit);
  visit(geometry.coordinates);
  return box;
}

/** Przeładowanie kafelków po zasileniu bazy (znacznik czasu omija pamięć podręczną przeglądarki). */
function reloadTiles() {
  const stamp = Date.now();
  for (const layer of Object.keys(TILE_LAYERS)) {
    map
      .getSource(layer)
      .setTiles([`${window.location.origin}${API.tiles}/${layer}/{z}/{x}/{y}.pbf?v=${TILE_VERSION}&t=${stamp}`]);
  }
}

/** Budynki płaskie albo bryły 3D – zależnie od przełącznika „Budynki” i widoku 3D – oraz bryła dopuszczalnej zabudowy. */
function applyBuildingView() {
  const visible = document.querySelector('[data-layer="budynki"]').checked;
  const show = (ids, on) => ids.forEach((id) => map.setLayoutProperty(id, "visibility", on ? "visible" : "none"));
  show(LAYER_GROUPS.budynki, visible && !view3d);
  show([BUILDING_3D_LAYER], visible && view3d);
  show(ENVELOPE_LAYERS, view3d && envelopeOn);
  // Przełącznik bryły ma sens tylko w 3D
  $("envelope-3d").disabled = !view3d;
  map.setPaintProperty("budynki-fill", "fill-color", buildingColor());
  map.setPaintProperty(BUILDING_3D_LAYER, "fill-extrusion-color", building3dColor(selectedBuildingId));
  // Legenda kolorów budynków: przekroczenia (2D i 3D) albo źródła wysokości (3D), w 3D także bryła działki
  const entries = [
    ...(excessOn
      ? [
          [colors.excess, "wysokość ponad limit strefy"],
          [colors.withinLimit, "wysokość w limicie strefy"],
          [colors.notAssessed, "bez oceny (brak strefy, limitu albo wysokości)"],
        ]
      : view3d
        ? [
            [colors.lod1, `z ${HEIGHT_SOURCES.lod1}`],
            [colors.domyslna, HEIGHT_SOURCES.domyslna],
            [colors.noHeight, `brak wysokości (${FALLBACK_HEIGHT_M} m)`],
          ]
        : []),
    ...(view3d ? [[colors.envelope, "bryła dopuszczalnej zabudowy działki (limit wysokości strefy)"]] : []),
  ];
  $("height-legend").replaceChildren(
    ...entries.map(([color, label]) => el("li", {}, el("span", { class: "swatch", style: `background:${color}` }), label)),
  );
  $("height-legend").hidden = !entries.length;
}

function setView3d(enabled) {
  view3d = enabled;
  localStorage.setItem(VIEW_3D_KEY, enabled ? "1" : "0");
  applyBuildingView();
  // Powrót do 2D prostuje też obrót mapy (północ u góry)
  map.easeTo(enabled ? { pitch: PITCH_3D } : { pitch: 0, bearing: 0 });
}

function setupLayerToggles() {
  for (const input of document.querySelectorAll("[data-layer]")) {
    // Podkład: stan zapamiętany, przełącznik obejmuje też mini-mapę
    if (input.dataset.layer === "podklad") input.checked = basemapOn;
    input.addEventListener("change", () => {
      if (input.dataset.layer === "podklad") return setBasemap(input.checked);
      if (input.dataset.layer === "budynki") return applyBuildingView();
      const visibility = input.checked ? "visible" : "none";
      for (const id of LAYER_GROUPS[input.dataset.layer]) map.setLayoutProperty(id, "visibility", visibility);
    });
  }
  const toggle3d = $("view-3d");
  toggle3d.checked = view3d;
  toggle3d.addEventListener("change", () => setView3d(toggle3d.checked));
  const toggleEnvelope = $("envelope-3d");
  toggleEnvelope.checked = envelopeOn;
  toggleEnvelope.addEventListener("change", () => {
    envelopeOn = toggleEnvelope.checked;
    localStorage.setItem(ENVELOPE_KEY, envelopeOn ? "1" : "0");
    applyBuildingView();
  });
  const toggleExcess = $("height-excess");
  toggleExcess.checked = excessOn;
  toggleExcess.addEventListener("change", () => {
    excessOn = toggleExcess.checked;
    localStorage.setItem(EXCESS_KEY, excessOn ? "1" : "0");
    applyBuildingView();
  });
  applyBuildingView();
  applyGraphics();
  // Spacer zmienia warstwy, a trasa rysuje na źródle mapy – przyciski trybów dopiero po wczytaniu stylu mapy
  for (const id of MODE_BUTTONS) $(id).disabled = false;
  $("legend").replaceChildren(
    ...Object.entries(ZONES).map(([symbol, [name, color]]) =>
      el("li", {}, el("span", { class: "swatch", style: `background:${color}` }), `${symbol} – ${name}`),
    ),
  );
}

// --- spacer ---

// Stan spaceru: położenie oka, kierunek, pochylenie, wciśnięte klawisze i ustawienia mapy sprzed spaceru; null poza spacerem
let walk = null;

const radians = (degrees) => (degrees * Math.PI) / 180;
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

/** Obiekt JSON zapisany w przeglądarce pod kluczem; brak albo uszkodzony zapis – pusty obiekt. */
function storedObject(key) {
  try {
    const stored = JSON.parse(localStorage.getItem(key));
    return stored && typeof stored === "object" ? stored : {};
  } catch {
    return {};
  }
}

/** Ustawienia ruchu z przeglądarki, przycięte do zakresów; brak wartości – domyślna, nieznane klucze pomijane. */
function loadWalkSettings() {
  const stored = storedObject(WALK_SETTINGS_KEY);
  return Object.fromEntries(
    Object.entries(WALK_SETTINGS).map(([name, setting]) => {
      const value = Number(stored[name]);
      return [name, Number.isFinite(value) ? clamp(value, setting.min, setting.max) : setting.value];
    }),
  );
}

let walkSettings = loadWalkSettings();

/** Zmienia ustawienie ruchu (przycięte do zakresu) i zapisuje je; pętla spaceru czyta je w każdej klatce. */
function setWalkSetting(name, value) {
  const setting = WALK_SETTINGS[name];
  walkSettings[name] = clamp(Number.isFinite(value) ? value : setting.value, setting.min, setting.max);
  localStorage.setItem(WALK_SETTINGS_KEY, JSON.stringify(walkSettings));
}

/**
 * Ustawienia ogólne z przeglądarki; brak wartości albo zła wartość (inny typ, motyw spoza THEMES, grafika spoza
 * GRAPHICS) – domyślna.
 */
function loadGeneralSettings() {
  const stored = storedObject(GENERAL_SETTINGS_KEY);
  const choices = { theme: THEMES, graphics: GRAPHICS };
  const valid = (name, value) =>
    choices[name] ? choices[name].includes(value) : typeof value === typeof GENERAL_SETTINGS[name];
  return Object.fromEntries(
    Object.entries(GENERAL_SETTINGS).map(([name, value]) => [name, valid(name, stored[name]) ? stored[name] : value]),
  );
}

let generalSettings = loadGeneralSettings();

/** Motyw w użyciu: "dark" albo "light"; przy "system" według ustawień systemu (prefers-color-scheme). */
function themeName() {
  const { theme } = generalSettings;
  return theme === "dark" || (theme === "system" && DARK_SCHEME.matches) ? "dark" : "light";
}

/** Motyw: klasa dark na body (zmienne CSS) oraz tło, podkład i granice działek na mapie i mini-mapie. */
function applyTheme() {
  const theme = themeName();
  document.body.classList.toggle("dark", theme === "dark");
  // Przed wczytaniem stylu mapy warstw jeszcze nie ma – dostaną motyw ze stylu w createMap i createMinimap
  for (const target of [map, minimap]) {
    if (!target?.getLayer("osm")) continue;
    target.setPaintProperty("tlo", "background-color", BACKGROUND_COLOR[theme]);
    for (const [name, value] of Object.entries(BASEMAP_PAINT[theme])) target.setPaintProperty("osm", name, value);
    target.setPaintProperty("dzialki-line", "line-color", PARCEL_LINE_COLOR[theme]);
  }
}

const economyGraphics = () => generalSettings.graphics === "economy";

/** Górny kąt wzroku w spacerze i jeździe; w grafice oszczędnej niższy. */
const walkMaxPitch = () => (economyGraphics() ? ECONOMY_MAX_PITCH : WALK_MAX_PITCH);

/**
 * Opcje konstruktora mapy i mini-mapy zależne od grafiki. W pełnej żadnych: MapLibre łączy opcje z domyślnymi przez
 * rozwinięcie obiektu, więc klucz z wartością undefined nadpisałby wartość domyślną.
 */
function graphicsMapOptions() {
  return economyGraphics()
    ? { pixelRatio: ECONOMY_PIXEL_RATIO, maxTileCacheZoomLevels: ECONOMY_TILE_CACHE_ZOOM_LEVELS }
    : {};
}

/** Stosuje grafikę: gęstość pikseli mapy i mini-mapy, zoom od którego są bryły budynków, górny kąt wzroku. */
function applyGraphics() {
  const economy = economyGraphics();
  // null przywraca gęstość pikseli ekranu (devicePixelRatio)
  for (const target of [map, minimap]) target?.setPixelRatio(economy ? ECONOMY_PIXEL_RATIO : null);
  if (map.getLayer(BUILDING_3D_LAYER)) {
    map.setLayerZoomRange(BUILDING_3D_LAYER, economy ? ECONOMY_BUILDING_3D_MIN_ZOOM : 0, WALK_MAX_ZOOM);
  }
  $("walk-max-pitch").textContent = `${walkMaxPitch()}°`;
  if (walk) {
    walk.pitch = Math.min(walk.pitch, walkMaxPitch());
    walk.dirty = true;
  }
}

/** Kolorystyka z przeglądarki: kolor w formacie #rrggbb, krycie przycięte do 0–1; zła albo brak wartości – domyślna. */
function loadColorSettings() {
  const stored = storedObject(COLOR_SETTINGS_KEY);
  return Object.fromEntries(
    Object.entries(COLOR_SETTINGS).map(([name, setting]) => {
      const value = stored[name];
      if (setting.type === "color") return [name, HEX_COLOR.test(value) ? value : setting.value];
      const number = Number(value);
      return [name, value != null && Number.isFinite(number) ? clamp(number, 0, 1) : setting.value];
    }),
  );
}

let colors = loadColorSettings();

/** Stosuje kolorystykę na mapie, w legendzie i na mini-mapie (zmiana działa od razu, bez przeładowania). */
function applyColors() {
  map.setPaintProperty("budynki-fill", "fill-opacity", colors.buildingOpacity);
  map.setPaintProperty(BUILDING_3D_LAYER, "fill-extrusion-opacity", colors.building3dOpacity);
  map.setPaintProperty("bryla-3d", "fill-extrusion-color", colors.envelope);
  map.setPaintProperty("bryla-3d", "fill-extrusion-opacity", colors.envelopeOpacity);
  map.setPaintProperty("bryla-line", "line-color", colors.envelope);
  map.setPaintProperty("wybor-fill", "fill-color", colors.selected);
  map.setPaintProperty("wybor-line", "line-color", colors.selected);
  map.setPaintProperty("trasa-line", "line-color", colors.route);
  // Kolory budynków 2D i 3D oraz legenda
  applyBuildingView();
  minimap?.setPaintProperty("budynki-fill", "fill-color", colors.building);
}

function setColorSetting(name, value) {
  colors[name] = value;
  localStorage.setItem(COLOR_SETTINGS_KEY, JSON.stringify(colors));
  applyColors();
}

/** Stosuje ustawienia ogólne: informację o danych badawczych (baner i ramki w panelach) ukrywa klasa na body. */
function applyGeneralSettings() {
  document.body.classList.toggle("hide-research", !generalSettings.showResearchInfo);
  applyTheme();
}

function setGeneralSetting(name, value) {
  generalSettings[name] = value;
  localStorage.setItem(GENERAL_SETTINGS_KEY, JSON.stringify(generalSettings));
  applyGeneralSettings();
  if (name === "graphics") applyGraphics();
  applyMinimap();
}

// --- mini-mapa ---

// Druga, mała mapa MapLibre; tworzona przy pierwszym spacerze, żeby bez spaceru nie zajmować drugiego kontekstu WebGL
let minimap = null;
// Strzałka spacerowicza (znacznik MapLibre): po przesunięciu mini-mapy nadal pokazuje, gdzie stoi spacerowicz
let minimapMarker = null;
// Mini-mapa idzie za spacerowiczem, dopóki użytkownik jej nie przeciągnie; przycisk centrowania przywraca śledzenie
let minimapFollow = true;
let minimapView = loadMinimapView();

/** Zoom i skala (szerokość, wysokość jako wielokrotność rozmiaru podstawowego) z przeglądarki, przycięte do zakresów. */
function loadMinimapView() {
  const stored = storedObject(MINIMAP_KEY);
  const number = (value, min, max, fallback) => {
    const parsed = Number(value);
    return value != null && Number.isFinite(parsed) ? clamp(parsed, min, max) : fallback;
  };
  return {
    zoom: number(stored.zoom, MINIMAP_ZOOM_MIN, MINIMAP_ZOOM_MAX, MINIMAP_ZOOM),
    width: number(stored.width, 1, MINIMAP_MAX_SCALE, 1),
    height: number(stored.height, 1, MINIMAP_MAX_SCALE, 1),
  };
}

function saveMinimapView() {
  localStorage.setItem(MINIMAP_KEY, JSON.stringify(minimapView));
}

/** Rozmiar podstawowy mini-mapy w pikselach z CSS (mniejszy na wąskim ekranie). */
function minimapBaseSize() {
  return parseFloat(getComputedStyle($("minimap")).getPropertyValue("--minimap-size")) || 200;
}

/** Rozmiar mini-mapy ze skali, przycięty do obszaru mapy w oknie; mini-mapa jest przypięta do prawego dolnego rogu. */
function applyMinimapSize() {
  const box = $("minimap");
  const base = minimapBaseSize();
  const area = $("map").getBoundingClientRect();
  const own = box.getBoundingClientRect();
  const size = (scale, available) => Math.max(base, Math.min(base * scale, available - MINIMAP_MARGIN_PX));
  box.style.width = `${size(minimapView.width, own.right - area.left)}px`;
  box.style.height = `${size(minimapView.height, own.bottom - area.top)}px`;
  minimap?.resize();
}

function setMinimapFollow(follow) {
  minimapFollow = follow;
  $("minimap-center").classList.toggle("off", !follow);
}

function createMinimap() {
  const created = new maplibregl.Map({
    container: "minimap-map",
    center: [walk.lng, walk.lat],
    zoom: minimapView.zoom,
    minZoom: MINIMAP_ZOOM_MIN,
    maxZoom: MINIMAP_ZOOM_MAX,
    // Przeciąganie i kółko myszy; bez obrotu i pochylenia (północ u góry), bez klawiatury (WASD steruje spacerem)
    // i bez podwójnego kliknięcia (pojedyncze przenosi spacerowicza)
    dragRotate: false,
    pitchWithRotate: false,
    touchPitch: false,
    keyboard: false,
    doubleClickZoom: false,
    attributionControl: false,
    ...graphicsMapOptions(),
    style: {
      version: 8,
      // Te same źródła co główna mapa (adresy z TILE_VERSION), więc przeglądarka pobiera kafelki raz
      sources: { osm: OSM_SOURCE, dzialki: tileSource("dzialki"), budynki: tileSource("budynki") },
      layers: [
        { id: "tlo", type: "background", paint: { "background-color": BACKGROUND_COLOR[themeName()] } },
        { id: "osm", type: "raster", source: "osm", layout: basemapLayout(), paint: BASEMAP_PAINT[themeName()] },
        {
          id: "dzialki-line",
          type: "line",
          source: "dzialki",
          "source-layer": "dzialki",
          paint: { "line-color": PARCEL_LINE_COLOR[themeName()], "line-width": 0.6 },
        },
        {
          id: "budynki-fill",
          type: "fill",
          source: "budynki",
          "source-layer": "budynki",
          paint: { "fill-color": colors.building, "fill-opacity": 0.7 },
        },
      ],
    },
  });
  created.touchZoomRotate.disableRotation();
  // Zoom kółkiem względem środka, żeby przy śledzeniu spacerowicz został w środku; enable() włączonego
  // już modułu pomija opcje, stąd najpierw disable()
  created.scrollZoom.disable();
  created.scrollZoom.enable({ around: "center" });
  created.on("dragstart", () => setMinimapFollow(false));
  created.on("zoomend", () => {
    minimapView.zoom = created.getZoom();
    saveMinimapView();
    updateMinimap();
  });
  // Kliknięcie bez przeciągania przenosi spacerowicza w to miejsce z obecnym kierunkiem patrzenia
  created.on("click", (event) => {
    // W jeździe położenie wyznacza trasa
    if (walk && !walk.drive) startWalk(event.lngLat, walk.bearing);
  });
  minimapMarker = new maplibregl.Marker({ element: el("div", { class: "minimap-arrow" }), rotationAlignment: "map" })
    .setLngLat([walk.lng, walk.lat])
    .addTo(created);
  return created;
}

/** Mini-mapa widoczna w spacerze, gdy włączona w ustawieniach; po odkryciu kontenera MapLibre musi znać jego rozmiar. */
function applyMinimap() {
  const visible = Boolean(walk) && generalSettings.showMinimap;
  $("minimap").hidden = !visible;
  if (!visible) return;
  setMinimapFollow(true);
  applyMinimapSize();
  if (!minimap) minimap = createMinimap();
  updateMinimap();
}

/** Strzałka w miejscu spacerowicza i w kierunku patrzenia; przy śledzeniu mini-mapa w jego miejscu. */
function updateMinimap() {
  if (!minimap || $("minimap").hidden) return;
  minimapMarker.setLngLat([walk.lng, walk.lat]).setRotation(walk.bearing);
  // W trakcie zoomu bez przestawiania (jumpTo przerwałby animację); po zoomend mini-mapa wraca na spacerowicza
  if (minimapFollow && !minimap.isZooming()) minimap.jumpTo({ center: [walk.lng, walk.lat] });
}

/** Uchwyt w lewym górnym rogu: przeciąganie zmienia szerokość i wysokość niezależnie (1–2 rozmiarów podstawowych). */
function setupMinimapResize() {
  const handle = $("minimap-resize");
  handle.addEventListener("pointerdown", (event) => {
    event.preventDefault();
    handle.setPointerCapture(event.pointerId);
    const box = $("minimap").getBoundingClientRect();
    const base = minimapBaseSize();
    const move = (moved) => {
      minimapView.width = clamp((box.right - moved.clientX) / base, 1, MINIMAP_MAX_SCALE);
      minimapView.height = clamp((box.bottom - moved.clientY) / base, 1, MINIMAP_MAX_SCALE);
      applyMinimapSize();
    };
    const end = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", end);
      handle.removeEventListener("pointercancel", end);
      saveMinimapView();
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", end);
    handle.addEventListener("pointercancel", end);
  });
}

/** Przyciski powiększania i centrowania, uchwyt rozmiaru i dopasowanie rozmiaru do okna. */
function setupMinimap() {
  $("minimap-zoom-in").addEventListener("click", () => minimap?.zoomIn());
  $("minimap-zoom-out").addEventListener("click", () => minimap?.zoomOut());
  $("minimap-center").addEventListener("click", () => {
    setMinimapFollow(true);
    updateMinimap();
  });
  setupMinimapResize();
  window.addEventListener("resize", () => {
    if (!$("minimap").hidden) applyMinimapSize();
  });
}

// Wysokość oczu: spacerowicza albo kierowcy w jeździe trasą
const walkEyeHeight = () => (walk.drive ? DRIVER_EYE_M : EYE_HEIGHT_M);

/** Ustawia kamerę w oku spacerowicza. */
function placeWalkCamera() {
  // MapLibre liczy kamerę od bieżącej wysokości środka mapy, a ta po patrzeniu w poziom bywa wysoko nad ziemią (E7.0)
  map.setCenterElevation(0);
  map.jumpTo(
    map.calculateCameraOptionsFromCameraLngLatAltRotation([walk.lng, walk.lat], walkEyeHeight(), walk.bearing, walk.pitch, 0),
  );
  updateMinimap();
}

/** Kierunek patrzenia na pasku spaceru, np. „90° (wsch.)”. */
function updateWalkBar() {
  const bearing = ((Math.round(walk.bearing) % 360) + 360) % 360;
  $("walk-heading").textContent = `${bearing}° (${COMPASS[Math.round(bearing / 45) % 8]})`;
}

/** Rozpoczyna spacer w punkcie (LngLat) z podanym kierunkiem; w trakcie spaceru tylko przenosi spacerowicza. */
function startWalk(lngLat, bearing = map.getBearing()) {
  walls = null;
  if (walk) {
    Object.assign(walk, { lng: lngLat.lng, lat: lngLat.lat, bearing, dirty: true });
    return;
  }
  // Start z panelu w trakcie wskazywania miejsca albo przy otwartym dymku kończy wybór miejsca startu
  closeWalkMenu();
  setWalkPicking(false);
  map.stop();
  walk = {
    lng: lngLat.lng,
    lat: lngLat.lat,
    bearing,
    pitch: Math.min(WALK_PITCH.start, walkMaxPitch()),
    keys: new Set(),
    drag: null,
    dirty: true,
    last: performance.now(),
    savedAt: performance.now(),
    frame: 0,
    saved: { maxZoom: map.getMaxZoom(), maxPitch: map.getMaxPitch(), clamped: map.getCenterClampedToGround() },
  };
  // Spacer wymaga brył budynków: widok 3D włączony bez animacji, przełącznik zablokowany do końca spaceru
  view3d = true;
  localStorage.setItem(VIEW_3D_KEY, "1");
  $("view-3d").checked = true;
  $("view-3d").disabled = true;
  applyBuildingView();
  map.setMaxZoom(WALK_MAX_ZOOM);
  map.setMaxPitch(WALK_MAX_PITCH + WALK_PITCH_MARGIN);
  map.setCenterClampedToGround(false);
  for (const name of WALK_HANDLERS) map[name].disable();
  map.getCanvasContainer().classList.add("walking");
  $("walk-bar").hidden = false;
  updateModeButtons();
  applyMinimap();
  walk.frame = requestAnimationFrame(stepWalk);
}

/** Kończy spacer: przywraca ustawienia mapy i widok 3D nad miejscem, w którym stał spacerowicz. */
function stopWalk() {
  if (!walk) return;
  cancelAnimationFrame(walk.frame);
  saveWalkPlace();
  const { lng, lat, bearing, saved } = walk;
  walk = null;
  for (const name of WALK_HANDLERS) map[name].enable();
  map.setCenterClampedToGround(saved.clamped);
  map.setCenterElevation(0);
  // Najpierw widok w granicach zwykłych ustawień, potem przywrócenie granic (bez przycinania bieżącej kamery)
  map.jumpTo({ center: [lng, lat], zoom: 18, pitch: PITCH_3D, bearing });
  map.setMaxPitch(saved.maxPitch);
  map.setMaxZoom(saved.maxZoom);
  map.getCanvasContainer().classList.remove("walking", "looking");
  $("view-3d").disabled = false;
  $("walk-bar").hidden = true;
  $("walk-bar").classList.remove("driving");
  $("walk-stop").textContent = "Zakończ spacer (Esc)";
  updateModeButtons();
  applyMinimap();
}

/** Klatka spaceru: ruch i obrót z wciśniętych klawiszy (prędkość niezależna od liczby klatek na sekundę). */
function stepWalk(now) {
  if (!walk) return;
  // Grafika oszczędna: klatka po krótszym odstępie pominięta – kamera stoi, więc MapLibre nie rysuje mapy od nowa
  if (economyGraphics() && now - walk.last < ECONOMY_FRAME_MS) {
    walk.frame = requestAnimationFrame(stepWalk);
    return;
  }
  const dt = Math.min((now - walk.last) / 1000, 0.1);
  walk.last = now;
  if (walk.drive) {
    // Jazda trasą: kamerę przesuwa trasa, klawisze tylko rozglądają
    stepDrive(dt);
    walk.frame = requestAnimationFrame(stepWalk);
    return;
  }
  const keys = walk.keys;
  const pressed = (code) => (keys.has(code) ? 1 : 0);
  const forward = pressed("KeyW") - pressed("KeyS");
  const side = pressed("KeyD") - pressed("KeyA");
  const turn = pressed("ArrowRight") - pressed("ArrowLeft");
  const tilt = pressed("ArrowUp") - pressed("ArrowDown");
  if (forward || side || turn || tilt || walk.dirty) {
    const running = keys.has("ShiftLeft") || keys.has("ShiftRight");
    const step = (running ? walkSettings.runSpeed : walkSettings.walkSpeed) * dt;
    walk.bearing += turn * walkSettings.turnSpeed * dt;
    walk.pitch = clamp(walk.pitch + tilt * PITCH_DEG_S * dt, WALK_PITCH.min, walkMaxPitch());
    // Kierunek 0° to północ: przód to (cos, sin) w (północ, wschód), krok w prawo to kierunek + 90°
    const angle = radians(walk.bearing);
    const north = (forward * Math.cos(angle) - side * Math.sin(angle)) * step;
    const east = (forward * Math.sin(angle) + side * Math.cos(angle)) * step;
    moveWalker(east / (METERS_PER_DEGREE * Math.cos(radians(walk.lat))), north / METERS_PER_DEGREE);
    walk.dirty = false;
    placeWalkCamera();
    updateWalkBar();
  }
  if (now - walk.savedAt >= WALK_PLACE_SAVE_MS) saveWalkPlace();
  walk.frame = requestAnimationFrame(stepWalk);
}

// --- kolizja ze ścianami ---

// Obrysy budynków wokół spacerowicza (pierścienie w lokalnych metrach); null – do odświeżenia przy następnym kroku
let walls = null;

/** Obrysy budynków z załadowanych kafelków, których prostokąt otaczający sięga COLLISION_RADIUS_M od spacerowicza. */
function loadWalls() {
  const local = localMeters({ lng: walk.lng, lat: walk.lat });
  const near = (values) => Math.min(...values) <= COLLISION_RADIUS_M && Math.max(...values) >= -COLLISION_RADIUS_M;
  const polygons = [];
  for (const feature of map.querySourceFeatures("budynki", { sourceLayer: "budynki" })) {
    for (const rings of polygonsOf(feature.geometry)) {
      const projected = rings.map((ring) => ring.map(local.toXY));
      // Zewnętrzny pierścień wyznacza prostokąt otaczający wielokąta
      if (near(projected[0].map(([x]) => x)) && near(projected[0].map(([, y]) => y))) polygons.push(projected);
    }
  }
  walls = { local, polygons };
}

/** Odległość punktu od odcinka (współrzędne w metrach). */
function distanceToSegment([px, py], [ax, ay], [bx, by]) {
  const dx = bx - ax;
  const dy = by - ay;
  const squared = dx * dx + dy * dy;
  const t = squared ? clamp(((px - ax) * dx + (py - ay) * dy) / squared, 0, 1) : 0;
  return Math.hypot(px - ax - t * dx, py - ay - t * dy);
}

/** Punkt (lng, lat) w obrysie budynku albo bliżej ściany niż WALL_MARGIN_M. */
function blockedByWall({ lng, lat }) {
  const point = walls.local.toXY([lng, lat]);
  const nearEdge = (ring) =>
    ring.some((vertex, i) => i > 0 && distanceToSegment(point, ring[i - 1], vertex) < WALL_MARGIN_M);
  return walls.polygons.some((rings) => insidePolygon(point, rings) || rings.some(nearEdge));
}

/**
 * Przesuwa spacerowicza o (dLng, dLat). Przy włączonej kolizji ściana zatrzymuje krok, a przy skośnym podejściu
 * spacerowicz ślizga się wzdłuż niej (sama składowa północ–południe albo wschód–zachód).
 */
function moveWalker(dLng, dLat) {
  if (!dLng && !dLat) return;
  if (generalSettings.walkCollision) {
    if (!walls || Math.hypot(...walls.local.toXY([walk.lng, walk.lat])) > COLLISION_REFRESH_M) loadWalls();
    // W budynku albo przy ścianie (start „Spacer stąd”, przeniesienie, wznowienie) ruch jest wolny, żeby dało się wyjść
    if (!blockedByWall(walk)) {
      const moves = [
        [dLng, dLat],
        [0, dLat],
        [dLng, 0],
      ];
      const free = moves.find(([x, y]) => (x || y) && !blockedByWall({ lng: walk.lng + x, lat: walk.lat + y }));
      if (!free) return;
      [dLng, dLat] = free;
    }
  }
  walk.lng += dLng;
  walk.lat += dLat;
}

/** Zapisuje miejsce trwającego spaceru (położenie, kierunek, pochylenie) do powrotu opcją „Ostatnie miejsce”. */
function saveWalkPlace() {
  const { lng, lat, bearing, pitch } = walk;
  localStorage.setItem(WALK_PLACE_KEY, JSON.stringify({ lng, lat, bearing, pitch }));
  walk.savedAt = performance.now();
}

/** Zapisane miejsce spaceru albo null (brak zapisu albo uszkodzony zapis). */
function storedWalkPlace() {
  const place = storedObject(WALK_PLACE_KEY);
  return [place.lng, place.lat, place.bearing, place.pitch].every(Number.isFinite) ? place : null;
}

function resumeWalk() {
  const place = storedWalkPlace();
  if (!place) return;
  startWalk({ lng: place.lng, lat: place.lat }, place.bearing);
  walk.pitch = clamp(place.pitch, WALK_PITCH.min, walkMaxPitch());
}

// --- start spaceru przed budynkiem ---

/** Lokalny układ w metrach (x na wschód, y na północ) wokół punktu – wystarczy w skali budynku. */
function localMeters(origin) {
  const east = METERS_PER_DEGREE * Math.cos(radians(origin.lat));
  return {
    toXY: ([lng, lat]) => [(lng - origin.lng) * east, (lat - origin.lat) * METERS_PER_DEGREE],
    toLngLat: ([x, y]) => ({ lng: origin.lng + x / east, lat: origin.lat + y / METERS_PER_DEGREE }),
  };
}

/** Wielokąty geometrii GeoJSON (Polygon albo MultiPolygon) jako listy pierścieni. */
const polygonsOf = (geometry) => (geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates);

/** Punkt w wielokącie z dziurami (reguła parzystości po wszystkich pierścieniach, także dziedzińcach). */
function insidePolygon([x, y], rings) {
  let inside = false;
  for (const ring of rings) {
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [xi, yi] = ring[i];
      const [xj, yj] = ring[j];
      if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
    }
  }
  return inside;
}

/**
 * Miejsce przed budynkiem: ze środka obrysu w kierunku direction (wektor jednostkowy x, y) do ostatniego punktu
 * w obrysie, za nim WALK_START_DISTANCE_M; kierunek patrzenia z powrotem na budynek.
 */
function placeBeforeBuilding(geometry, direction) {
  const box = bounds(geometry);
  const center = box.getCenter();
  const local = localMeters(center);
  const polygons = polygonsOf(geometry).map((rings) => rings.map((ring) => ring.map(local.toXY)));
  const [cornerX, cornerY] = local.toXY(box.getNorthEast().toArray());
  // Środek obrysu bywa poza budynkiem (np. budynek w kształcie litery L) – sprawdzamy całą półprostą do krawędzi
  const reach = Math.hypot(cornerX, cornerY) + WALK_EXIT_STEP_M;
  let exit = 0;
  for (let distance = 0; distance <= reach; distance += WALK_EXIT_STEP_M) {
    const point = [direction[0] * distance, direction[1] * distance];
    if (polygons.some((rings) => insidePolygon(point, rings))) exit = distance + WALK_EXIT_STEP_M;
  }
  const distance = exit + WALK_START_DISTANCE_M;
  return {
    lngLat: local.toLngLat([direction[0] * distance, direction[1] * distance]),
    bearing: (Math.atan2(-direction[0], -direction[1]) * 180) / Math.PI,
  };
}

/**
 * Spacer przed budynkiem. Z punktem adresowym: od strony tego punktu (punkt EMUiA zwykle leży bliżej elewacji
 * frontowej niż środek obrysu); bez niego – od dołu ekranu, patrząc w kierunku obrotu mapy.
 */
function walkBeforeBuilding(geometry, addressPoint = null) {
  const center = bounds(geometry).getCenter();
  let direction = null;
  if (addressPoint) {
    const [x, y] = localMeters(center).toXY([addressPoint.lng, addressPoint.lat]);
    const length = Math.hypot(x, y);
    if (length >= ADDRESS_MIN_OFFSET_M) direction = [x / length, y / length];
  }
  if (!direction) {
    const bearing = radians(map.getBearing());
    direction = [-Math.sin(bearing), -Math.cos(bearing)];
  }
  const place = placeBeforeBuilding(geometry, direction);
  startWalk(place.lngLat, place.bearing);
}

/** Spacer przed budynkiem pod adresem; bez budynku (albo przy błędzie API) – w samym punkcie adresowym. */
async function walkToAddress(addressPoint, buildingId) {
  const building = buildingId ? await api(API.building, { id: buildingId }).catch(() => null) : null;
  if (building?.geometry) walkBeforeBuilding(building.geometry, addressPoint);
  else startWalk(addressPoint);
}

// --- tryby: Mapa, Spacer, Trasa ---

// Przyciski trybów na środku górnego paska; Spacer otwiera dymek z wyborem miejsca startu
const MODE_BUTTONS = ["mode-map", "walk-start", "route-start"];
// „Wskaż na mapie”: następne kliknięcie mapy zaczyna spacer w tym miejscu
let walkPicking = false;

/** Bieżący tryb: spacer, trasa (także jazda trasą – zaczyna się w panelu Trasa) albo mapa. */
function appMode() {
  if (walk && !walk.drive) return "spacer";
  return routeMode ? "trasa" : "mapa";
}

/** Wciśnięty przycisk bieżącego trybu; Spacer także w czasie wskazywania miejsca startu. */
function updateModeButtons() {
  const mode = appMode();
  $("mode-map").setAttribute("aria-pressed", String(mode === "mapa" && !walkPicking));
  $("walk-start").setAttribute("aria-pressed", String(mode === "spacer" || walkPicking));
  $("route-start").setAttribute("aria-pressed", String(mode === "trasa"));
}

/** Przechodzi do trybu: kończy spacer (w trybie Trasa zostawia jazdę), wskazywanie i tryb trasy, jeśli trzeba. */
function setAppMode(mode) {
  closeWalkMenu();
  setWalkPicking(false);
  if (walk && !(mode === "trasa" && walk.drive)) stopWalk();
  if (routeMode !== (mode === "trasa")) setRouteMode(mode === "trasa");
  updateModeButtons();
}

function setWalkPicking(enabled) {
  walkPicking = enabled;
  map.getCanvasContainer().classList.toggle("walk-picking", enabled);
  updateModeButtons();
}

function openWalkMenu() {
  const menu = $("walk-menu");
  // Dymek pod przyciskiem Spacer; Ostatnie miejsce tylko z zapisanym spacerem
  menu.style.left = `${$("walk-start").offsetLeft}px`;
  $("walk-resume").disabled = !storedWalkPlace();
  menu.hidden = false;
  $("walk-start").setAttribute("aria-expanded", "true");
  menu.querySelector("button:not(:disabled)").focus();
}

function closeWalkMenu() {
  $("walk-menu").hidden = true;
  $("walk-start").setAttribute("aria-expanded", "false");
}

/** Opcja dymka: wyjście z bieżącego trybu (także z jazdy i trybu trasy), potem start spaceru. */
function chooseWalkStart(begin) {
  setAppMode("mapa");
  begin();
}

/** Budynek pod punktem ekranu: w widoku 3D bryła (także jej ściana), w 2D obrys; ukryta warstwa – brak. */
function buildingAt(point) {
  const layer = view3d ? BUILDING_3D_LAYER : "budynki-fill";
  const visible = map.getLayoutProperty(layer, "visibility") !== "none";
  const [building] = visible ? map.queryRenderedFeatures(point, { layers: [layer] }) : [];
  return building?.properties.id_budynku ?? null;
}

/** Spacer ze wskazanego miejsca; kliknięcie w budynek – przed budynkiem, od strony kliknięcia. */
async function walkFromPoint(event) {
  setWalkPicking(false);
  const id = buildingAt(event.point);
  const building = id ? await api(API.building, { id }).catch(() => null) : null;
  // Kliknięty punkt wskazuje stronę budynku tak jak punkt adresowy (blisko środka obrysu – od dołu ekranu)
  if (building?.geometry) walkBeforeBuilding(building.geometry, event.lngLat);
  else startWalk(event.lngLat);
}

function setupModes() {
  const button = $("walk-start");
  const menu = $("walk-menu");
  $("mode-map").addEventListener("click", () => setAppMode("mapa"));
  $("route-start").addEventListener("click", () => setAppMode("trasa"));
  button.addEventListener("click", () => {
    // W spacerze przycisk tylko pokazuje tryb; ze spaceru wychodzi się przyciskiem Mapa albo Esc
    if (appMode() === "spacer") return;
    if (menu.hidden) openWalkMenu();
    else closeWalkMenu();
  });
  $("walk-resume").addEventListener("click", () => chooseWalkStart(resumeWalk));
  $("walk-pick").addEventListener("click", () => chooseWalkStart(() => setWalkPicking(true)));
  $("walk-center").addEventListener("click", () => chooseWalkStart(() => startWalk(map.getCenter())));
  // Strzałki przechodzą między dostępnymi opcjami dymka (Enter i spacja wybierają jak na przycisku)
  menu.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const items = [...menu.querySelectorAll("button:not(:disabled)")];
    const step = event.key === "ArrowDown" ? 1 : -1;
    const index = items.indexOf(document.activeElement);
    const next = index < 0 ? (step > 0 ? 0 : items.length - 1) : (index + step + items.length) % items.length;
    items[next].focus();
  });
  // Kliknięcie poza dymkiem i przyciskiem Spacer zamyka dymek
  document.addEventListener("pointerdown", (event) => {
    if (!menu.hidden && !menu.contains(event.target) && !button.contains(event.target)) closeWalkMenu();
  });
  // Esc zamyka dymek (fokus wraca na przycisk) albo przerywa wskazywanie miejsca startu
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if (!menu.hidden) {
      closeWalkMenu();
      button.focus();
    } else if (walkPicking) setWalkPicking(false);
  });
}

function setupWalk() {
  $("walk-stop").addEventListener("click", stopWalk);
  // Nowe kafelki budynków (np. dalsze po przejściu kawałka) – lista obrysów do kolizji odświeżana przy następnym kroku
  map.on("sourcedata", (event) => {
    if (walk && event.sourceId === "budynki" && event.tile) walls = null;
  });
  document.addEventListener("keydown", (event) => {
    // Przy otwartym oknie ustawień klawisze należą do okna (Esc zamyka okno, nie spacer)
    if (!walk || $("settings").open) return;
    const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName);
    // Esc przy otwartej wyszukiwarce zamyka wyszukiwarkę, nie spacer
    if (event.key === "Escape" && $("search-dialog").hidden && !typing) return stopWalk();
    // Jazda: pojedyncze naciśnięcia – pauza i zmiana prędkości
    if (walk.drive && !typing && Object.hasOwn(DRIVE_KEYS, event.code)) {
      event.preventDefault();
      if (!event.repeat) DRIVE_KEYS[event.code] ? changeDriveSpeed(DRIVE_KEYS[event.code]) : toggleDrivePause();
      return;
    }
    if (typing || !WALK_KEYS.includes(event.code)) return;
    event.preventDefault();
    walk.keys.add(event.code);
  });
  document.addEventListener("keyup", (event) => walk?.keys.delete(event.code));
  // Okno bez fokusu nie dostanie keyup – bez czyszczenia spacerowicz szedłby dalej sam
  window.addEventListener("blur", () => walk?.keys.clear());
  // Obrót myszą: przeciągnięcie w prawo obraca w prawo, w górę – podnosi wzrok; kliknięcie bez ruchu otwiera panel
  map.getCanvas().addEventListener("pointerdown", (event) => {
    if (!walk || event.button !== 0) return;
    // Suwak z fokusem przejmowałby klawisze ruchu – kliknięcie w mapę oddaje je spacerowi
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    walk.drag = { x: event.clientX, y: event.clientY };
  });
  window.addEventListener("pointermove", (event) => {
    if (!walk?.drag) return;
    const degreesPerPixel = walkSettings.mouseSensitivity / 100;
    walk.bearing += (event.clientX - walk.drag.x) * degreesPerPixel;
    walk.pitch = clamp(
      walk.pitch - (event.clientY - walk.drag.y) * degreesPerPixel,
      WALK_PITCH.min,
      walkMaxPitch(),
    );
    walk.drag = { x: event.clientX, y: event.clientY };
    walk.dirty = true;
    map.getCanvasContainer().classList.add("looking");
  });
  window.addEventListener("pointerup", () => {
    if (!walk) return;
    walk.drag = null;
    map.getCanvasContainer().classList.remove("looking");
  });
}

// --- ustawienia ---

/** Zakładka okna ustawień (Ogólne, Ruch, Kolorystyka, Dane, O programie); wybór zapamiętany w przeglądarce. */
function selectSettingsTab(name) {
  const tabs = [...document.querySelectorAll("#settings [data-tab]")];
  // Nieznana zapisana nazwa (np. po zmianie zakładek) – pierwsza zakładka
  const current = tabs.some((tab) => tab.dataset.tab === name) ? name : tabs[0].dataset.tab;
  for (const tab of tabs) tab.setAttribute("aria-selected", String(tab.dataset.tab === current));
  for (const panel of document.querySelectorAll("#settings [data-panel]")) panel.hidden = panel.dataset.panel !== current;
  localStorage.setItem(SETTINGS_TAB_KEY, current);
  // Stan danych i wersja programu czytane przy pokazaniu zakładki, a nie przy starcie strony
  refreshDataTab();
}

/** Wiersz ustawienia: etykieta, suwak i pole liczbowe (zsynchronizowane) oraz jednostka. */
function settingRow(name, setting) {
  const attrs = { min: setting.min, max: setting.max, step: setting.step, value: walkSettings[name] };
  const range = el("input", { type: "range", id: `setting-${name}`, ...attrs });
  const number = el("input", { type: "number", "aria-label": setting.label, ...attrs });
  const update = (source, other) => {
    setWalkSetting(name, Number(source.value));
    other.value = walkSettings[name];
  };
  range.addEventListener("input", () => update(range, number));
  // Pole liczbowe przycinane do zakresu po zatwierdzeniu, żeby nie przeszkadzać w pisaniu
  number.addEventListener("change", () => {
    update(number, range);
    number.value = walkSettings[name];
  });
  return el(
    "div",
    { class: "setting" },
    el("label", { for: `setting-${name}` }, setting.label),
    range,
    number,
    el("span", { class: "unit" }, setting.unit),
  );
}

function renderWalkSettings() {
  $("settings-walk").replaceChildren(...Object.entries(WALK_SETTINGS).map(([name, setting]) => settingRow(name, setting)));
}

/** Wiersz kolorystyki: próbnik koloru albo suwak krycia w procentach z polem liczbowym. */
function colorRow(name, setting) {
  const id = `color-${name}`;
  const label = el("label", { for: id }, setting.label);
  if (setting.type === "color") {
    const picker = el("input", { type: "color", id, value: colors[name] });
    picker.addEventListener("input", () => setColorSetting(name, picker.value));
    return el("div", { class: "setting color" }, label, picker);
  }
  const attrs = { min: 0, max: 100, step: 5, value: Math.round(colors[name] * 100) };
  const range = el("input", { type: "range", id, ...attrs });
  const number = el("input", { type: "number", "aria-label": setting.label, ...attrs });
  const update = (source, other) => {
    setColorSetting(name, clamp(Number(source.value) || 0, 0, 100) / 100);
    other.value = Math.round(colors[name] * 100);
  };
  range.addEventListener("input", () => update(range, number));
  number.addEventListener("change", () => {
    update(number, range);
    number.value = Math.round(colors[name] * 100);
  });
  return el("div", { class: "setting" }, label, range, number, el("span", { class: "unit" }, "%"));
}

function renderColorSettings() {
  $("settings-colors").replaceChildren(...Object.entries(COLOR_SETTINGS).map(([name, setting]) => colorRow(name, setting)));
}

/** Okno ustawień (element dialog): przycisk z kołem zębatym w pasku, zakładki, Esc i kliknięcie w tło zamykają. */
function setupSettings() {
  const dialog = $("settings");
  applyGeneralSettings();
  renderWalkSettings();
  renderColorSettings();
  // Przywraca kolorystykę domyślną (zakładka Kolorystyka)
  $("colors-reset").addEventListener("click", () => {
    colors = Object.fromEntries(Object.entries(COLOR_SETTINGS).map(([name, setting]) => [name, setting.value]));
    localStorage.setItem(COLOR_SETTINGS_KEY, JSON.stringify(colors));
    applyColors();
    renderColorSettings();
  });
  selectSettingsTab(localStorage.getItem(SETTINGS_TAB_KEY));
  $("settings-open").addEventListener("click", () => {
    dialog.showModal();
    refreshDataTab();
  });
  $("settings-close").addEventListener("click", () => dialog.close());
  // Kliknięcie w przyciemnione tło trafia w sam element dialog, a nie w jego zawartość
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
  for (const tab of dialog.querySelectorAll("[data-tab]")) {
    tab.addEventListener("click", () => selectSettingsTab(tab.dataset.tab));
  }
  const research = $("setting-showResearchInfo");
  research.checked = generalSettings.showResearchInfo;
  research.addEventListener("change", () => setGeneralSetting("showResearchInfo", research.checked));
  for (const radio of dialog.querySelectorAll('input[name="theme"]')) {
    radio.checked = radio.value === generalSettings.theme;
    radio.addEventListener("change", () => setGeneralSetting("theme", radio.value));
  }
  for (const radio of dialog.querySelectorAll('input[name="graphics"]')) {
    radio.checked = radio.value === generalSettings.graphics;
    radio.addEventListener("change", () => setGeneralSetting("graphics", radio.value));
  }
  // Motyw „według systemu” idzie za zmianą motywu systemu bez odświeżania strony
  DARK_SCHEME.addEventListener("change", () => {
    if (generalSettings.theme === "system") applyTheme();
  });
  const minimapSwitch = $("setting-showMinimap");
  minimapSwitch.checked = generalSettings.showMinimap;
  minimapSwitch.addEventListener("change", () => setGeneralSetting("showMinimap", minimapSwitch.checked));
  const collisionSwitch = $("setting-walkCollision");
  collisionSwitch.checked = generalSettings.walkCollision;
  collisionSwitch.addEventListener("change", () => setGeneralSetting("walkCollision", collisionSwitch.checked));
  // Przywraca ustawienia zakładki Ruch: liczby spaceru oraz przełączniki mini-mapy i kolizji
  $("settings-reset").addEventListener("click", () => {
    for (const [name, setting] of Object.entries(WALK_SETTINGS)) setWalkSetting(name, setting.value);
    renderWalkSettings();
    for (const [name, element] of [
      ["showMinimap", minimapSwitch],
      ["walkCollision", collisionSwitch],
    ]) {
      element.checked = GENERAL_SETTINGS[name];
      setGeneralSetting(name, GENERAL_SETTINGS[name]);
    }
  });
}

// --- panel ---

let panelRequest = 0;

/** Wyświetla wynik wczytania w panelu; starsze odpowiedzi (kliknięcie w trakcie ładowania) są pomijane. */
async function showInPanel(load) {
  const request = ++panelRequest;
  $("panel-content").replaceChildren(el("p", { class: "muted" }, "Wczytywanie…"));
  try {
    const content = await load();
    // Treść panelu to zagnieżdżone listy węzłów z pustymi miejscami (null) – do replaceChildren tylko węzły
    if (request === panelRequest) $("panel-content").replaceChildren(...nodes(content));
  } catch (error) {
    if (request !== panelRequest) return;
    const text = error instanceof ApiError && error.status === 404 ? error.message : `Nie udało się wczytać: ${error.message}`;
    $("panel-content").replaceChildren(el("p", { class: "muted" }, text));
    highlight();
  }
}

/** Odnośnik do panelu strefy lub regulacji z powrotem do działki; sam tekst, gdy brak identyfikatora. */
function planLink(text, show, lokalnyId, parcelId, address) {
  return lokalnyId ? el("a", { onclick: () => show(lokalnyId, { fit: true, parcelId, address }) }, text) : text;
}

/**
 * Sekcja strefy w panelu działki z oceną zgodności części działki (compliance: część z /api/parcel/compliance,
 * undefined – nie udało się wczytać) i dopuszczalną zabudową z bryły (envelope: obiekt z /api/parcel/envelope).
 */
function zoneSection(zone, parcelId, address, { compliance, envelope, floorHeight } = {}) {
  return el(
    "div",
    { class: "zone", style: `--zone-color:${zoneColor(zone.symbol)}` },
    el(
      "h4",
      {},
      planLink(zone.oznaczenie, showZone, zone.lokalny_id, parcelId, address),
      ` – ${zoneName(zone.symbol, zone.nazwa)}`,
    ),
    rows([["Część działki", `${area(zone.pole_m2)} (${percent(zone.udzial)})`], ...zoneParameters(zone)]),
    complianceSection(compliance, envelope, floorHeight),
  );
}

// Część działki w strefie w odpowiedziach compliance i envelope odpowiada strefie z /api/parcel po tym kluczu
const zoneKey = (zone) => `${zone.lokalny_id ?? ""}|${zone.oznaczenie}`;

/** Zgodność zabudowy części działki z parametrami strefy i dopuszczalna zabudowa (bryła). */
function complianceSection(part, envelope, floorHeight) {
  const heading = el("h5", {}, "Zgodność ze strefą");
  if (part === undefined) return [heading, el("p", { class: "muted" }, "Nie udało się wczytać oceny zgodności.")];
  if (part === null) return null;
  const estimated = part.wskazniki.some((indicator) => indicator.szacowana);
  const coverage = part.wskazniki.find((indicator) => indicator.parametr === "maks_udzial_powierzchni_zabudowy");
  const built = coverage?.wartosc === null || coverage?.wartosc === undefined ? null : (coverage.wartosc * part.pole_m2) / 100;
  const limits = envelope?.properties;
  return [
    heading,
    el(
      "table",
      { class: "compliance" },
      el("thead", {}, el("tr", {}, ["Parametr", "Limit", "Stan", "Wynik"].map((title) => el("th", {}, title)))),
      el("tbody", {}, part.wskazniki.map((indicator) => complianceRow(indicator))),
    ),
    estimated
      ? el(
          "p",
          { class: "note" },
          `* z wysokości szacowanej albo z kondygnacji liczonych z wysokości (${number(floorHeight, 0)} m na kondygnację)`,
        )
      : null,
    limits
      ? rows([
          [
            "Dopuszczalna zabudowa",
            limits.maks_pole_zabudowy_m2 === null
              ? "brak limitu"
              : `${area(limits.maks_pole_zabudowy_m2)}${built === null ? "" : ` (jest ${area(built)})`}`,
          ],
          [
            "Dopuszczalna powierzchnia kondygnacji",
            limits.maks_powierzchnia_kondygnacji_m2 === null ? "brak limitu" : area(limits.maks_powierzchnia_kondygnacji_m2),
          ],
          [
            "Bryła dopuszczalnej zabudowy",
            limits.wysokosc_m === null ? "brak limitu wysokości" : `do ${number(limits.wysokosc_m, 1)} m (widok 3D)`,
          ],
        ])
      : null,
  ];
}

/** Wiersz wskaźnika: limit (dla minimum ze znakiem ≥), stan zabudowy (* – szacowany) i status. */
function complianceRow(indicator) {
  const [name, format] = COMPLIANCE_PARAMETERS[indicator.parametr] ?? [indicator.parametr, (value) => number(value, 2)];
  const [label, cssClass] = COMPLIANCE_STATUSES[indicator.status] ?? [indicator.status, "status-szary"];
  const limit =
    indicator.limit === null
      ? "—"
      : `${indicator.parametr === COMPLIANCE_MINIMUM ? "≥ " : "≤ "}${format(indicator.limit)}`;
  const value = indicator.wartosc === null ? "—" : `${format(indicator.wartosc)}${indicator.szacowana ? " *" : ""}`;
  return el(
    "tr",
    {},
    el("th", {}, name),
    el("td", {}, limit),
    el("td", {}, value),
    el("td", {}, el("span", { class: `status ${cssClass}` }, label)),
  );
}

/** Parametry zabudowy strefy (panel działki i panel strefy). */
function zoneParameters(zone) {
  return [
      ["Maks. wysokość zabudowy", zone.maks_wysokosc_zabudowy === null ? "—" : `${number(zone.maks_wysokosc_zabudowy, 1)} m`],
      ["Maks. nadziemna intensywność zabudowy", number(zone.maks_nadziemna_intensywnosc_zabudowy, 2)],
      [
        "Maks. udział powierzchni zabudowy",
        zone.maks_udzial_powierzchni_zabudowy === null ? "—" : `${number(zone.maks_udzial_powierzchni_zabudowy, 0)}%`,
      ],
      [
        "Min. udział powierzchni biologicznie czynnej",
        zone.min_udzial_powierzchni_biologicznie_czynnej === null
          ? "—"
          : `${number(zone.min_udzial_powierzchni_biologicznie_czynnej, 0)}%`,
      ],
      // Profile funkcjonalne; wiersz bez profili jest pomijany
      ["Profil podstawowy", zone.profile_podstawowe?.length ? zone.profile_podstawowe.join(", ") : undefined],
      ["Profil dodatkowy", zone.profile_dodatkowe?.length ? zone.profile_dodatkowe.join(", ") : undefined],
      ["Akt planowania", zone.akt_tytul],
  ];
}

/**
 * Szczegóły działki z oceną zgodności i bryłą dopuszczalnej zabudowy; błąd oceny albo bryły nie blokuje panelu
 * (null – sekcja zgodności z informacją o błędzie, bez bryły).
 */
async function loadParcel(id) {
  const optional = (path) => api(path, { id }).catch(() => null);
  const [details, compliance, envelope] = await Promise.all([
    api(API.parcel, { id }),
    optional(API.parcelCompliance),
    optional(API.parcelEnvelope),
  ]);
  return { details, compliance, envelope };
}

function parcelContent({ details, compliance, envelope }, { address, addressPoint, addressBuilding, fit = false } = {}) {
  const { parcel, buildings, zones, regulations } = details;
  highlight(parcel.geometry);
  showEnvelope(envelope);
  if (fit) fitTo(parcel.geometry);
  const parts = new Map((compliance?.strefy ?? []).map((part) => [zoneKey(part), part]));
  const envelopes = new Map((envelope?.features ?? []).map((feature) => [zoneKey(feature.properties), feature]));
  // undefined – ocena się nie wczytała; null – część zbyt mała do oceny (pominięta w odpowiedzi)
  const zoneCompliance = (zone) => ({
    compliance: compliance ? (parts.get(zoneKey(zone)) ?? null) : undefined,
    envelope: envelopes.get(zoneKey(zone)),
    floorHeight: compliance?.wysokosc_kondygnacji_m,
  });
  const research = zones.some((zone) => zone.dane_badawcze) || regulations.some((r) => r.dane_badawcze);
  return [
    address ? el("p", { class: "muted" }, address) : null,
    el("h2", {}, `Działka ${parcel.numer_dzialki ?? parcel.id_dzialki}`),
    el(
      "p",
      { class: "walk-buttons" },
      // Działka wybrana po adresie: spacer przed budynkiem pod tym adresem, od strony punktu adresowego
      addressPoint
        ? el("button", { type: "button", onclick: () => walkToAddress(addressPoint, addressBuilding) }, "Spacer przed budynkiem")
        : null,
      parcel.geometry
        ? el("button", { type: "button", onclick: () => startWalk(bounds(parcel.geometry).getCenter()) }, "Spacer stąd")
        : null,
    ),
    rows([
      ["Identyfikator", parcel.id_dzialki],
      ["Obręb", [parcel.numer_obrebu, parcel.nazwa_obrebu].filter(Boolean).join(" ") || "—"],
      ["Gmina", parcel.nazwa_gminy],
      ["Pole (z geometrii)", area(parcel.pole_m2)],
      ["Data danych EGiB", date(parcel.data)],
    ]),
    el("h3", {}, "Plan ogólny"),
    research ? el("div", { class: "warning research" }, RESEARCH_DATA_WARNING) : null,
    zones.length
      ? zones.map((zone) => zoneSection(zone, parcel.id_dzialki, address, zoneCompliance(zone)))
      : el("p", { class: "muted" }, "Działka nie leży w żadnej strefie planu."),
    regulations.length
      ? [
          el("h3", {}, "Regulacje"),
          el("ul", {}, regulations.map((r) =>
            el(
              "li",
              {},
              planLink(r.oznaczenie, showRegulation, r.lokalny_id, parcel.id_dzialki, address),
              ` – ${r.nazwa ?? words(r.rodzaj)} (${area(r.pole_m2)})`,
            ),
          )),
        ]
      : null,
    el("h3", {}, "Budynki"),
    buildings.length
      ? el("ul", {}, buildings.map((b) =>
          el(
            "li",
            {},
            el("a", { onclick: () => showBuilding(b.id_budynku, { parcelId: parcel.id_dzialki, address }) }, b.id_budynku),
            ` – ${area(b.pole_m2)}`,
            b.rodzaj ? `, ${buildingKind(b)}` : "",
            b.kondygnacje_nadziemne ? `, kondygnacje: ${b.kondygnacje_nadziemne}` : "",
            b.wysokosc_m === null || b.wysokosc_m === undefined
              ? ""
              : `, wysokość: ${height(b.wysokosc_m)}${b.zrodlo_wysokosci === "domyslna" ? " (szacowana)" : ""}`,
          ),
        ))
      : el("p", { class: "muted" }, "Brak budynków na działce."),
  ];
}

function showParcel(id, options) {
  return showInPanel(async () => parcelContent(await loadParcel(id), options));
}

function showParcelAt(lngLat) {
  return showInPanel(async () => {
    const parcel = await api(API.parcelAt, { lon: lngLat.lng, lat: lngLat.lat });
    return parcelContent(await loadParcel(parcel.id_dzialki));
  });
}

/** Panel budynku z przyciskiem powrotu do działki: tej, z której listy wybrano budynek, albo działki w klikniętym punkcie. */
function showBuilding(id, { lngLat, parcelId, address } = {}) {
  const back = parcelId
    ? el("button", { type: "button", onclick: () => showParcel(parcelId, { address }) }, "Wróć do działki")
    : lngLat
      ? el("button", { type: "button", onclick: () => showParcelAt(lngLat) }, "Działka pod budynkiem")
      : null;
  return showInPanel(async () => {
    const building = await api(API.building, { id });
    highlight(building.geometry);
    selectBuilding(building.id_budynku);
    return [
      el("h2", {}, "Budynek"),
      building.geometry
        ? el(
            "p",
            {},
            el("button", { type: "button", onclick: () => walkBeforeBuilding(building.geometry) }, "Spacer przed budynkiem"),
          )
        : null,
      rows([
        ["Identyfikator", building.id_budynku],
        ["Rodzaj (kod KŚT)", building.rodzaj ? buildingKind(building) : null],
        ["Kondygnacje nadziemne", building.kondygnacje_nadziemne],
        ["Kondygnacje podziemne", building.kondygnacje_podziemne],
        ["Wysokość", height(building.wysokosc_m)],
        ["Źródło wysokości", heightSource(building.zrodlo_wysokosci)],
        ["Pole obrysu", area(building.pole_m2)],
        ["Data danych EGiB", date(building.data)],
      ]),
      el("h3", {}, "Adresy"),
      building.adresy.length
        ? el("ul", {}, building.adresy.map((adres) => el("li", {}, adres)))
        : el("p", { class: "muted" }, "Brak adresów w obrysie."),
      back ? el("p", {}, back) : null,
    ];
  });
}

/** Przybliża mapę do obrysu obiektu (strefa planu bywa dużo większa niż widok). */
function fitTo(geometry) {
  if (geometry) map.fitBounds(bounds(geometry), { padding: 40, maxZoom: 18 });
}

/** Przycisk powrotu do działki, z której panelu otwarto obiekt. */
function backToParcel(parcelId, address) {
  return parcelId
    ? el("p", {}, el("button", { type: "button", onclick: () => showParcel(parcelId, { address, fit: true }) }, "Wróć do działki"))
    : null;
}

function showZone(id, { fit = false, parcelId, address } = {}) {
  return showInPanel(async () => {
    const zone = await api(API.zone, { id });
    highlight(zone.geometry);
    if (fit) fitTo(zone.geometry);
    return [
      el("h2", { class: "zone", style: `--zone-color:${zoneColor(zone.symbol)}` }, `Strefa ${zone.oznaczenie}`),
      el("p", {}, zoneName(zone.symbol, zone.nazwa)),
      zone.dane_badawcze ? el("div", { class: "warning research" }, RESEARCH_DATA_WARNING) : null,
      rows([
        ["Symbol", zone.symbol],
        ["Nazwa w planie", zone.nazwa_alternatywna ?? undefined],
        ["Pole strefy", area(zone.pole_m2)],
        ...zoneParameters(zone),
        ["Status", zone.status ?? undefined],
        ["Obowiązuje od", zone.obowiazuje_od ? date(zone.obowiazuje_od) : undefined],
        ["Identyfikator lokalny", zone.lokalny_id],
      ]),
      backToParcel(parcelId, address),
    ];
  });
}

function showRegulation(id, { fit = false, parcelId, address } = {}) {
  return showInPanel(async () => {
    const regulation = await api(API.regulation, { id });
    highlight(regulation.geometry);
    if (fit) fitTo(regulation.geometry);
    return [
      el("h2", {}, `Regulacja ${regulation.oznaczenie}`),
      el("p", {}, regulation.nazwa ?? words(regulation.rodzaj)),
      regulation.dane_badawcze ? el("div", { class: "warning research" }, RESEARCH_DATA_WARNING) : null,
      rows([
        ["Rodzaj", words(regulation.rodzaj)],
        ["Symbol", regulation.symbol],
        ["Pole", area(regulation.pole_m2)],
        ["Akt planowania", regulation.akt_tytul],
        ["Status", regulation.status ?? undefined],
        ["Obowiązuje od", regulation.obowiazuje_od ? date(regulation.obowiazuje_od) : undefined],
        ["Identyfikator lokalny", regulation.lokalny_id],
      ]),
      backToParcel(parcelId, address),
    ];
  });
}


function onMapClick(event) {
  // W jeździe kliknięcie służy tylko rozglądaniu (zmiana punktów skasowałaby trasę pod jadącym)
  if (walk?.drive) return;
  if (walkPicking) return walkFromPoint(event);
  if (routeMode) return addRoutePoint(event.lngLat);
  const building = buildingAt(event.point);
  if (building) showBuilding(building, { lngLat: event.lngLat });
  else showParcelAt(event.lngLat);
}

// --- wyszukiwarka ---

// Zakładki okienka wyszukiwania: parametr kind w /api/search, podpowiedź i etykieta wyniku
const SEARCH_TABS = {
  adres: { hint: "Ulica i numer, np. najświętszej maryi panny 1 (wielkość liter i polskie znaki bez znaczenia)." },
  dzialka: { hint: "Identyfikator (246401_1.0095.58/4), obręb i numer (95 58/4) albo sam numer (58/4)." },
  budynek: { hint: "Identyfikator EGiB budynku (także początek) albo adres – budynek z tym adresem." },
  pog: { hint: "Oznaczenie strefy lub regulacji (1SU, 12OUZ), symbol (SU) albo nazwa (usługowa)." },
};
const RESULT_KINDS = { adres: "adres", dzialka: "działka", budynek: "budynek", strefa: "strefa", regulacja: "regulacja" };
const SEARCH_TAB_KEY = "spacerownik.searchTab";

/** Etykieta wyniku; strefa dostaje nazwę z legendy (w bazie jest kod listy, np. StrefaUslugowa). */
function resultLabel(result) {
  return result.kind === "strefa" && ZONES[result.symbol] ? `${result.label} – ${ZONES[result.symbol][0]}` : result.label;
}

function chooseResult(result) {
  if (routeMode) {
    // Tryb trasy: wynik wyszukiwania to kolejny punkt trasy z etykietą adresu
    map.flyTo({ center: [result.lon, result.lat], zoom: Math.max(map.getZoom(), 15) });
    addRoutePoint({ lng: result.lon, lat: result.lat }, resultLabel(result));
    return;
  }
  if (result.kind === "strefa" || result.kind === "regulacja") {
    // Obiekt planu bywa duży: mapa dopasowuje się do obrysu po wczytaniu panelu
    (result.kind === "strefa" ? showZone : showRegulation)(result.id, { fit: true });
    return;
  }
  map.flyTo({ center: [result.lon, result.lat], zoom: 18 });
  if (result.kind === "budynek") showBuilding(result.id_budynku, { lngLat: { lng: result.lon, lat: result.lat } });
  else if (result.kind === "adres" && result.id_dzialki) {
    // Punkt adresowy i budynek pod adresem – do spaceru przed budynkiem z panelu działki
    showParcel(result.id_dzialki, {
      address: result.label,
      addressPoint: { lng: result.lon, lat: result.lat },
      addressBuilding: result.id_budynku,
    });
  } else if (result.id_dzialki) showParcel(result.id_dzialki);
  else if (result.id_budynku) showBuilding(result.id_budynku);
}

// Pola wyszukiwania szczegółowego (GET /api/search/<zakładka>): tekst, lista z /api/dictionary albo zakres od–do.
// parent: pole, którego wartość zawęża listę (obręby jednostki, ulice miejscowości); only: obiekt planu, dla
// którego pole ma sens (strefa albo regulacja)
const DETAIL_FIELDS = {
  adres: [
    { name: "miejscowosc", label: "Miejscowość", type: "select", dictionary: "miejscowosci" },
    { name: "ulica", label: "Ulica", type: "text", dictionary: "ulice", parent: "miejscowosc" },
    { name: "numer", label: "Numer", type: "text", placeholder: "np. 12 (także 12A, 12/14)" },
  ],
  dzialka: [
    { name: "id", label: "Identyfikator", type: "text", placeholder: "początek, np. 246401_1.0095." },
    { name: "jednostka", label: "Jednostka (TERYT)", type: "select", dictionary: "jednostki" },
    { name: "obreb", label: "Obręb", type: "select", dictionary: "obreby", parent: "jednostka" },
    { name: "numer", label: "Numer działki", type: "text", placeholder: "np. 58 (także 58/1) albo 58/4" },
  ],
  budynek: [
    { name: "id", label: "Identyfikator", type: "text", placeholder: "początek identyfikatora EGiB" },
    { name: "jednostka", label: "Jednostka (TERYT)", type: "select", dictionary: "jednostki" },
    { name: "obreb", label: "Obręb", type: "select", dictionary: "obreby", parent: "jednostka" },
    { name: "numer", label: "Numer budynku", type: "text", placeholder: "numer w obrębie z identyfikatora" },
    { name: "ulica", label: "Ulica", type: "text", dictionary: "ulice" },
    { name: "numer_adresu", label: "Numer adresu", type: "text" },
    { name: "rodzaj", label: "Rodzaj (KŚT)", type: "select", dictionary: "rodzaje_budynkow" },
  ],
  pog: [
    {
      name: "obiekt",
      label: "Obiekt",
      type: "select",
      options: [["strefa", "Strefy planistyczne"], ["regulacja", "Regulacje"]],
    },
    { name: "oznaczenie", label: "Oznaczenie", type: "text", placeholder: "początek, np. 1S" },
    {
      name: "symbol",
      label: "Strefa",
      type: "select",
      dictionary: "symbole_stref",
      only: "strefa",
      format: (entry) => `${entry.value} – ${zoneName(entry.value, entry.value)}`,
    },
    { name: "profil_podstawowy", label: "Profil podstawowy", type: "select", dictionary: "profile_podstawowe", only: "strefa" },
    { name: "profil_dodatkowy", label: "Profil dodatkowy", type: "select", dictionary: "profile_dodatkowe", only: "strefa" },
    { name: "wysokosc", label: "Maks. wysokość zabudowy (m)", type: "range", only: "strefa" },
    { name: "intensywnosc", label: "Maks. intensywność zabudowy", type: "range", only: "strefa" },
    { name: "zabudowa", label: "Maks. udział pow. zabudowy (%)", type: "range", only: "strefa" },
    { name: "pbc", label: "Min. udział pow. biol. czynnej (%)", type: "range", only: "strefa" },
    {
      name: "rodzaj",
      label: "Rodzaj regulacji",
      type: "select",
      dictionary: "rodzaje_regulacji",
      only: "regulacja",
      format: (entry) => words(entry.label),
    },
  ],
};
// Wyszukiwanie szczegółowe zwraca najwyżej tyle wyników (limit API)
const DETAIL_LIMIT = 50;

const dictionaryCache = new Map();

/** Lista wartości pola z liczbą obiektów; wynik zapamiętany na czas działania strony. */
function dictionary(name, parent) {
  const key = `${name}|${parent ?? ""}`;
  if (!dictionaryCache.has(key)) {
    const params = parent ? { parent } : {};
    const request = api(`${API.dictionary}/${name}`, params).catch((error) => {
      dictionaryCache.delete(key);
      throw error;
    });
    dictionaryCache.set(key, request);
  }
  return dictionaryCache.get(key);
}

/** Formularz szczegółowy zakładki; `values` to stan pól zakładki, `onChange(opóźnienie)` uruchamia wyszukiwanie. */
function detailForm(kind, values, onChange) {
  const fields = DETAIL_FIELDS[kind];
  const rowsByName = new Map();
  const inputs = new Map();

  const set = (name, value) => {
    if (value === "" || value === undefined) delete values[name];
    else values[name] = value;
  };

  const fillSelect = async (field, select) => {
    const parent = field.parent ? values[field.parent] : undefined;
    select.replaceChildren(el("option", { value: "" }, "wczytywanie…"));
    try {
      const entries = await dictionary(field.dictionary, parent);
      const label = field.format ?? ((entry) => entry.label);
      select.replaceChildren(
        el("option", { value: "" }, "— dowolna —"),
        ...entries.map((entry) => el("option", { value: entry.value }, `${label(entry)} (${number(entry.count)})`)),
      );
      select.value = values[field.name] ?? "";
    } catch (error) {
      select.replaceChildren(el("option", { value: "" }, `lista niedostępna: ${error.message}`));
    }
  };

  const fillDatalist = async (field, datalist) => {
    const parent = field.parent ? values[field.parent] : undefined;
    try {
      const entries = await dictionary(field.dictionary, parent);
      datalist.replaceChildren(...entries.map((entry) => el("option", { value: entry.value })));
    } catch {
      datalist.replaceChildren();
    }
  };

  // Pola zależne od obiektu planu (strefa albo regulacja) są widoczne tylko dla wybranego obiektu
  const updateVisibility = () => {
    const object = values.obiekt ?? "strefa";
    for (const field of fields) if (field.only) rowsByName.get(field.name).hidden = field.only !== object;
  };

  // Zmiana pola nadrzędnego czyści i przeładowuje pola od niego zależne
  const resetChildren = (parentName) => {
    for (const child of fields.filter((field) => field.parent === parentName)) {
      delete values[child.name];
      const [childControl, childList] = inputs.get(child.name);
      if (child.type === "select") {
        fillSelect(child, childControl);
      } else {
        childControl.value = "";
        fillDatalist(child, childList);
      }
    }
  };

  const selectControl = (field) => {
    const select = el("select", { name: field.name });
    if (field.options) {
      select.append(...field.options.map(([value, text]) => el("option", { value }, text)));
      select.value = values[field.name] ?? field.options[0][0];
      set(field.name, select.value);
    } else {
      fillSelect(field, select);
    }
    select.addEventListener("change", () => {
      set(field.name, select.value);
      resetChildren(field.name);
      updateVisibility();
      onChange(0);
    });
    inputs.set(field.name, [select]);
    return select;
  };

  const rangeControl = (field) => {
    const box = el("span", { class: "range" });
    for (const suffix of ["od", "do"]) {
      const name = `${field.name}_${suffix}`;
      const input = el("input", {
        type: "number",
        name,
        min: "0",
        step: "any",
        placeholder: suffix,
        "aria-label": `${field.label} ${suffix}`,
      });
      input.value = values[name] ?? "";
      input.addEventListener("input", () => {
        set(name, input.value.trim());
        onChange(SEARCH_DELAY_MS);
      });
      box.append(input);
    }
    return box;
  };

  const textControl = (field) => {
    const input = el("input", {
      type: "text",
      name: field.name,
      autocomplete: "off",
      spellcheck: "false",
      placeholder: field.placeholder,
    });
    input.value = values[field.name] ?? "";
    let datalist = null;
    if (field.dictionary) {
      // Podpowiedzi z bazy (np. nazwy ulic); można też wpisać fragment
      datalist = el("datalist", { id: `lista-${kind}-${field.name}` });
      input.setAttribute("list", datalist.id);
      fillDatalist(field, datalist);
    }
    input.addEventListener("input", () => {
      set(field.name, input.value.trim());
      onChange(SEARCH_DELAY_MS);
    });
    inputs.set(field.name, [input, datalist]);
    return [input, datalist];
  };

  const controls = { select: selectControl, range: rangeControl, text: textControl };
  const form = el("div", { class: "search-form" });
  for (const field of fields) {
    const row = el("label", { class: "field" }, el("span", {}, field.label), controls[field.type](field));
    rowsByName.set(field.name, row);
    form.append(row);
  }
  updateVisibility();
  return form;
}

/** Parametry wyszukiwania szczegółowego: wypełnione pola bez pól ukrytych dla wybranego obiektu planu. */
function detailParams(kind, values) {
  const object = values.obiekt ?? "strefa";
  const visible = new Set(
    DETAIL_FIELDS[kind]
      .filter((field) => !field.only || field.only === object)
      .flatMap((field) => (field.type === "range" ? [`${field.name}_od`, `${field.name}_do`] : [field.name])),
  );
  return Object.fromEntries(Object.entries(values).filter(([name, value]) => visible.has(name) && value !== ""));
}

function setupSearch() {
  const dialog = $("search-dialog");
  const opener = $("search-open");
  const input = $("search");
  const list = $("search-results");
  const details = $("search-details");
  const tabs = [...dialog.querySelectorAll("[data-kind]")];
  let kind = SEARCH_TABS[localStorage.getItem(SEARCH_TAB_KEY)] ? localStorage.getItem(SEARCH_TAB_KEY) : "adres";
  // Stan pól szczegółowych każdej zakładki zostaje przy przełączaniu zakładek
  const detailValues = Object.fromEntries(Object.keys(DETAIL_FIELDS).map((name) => [name, {}]));
  let timer;
  let controller;
  let results = [];
  let active = -1;
  let truncated = false;

  const open = () => {
    dialog.hidden = false;
    opener.setAttribute("aria-expanded", "true");
    if (!details.open) {
      input.focus();
      input.select();
    }
  };

  const close = () => {
    dialog.hidden = true;
    opener.setAttribute("aria-expanded", "false");
  };

  const render = () => {
    list.replaceChildren(
      ...nodes([
        results.length
          ? results.map((result, index) =>
              el(
                "li",
                { role: "option", "aria-selected": index === active ? "true" : "false", onclick: () => choose(index) },
                el("span", { class: "kind" }, RESULT_KINDS[result.kind] ?? result.kind),
                resultLabel(result),
              ),
            )
          : el("li", { class: "empty" }, "Brak wyników."),
        truncated ? el("li", { class: "empty" }, `Pokazano pierwsze ${DETAIL_LIMIT} wyników – zawęź wyszukiwanie.`) : null,
      ]),
    );
  };

  const choose = (index) => {
    const result = results[index];
    if (!result) return;
    close();
    chooseResult(result);
  };

  const run = async (request, limit) => {
    controller?.abort();
    controller = new AbortController();
    try {
      results = await request(controller.signal);
      truncated = limit !== undefined && results.length >= limit;
      active = -1;
      render();
    } catch (error) {
      if (error.name === "AbortError") return;
      results = [];
      list.replaceChildren(el("li", { class: "empty" }, error.message));
    }
  };

  const clear = () => {
    controller?.abort();
    results = [];
    list.replaceChildren();
  };

  // Otwarta sekcja „Szczegółowe” przejmuje wyszukiwanie: wyniki z pól formularza zamiast z pola szybkiego
  const schedule = (delay) => {
    clearTimeout(timer);
    if (details.open) {
      const params = detailParams(kind, detailValues[kind]);
      // Sam wybór obiektu planu (strefy albo regulacje) to jeszcze nie warunek
      if (!Object.keys(params).some((name) => name !== "obiekt")) return clear();
      const request = (signal) => api(`${API.search}/${kind}`, { ...params, limit: DETAIL_LIMIT }, { signal });
      timer = setTimeout(() => run(request, DETAIL_LIMIT), delay);
      return;
    }
    const query = input.value.trim();
    // Numer działki może mieć jeden znak; pozostałe rodzaje wymagają co najmniej dwóch
    if (query.length < (kind === "dzialka" ? 1 : 2)) return clear();
    const request = (signal) => api(API.search, { q: query, kind }, { signal });
    timer = setTimeout(() => run(request), delay);
  };

  const showDetails = () => {
    input.hidden = details.open;
    $("search-hint").hidden = details.open;
    $("search-form").replaceChildren(...nodes(details.open ? detailForm(kind, detailValues[kind], schedule) : null));
    schedule(0);
  };

  const selectTab = (name) => {
    kind = name;
    localStorage.setItem(SEARCH_TAB_KEY, name);
    for (const tab of tabs) tab.setAttribute("aria-selected", tab.dataset.kind === name ? "true" : "false");
    $("search-hint").textContent = SEARCH_TABS[name].hint;
    input.placeholder = `Szukaj: ${tabs.find((tab) => tab.dataset.kind === name).textContent}`;
    if (!details.open) input.focus();
    // Ten sam tekst albo te same pola w nowej zakładce wyszukiwane od razu
    showDetails();
  };

  for (const tab of tabs) tab.addEventListener("click", () => selectTab(tab.dataset.kind));
  details.addEventListener("toggle", showDetails);
  opener.addEventListener("click", () => (dialog.hidden ? open() : close()));
  input.addEventListener("input", () => schedule(SEARCH_DELAY_MS));

  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") return close();
    if (!results.length) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      active = (active + step + results.length) % results.length;
      render();
    } else if (event.key === "Enter") {
      event.preventDefault();
      choose(Math.max(active, 0));
    }
  });

  // Kliknięcie poza okienkiem i przyciskiem zamyka okienko; Esc poza polem też
  document.addEventListener("mousedown", (event) => {
    if (!dialog.hidden && !dialog.contains(event.target) && !opener.contains(event.target)) close();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !dialog.hidden) close();
    // Skrót "/" otwiera wyszukiwarkę, gdy kursor nie stoi w polu formularza
    const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName);
    if (event.key === "/" && dialog.hidden && !typing) {
      event.preventDefault();
      open();
    }
  });

  selectTab(kind);
}

// --- trasa samochodowa ---

// Punkty trasy (start, przystanki, przy stałym końcu – koniec na końcu listy) i opcje, zapamiętane w przeglądarce
const ROUTE_KEY = "spacerownik.route";
// Limit przystanków jak w POST /api/route
const ROUTE_MAX_STOPS = 25;
const ROUTE_ENDINGS = { dowolny: "na ostatnim przystanku", staly: "w ostatnim punkcie listy", powrot: "powrót na start" };
const ROUTE_METRICS = { czas: "najszybsza", dlugosc: "najkrótsza" };
const ROUTE_METHODS = {
  dokladna: "kolejność optymalna",
  przyblizona: "kolejność przybliżona (dużo przystanków)",
  uzytkownika: "kolejność z listy",
};

// Podpowiedź pustego panelu (jak w index.html)
const PANEL_HINT = "Kliknij działkę lub budynek na mapie albo wyszukaj adres.";
const finite = (value) => typeof value === "number" && Number.isFinite(value);

// Tryb trasy: kliknięcie mapy i wynik wyszukiwania dodają punkt zamiast otwierać panel działki
let routeMode = false;
// Wczytanie przy starcie modułu, więc dopiero po stałych używanych w loadRoutePlan
let routePlan = loadRoutePlan();
// Wynik POST /api/route dla bieżącej listy; każda zmiana listy albo opcji go kasuje
let routeResult = null;
let routeBusy = false;
let routeMessage = null;
let routeMarkers = [];
// Numer zmiany listy: wynik wyznaczony dla starszej listy (zmiana w trakcie obliczeń) jest pomijany
let routeRevision = 0;

/** Punkty i opcje trasy z przeglądarki; złe wpisy pomijane, nieznane opcje – domyślne. */
function loadRoutePlan() {
  const stored = storedObject(ROUTE_KEY);
  const points = (Array.isArray(stored.points) ? stored.points : [])
    .filter((point) => point && finite(point.lng) && finite(point.lat))
    .slice(0, ROUTE_MAX_STOPS + 2)
    .map(({ lng, lat, label }) => ({ lng, lat, label: typeof label === "string" ? label : null }));
  return {
    points,
    zakonczenie: Object.hasOwn(ROUTE_ENDINGS, stored.zakonczenie) ? stored.zakonczenie : "dowolny",
    metryka: Object.hasOwn(ROUTE_METRICS, stored.metryka) ? stored.metryka : "czas",
    optymalizuj: stored.optymalizuj !== false,
  };
}

const pointText = (point) => point.label ?? `${number(point.lat, 5)}, ${number(point.lng, 5)}`;
const fixedEnd = () => routePlan.zakonczenie === "staly";

/** Przystanki listy (bez startu i stałego końca). */
function routeStops() {
  return routePlan.points.slice(1, fixedEnd() ? -1 : undefined);
}

/** Powód, dla którego trasy nie da się jeszcze wyznaczyć; null – można wyznaczać. */
function routeProblem() {
  const stops = routeStops().length;
  if (routePlan.points.length < (fixedEnd() ? 3 : 2)) {
    return `Dodaj start i co najmniej jeden przystanek${fixedEnd() ? " oraz koniec" : ""}.`;
  }
  if (stops > ROUTE_MAX_STOPS) return `Najwyżej ${ROUTE_MAX_STOPS} przystanków (jest ${stops}).`;
  return null;
}

/** Zmiana listy albo opcji: zapis w przeglądarce, skasowany wynik, nowe znaczniki i panel. */
function routeChanged() {
  localStorage.setItem(ROUTE_KEY, JSON.stringify(routePlan));
  routeRevision++;
  routeResult = null;
  routeMessage = null;
  map.getSource("trasa").setData(EMPTY_COLLECTION);
  renderRoute();
}

function addRoutePoint({ lng, lat }, label = null) {
  if (routePlan.points.length >= ROUTE_MAX_STOPS + 2) {
    routeMessage = `Najwyżej ${ROUTE_MAX_STOPS} przystanków.`;
    renderRoute();
    return;
  }
  routePlan.points.push({ lng, lat, label });
  routeChanged();
}

function moveRoutePoint(index, step) {
  const points = routePlan.points;
  [points[index], points[index + step]] = [points[index + step], points[index]];
  routeChanged();
}

function removeRoutePoint(index) {
  routePlan.points.splice(index, 1);
  routeChanged();
}

/** Etykieta punktu listy: S – start, K – stały koniec, przystanki numerami w kolejności przejazdu z wyniku. */
function routePointName(index) {
  const last = routePlan.points.length - 1;
  if (index === 0) return "S";
  if (fixedEnd() && index === last && last > 0) return "K";
  const stop = index - 1;
  return String(routeResult ? routeResult.kolejnosc.indexOf(stop) + 1 : stop + 1);
}

// Start i koniec (litery) w kolorze akcentu, przystanki (numery) – w kolorze odnośników
const routeBadgeClass = (base, name) => (/^\d+$/.test(name) ? base : `${base} route-marker-end`);

/** Znaczniki punktów; przeciągnięcie przenosi punkt (etykieta adresu przestaje pasować, więc znika). */
function renderRouteMarkers() {
  routeMarkers.forEach((marker) => marker.remove());
  routeMarkers = [];
  if (!routeMode) return;
  routePlan.points.forEach((point, index) => {
    const name = routePointName(index);
    const element = el("div", { class: routeBadgeClass("route-marker", name), title: pointText(point) }, name);
    const marker = new maplibregl.Marker({ element, draggable: true }).setLngLat([point.lng, point.lat]).addTo(map);
    marker.on("dragend", () => {
      const { lng, lat } = marker.getLngLat();
      routePlan.points[index] = { lng, lat, label: null };
      routeChanged();
    });
    routeMarkers.push(marker);
  });
}

const routeKm = (meters) => `${number(meters / 1000, 1)} km`;
const routeMinutes = (seconds) => (seconds < 60 ? "poniżej 1 min" : `${number(seconds / 60)} min`);

/** Nazwy kolejnych punktów przejazdu z wyniku: S, numery przystanków, K albo powrót na S. */
function routeLegNames(result) {
  const names = ["S", ...result.kolejnosc.map((_, position) => String(position + 1))];
  if (fixedEnd()) names.push("K");
  if (routePlan.zakonczenie === "powrot") names.push("S");
  return names;
}

/** Przestawia przystanki listy w kolejność z wyniku (wynik zostaje, numery znaczników się nie zmieniają). */
function acceptRouteOrder() {
  const stops = routeStops();
  const ordered = routeResult.kolejnosc.map((stop) => stops[stop]);
  const end = fixedEnd() ? routePlan.points.slice(-1) : [];
  routePlan.points = [routePlan.points[0], ...ordered, ...end];
  localStorage.setItem(ROUTE_KEY, JSON.stringify(routePlan));
  routeResult = { ...routeResult, kolejnosc: ordered.map((_, position) => position) };
  renderRoute();
}

const routeButton = (text, onclick, disabled = false) =>
  el("button", { type: "button", class: "route-button", disabled, onclick }, text);

function routeResultSection(result) {
  const names = routeLegNames(result);
  const reordered = result.kolejnosc.some((stop, position) => stop !== position);
  return [
    el("h3", {}, "Wynik"),
    rows([
      ["Długość", routeKm(result.dlugosc_m)],
      ["Czas przejazdu", routeMinutes(result.czas_s)],
      ["Kolejność", ROUTE_METHODS[result.metoda] ?? result.metoda],
    ]),
    el(
      "div",
      { class: "route-actions" },
      routeButton("Jedź trasą", () => startDrive(result)),
      reordered && routeButton("Przyjmij kolejność", acceptRouteOrder),
    ),
    el("p", { class: "note" }, "Czas przy dopuszczalnych prędkościach, bez ruchu ulicznego i świateł."),
    result.odcinki.map((leg, index) =>
      el(
        "details",
        { class: "route-leg" },
        el("summary", {}, `${names[index]} → ${names[index + 1]}: ${routeKm(leg.dlugosc_m)}, ${routeMinutes(leg.czas_s)}`),
        leg.ulice.length
          ? el("ul", {}, leg.ulice.map((street) => el("li", {}, street)))
          : el("p", { class: "muted" }, "Bez nazw ulic."),
      ),
    ),
  ];
}

function routePointRow(point, index) {
  const last = routePlan.points.length - 1;
  const button = (text, title, onclick, disabled = false) =>
    el("button", { type: "button", title, "aria-label": title, disabled, onclick }, text);
  return el(
    "li",
    {},
    el("span", { class: routeBadgeClass("route-badge", routePointName(index)) }, routePointName(index)),
    el("span", { class: "route-label", title: pointText(point) }, pointText(point)),
    button("↑", "Przesuń wyżej", () => moveRoutePoint(index, -1), index === 0),
    button("↓", "Przesuń niżej", () => moveRoutePoint(index, 1), index === last),
    button("×", "Usuń punkt", () => removeRoutePoint(index)),
  );
}

function routeSelect(name, choices) {
  return el(
    "select",
    {
      onchange: (event) => {
        routePlan[name] = event.target.value;
        routeChanged();
      },
    },
    Object.entries(choices).map(([value, label]) => el("option", { value, selected: routePlan[name] === value }, label)),
  );
}

/** Panel trasy: lista punktów, opcje, przycisk wyznaczania, komunikat i wynik. */
function renderRoute() {
  renderRouteMarkers();
  if (!routeMode) return;
  // Wczytywanie innego panelu (np. działki sprzed włączenia trasy) nie nadpisze panelu trasy
  panelRequest++;
  const problem = routeProblem();
  $("panel-content").replaceChildren(
    ...nodes([
      el("h2", {}, "Trasa samochodowa"),
      el(
        "p",
        { class: "hint" },
        "Klikaj na mapie albo wybieraj adresy w wyszukiwarce: pierwszy punkt to start, kolejne – przystanki. "
          + "Znaczniki można przeciągać.",
      ),
      routePlan.points.length
        ? el("ol", { class: "route-points" }, routePlan.points.map(routePointRow))
        : el("p", { class: "muted" }, "Brak punktów."),
      el(
        "div",
        { class: "route-options" },
        el("label", {}, "Koniec trasy ", routeSelect("zakonczenie", ROUTE_ENDINGS)),
        el("label", {}, "Trasa ", routeSelect("metryka", ROUTE_METRICS)),
        el(
          "label",
          {},
          el("input", {
            type: "checkbox",
            checked: routePlan.optymalizuj,
            onchange: (event) => {
              routePlan.optymalizuj = event.target.checked;
              routeChanged();
            },
          }),
          " Optymalizuj kolejność przystanków",
        ),
      ),
      el(
        "div",
        { class: "route-actions" },
        routeButton("Wyznacz trasę", calculateRoute, routeBusy || Boolean(problem)),
        routeButton("Wyczyść", clearRoute, routeBusy || !routePlan.points.length),
        routeButton("Zamknij", () => setRouteMode(false)),
      ),
      routeBusy && el("p", { class: "muted" }, "Wyznaczanie… (do kilku sekund)"),
      (routeMessage || problem) && el("p", { class: "route-message" }, routeMessage ?? problem),
      routeResult && routeResultSection(routeResult),
    ]),
  );
}

/** Ciało POST /api/route z listy punktów i opcji. */
function routeRequest() {
  const point = ({ lng, lat }) => ({ lon: lng, lat });
  const body = {
    start: point(routePlan.points[0]),
    przystanki: routeStops().map(point),
    zakonczenie: routePlan.zakonczenie,
    metryka: routePlan.metryka,
    optymalizuj: routePlan.optymalizuj,
  };
  if (fixedEnd()) body.koniec = point(routePlan.points.at(-1));
  return body;
}

async function calculateRoute() {
  const revision = routeRevision;
  routeBusy = true;
  routeMessage = null;
  renderRoute();
  try {
    const result = await api(API.route, {}, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(routeRequest()),
    });
    if (revision !== routeRevision || !routeMode) return;
    routeResult = result;
    const features = result.odcinki.map((leg) => ({ type: "Feature", geometry: leg.geometria, properties: {} }));
    map.getSource("trasa").setData({ type: "FeatureCollection", features });
    fitTo({ type: "MultiLineString", coordinates: result.odcinki.map((leg) => leg.geometria.coordinates) });
  } catch (error) {
    if (revision !== routeRevision) return;
    routeMessage = error instanceof ApiError ? error.message : `Nie udało się wyznaczyć trasy: ${error.message}`;
  } finally {
    routeBusy = false;
    renderRoute();
  }
}

function clearRoute() {
  routePlan.points = [];
  routeChanged();
}

/** Włącza albo wyłącza tryb trasy; po wyłączeniu linia i znaczniki znikają, a lista zostaje zapamiętana. */
function setRouteMode(enabled) {
  routeMode = enabled;
  updateModeButtons();
  map.getCanvasContainer().classList.toggle("route-picking", enabled);
  if (enabled) {
    highlight();
    renderRoute();
    return;
  }
  routeRevision++;
  routeResult = null;
  routeMessage = null;
  map.getSource("trasa").setData(EMPTY_COLLECTION);
  renderRouteMarkers();
  panelRequest++;
  $("panel-content").replaceChildren(el("p", { class: "hint" }, PANEL_HINT));
}

function setupRoute() {
  $("drive-pause").addEventListener("click", (event) => {
    toggleDrivePause();
    // Bez fokusu na przycisku spacja nie przełączy pauzy drugi raz (klawisz jazdy i aktywacja przycisku)
    event.currentTarget.blur();
  });
}

// --- jazda trasą ---

// Jazda wzdłuż wyznaczonej trasy to tryb spaceru, w którym kamerę przesuwa trasa: oczy kierowcy, kierunek patrzenia
// na punkt DRIVE_LOOKAHEAD_M przed kamerą z ograniczoną szybkością obrotu (bez szarpnięć na zakrętach), postój
// na każdym przystanku. Prędkość jedna na całej trasie (ustawienie driveSpeed)
const DRIVER_EYE_M = 1.2;
const DRIVE_LOOKAHEAD_M = 20;
const DRIVE_TURN_DEG_S = 90;
const DRIVE_SPEED_STEP = 10;
// Klawisze jazdy (pojedyncze naciśnięcia): 0 – pauza, ±1 – prędkość o DRIVE_SPEED_STEP km/h; poza WALK_KEYS
const DRIVE_KEYS = { Space: 0, Equal: 1, NumpadAdd: 1, Minus: -1, NumpadSubtract: -1 };
const DRIVE_STOP_TITLES = { S: "Start", K: "Koniec" };

// Różnica kątów sprowadzona do przedziału od -180° do 180°
const angleDelta = (degrees) => ((((degrees + 180) % 360) + 360) % 360) - 180;

/** Opis punktu przejazdu o nazwie z wyniku (S, numer albo K): adres albo współrzędne z listy punktów trasy. */
function drivePointLabel(result, name, position) {
  const points = routePlan.points;
  if (name === "S") return pointText(points[0]);
  if (name === "K") return pointText(points.at(-1));
  return pointText(points[result.kolejnosc[position - 1] + 1]);
}

/** Trasa z wyniku jako jedna linia w lokalnych metrach z długościami narastająco i przystankami na końcach odcinków. */
function drivePath(result) {
  const [lng, lat] = result.odcinki[0].geometria.coordinates[0];
  const local = localMeters({ lng, lat });
  const names = routeLegNames(result);
  const points = [];
  const lengths = [];
  const stops = [];
  result.odcinki.forEach((leg, index) => {
    for (const coordinate of leg.geometria.coordinates) {
      const [x, y] = local.toXY(coordinate);
      const previous = points.at(-1);
      if (previous && previous[0] === x && previous[1] === y) continue;
      lengths.push(previous ? lengths.at(-1) + Math.hypot(x - previous[0], y - previous[1]) : 0);
      points.push([x, y]);
    }
    const name = names[index + 1];
    const title = DRIVE_STOP_TITLES[name] ?? `Przystanek ${name}`;
    stops.push({ distance: lengths.at(-1), title, label: drivePointLabel(result, name, index + 1) });
  });
  return { local, points, lengths, stops, length: lengths.at(-1) };
}

/** Punkt trasy (lokalne metry) po przejechaniu `distance` metrów od startu. */
function drivePointAt(path, distance) {
  const { points, lengths } = path;
  const along = clamp(distance, 0, path.length);
  let low = 0;
  let high = lengths.length - 1;
  while (high - low > 1) {
    const middle = (low + high) >> 1;
    if (lengths[middle] < along) low = middle;
    else high = middle;
  }
  const span = lengths[high] - lengths[low];
  const t = span ? (along - lengths[low]) / span : 0;
  const [[ax, ay], [bx, by]] = [points[low], points[high]];
  return [ax + t * (bx - ax), ay + t * (by - ay)];
}

/** Kierunek jazdy w stopniach (0° – północ) na punkt DRIVE_LOOKAHEAD_M dalej; na końcu trasy – z ostatniego kawałka. */
function driveHeading(path, distance) {
  for (const [from, to] of [
    [distance, distance + DRIVE_LOOKAHEAD_M],
    [distance - DRIVE_LOOKAHEAD_M, distance],
  ]) {
    const [ax, ay] = drivePointAt(path, from);
    const [bx, by] = drivePointAt(path, to);
    if (Math.hypot(bx - ax, by - ay) > 0.5) return (Math.atan2(bx - ax, by - ay) * 180) / Math.PI;
  }
  return null;
}

/** Rusza z punktu S trasy z wyniku POST /api/route (trwający spacer kończy). */
function startDrive(result) {
  const path = drivePath(result);
  if (walk) stopWalk();
  const heading = driveHeading(path, 0) ?? map.getBearing();
  startWalk(path.local.toLngLat(path.points[0]), heading);
  // stop – numer przystanku, do którego jedzie; wait – pozostały postój w sekundach
  walk.drive = { path, distance: 0, heading, stop: 0, wait: 0, paused: false, finished: false };
  $("walk-bar").classList.add("driving");
  $("walk-stop").textContent = "Zakończ jazdę (Esc)";
  // Jazda to tryb Trasa (startWalk wcisnął Spacer, zanim jazda się zaczęła)
  updateModeButtons();
  updateDriveBar();
}

/** Klatka jazdy: rozglądanie (mysz i strzałki jako przesunięcie względem kierunku jazdy), ruch i postoje. */
function stepDrive(dt) {
  const drive = walk.drive;
  const pressed = (code) => (walk.keys.has(code) ? 1 : 0);
  // Mysz zmienia walk.bearing między klatkami – różnica względem kierunku jazdy to rozglądanie
  const turn = pressed("ArrowRight") - pressed("ArrowLeft");
  const look = angleDelta(walk.bearing - drive.heading) + turn * walkSettings.turnSpeed * dt;
  const tilt = pressed("ArrowUp") - pressed("ArrowDown");
  walk.pitch = clamp(walk.pitch + tilt * PITCH_DEG_S * dt, WALK_PITCH.min, walkMaxPitch());
  if (!drive.paused && !drive.finished) {
    if (drive.wait > 0) drive.wait -= dt;
    else {
      const target = drive.path.stops[drive.stop];
      drive.distance = Math.min(drive.distance + (walkSettings.driveSpeed / 3.6) * dt, target.distance);
      if (drive.distance >= target.distance) {
        if (drive.stop === drive.path.stops.length - 1) drive.finished = true;
        else {
          drive.stop++;
          drive.wait = walkSettings.stopPause;
        }
      }
    }
  }
  const heading = driveHeading(drive.path, drive.distance);
  if (heading !== null) {
    const limit = DRIVE_TURN_DEG_S * dt;
    drive.heading += clamp(angleDelta(heading - drive.heading), -limit, limit);
  }
  const { lng, lat } = drive.path.local.toLngLat(drivePointAt(drive.path, drive.distance));
  walk.lng = lng;
  walk.lat = lat;
  walk.bearing = drive.heading + look;
  placeWalkCamera();
  updateDriveBar();
}

const driveStopText = (stop) => `${stop.title}: ${stop.label}`;

/** Pasek jazdy: prędkość, następny przystanek albo postój, pozostała droga; przycisk pauzy. */
function updateDriveBar() {
  const drive = walk.drive;
  const { stops, length } = drive.path;
  let state;
  if (drive.finished) state = "Koniec trasy";
  else if (drive.wait > 0) state = `Postój – ${driveStopText(stops[drive.stop - 1])}`;
  else state = `Do: ${driveStopText(stops[drive.stop])}`;
  if (drive.paused) state = `Pauza · ${state}`;
  const left = routeKm(length - drive.distance);
  $("drive-info").textContent = `${number(walkSettings.driveSpeed)} km/h · ${state} · do końca ${left}`;
  $("drive-pause").textContent = drive.paused ? "Jedź dalej" : "Pauza";
}

function toggleDrivePause() {
  if (!walk?.drive) return;
  walk.drive.paused = !walk.drive.paused;
  updateDriveBar();
}

function changeDriveSpeed(direction) {
  setWalkSetting("driveSpeed", walkSettings.driveSpeed + direction * DRIVE_SPEED_STEP);
  updateDriveBar();
}

// --- stan danych i inicjalne zasilenie ---

/** Baner pod paskiem; research – informacja o danych badawczych, którą ustawienie ogólne może ukryć. */
function showBanner(text, { action = false, disabled = false, research = false } = {}) {
  $("banner").hidden = false;
  $("banner").classList.toggle("research", research);
  $("banner-text").textContent = text;
  $("banner-action").hidden = !action;
  $("banner-action").disabled = disabled;
}

const hideBanner = () => ($("banner").hidden = true);

/** Czy przebieg to import jednego zbioru z pliku (zakładka Dane), a nie zasilenie pustej bazy. */
const isFileImport = (state) => Boolean(state.kind) && state.kind !== INITIAL_KIND;

function importProgress(state) {
  const pages = state.pages_total ? ` (strona ${state.pages_done ?? 0} z ${state.pages_total})` : "";
  const what = isFileImport(state) ? "Import z pliku" : "Zasilanie bazy";
  return `${what}: ${state.step ?? "przygotowanie"}${pages}…`;
}

/** Podsumowanie zakończonego przebiegu; wysokości budynków osobno, bo to nie nowe obiekty. */
function importDoneText(state) {
  const total = (results) => results.reduce((sum, result) => sum + result.saved, 0);
  const objects = total(state.results.filter((result) => result.name !== HEIGHTS_STEP));
  const heights = state.results.filter((result) => result.name === HEIGHTS_STEP);
  const heightsText = heights.length ? `, wysokości ${number(total(heights))} budynków` : "";
  // Uwagi przebiegu, np. drogi OSM pominięte przy przeciążonym serwerze Overpass
  const note = state.message ? ` ${state.message}` : "";
  if (isFileImport(state)) {
    const title = FILE_DATASET_TITLES[state.kind] ?? state.kind;
    return `Zaimportowano ${title}: ${number(objects)} obiektów${heightsText}.${note}`;
  }
  return `Baza zasilona: ${number(objects)} obiektów${heightsText}.${note}`;
}

async function pollImport() {
  let state;
  try {
    state = await api(API.importStatus);
  } catch (error) {
    showBanner(`Nie udało się odczytać stanu zasilenia: ${error.message}`);
    return;
  }
  if (state.status === "running") {
    showBanner(importProgress(state));
    setTimeout(pollImport, IMPORT_POLL_MS);
  } else if (state.status === "done") {
    showBanner(importDoneText(state));
    reloadTiles();
    refreshDataTab();
    // Komunikat z uwagą (np. pominięte drogi) zostaje, aż użytkownik go przeczyta
    if (!state.message) setTimeout(hideBanner, 8000);
  } else if (state.status === "failed" && isFileImport(state)) {
    showBanner(`Import z pliku nie powiódł się: ${state.message ?? "nieznany błąd"}`);
    refreshDataTab();
  } else if (state.status === "failed") {
    showBanner(`Zasilenie nie powiodło się: ${state.message ?? "nieznany błąd"}`, { action: true });
  } else if (state.status === "skipped" && isFileImport(state)) {
    // Zbiór zdążył trafić do bazy innym sposobem: komunikat mówi, że nic nie zmieniono
    showBanner(state.message ?? "Import pominięty.");
    refreshDataTab();
  } else {
    // idle albo skipped: nic nie trwa – sprawdzamy, czy baza nadal jest pusta
    await checkData();
  }
}

async function startImport() {
  showBanner("Uruchamianie zasilenia…", { action: true, disabled: true });
  try {
    await api(API.importInitial, {}, { method: "POST" });
  } catch (error) {
    // 409: zasilenie już trwa albo baza ma dane – stan pokaże odczyt statusu
    if (!(error instanceof ApiError && error.status === 409)) {
      showBanner(`Nie udało się uruchomić zasilenia: ${error.message}`, { action: true });
      return;
    }
  }
  pollImport();
}

// --- zakładka Dane: zbiory w bazie i import z pliku ---

/** Odświeża zakładkę Dane, gdy jest widoczna (okno ustawień otwarte na tej zakładce). */
function refreshDataTab() {
  if (!$("settings").open) return;
  const tab = localStorage.getItem(SETTINGS_TAB_KEY);
  if (tab === "dane") renderDataSets();
  if (tab === "oprogramie") renderAboutVersion();
}

/** Wersja programu w zakładce O programie z /api/health; przy niedostępnej bazie (503) ciało też ma wersję. */
async function renderAboutVersion() {
  const target = $("about-version");
  if (target.dataset.loaded) return;
  try {
    const body = await (await fetch(API.health)).json();
    if (typeof body.wersja !== "string") return;
    target.textContent = body.wersja;
    target.dataset.loaded = "1";
  } catch {
    // Serwer nie odpowiada – zostaje „—”, kolejne otwarcie zakładki spróbuje ponownie
  }
}

async function renderDataSets() {
  const body = $("data-sets").tBodies[0];
  let status;
  try {
    status = await api(API.dataStatus);
  } catch (error) {
    body.replaceChildren(el("tr", {}, el("td", { colspan: 3 }, `Nie udało się odczytać stanu danych: ${error.message}`)));
    return;
  }
  body.replaceChildren(...DATA_SETS.map((set) => dataSetRow(set, status[set.count] ?? 0)));
}

/** Wiersz zbioru: liczba w bazie, a przy pustym zbiorze z pliku – wybór pliku i przycisk importu. */
function dataSetRow(set, count) {
  const cells = [el("td", {}, set.label), el("td", { class: "count" }, number(count))];
  if (!set.file || count > 0) {
    const note = count > 0 ? "w bazie" : "zasilenie pustej bazy";
    return el("tr", {}, ...cells, el("td", { class: "muted" }, note));
  }
  const input = el("input", { type: "file", accept: set.accept, "aria-label": `Plik: ${set.label}` });
  const button = el("button", { type: "button", disabled: true }, "Importuj");
  input.addEventListener("change", () => (button.disabled = input.files.length === 0));
  button.addEventListener("click", () => uploadDataset(set.file, input.files[0], button));
  return el("tr", {}, ...cells, el("td", { class: "upload" }, input, button));
}

/** Wysyła plik jako surowe ciało PUT (XMLHttpRequest, żeby pokazać postęp wysyłania), potem śledzi import. */
function uploadDataset(kind, file, button) {
  button.disabled = true;
  const url = new URL(`${API.importFile}/${kind}`, window.location.origin);
  url.searchParams.set("nazwa", file.name);
  const request = new XMLHttpRequest();
  const failed = (detail) => {
    showBanner(`Nie udało się zaimportować pliku ${file.name}: ${detail}`);
    button.disabled = false;
  };
  request.upload.addEventListener("progress", (event) => {
    if (!event.lengthComputable) return;
    showBanner(`Wysyłanie pliku ${file.name}: ${Math.round((event.loaded / event.total) * 100)}%…`);
  });
  request.addEventListener("load", () => {
    if (request.status === 202) {
      pollImport();
      return;
    }
    let detail = `błąd ${request.status}`;
    try {
      const body = JSON.parse(request.responseText);
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // treść bez JSON – zostaje sam kod
    }
    failed(detail);
  });
  request.addEventListener("error", () => failed("brak połączenia z serwerem"));
  request.open("PUT", url);
  showBanner(`Wysyłanie pliku ${file.name}…`);
  request.send(file);
}

async function checkData() {
  try {
    const [status, importState] = await Promise.all([api(API.dataStatus), api(API.importStatus)]);
    if (importState.status === "running") return pollImport();
    if (status.empty) {
      showBanner("Baza danych jest pusta. Zasil ją danymi EGiB, adresami i planem ogólnym.", { action: true });
    } else if (status.plan_dane_badawcze) {
      showBanner(RESEARCH_DATA_WARNING, { research: true });
    } else {
      hideBanner();
    }
  } catch (error) {
    showBanner(error instanceof ApiError && error.status === 503 ? "Baza danych nie odpowiada." : error.message);
  }
}

// --- start ---

function start() {
  try {
    map = createMap();
  } catch (error) {
    // MapLibre 6 wymaga WebGL2; bez niego konstruktor rzuca wyjątek
    $("map").replaceChildren(
      el("p", { class: "map-error" }, `Nie można wyświetlić mapy (przeglądarka bez WebGL2?): ${error.message}`),
    );
    return;
  }
  // Kompas z pochyleniem: po obróceniu mapy w 3D kliknięcie przywraca północ u góry
  map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-left");
  map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
  map.on("load", setupLayerToggles);
  map.on("click", onMapClick);
  map.on("mouseenter", "budynki-fill", () => (map.getCanvas().style.cursor = "pointer"));
  map.on("mouseleave", "budynki-fill", () => (map.getCanvas().style.cursor = ""));
  map.on("mouseenter", BUILDING_3D_LAYER, () => (map.getCanvas().style.cursor = "pointer"));
  map.on("mouseleave", BUILDING_3D_LAYER, () => (map.getCanvas().style.cursor = ""));
  map.on("error", (event) => console.warn("MapLibre:", event.error?.message ?? event));
  $("banner-action").addEventListener("click", startImport);
  setupSearch();
  setupModes();
  setupWalk();
  setupRoute();
  setupSettings();
  setupMinimap();
  checkData();
}

start();
