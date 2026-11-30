# CI/CD: GitHub Actions

Workflowy są w katalogu `.github/workflows/`. Stan przebiegów: zakładka **Actions** repozytorium.

| Workflow | Plik | Kiedy | Co robi |
|---|---|---|---|
| CI | `ci.yml` | push i pull request do `main`, ręcznie | lint i formatowanie (ruff), schemat bazy, testy pytest z bazą PostGIS, test e2e aplikacji w Docker Compose |
| Dokumentacja | `docs.yml` | push do `main` ze zmianą w `docs/`, `src/`, `zensical.toml`, `pyproject.toml` lub `.github/workflows/docs.yml`, ręcznie | eksport `openapi.json`, strona Zensical (markdown + referencja API z docstringów), publikacja na GitHub Pages |
| Wydanie | `release.yml` | push tagu `v*` | sprawdzenie tagu z wersją, obraz aplikacji w GitHub Container Registry, GitHub Release z notatkami z `CHANGELOG.md` |

Testy nie pobierają danych z publicznych usług: korzystają z syntetycznych próbek w `tests/data/`, więc przebieg
jest powtarzalny i nie obciąża cudzych serwerów.

## CI (`ci.yml`)

### Zadanie „Lint i testy” (`lint-test`)

1. Serwis `db` z obrazu `postgis/postgis:18-3.7` (ten sam co w `docker-compose.yml`), z healthcheckiem `pg_isready`.
2. Python 3.14 z pamięcią podręczną pip (klucz: `pyproject.toml`), `pip install -e ".[dev]"`.
3. `ruff check .` i `ruff format --check .`.
4. Schemat bazy: `sql/schema.sql` wykonany przez `psql` w kontenerze serwisu (serwis startuje przed pobraniem
   repozytorium, więc skryptu nie da się podmontować jak w compose).
5. `pytest` – wszystkie testy, w tym oznaczone `db` (testy e2e są pomijane, bo nie ma `SPACEROWNIK_E2E_URL`).
   W CI (zmienna `CI`) brak bazy jest błędem, a nie pominięciem testu.
6. Wyniki testów (JUnit XML) jako artefakt `wyniki-testow`.

### Zadanie „Test e2e (Docker Compose)” (`e2e`)

Uruchamiane po udanym `lint-test`:

1. Plik `.env` z hasłem testowym oraz katalogami cache, planu, LoD1 i dróg OSM zasilenia (`SPACEROWNIK_CACHE_DIR`,
   `SPACEROWNIK_PLAN_FILE`, `SPACEROWNIK_CITYGML_DIR`, `SPACEROWNIK_OSM_DIR` w `data/e2e/initial/`); dzięki arkuszowi
   i plikowi dróg próbek zasilenie nie pobiera paczki GUGiK ani nie pyta serwera Overpass.
2. `mkdir -p data` – katalog podmontowany w kontenerze aplikacji; utworzony przez Dockera należałby do roota
   i test nie mógłby zapisać w nim próbek.
3. `docker compose up -d --build --wait` – obraz aplikacji z `Dockerfile` i baza, z oczekiwaniem na healthcheck.
4. „Test e2e zasilenia”: `pytest tests/e2e/test_initial_import.py -v` z `SPACEROWNIK_E2E_INITIAL=1` – próbki
   w cache pod nazwami prawdziwych źródeł, arkusz LoD1 i plik dróg OSM, `POST /api/import/initial` na pustej bazie,
   oczekiwanie na stan `done` z krokami warstw, LoD1, wysokości, dróg i planu, drugi start odrzucony (409), wynik
   (także wysokości według źródła i sieć drogowa) sprawdzany w bazie. Krok jest przed pozostałymi testami e2e, bo zasilenie
   wymaga pustej bazy, a test importu podmienia tabele.
5. `pytest -m e2e -v` z `SPACEROWNIK_E2E_URL=http://localhost:8000` i `SPACEROWNIK_E2E_IMPORT=1`:
    - aplikacja: `/api/health` (z oczekiwaniem na start), `/openapi.json` i `/docs`;
    - import: `spacerownik-import` w kontenerze (`docker compose exec`) – konfiguracja źródeł w obrazie, import
      próbek WFS z podmontowanego cache, import planu, import arkusza LoD1 z przeliczeniem wysokości (`citygml`,
      `heights`), kod wyjścia 1 przy braku cache i przy złej ścieżce CityGML; wynik sprawdzany w bazie;
    - mapa (`tests/e2e/test_map.py`): strona `/`, pliki interfejsu i MapLibre z typami treści, przełącznik i warstwa
      widoku 3D, przełączniki bryły dopuszczalnej zabudowy i przekroczeń wysokości, wyszukiwanie szybkie
      i szczegółowe, słowniki, panel działki, zgodność i bryła działki (spójne ze strefami panelu, 404 dla
      nieznanej działki), strefa i regulacja z profilami, wysokości budynków w panelu i stanie danych, kafelki
      z atrybutami wysokości i z wersją w adresie (`?v=`), dane startu spaceru (obrys budynku, punkt adresowy)
      oraz słownik rodzajów budynków KŚT (lista, wyszukiwanie po rodzaju, nazwa w panelu) – na próbkach w bazie
      (po zasileniu i imporcie), bez zmian w konfiguracji joba; tryb spaceru (elementy spaceru, okno ustawień
      z zakładkami i przełącznikami, mini-mapa, stały górny kąt wzroku), kolorystyka, ciemny motyw i baner
      zasilenia w serwowanych plikach;
    - trasy (`tests/e2e/test_route.py`): elementy panelu Trasa i paska jazdy, `POST /api/route` na sieci z próbki
      OSM (zakazy skrętu, kolejność przystanków, odpowiedzi 422) oraz import dróg z pliku przez
      `PUT /api/import/file/osm` (409 przy niepustym zbiorze, import do pustego po usunięciu dróg, trasa po
      ponownym wczytaniu grafu). Test nadaje katalogowi dróg prawa zapisu dla wszystkich, bo aplikacja w kontenerze
      działa jako inny użytkownik niż właściciel katalogu na runnerze.
6. Przy błędzie logi kontenerów, na końcu zawsze `docker compose down -v`.

## Dokumentacja (`docs.yml`)

Dwa zadania: „Budowanie” (`build`) i po nim „Publikacja” (`deploy`, `needs: build`).

1. `build`: Python 3.14, `pip install -e ".[docs]"` (pakiet z zależnościami aplikacji, Zensical, mkdocstrings-python).
2. `build`: eksport specyfikacji OpenAPI z obiektu aplikacji do `docs/openapi.json` – bez uruchamiania serwera i bazy.
3. `build`: `zensical build --clean` – strona w katalogu `site/`, wgrana jako artefakt `actions/upload-pages-artifact`.
4. `deploy` (środowisko `github-pages`): `actions/deploy-pages` – publikacja pod adresem
   <https://olimo54323.github.io/Spacerownik/>.

Publikacja jest osobnym zadaniem, bo `deploy-pages` uruchomione tuż po `upload-pages-artifact` w tym samym zadaniu
potrafi nie znaleźć świeżo zapisanego artefaktu (błąd „No artifacts named github-pages”,
[actions/deploy-pages#451](https://github.com/actions/deploy-pages/issues/451)). Po takim błędzie nie ponawiaj
nieudanego zadania („Re-run”) – dokłada drugi artefakt i kończy się błędem „Multiple artifacts” – tylko uruchom
workflow od nowa (**Actions → Dokumentacja → Run workflow**).

Uprawnienia workflowu: `contents: read`, `pages: write`, `id-token: write`. Jednocześnie trwa najwyżej jedna
publikacja (`concurrency: pages`).

## Wydanie (`release.yml`)

Uruchamia się po wypchnięciu tagu `v*` (np. `v1.0.0`); kolejność kroków w wydaniu wersji opisuje
[Instrukcja programisty](developer.md#9-wydanie-wersji).

1. „Wersja i notatki wydania”: `.github/scripts/release_notes.py` sprawdza, że tag to `v` + `version`
   z `pyproject.toml`, i wypisuje sekcję tej wersji z `CHANGELOG.md` do `release-notes.md`. Przy niezgodności
   albo braku sekcji workflow kończy się błędem, zanim cokolwiek opublikuje (tę samą zgodność sprawdza
   `tests/test_release.py` w CI na `main`).
2. „Obraz Dockera”: `docker build` z `Dockerfile` z etykietami `org.opencontainers.image.source` (łączy pakiet
   z repozytorium) i `org.opencontainers.image.version`, wypchnięcie do `ghcr.io/<właściciel>/spacerownik`
   z tagiem wersji i `latest`. Logowanie tokenem workflowu, bez dodatkowych akcji.
3. „GitHub Release”: `gh release create` z tytułem `Spacerownik <wersja>` i notatkami z kroku 1. Obraz powstaje
   wcześniej, więc nieudane budowanie nie zostawia wydania bez obrazu.

Uprawnienia workflowu: `contents: write` (wydanie), `packages: write` (rejestr obrazów). Powiadomienia e-mail
o wydaniach wysyła GitHub obserwującym repozytorium z opcją **Watch → Custom → Releases**.

Po pierwszym wydaniu pakiet `spacerownik` w rejestrze jest prywatny; publiczny obraz (pobieranie bez logowania)
wymaga jednorazowej zmiany widoczności w ustawieniach pakietu (**Package settings → Change visibility**).

## Konfiguracja jednorazowa

### GitHub Pages

**Settings → Pages → Build and deployment → Source: GitHub Actions.** Po pierwszym przebiegu workflowu Dokumentacja
strona jest pod adresem `https://<użytkownik>.github.io/<repozytorium>/`, tu
<https://olimo54323.github.io/Spacerownik/>.

## Znaczki statusu

```markdown
[![CI](https://github.com/olimo54323/Spacerownik/actions/workflows/ci.yml/badge.svg)](https://github.com/olimo54323/Spacerownik/actions/workflows/ci.yml)
[![Dokumentacja](https://github.com/olimo54323/Spacerownik/actions/workflows/docs.yml/badge.svg)](https://olimo54323.github.io/Spacerownik/)
[![Wydanie](https://img.shields.io/github/v/release/olimo54323/Spacerownik)](https://github.com/olimo54323/Spacerownik/releases)
```
