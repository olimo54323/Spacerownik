# Instrukcja dla programisty

## 1. Wymagania

| Składnik | Wersja | Uwagi |
|---|---|---|
| Docker z Docker Compose | Docker Desktop 4.x / Engine 27+ | baza PostGIS i obraz aplikacji |
| Python | 3.14 | tylko do pracy bez Dockera: testy, lint, dokumentacja, uruchamianie z `--reload` |
| Git | 2.x | |
| `psql` | 18 | opcjonalnie; można też `docker exec -it spacerownik-db psql ...` |

Baza działa w kontenerze z obrazu `postgis/postgis:18-3.7` (PostgreSQL 18, PostGIS 3.7), więc lokalna instalacja
PostgreSQL nie jest potrzebna.

## 2. Pobranie i konfiguracja

```bash
git clone https://github.com/olimo54323/Spacerownik.git
cd Spacerownik
copy .env.example .env        # Linux/macOS: cp .env.example .env
```

Uzupełnij w `.env` co najmniej hasło bazy. Plik czytają Docker Compose i aplikacja (pydantic-settings);
zmienne środowiskowe mają pierwszeństwo przed plikiem.

| Zmienna | Domyślnie | Opis |
|---|---|---|
| `POSTGRES_PASSWORD` | brak (wymagana) | hasło użytkownika bazy |
| `POSTGRES_DB` | `spacerownik` | nazwa bazy |
| `POSTGRES_USER` | `spacerownik` | użytkownik bazy |
| `POSTGRES_PORT` | `5434` | port bazy na komputerze (w sieci Dockera zawsze 5432) |
| `POSTGRES_HOST` | `localhost` | host bazy dla aplikacji uruchomionej poza Dockerem |
| `APP_PORT` | `8000` | port aplikacji na komputerze |
| `SPACEROWNIK_INITIAL_IMPORT` | `false` | inicjalne zasilenie pustej bazy przy starcie aplikacji |
| `SPACEROWNIK_PLAN_FILE` | brak | plik planu ogólnego dla zasilenia (w kontenerze w `data/`) |
| `SPACEROWNIK_PLAN_DANE_BADAWCZE` | `true` | plan z zasilenia zapisywany jako dane badawcze |
| `SPACEROWNIK_CACHE_DIR` | `data/cache` | katalog cache WFS zasilenia |
| `SPACEROWNIK_CITYGML_DIR` | `data/citygml` | katalog paczki LoD1 (pobieranej przy zasileniu, gdy jej brak) albo arkuszy `.gml` |
| `SPACEROWNIK_SOURCES` | `sources.toml` | plik konfiguracji źródeł zasilenia |
| `SPACEROWNIK_WEB_DIR` | `web` | katalog interfejsu serwowanego pod `/`; brak katalogu – aplikacja działa bez interfejsu |

Zasilenie opisuje [Import danych](import.md#7-inicjalne-zasilenie-z-aplikacji).

- `.env` jest w `.gitignore` i w `.dockerignore` – nie trafia do repozytorium ani do obrazu.
- Paczki LoD1 (`data/citygml/`, ok. 14 MB na powiat) też są w `.gitignore`; pobiera je
  `spacerownik-import citygml-download` albo zasilenie.
- Port 5434 zamiast 5432 lub 5433, bo te bywają zajęte przez lokalne instalacje PostgreSQL.

## 3. Uruchomienie w Dockerze

```bash
docker compose up -d --build --wait
docker compose ps
```

| Kontener | Usługa | Adres na komputerze |
|---|---|---|
| `spacerownik-app` | aplikacja FastAPI (uvicorn) | <http://localhost:8000> |
| `spacerownik-db` | PostgreSQL + PostGIS | `localhost:5434` |

Aplikacja startuje dopiero, gdy baza przejdzie healthcheck. Sprawdzenie:

```bash
curl http://localhost:8000/api/health
```

Odpowiedź `{"status":"ok","database":"ok","postgis":"3.7.0"}` oznacza działającą aplikację i bazę.

Katalog `./data` jest podmontowany w kontenerze aplikacji jako `/app/data` (cache WFS, pliki do importu), a obraz
zawiera `sources.toml`, więc import działa także w kontenerze: `docker compose exec app spacerownik-import …`.
Pobieranie i import danych: [Import danych](import.md).

### Interfejs w przeglądarce

Interfejs mapy to pliki statyczne w katalogu `web/` (`index.html`, `style.css`, `app.js`), serwowane przez FastAPI
pod `/` (`StaticFiles`, montowane po wszystkich routerach, więc `/api/...`, `/docs` i `/openapi.json` mają
pierwszeństwo). Nie ma kroku budowania ani npm: `app.js` to zwykły moduł ES.

- MapLibre GL JS 6 jest dostępny tylko jako moduł ES; pliki biblioteki leżą w `web/vendor/maplibre-gl/`
  (`maplibre-gl.mjs`, `maplibre-gl-worker.mjs`, `maplibre-gl.css`, `LICENSE.txt`). Worker ładuje się z adresu
  względnego do modułu, dlatego strona musi być otwierana przez serwer (`http://`), a nie z dysku.
- Aplikacja rejestruje typ `text/javascript` dla `.js` i `.mjs` – bez niego przeglądarka (np. na Windows z błędnym
  wpisem w rejestrze) odrzuci moduł.
- Aktualizacja MapLibre: podmiana czterech plików z katalogu `dist/` pakietu `maplibre-gl` w tej samej wersji
  (np. z jsDelivr) i sprawdzenie mapy w przeglądarce.
- Mapa wymaga WebGL2; bez niego `app.js` pokazuje komunikat zamiast mapy.
- Po zmianie plików w `web/` wystarczy odświeżyć stronę przy `uvicorn --reload` uruchomionym z katalogu repozytorium
  (ścieżka `web` jest względna do katalogu roboczego). Obraz Dockera kopiuje `web/` przy budowaniu, więc w kontenerze
  zmiana wymaga `docker compose up -d --build`.

### Schemat bazy

Skrypt `sql/schema.sql` jest montowany do `docker-entrypoint-initdb.d` i wykonuje się **tylko przy pierwszym starcie
z pustym wolumenem**. Nową tabelę z końca skryptu można dodać do istniejącej bazy bez utraty danych (przykład
dla tabel LoD1 i wysokości: [Baza danych](database.md#spacerownikbudynek_wysokosc-wysokosci-budynkow-egib)).
Po innej zmianie schematu trzeba usunąć wolumen (dane zostaną skasowane):

```bash
docker compose down -v
docker compose up -d --build --wait
```

Podgląd tabel:

```bash
docker exec -it spacerownik-db psql -U spacerownik -d spacerownik -P pager=off -c "\dt public.*"
```

## 4. Środowisko Pythona (bez Dockera)

Windows (PowerShell):

```powershell
py -3.14 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Linux/macOS:

```bash
python3.14 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Aplikacja z automatycznym przeładowaniem, z bazą z Dockera:

```bash
docker compose up -d db
uvicorn spacerownik.api.app:app --reload
```

Grupy zależności w `pyproject.toml`: podstawowe (aplikacja i importery, w tym klient HTTP httpx2), `dev` (pytest,
ruff), `docs` (Zensical, mkdocstrings-python). Instalacja tworzy też komendę `spacerownik-import`
([Import danych](import.md)).

## 5. Testy

```bash
pytest
```

| Rodzaj | Znacznik | Wymaga | Bez wymaganego środowiska |
|---|---|---|---|
| jednostkowe | brak | nic (dane z `tests/data/`) | – |
| bazodanowe | `db` | bazy ze schematem (`docker compose up -d db`) | lokalnie pominięte, w CI błąd |
| e2e | `e2e` | aplikacji z bazą w Docker Compose i zmiennej `SPACEROWNIK_E2E_URL` | pominięte |
| e2e importu | `e2e` | jak e2e oraz zmiennej `SPACEROWNIK_E2E_IMPORT=1` | pominięte |
| e2e zasilenia | `e2e` | jak e2e, **pustej bazy** i zmiennej `SPACEROWNIK_E2E_INITIAL=1` | pominięte |
| e2e mapy | `e2e` | jak e2e; testy API dodatkowo bazy z próbek `tests/data` | testy API pominięte |

Test e2e (Windows PowerShell):

```powershell
docker compose up -d --build --wait
$env:SPACEROWNIK_E2E_URL = "http://localhost:8000"
pytest -m e2e -v
```

Interfejs (`web/`) jest kopiowany do obrazu aplikacji (`COPY web ./web`), a nie podmontowany: po zmianach w `web/`
i w kodzie przed testem e2e trzeba przebudować obraz (`--build`), inaczej kontener serwuje stare pliki.

- Testy bazodanowe działają w transakcjach wycofywanych na końcu, więc nie zmieniają danych. Testy importu
  (`tests/test_load_db.py`) otwierają transakcję przed importem: `conn.transaction()` w zapisie tworzy wtedy punkt
  zapisu zamiast własnej, zatwierdzanej transakcji, a wycofanie obejmuje też `TRUNCATE` i indeksy.
- Test e2e importu (`tests/e2e/test_import.py`) uruchamia `spacerownik-import` w kontenerze na próbkach z
  `data/e2e/` i **zastępuje zawartość tabel działek, budynków, adresów i brył LoD1** – dlatego działa tylko przy
  `SPACEROWNIK_E2E_IMPORT=1` (w CI). Po uruchomieniu lokalnym przywróć dane z cache:
  `spacerownik-import load powiat-2464`, `spacerownik-import load emuia-2464011` i `spacerownik-import citygml`.
- Test e2e zasilenia (`tests/e2e/test_initial_import.py`) kładzie próbki do `data/e2e/initial/` pod nazwami
  prawdziwych źródeł i zasila bazę przez `POST /api/import/initial`. Aplikacja musi mieć w `.env`
  `SPACEROWNIK_CACHE_DIR=data/e2e/initial/cache`, `SPACEROWNIK_PLAN_FILE=data/e2e/initial/plan_ogolny.gml`
  i `SPACEROWNIK_CITYGML_DIR=data/e2e/initial/citygml` (arkusz LoD1 próbki zamiast pobierania paczki GUGiK),
  a baza musi być pusta – w praktyce uruchamiany tylko w CI.
- Test e2e mapy (`tests/e2e/test_map.py`) sprawdza interfejs (strona, pliki z typami treści, MapLibre) na każdej
  bazie, a wyszukiwanie, panel działki, strefę, regulację i kafelki tylko na bazie z próbek: bez działki
  `246401_1.9999.1` i strefy `1POG-1SU` z próbek (pusta baza albo prawdziwe dane) te testy są pomijane. W CI działają
  po zasileniu próbkami; sprawdzają też przełącznik i warstwę widoku 3D oraz wysokości z brył próbki
  (`tests/data/citygml_lod1.gml`) w panelu, stanie danych i kafelku budynków. Zgodność (`/api/parcel/compliance`)
  i bryłę (`/api/parcel/envelope`) sprawdzają przez spójność z częściami w strefach z `/api/parcel`, a nie przez
  konkretne wartości: strefy próbki planu (`plan_ogolny.gml`, EPSG:2177) mogą nie obejmować działek próbek.
  Tryb spaceru sprawdzają na każdej bazie przez serwowane pliki (elementy spaceru, okno ustawień z zakładkami
  i przełącznikami, mini-mapa, stały górny kąt wzroku), a na bazie z próbek – kafelek z wersją w adresie (`?v=`
  daje ten sam kafelek) i dane startu spaceru (obrys budynku, punkt adresowy z budynkiem). Kolorystykę, motyw
  i baner zasilenia sprawdzają w serwowanych plikach, a słownik rodzajów KŚT (lista, wyszukiwanie po rodzaju, nazwa
  w panelu budynku i działki) na próbkach.
- Zgodność, bryłę i przekroczenia wysokości liczbowo sprawdzają testy bazodanowe (`tests/test_queries_db.py`)
  na strefie wstawianej w fixture: udział zabudowy, intensywność z kondygnacjami szacowanymi, brak danych przy
  budynku bez wysokości, pola dopuszczalne bryły, przekroczenie w kafelku budynków (także wartość równa limitowi).
  Reguły porównania i statusy mają testy jednostkowe (`tests/test_compliance.py`).
- Testy interfejsu bez przeglądarki (`tests/test_web.py`) sprawdzają, że `index.html` wskazuje istniejące pliki,
  `app.js` używa tylko endpointów obecnych w OpenAPI, czyta tylko atrybuty obecne w kafelku budynków i właściwości
  bryły z `EnvelopePropertiesResponse`, zna każdy status i parametr zgodności, a wysokość zastępcza brył jest równa
  `DEFAULT_HEIGHT_M`. W trybie spaceru sprawdzają ustawienia ruchu (wartości domyślne w zakresach), okno ustawień
  z zakładkami i zapisem w przeglądarce, górny kąt wzroku poniżej 89,25°, przywracanie ustawień mapy po spacerze,
  starty spaceru, mini-mapę (gesty, przyciski, rozmiar, źródła kafelków z wersją) i stałe kolizji ze ścianami.
  Pilnują też kolorystyki (poprawne wartości domyślne, brak kolorów budynków wpisanych na sztywno, aktualizacja
  warstw), motywu (kolory interfejsu tylko w zmiennych CSS, każda z wartością ciemną), nazwy kroku wysokości
  w banerze zasilenia (`HEIGHTS_STEP` jak w `spacerownik.importers.initial`) i list wartości wyszukiwarki
  (każda istnieje w `/api/dictionary`).
  Samego renderowania WebGL (widok 3D, bryła działki, spacer) ani sterowania nie testujemy automatycznie – nie ma
  testów JavaScriptu w przeglądarce, więc testy czytają `app.js` jako tekst.
- `tests/conftest.py` ustawia `SPACEROWNIK_INITIAL_IMPORT=false`: testy uruchamiające `lifespan` nie zasilą bazy,
  nawet gdy `.env` włącza zasilenie przy starcie.
- Testy wiersza poleceń (`tests/test_cli.py`) nie łączą się z bazą ani siecią: usługa WFS jest atrapą
  (`httpx2.MockTransport`), a zapis podmieniony.
- Fixture `database` (w `tests/conftest.py`) pomija test, gdy baza nie odpowiada; w GitHub Actions (zmienna `CI`)
  zgłasza błąd, żeby awaria serwisu bazy nie przeszła niezauważona.
- Dane w `tests/data/` są **syntetyczne** (obręb 9999, przestrzeń nazw `PL.ZIPPZP.0000`), ale mają strukturę,
  układy i kolejność osi prawdziwych źródeł – patrz [Źródła danych](data-sources.md#7-dane-testowe).

## 6. Lint i formatowanie

```bash
ruff check .
ruff format --check .
```

Reguły (`pyproject.toml`): E, F, W, I, UP, B; długość linii 120. `ruff format .` formatuje pliki, a CI tylko sprawdza
formatowanie.

## 7. Dokumentacja

```bash
pip install -e ".[docs]"
zensical serve
```

Podgląd pod <http://localhost:8001> (port 8001 ustawiony w `zensical.toml`, żeby nie kolidował z aplikacją).
Strona statyczna powstaje poleceniem `zensical build --clean` w katalogu `site/` (poza gitem).
Referencja API jest generowana z docstringów modułów w `src/`.

## 8. Konwencje

- Identyfikatory w kodzie po angielsku, komentarze i docstringi po polsku.
- Endpointy FastAPI to zwykłe funkcje `def` (sterownik bazy jest synchroniczny; FastAPI uruchamia je w puli wątków).
- Identyfikatory w API to identyfikatory biznesowe (`id_dzialki`, `id_budynku`, `lokalny_id` obiektów planu),
  nigdy `oid`, bo `oid` zmienia się przy ponownym imporcie.
- Zapytania aplikacji do bazy są w `spacerownik.queries` (niezależne od FastAPI, zwracają dataclassy), a endpointy
  w `spacerownik.api.map` tylko walidują parametry i mapują wynik na modele odpowiedzi.
- Parametry wyszukiwania szczegółowego to modele Pydantic z `extra="forbid"`: nieznany parametr daje 422.
- Geometria w bazie: `MultiPolygon` w EPSG:2180, kolejność (wschód, północ).
- **Kolejność osi deklaruje się dla każdego źródła** (`AxisOrder`), nie wyprowadza z postaci `srsName`.
- Własne tabele Spacerownika zawsze z jawnym schematem `spacerownik.` (tabele zgodne z GeoBench są w `public`).
- **Zmiana atrybutów warstwy kafelków** (`LAYERS` w `spacerownik.queries.tiles`) wymaga podbicia `TILE_VERSION`
  w `web/app.js`: kafelki są w pamięci przeglądarki przez godzinę, a wersja w adresie (`?v=`) wymusza pobranie
  nowych. Bez tego stare kafelki mieszają się z nowymi (np. jeden budynek w dwóch kolorach na granicy kafelków).
  Test w `tests/test_web.py` pilnuje, że wersja jest w adresach kafelków; samego podbicia test nie wymusi.
- **Kamera spaceru** (`placeWalkCamera` w `web/app.js`) jest ustawiana z punktu, wysokości i kątów przez
  `calculateCameraOptionsFromCameraLngLatAltRotation` MapLibre. MapLibre liczy ją od bieżącej wysokości środka mapy,
  więc przed każdym ustawieniem trzeba wyzerować tę wysokość (`setCenterElevation(0)`). Od pochylenia 89,25°
  MapLibre stawia środek mapy 10 km przed kamerą i widok się rozpada, dlatego górny kąt wzroku to stała
  `WALK_MAX_PITCH = 89`, a nie ustawienie użytkownika.

## 9. Zapis w przeglądarce

Interfejs zapisuje stan w `localStorage` przeglądarki (bez konta i bez serwera). Uszkodzony albo nieznany zapis
jest pomijany, a wartości liczbowe są przycinane do zakresów. Wyczyszczenie danych strony w przeglądarce przywraca
wszystko do wartości domyślnych.

| Klucz | Zawartość |
|---|---|
| `spacerownik.view3d`, `spacerownik.envelope`, `spacerownik.heightExcess` | przełączniki widoku 3D, bryły dopuszczalnej zabudowy i przekroczeń wysokości |
| `spacerownik.searchTab` | ostatnia zakładka wyszukiwarki |
| `spacerownik.settingsTab` | ostatnia zakładka okna ustawień |
| `spacerownik.walkSettings` | ustawienia ruchu spaceru: `walkSpeed`, `runSpeed`, `mouseSensitivity`, `turnSpeed` |
| `spacerownik.generalSettings` | przełączniki `showResearchInfo`, `showMinimap`, `walkCollision` i motyw `theme` (`system`, `light`, `dark`) |
| `spacerownik.colorSettings` | kolorystyka: kolory `#rrggbb` i krycie 0–1 według `COLOR_SETTINGS` |
| `spacerownik.walkPlace` | miejsce ostatniego spaceru: `lng`, `lat`, `bearing`, `pitch` |
| `spacerownik.minimap` | przybliżenie i skala mini-mapy: `zoom`, `width`, `height` (1–2 rozmiarów podstawowych) |

Nowe ustawienie z przełącznikiem trafia do `GENERAL_SETTINGS`, liczbowe z zakresem do `WALK_SETTINGS`, a kolor
albo krycie do `COLOR_SETTINGS` w `web/app.js` (wiersze zakładek **Ruch** i **Kolorystyka** budują się same
z definicji). Kolory interfejsu (tła, tekst, linie, plakietki) zapisuje się wyłącznie jako zmienne CSS w `:root`
z wartością dla ciemnego motywu w `body.dark` w `web/style.css` – kolor wpisany na sztywno poza tymi blokami
wykrywa test.
