# Biblioteki open source

Spacerownik korzysta wyłącznie z bibliotek i narzędzi open source oraz z otwartych danych. Zależności Pythona
(pakiety z PyPI) i ich minimalne wersje są w `pyproject.toml`.

## Aplikacja

| Pakiet | Zastosowanie | Licencja |
|---|---|---|
| [FastAPI](https://github.com/fastapi/fastapi) | API HTTP, walidacja, opis OpenAPI | MIT |
| [Uvicorn](https://github.com/Kludex/uvicorn) | serwer ASGI uruchamiający aplikację | BSD-3-Clause |
| [Pydantic](https://github.com/pydantic/pydantic) | modele odpowiedzi API (zależność FastAPI) | MIT |
| [pydantic-settings](https://github.com/pydantic/pydantic-settings) | konfiguracja ze zmiennych środowiskowych i `.env` | MIT |
| [psycopg](https://www.psycopg.org/) (+ `psycopg-pool`) | sterownik PostgreSQL, pula połączeń | LGPL-3.0-only |
| [pyproj](https://github.com/pyproj4/pyproj) | odczyt układów współrzędnych i przeliczenie do EPSG:2180 (PROJ) | MIT |
| [lxml](https://lxml.de/) | strumieniowy odczyt plików GML | BSD-3-Clause |
| [Shapely](https://github.com/shapely/shapely) | geometria, walidacja i naprawa (GEOS) | BSD-3-Clause |
| [httpx2](https://github.com/pydantic/httpx2) | asynchroniczny klient HTTP pobierający strony WFS | BSD-3-Clause |

psycopg jest na licencji LGPL: używamy go jako niezmienionej biblioteki, co nie nakłada licencji LGPL na kod
Spacerownika (MIT).

## Interfejs

| Biblioteka | Zastosowanie | Licencja |
|---|---|---|
| [MapLibre GL JS](https://github.com/maplibre/maplibre-gl-js) 6.20.0 | mapa 2D w przeglądarce (kafelki wektorowe, podkład rastrowy) | BSD-3-Clause |

MapLibre jest dołączony do repozytorium w `web/vendor/maplibre-gl/` (pliki `dist/` pakietu bez zmian) razem
z tekstem licencji `LICENSE.txt`; interfejs nie pobiera bibliotek z CDN i nie wymaga npm.

## Testy i jakość kodu

| Pakiet | Zastosowanie | Licencja |
|---|---|---|
| [pytest](https://github.com/pytest-dev/pytest) | testy jednostkowe, bazodanowe i e2e | MIT |
| [httpx2](https://github.com/pydantic/httpx2) | `TestClient` FastAPI i atrapa usługi WFS (`MockTransport`) w testach | BSD-3-Clause |
| [Ruff](https://github.com/astral-sh/ruff) | lint i formatowanie | MIT |

## Dokumentacja

| Pakiet | Zastosowanie | Licencja |
|---|---|---|
| [Zensical](https://github.com/zensical/zensical) | strona dokumentacji (GitHub Pages) | MIT |
| [mkdocstrings-python](https://github.com/mkdocstrings/python) | referencja API z docstringów | ISC |

## Infrastruktura

| Element | Zastosowanie | Licencja |
|---|---|---|
| [Python](https://www.python.org/) 3.14 | język i obraz bazowy `python:3.14-slim` | PSF-2.0 |
| [PostgreSQL](https://www.postgresql.org/) 18 | baza danych | PostgreSQL License |
| [PostGIS](https://postgis.net/) 3.7 | typy i funkcje przestrzenne | GPL-2.0-or-later |
| [docker-postgis](https://github.com/postgis/docker-postgis) | obraz `postgis/postgis:18-3.7` | MIT |
| [Docker Engine (Moby)](https://github.com/moby/moby) / [Docker Compose](https://github.com/docker/compose) | kontenery aplikacji i bazy | Apache-2.0 (Docker Desktop ma własne warunki) |
| [GitHub Actions](https://github.com/features/actions) | CI i publikacja dokumentacji | usługa GitHub |

PostGIS działa jako osobny serwer bazy w kontenerze; aplikacja łączy się z nim przez sieć i nie zawiera jego kodu.

## Planowane

| Pakiet | Zastosowanie | Licencja |
|---|---|---|
| [three.js](https://github.com/mrdoob/three.js) | budynki LoD2 w warstwie własnej MapLibre | MIT |

## Dane

| Dane | Zastosowanie | Warunki |
|---|---|---|
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | podkład mapy (kafelki `tile.openstreetmap.org`) | ODbL 1.0, wymagana atrybucja „© OpenStreetMap contributors” (pokazywana na mapie); kafelki według [zasad użycia](https://operations.osmfoundation.org/policies/tiles/) – przy większym ruchu własny serwer kafelków |
| [OpenStreetMap](https://www.openstreetmap.org/copyright) przez [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API) | sieć drogowa tras samochodowych (drogi, kierunki, prędkości, zakazy skrętu) | ODbL 1.0, ta sama atrybucja; baza z danych OSM udostępniana dalej musi być na ODbL. Publiczny serwer Overpass jest wspólny: jedno zapytanie o miasto, bez częstego ponawiania; plik dróg nie trafia do repozytorium |
| WFS EGiB powiatu częstochowskiego | działki i budynki | publiczna usługa powiatu; dane bez danych osobowych |
| WFS EMUiA gminy Częstochowa | punkty adresowe i miejscowości | publiczna usługa gminy; adresy bez danych osobowych |
| Plan ogólny gminy Częstochowa | strefy i regulacje | plan nieobowiązujący – wyłącznie dane badawcze |
| Modele 3D budynków GUGiK | wysokości i bryły budynków | udostępniane bezpłatnie do dowolnego wykorzystania |

Pliki w `tests/data/` są syntetyczne i nie zawierają danych z powyższych źródeł.
