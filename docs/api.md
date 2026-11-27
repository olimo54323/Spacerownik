# Opis API

API HTTP Spacerownika (FastAPI) opisuje samo siebie w standardzie OpenAPI 3.1. Każdy endpoint ma podsumowanie,
opis i model odpowiedzi.

| Adres | Zawartość |
|---|---|
| `/docs` | interaktywny opis (Swagger UI) z możliwością wysłania zapytania |
| `/redoc` | opis do czytania (ReDoc) |
| `/openapi.json` | specyfikacja OpenAPI działającej aplikacji |
| [openapi.json](openapi.json) | ta sama specyfikacja wyeksportowana przy budowaniu dokumentacji (bez uruchamiania aplikacji) |

Adres bazowy przy uruchomieniu przez Docker Compose: `http://localhost:8000`.

## Zasady

- Odpowiedzi w JSON, kodowanie UTF-8.
- Błędy zwracają kod HTTP i treść w JSON.
- Identyfikatory obiektów to identyfikatory biznesowe ze schematu GeoBench (`id_dzialki`, `id_budynku`, `oznaczenie`
  strefy), nigdy techniczne `oid`. Identyfikator działki zawiera ukośnik (np. `246401_1.0219.37/6`), więc będzie
  przekazywany w parametrze zapytania, a nie w ścieżce.
- Geometrie w odpowiedziach dla mapy będą w WGS 84 (EPSG:4326, GeoJSON).

## Endpointy

| Metoda | Ścieżka | Grupa | Opis |
|---|---|---|---|
| GET | `/api/health` | system | stan serwera i bazy danych |
| POST | `/api/import/initial` | import | inicjalne zasilenie pustej bazy w tle |
| GET | `/api/import/status` | import | stan zasilenia |

### GET /api/health

Sprawdza połączenie z bazą (czeka na wolne połączenie z puli najwyżej 2 s) i zwraca wersję PostGIS.
Używany przez testy e2e i do sprawdzenia, czy kontenery działają.

| Kod | Kiedy | Treść |
|---|---|---|
| 200 | baza odpowiada | `HealthResponse` ze `status: "ok"` |
| 503 | baza nie odpowiada (brak połączenia, przekroczony czas, błąd zapytania) | `HealthResponse` ze `status: "error"` |

Model `HealthResponse`:

| Pole | Typ | Wartości |
|---|---|---|
| `status` | string | `ok`, `error` |
| `database` | string | `ok`, `unavailable` |
| `postgis` | string albo `null` | wersja biblioteki PostGIS (`postgis_lib_version()`); `null` przy błędzie |

Przykład:

```bash
curl -i http://localhost:8000/api/health
```

```http
HTTP/1.1 200 OK
content-type: application/json

{"status":"ok","database":"ok","postgis":"3.7.0"}
```

Przy zatrzymanej bazie:

```http
HTTP/1.1 503 Service Unavailable
content-type: application/json

{"status":"error","database":"unavailable","postgis":null}
```

### POST /api/import/initial

Startuje w tle inicjalne zasilenie pustej bazy: pobranie warstw WFS, których brak w cache, import do bazy i plan
ogólny z pliku z ustawień. Działa tylko, gdy w bazie nie ma danych, więc nie wymaga uprawnień. Przebieg i ustawienia:
[Import danych](import.md#7-inicjalne-zasilenie-z-aplikacji).

| Kod | Kiedy | Treść |
|---|---|---|
| 202 | zasilenie wystartowało | `ImportStatusResponse` ze `status: "running"` |
| 409 | baza ma już dane albo zasilenie trwa | `{"detail": "..."}` z powodem |
| 503 | baza nie odpowiada | `{"detail": "Baza danych nie odpowiada."}` |

```http
HTTP/1.1 409 Conflict
content-type: application/json

{"detail":"Baza ma już dane; zasilenie działa tylko na pustej bazie. Aktualizacja: spacerownik-import."}
```

### GET /api/import/status

Stan zasilenia od startu aplikacji (stan nie jest zapisywany w bazie, po restarcie wraca do `idle`).

Model `ImportStatusResponse`:

| Pole | Typ | Wartości |
|---|---|---|
| `status` | string | `idle`, `running`, `done`, `skipped`, `failed` |
| `step` | string albo `null` | bieżący krok, np. `import powiat-2464/budynki`; `null` poza przebiegiem |
| `pages_done`, `pages_total` | int albo `null` | postęp pobierania stron bieżącej warstwy |
| `results` | lista | wynik każdej warstwy i planu: `name`, `read`, `saved`, `rejected`, `warnings`, `duration_s` |
| `message` | string albo `null` | powód pominięcia (`skipped`) albo komunikat błędu (`failed`) |
| `started_utc`, `finished_utc` | data i czas (UTC) albo `null` | początek i koniec ostatniego przebiegu |

Przykład po zasileniu przy starcie na bazie z danymi:

```json
{"status":"skipped","step":null,"pages_done":null,"pages_total":null,"results":[],
 "message":"Baza ma już dane; zasilenie działa tylko na pustej bazie. Aktualizacja: spacerownik-import.",
 "started_utc":"2026-11-27T21:49:30.262110Z","finished_utc":"2026-11-27T21:49:30.284349Z"}
```

## Planowane endpointy

Lista robocza; ostateczny kształt zapytań i odpowiedzi będzie opisany tutaj i w OpenAPI po implementacji.

| Endpoint | Zwraca |
|---|---|
| `GET /api/search?q=` | dopasowania: identyfikator działki, adres |
| `GET /api/parcels/at?lon=&lat=` | działka w punkcie (kliknięcie na mapie) |
| `GET /api/parcel?id=` | dane działki, budynki na niej, części według stref planu ogólnego |
| `GET /api/buildings?bbox=` | budynki w oknie widoku z wysokością i jej źródłem |
| `GET /api/tiles/{warstwa}/{z}/{x}/{y}.pbf` | kafelki wektorowe (`ST_AsMVT`) |

## Używane otwarte API

| Usługa | Standard | Zastosowanie |
|---|---|---|
| WFS EGiB powiatu częstochowskiego (`geoportal.czestochowa.pl/wfs2464_egib`) | WFS 2.0.0, GML 3.2 | działki i budynki |
| WFS EMUiA gminy Częstochowa (`geoportal.czestochowa.pl/wfs2464011_emuia`) | WFS 2.0.0, GML 3.2 | punkty adresowe i miejscowości (wyszukiwanie budynku po adresie) |
| Modele 3D budynków GUGiK (`opendata.geoportal.gov.pl`, WMS `ModeleBudynkow3D`) | CityGML 2.0, WMS 1.3.0 | wysokości i bryły budynków |
| OpenStreetMap | kafelki mapy | podkład mapy |

Szczegóły źródeł: [Źródła danych](data-sources.md). Klasy i funkcje pakietu: [Referencja API](reference.md).
