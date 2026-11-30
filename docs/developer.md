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
| `POSTGRES_HOST` | `127.0.0.1` | host bazy dla aplikacji i testów uruchomionych poza Dockerem; nie `localhost` – patrz niżej |
| `APP_PORT` | `8000` | port aplikacji na komputerze |
| `APP_HOST` | `127.0.0.1` | adres, na którym Docker publikuje port aplikacji; `0.0.0.0` – dostęp z innych komputerów w sieci |
| `SPACEROWNIK_INITIAL_IMPORT` | `false` | inicjalne zasilenie pustej bazy przy starcie aplikacji |
| `SPACEROWNIK_PLAN_FILE` | brak | plik planu ogólnego dla zasilenia (w kontenerze w `data/`) |
| `SPACEROWNIK_PLAN_DANE_BADAWCZE` | `true` | plan z zasilenia zapisywany jako dane badawcze |
| `SPACEROWNIK_CACHE_DIR` | `data/cache` | katalog cache WFS zasilenia |
| `SPACEROWNIK_CITYGML_DIR` | `data/citygml` | katalog paczki LoD1 (pobieranej przy zasileniu, gdy jej brak) albo arkuszy `.gml` |
| `SPACEROWNIK_OSM_DIR` | `data/osm` | katalog pliku dróg OSM (pobieranego przy zasileniu, gdy go brak; tu trafia też plik dróg z zakładki **Dane**) |
| `SPACEROWNIK_UPLOAD_DIR` | `data/upload` | katalog planów wgranych w zakładce **Dane** |
| `SPACEROWNIK_UPLOAD_MAX_MB` | `512` | największy plik wgrywany w zakładce **Dane** (MB) |
| `SPACEROWNIK_SOURCES` | `sources.toml` | plik konfiguracji źródeł zasilenia |
| `SPACEROWNIK_WEB_DIR` | `web` | katalog interfejsu serwowanego pod `/`; brak katalogu – aplikacja działa bez interfejsu |

Zasilenie opisuje [Import danych](import.md#7-inicjalne-zasilenie-z-aplikacji).

- `.env` jest w `.gitignore` i w `.dockerignore` – nie trafia do repozytorium ani do obrazu.
- Paczki LoD1 (`data/citygml/`, ok. 14 MB na powiat) też są w `.gitignore`; pobiera je
  `spacerownik-import citygml-download` albo zasilenie. Tak samo plik dróg OSM (`data/osm/`, pobiera go
  `spacerownik-import osm-download`) i pliki wgrane w zakładce **Dane** (`data/upload/`).

!!! warning "Aplikacja do uruchamiania lokalnie"
    Spacerownik nie ma logowania ani uprawnień. Import z pliku (`PUT /api/import/file`, do 512 MB) i wyznaczanie
    tras (kilka sekund obliczeń na żądanie) są dostępne dla każdego, kto dotrze do aplikacji. Nie wystawiaj jej
    publicznie w internecie; publiczne wdrożenie wymagałoby uwierzytelnienia i limitów żądań. `docker-compose.yml`
    publikuje porty aplikacji i bazy tylko na tym komputerze (`127.0.0.1`); dostęp z zaufanej sieci włącza
    `APP_HOST=0.0.0.0` w `.env` (port bazy zostaje lokalny).
- Port 5434 zamiast 5432 lub 5433, bo te bywają zajęte przez lokalne instalacje PostgreSQL.

## 3. Uruchomienie w Dockerze

```bash
docker compose up -d --build --wait
docker compose ps
```

| Kontener | Usługa | Adres na komputerze |
|---|---|---|
| `spacerownik-app` | aplikacja FastAPI (uvicorn) | <http://localhost:8000> |
| `spacerownik-db` | PostgreSQL + PostGIS | `127.0.0.1:5434` |

Aplikacja startuje dopiero, gdy baza przejdzie healthcheck. Sprawdzenie:

```bash
curl http://127.0.0.1:8000/api/health
```

Porty są publikowane tylko na IPv4 `127.0.0.1`. W poleceniach i testach używaj `127.0.0.1`, nie `localhost`:
Windows rozwiązuje `localhost` najpierw do IPv6 `::1` i każde połączenie traci ok. 2 s na odrzuconej próbie –
`/api/health` zgłasza wtedy 503, a testy bazodanowe bardzo zwalniają. Przeglądarka próbuje obu adresów naraz,
więc mapę można otwierać pod <http://localhost:8000>.

`docker compose up --build` buduje obraz z kodu w repozytorium. Usługa `app` ma też nazwę obrazu z wydania
(`ghcr.io/olimo54323/spacerownik`), więc `docker compose pull` pobiera gotowy obraz – patrz
[Uruchomienie wydania](#uruchomienie-wydania-bez-budowania).

Odpowiedź `{"status":"ok","database":"ok","postgis":"3.7.0","wersja":"1.0.0"}` oznacza działającą aplikację i bazę.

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
z pustym wolumenem**. Nową tabelę z końca skryptu można dodać do istniejącej bazy bez utraty danych (polecenie
dla tabel sieci drogowej, słownika i LoD1: [Baza danych](database.md#uzupenienie-istniejacej-bazy)).
Po innej zmianie schematu trzeba usunąć wolumen (dane zostaną skasowane):

```bash
docker compose down -v
docker compose up -d --build --wait
```

Podgląd tabel:

```bash
docker exec -it spacerownik-db psql -U spacerownik -d spacerownik -P pager=off -c "\dt public.*"
```

### Uruchomienie wydania (bez budowania)

Każde wydanie ma obraz aplikacji w GitHub Container Registry: `ghcr.io/olimo54323/spacerownik:<wersja>` i `:latest`.
Na komputerze, na którym aplikacja ma tylko działać (np. laptop), nie trzeba Pythona ani budowania obrazu.

Potrzebne pliki to `docker-compose.yml`, `.env.example` i `sql/schema.sql` (schemat nowej bazy) z tej samej
wersji. Najprościej pobrać archiwum **Source code** z wydania na GitHubie albo sklonować tag:

```bash
git clone --branch v1.0.0 --depth 1 https://github.com/olimo54323/Spacerownik.git
cd Spacerownik
copy .env.example .env        # Linux/macOS: cp .env.example .env
```

W `.env` ustaw co najmniej `POSTGRES_PASSWORD` i wersję obrazu, np. `SPACEROWNIK_VERSION=1.0.0` (bez niej
`latest`). Zasilenie pustej bazy przy starcie włącza `SPACEROWNIK_INITIAL_IMPORT=true`; plik planu ogólnego
musi leżeć w `data/` (np. `SPACEROWNIK_PLAN_FILE=data/raw/planOgolnyGminy.gml`). Bez tego bazę zasila się
przyciskiem **Zasil bazę** na banerze.

```bash
docker compose pull
docker compose up -d --wait
```

- `.env` zostaje na komputerze: Docker Compose czyta go przy starcie i podstawia wartości w `docker-compose.yml`,
  a do kontenera aplikacji trafiają tylko zmienne wymienione tam w `environment`. Obraz nie zawiera `.env`
  (`.dockerignore`), więc ten sam obraz działa z różnymi hasłami i ustawieniami.
- Dane bazy są w wolumenie Dockera `pgdata`, a pobrane pliki w `data/` – oba przetrwają aktualizację.
- Aktualizacja do nowego wydania: nowe `docker-compose.yml` i `sql/schema.sql` z tej wersji, nowa
  `SPACEROWNIK_VERSION` w `.env`, potem `docker compose pull` i `docker compose up -d --wait`. Tabele dodane
  w nowej wersji zakłada się w istniejącej bazie poleceniem z [Bazy danych](database.md#uzupenienie-istniejacej-bazy).
- Pakiet w rejestrze jest po pierwszym wydaniu prywatny: albo ustaw go jako publiczny (strona pakietu na GitHubie →
  **Package settings** → **Change visibility** → **Public**), albo zaloguj Dockera tokenem z uprawnieniem
  `read:packages` (`docker login ghcr.io -u <użytkownik>`).
- `docker compose up` bez `--build` używa obrazu z rejestru; `--build` buduje go z kodu w katalogu, nadpisując
  lokalnie ten sam tag.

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
| e2e tras | `e2e` | jak e2e; trasy dodatkowo sieci z próbki `osm_drogi.json`, import dróg z pliku – `SPACEROWNIK_E2E_IMPORT=1` | testy tras pominięte |

Test e2e (Windows PowerShell):

```powershell
docker compose up -d --build --wait
$env:SPACEROWNIK_E2E_URL = "http://127.0.0.1:8000"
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
  `SPACEROWNIK_CACHE_DIR=data/e2e/initial/cache`, `SPACEROWNIK_PLAN_FILE=data/e2e/initial/plan_ogolny.gml`,
  `SPACEROWNIK_CITYGML_DIR=data/e2e/initial/citygml` (arkusz LoD1 próbki zamiast pobierania paczki GUGiK)
  i `SPACEROWNIK_OSM_DIR=data/e2e/initial/osm` (próbka dróg zamiast zapytania do Overpass), a baza musi być pusta –
  w praktyce uruchamiany tylko w CI.
- Test e2e tras (`tests/e2e/test_route.py`) sprawdza na każdej bazie elementy panelu Trasa i paska jazdy oraz
  `POST /api/route` w OpenAPI, a na sieci z próbki OSM (10 krawędzi i 6 zakazów po zasileniu w CI) – trasę
  z zakazami skrętu, kolejność przystanków i odpowiedzi 422. Przy `SPACEROWNIK_E2E_IMPORT=1` usuwa drogi z bazy
  i wgrywa próbkę przez `PUT /api/import/file/osm` (409 przy niepustym zbiorze, 422 trasy bez sieci, import do
  pustego, trasa po ponownym wczytaniu grafu); kończy z tą samą siecią. Katalog `SPACEROWNIK_OSM_DIR` dostaje prawa
  zapisu dla wszystkich, bo w Linuksie aplikacja w kontenerze działa jako inny użytkownik niż właściciel katalogu.
- Trasy mają testy jednostkowe na małych sieciach w pamięci: wyszukiwanie z kierunkami i zakazami skrętu
  (`tests/test_routing.py`), kolejność przystanków – Held–Karp porównany z przeglądem wszystkich kolejności,
  wyżarzanie ze stałym ziarnem (`tests/test_stops.py`) – oraz endpoint z grafem próbki OSM podstawionym za cache
  (`tests/test_route_api.py`, bez bazy). Graf z bazy, ponowne wczytanie po zmianie sieci i kolejność na próbce
  sprawdzają `tests/test_routing_db.py` i `tests/test_stops_db.py`, a import dróg – `tests/test_osm.py`
  i `tests/test_osm_db.py`.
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
  (każda istnieje w `/api/dictionary`). Panel Trasa i jazdę sprawdzają przez zgodność z API tras (pola żądania
  `RouteRequest`, opcje, limit przystanków, czytane pola odpowiedzi), zakładkę **Dane** – przez zbiory i rozszerzenia
  z API importu z pliku, a klawisze jazdy – przez rozłączność z klawiszami spaceru.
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

### Pomiar wydajności tras

Na prawdziwej sieci (po imporcie dróg) w kontenerze, bo baza jest w sieci Dockera:

```powershell
docker compose exec app python -m spacerownik.routing.benchmark --stops 25
```

Pomiar wczytuje graf z bazy, liczy trasy A* między losowymi punktami w obu metrykach, przeszukania do wielu celów
(wiersz macierzy przystanków) oraz pełną macierz i kolejność dla 10 i `--stops` przystanków. Punkty losuje stałe
ziarno (`--seed`), więc kolejne pomiary są porównywalne. Wynik dla Częstochowy (listopad 2026):

| Pomiar | Wynik |
|---|---|
| graf | 13 898 krawędzi przejezdnych, 24 890 łuków, 11 495 węzłów; wczytanie 0,38 s |
| trasa A*, metryka długości | mediana 7 ms, najdłużej 46 ms |
| trasa A*, metryka czasu | mediana 36 ms, najdłużej 105 ms |
| przeszukanie do 25 celów | mediana 152 ms |
| 10 przystanków | macierz 1,38 s, Held–Karp 0,01 s |
| 25 przystanków | macierz 4,46 s, wyżarzanie 0,17 s |

Czas wyznaczania trasy z przystankami to prawie w całości macierz (jedno przeszukanie z każdego punktu); rośnie
liniowo z liczbą przystanków. Stąd limit 25 przystanków (`MAX_STOPS` w `spacerownik.routing.stops`, ok. 5 s
na żądanie) i jedno wyznaczanie naraz (`POST /api/route` zwraca 409 przy trwającym).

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
- **Trasy** są w `spacerownik.routing` (bez FastAPI): `graph` – graf łuków z zakazami skrętu i cache grafu
  w pamięci procesu, `search` – przyciąganie punktów i A*/Dijkstra, `stops` – macierz kosztów i kolejność
  przystanków; endpoint w `spacerownik.api.route`. Graf trzyma `GraphCache` w `app.state`, wczytywany przy pierwszym
  wyznaczaniu trasy i po zmianie sygnatury sieci w bazie.
- **Jazda trasą** to tryb spaceru z obiektem `walk.drive`: `stepWalk` oddaje wtedy klatkę `stepDrive`, który
  przesuwa kamerę wzdłuż trasy zamiast klawiszami. Nowe klawisze jazdy (`DRIVE_KEYS`) nie mogą się pokrywać
  z `WALK_KEYS` – pilnuje tego test.

## 9. Wydanie wersji

Wersję zmienia się tylko w `pyproject.toml`; API (`/api/health`, OpenAPI) i zakładka **O programie** czytają ją
z metadanych zainstalowanego pakietu. Wydanie robi workflow Wydanie ([CI/CD](ci.md#wydanie-releaseyml)) po
wypchnięciu tagu `v<wersja>`.

1. `version` w `pyproject.toml` według [wersjonowania semantycznego](https://semver.org/lang/pl/) (poprawka:
   1.0.1, nowe funkcje: 1.1.0, zmiana niezgodna wstecz: 2.0.0).
2. Sekcja `## [<wersja>] – <rrrr-mm-dd>` w `CHANGELOG.md` – jej treść to notatki wydania na GitHubie.
   `tests/test_release.py` sprawdza, że sekcja istnieje.
3. Commit i push do `main`; zaczekaj, aż przejdzie CI.
4. Tag na tym commicie i jego push:

```powershell
git tag v1.0.0
```

```powershell
git push origin v1.0.0
```

Workflow sprawdza, czy tag zgadza się z wersją w `pyproject.toml`, buduje i wypycha obraz do GitHub Container
Registry, a na końcu tworzy wydanie w zakładce **Releases**. Wynik: **Actions → Wydanie**. Powiadomienie e-mail
o nowych wydaniach daje **Watch → Custom → Releases** na stronie repozytorium.

## 10. Zapis w przeglądarce

Interfejs zapisuje stan w `localStorage` przeglądarki (bez konta i bez serwera). Uszkodzony albo nieznany zapis
jest pomijany, a wartości liczbowe są przycinane do zakresów. Wyczyszczenie danych strony w przeglądarce przywraca
wszystko do wartości domyślnych.

| Klucz | Zawartość |
|---|---|
| `spacerownik.view3d`, `spacerownik.envelope`, `spacerownik.heightExcess` | przełączniki widoku 3D, bryły dopuszczalnej zabudowy i przekroczeń wysokości |
| `spacerownik.searchTab` | ostatnia zakładka wyszukiwarki |
| `spacerownik.settingsTab` | ostatnia zakładka okna ustawień |
| `spacerownik.walkSettings` | ustawienia ruchu: spaceru `walkSpeed`, `runSpeed`, `mouseSensitivity`, `turnSpeed` i jazdy trasą `driveSpeed`, `stopPause` |
| `spacerownik.route` | punkty trasy (`points`: `lng`, `lat`, `label`) i opcje `zakonczenie`, `metryka`, `optymalizuj` |
| `spacerownik.generalSettings` | przełączniki `showResearchInfo`, `showMinimap`, `walkCollision`, motyw `theme` (`system`, `light`, `dark`) i grafika `graphics` (`full`, `economy`) |
| `spacerownik.basemap` | podkład OSM: `"0"` – wyłączony, brak albo `"1"` – włączony |
| `spacerownik.colorSettings` | kolorystyka: kolory `#rrggbb` i krycie 0–1 według `COLOR_SETTINGS` |
| `spacerownik.walkPlace` | miejsce ostatniego spaceru: `lng`, `lat`, `bearing`, `pitch` |
| `spacerownik.minimap` | przybliżenie i skala mini-mapy: `zoom`, `width`, `height` (1–2 rozmiarów podstawowych) |

Nowe ustawienie z przełącznikiem trafia do `GENERAL_SETTINGS`, liczbowe z zakresem do `WALK_SETTINGS`, a kolor
albo krycie do `COLOR_SETTINGS` w `web/app.js` (wiersze zakładek **Ruch** i **Kolorystyka** budują się same
z definicji). Kolory interfejsu (tła, tekst, linie, plakietki) zapisuje się wyłącznie jako zmienne CSS w `:root`
z wartością dla ciemnego motywu w `body.dark` w `web/style.css` – kolor wpisany na sztywno poza tymi blokami
wykrywa test.
