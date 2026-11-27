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
| `SPACEROWNIK_SOURCES` | `sources.toml` | plik konfiguracji źródeł zasilenia |

Zasilenie opisuje [Import danych](import.md#7-inicjalne-zasilenie-z-aplikacji).

- `.env` jest w `.gitignore` i w `.dockerignore` – nie trafia do repozytorium ani do obrazu.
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

### Schemat bazy

Skrypt `sql/schema.sql` jest montowany do `docker-entrypoint-initdb.d` i wykonuje się **tylko przy pierwszym starcie
z pustym wolumenem**. Po zmianie schematu trzeba usunąć wolumen (dane zostaną skasowane):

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

Test e2e (Windows PowerShell):

```powershell
docker compose up -d --build --wait
$env:SPACEROWNIK_E2E_URL = "http://localhost:8000"
pytest -m e2e -v
```

- Testy bazodanowe działają w transakcjach wycofywanych na końcu, więc nie zmieniają danych. Testy importu
  (`tests/test_load_db.py`) otwierają transakcję przed importem: `conn.transaction()` w zapisie tworzy wtedy punkt
  zapisu zamiast własnej, zatwierdzanej transakcji, a wycofanie obejmuje też `TRUNCATE` i indeksy.
- Test e2e importu (`tests/e2e/test_import.py`) uruchamia `spacerownik-import` w kontenerze na próbkach z
  `data/e2e/` i **zastępuje zawartość tabel działek, budynków i adresów** – dlatego działa tylko przy
  `SPACEROWNIK_E2E_IMPORT=1` (w CI). Po uruchomieniu lokalnym przywróć dane z cache:
  `spacerownik-import load powiat-2464` i `spacerownik-import load emuia-2464011`.
- Test e2e zasilenia (`tests/e2e/test_initial_import.py`) kładzie próbki do `data/e2e/initial/` pod nazwami
  prawdziwych źródeł i zasila bazę przez `POST /api/import/initial`. Aplikacja musi mieć w `.env`
  `SPACEROWNIK_CACHE_DIR=data/e2e/initial/cache` i `SPACEROWNIK_PLAN_FILE=data/e2e/initial/plan_ogolny.gml`,
  a baza musi być pusta – w praktyce uruchamiany tylko w CI.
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
- Identyfikatory w API to identyfikatory biznesowe (`id_dzialki`, `id_budynku`, `oznaczenie`), nigdy `oid`,
  bo `oid` zmienia się przy ponownym imporcie.
- Geometria w bazie: `MultiPolygon` w EPSG:2180, kolejność (wschód, północ).
- **Kolejność osi deklaruje się dla każdego źródła** (`AxisOrder`), nie wyprowadza z postaci `srsName`.
- Własne tabele Spacerownika zawsze z jawnym schematem `spacerownik.` (tabele zgodne z GeoBench są w `public`).
