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

- Odpowiedzi w JSON, kodowanie UTF-8 (poza kafelkami MVT).
- Błędy zwracają kod HTTP i treść w JSON `{"detail": ...}`: 404 z komunikatem po polsku (np. „Brak strefy 1POG-9XX.”),
  422 przy błędnej wartości parametru (w wyszukiwaniu szczegółowym `/api/search/{adres,dzialka,budynek,pog}` także
  przy nieznanym parametrze; pozostałe endpointy nieznane parametry pomijają), 503 przy niedostępnej bazie.
- Identyfikatory obiektów to identyfikatory biznesowe ze schematu GeoBench (`id_dzialki`, `id_budynku`), a dla
  obiektów planu identyfikator lokalny z pliku planu (`lokalny_id`, np. `1POG-1SU`), nigdy techniczne `oid`.
  Identyfikator działki zawiera ukośnik (np. `246401_1.0219.37/6`), więc jest przekazywany w parametrze zapytania,
  a nie w ścieżce.
- Współrzędne punktów (`lon`, `lat`) i geometrie w odpowiedziach (GeoJSON) są w WGS 84 (EPSG:4326); pola
  powierzchni (`pole_m2`) są liczone w EPSG:2180.
- Interfejs mapy jest serwowany pod `/` z katalogu `web/` (pliki statyczne); ścieżki `/api/...` mają pierwszeństwo.

## Endpointy

| Metoda | Ścieżka | Grupa | Opis |
|---|---|---|---|
| GET | `/api/health` | system | stan serwera i bazy danych |
| POST | `/api/import/initial` | import | inicjalne zasilenie pustej bazy w tle |
| GET | `/api/import/status` | import | stan zasilenia albo importu z pliku |
| PUT | `/api/import/file/{zbior}` | import | import zbioru z pliku (plan, bryły LoD1, drogi OSM) do pustego zbioru |
| POST | `/api/route` | route | trasa samochodowa przez przystanki |
| GET | `/api/data/status` | mapa | liczby obiektów w bazie (także brył LoD1, wysokości i dróg), pusta baza, plan badawczy |
| GET | `/api/search` | mapa | wyszukiwanie szybkie (adres, działka, budynek, plan ogólny) |
| GET | `/api/search/adres` | mapa | wyszukiwanie szczegółowe adresu |
| GET | `/api/search/dzialka` | mapa | wyszukiwanie szczegółowe działki |
| GET | `/api/search/budynek` | mapa | wyszukiwanie szczegółowe budynku |
| GET | `/api/search/pog` | mapa | wyszukiwanie szczegółowe stref i regulacji |
| GET | `/api/dictionary/{name}` | mapa | lista wartości pola wyszukiwania |
| GET | `/api/parcels/at` | mapa | działka w punkcie |
| GET | `/api/parcel` | mapa | działka z budynkami, częściami w strefach i regulacjami |
| GET | `/api/parcel/compliance` | mapa | zgodność zabudowy części działki z parametrami stref |
| GET | `/api/parcel/envelope` | mapa | bryła dopuszczalnej zabudowy działki (GeoJSON) |
| GET | `/api/buildings/at` | mapa | budynek w punkcie |
| GET | `/api/building` | mapa | budynek z adresami i wysokością |
| GET | `/api/zone` | mapa | strefa planu ogólnego |
| GET | `/api/regulation` | mapa | regulacja planu ogólnego |
| GET | `/api/tiles/{layer}/{z}/{x}/{y}.pbf` | mapa | kafelek wektorowy warstwy |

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
| `wersja` | string | wersja Spacerownika z `pyproject.toml` (metadane zainstalowanego pakietu, ta sama w OpenAPI); `dev` bez instalacji pakietu; także przy błędzie |

Przykład:

```bash
curl -i http://localhost:8000/api/health
```

```http
HTTP/1.1 200 OK
content-type: application/json

{"status":"ok","database":"ok","postgis":"3.7.0","wersja":"1.0.0"}
```

Przy zatrzymanej bazie:

```http
HTTP/1.1 503 Service Unavailable
content-type: application/json

{"status":"error","database":"unavailable","postgis":null,"wersja":"1.0.0"}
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

Stan zasilenia albo importu z pliku od startu aplikacji (stan nie jest zapisywany w bazie, po restarcie wraca
do `idle`). Zasilenie i import z pliku dzielą ten sam stan, więc naraz trwa tylko jeden z nich.

Model `ImportStatusResponse`:

| Pole | Typ | Wartości |
|---|---|---|
| `status` | string | `idle`, `running`, `done`, `skipped`, `failed` |
| `kind` | string albo `null` | `initial` (zasilenie pustej bazy) albo zbiór importowany z pliku: `plan`, `citygml`, `osm`; `null` przed pierwszym przebiegiem |
| `step` | string albo `null` | bieżący krok, np. `import powiat-2464/budynki`; `null` poza przebiegiem |
| `pages_done`, `pages_total` | int albo `null` | postęp pobierania stron bieżącej warstwy |
| `results` | lista | wynik każdej warstwy, LoD1 (`citygml 2464.zip`), wysokości (`wysokości budynków`) i planu: `name`, `read`, `saved`, `rejected`, `warnings`, `duration_s` |
| `message` | string albo `null` | powód pominięcia (`skipped`) albo komunikat błędu (`failed`) |
| `started_utc`, `finished_utc` | data i czas (UTC) albo `null` | początek i koniec ostatniego przebiegu |

Przykład po zasileniu przy starcie na bazie z danymi:

```json
{"status":"skipped","step":null,"pages_done":null,"pages_total":null,"results":[],
 "message":"Baza ma już dane; zasilenie działa tylko na pustej bazie. Aktualizacja: spacerownik-import.",
 "started_utc":"2026-11-27T21:49:30.262110Z","finished_utc":"2026-11-27T21:49:30.284349Z"}
```

### GET /api/data/status

Liczby obiektów w bazie i stan danych; interfejs na tej podstawie pokazuje baner pustej bazy albo danych badawczych.

| Pole | Typ | Znaczenie |
|---|---|---|
| `dzialki`, `budynki`, `adresy`, `miejscowosci`, `akty`, `strefy`, `regulacje` | int | liczby wierszy tabel |
| `adresy_pobrano` | data i czas albo `null` | kiedy pobrano adresy z EMUiA |
| `plan_dane_badawcze` | bool albo `null` | plan w bazie jest nieobowiązujący (dane badawcze); `null` bez planu |
| `budynki_lod1` | int | liczba brył LoD1 (`spacerownik.budynek_lod1`) |
| `wysokosci_lod1`, `wysokosci_domyslne` | int | budynki EGiB z wysokością z dopasowanej bryły i z wysokością domyślną |
| `drogi_krawedzie`, `drogi_zakazy` | int | krawędzie sieci drogowej OSM (`spacerownik.droga_krawedz`) i zakazy skrętu (`spacerownik.droga_zakaz`) |
| `empty` | bool | baza bez działek, budynków, adresów i aktów – do inicjalnego zasilenia (bryły i wysokości się nie liczą) |

### PUT /api/import/file/{zbior}

Zapisuje plik z ciała żądania (surowe bajty, bez `multipart/form-data`) i startuje w tle jego import. Działa tylko
do zbioru, którego nie ma jeszcze w bazie (dane nie są nadpisywane), więc – jak zasilenie – nie wymaga uprawnień.
Postęp i wynik: `GET /api/import/status` (`kind` to nazwa zbioru). Interfejs wysyła tu plik z zakładki **Dane**
ustawień.

| `zbior` | Plik (`nazwa`) | Gdzie aplikacja go zapisuje | Import |
|---|---|---|---|
| `plan` | `.gml` – plan ogólny | `SPACEROWNIK_UPLOAD_DIR/<nazwa>` (domyślnie `data/upload`) | jak `spacerownik-import plan` (dane badawcze według `SPACEROWNIK_PLAN_DANE_BADAWCZE`) |
| `citygml` | `.zip` (paczka powiatu) albo `.gml` (arkusz) | `SPACEROWNIK_CITYGML_DIR/<nazwa>` | jak `spacerownik-import citygml`, potem przeliczenie wysokości budynków |
| `osm` | `.json` – odpowiedź Overpass (eksport „raw OSM data”) | `SPACEROWNIK_OSM_DIR/<file_name z sources.toml>` (domyślnie `data/osm/drogi.json`) | jak `spacerownik-import osm` |

Parametr `nazwa` to sama nazwa pliku bez ścieżki (litery łacińskie, cyfry, spacja, `.`, `_`, `-`, nawiasy; do 160
znaków) z rozszerzeniem zbioru. Plik trafia
najpierw do pliku tymczasowego obok docelowego, więc przerwane wysyłanie nie zostawia niepełnych danych.

| Kod | Kiedy | Treść |
|---|---|---|
| 202 | plik zapisany, import wystartował | `ImportStatusResponse` ze `status: "running"` |
| 404 | nieznany zbiór | `{"detail": "Nieznany zbiór …"}` |
| 409 | zbiór ma już dane w bazie albo trwa zasilenie lub inny import | np. `{"detail": "Zbiór drogi OSM ma już dane w bazie."}` |
| 413 | plik większy niż `SPACEROWNIK_UPLOAD_MAX_MB` (domyślnie 512 MB) | `{"detail": "Plik większy niż 512 MB."}` |
| 422 | zła nazwa albo rozszerzenie pliku, pusty plik | `{"detail": "Zła nazwa pliku …; dozwolone rozszerzenia: .json."}` |
| 503 | baza nie odpowiada | `{"detail": "Baza danych nie odpowiada."}` |

```bash
curl -X PUT --data-binary @drogi.json "http://localhost:8000/api/import/file/osm?nazwa=drogi.json"
```

### POST /api/route

Trasa samochodowa ze startu przez wszystkie przystanki po sieci drogowej OSM (`spacerownik.droga_krawedz`) z kierunkami
jazdy i zakazami skrętu (`spacerownik.droga_zakaz`). Punkty są przyciągane do najbliższej drogi (najwyżej 300 m)
największej spójnej części sieci. Graf sieci aplikacja trzyma w pamięci i wczytuje ponownie po zmianie dróg w bazie.

Żądanie (`RouteRequest`, JSON):

| Pole | Typ | Domyślnie | Znaczenie |
|---|---|---|---|
| `start` | `{lon, lat}` | – | punkt startu |
| `przystanki` | lista `{lon, lat}`, 1–25 | – | przystanki w kolejności użytkownika |
| `koniec` | `{lon, lat}` albo `null` | `null` | punkt końcowy; tylko przy `zakonczenie: "staly"` |
| `zakonczenie` | string | `dowolny` | `dowolny` – koniec na ostatnim przystanku, `staly` – w punkcie `koniec`, `powrot` – powrót na start |
| `metryka` | string | `czas` | `czas` – najszybsza trasa przy dopuszczalnych prędkościach, `dlugosc` – najkrótsza |
| `optymalizuj` | bool | `true` | `true` – kolejność przystanków optymalizowana, `false` – jak w żądaniu |

Kolejność przy `optymalizuj: true`: do 10 przystanków dokładna (algorytm Helda–Karpa na macierzy kosztów między
punktami), powyżej przybliżona (symulowane wyżarzanie z ruchami 2-opt i przeniesienia przystanku, stałe ziarno, więc
te same dane dają ten sam wynik). Macierz jest niesymetryczna – drogi jednokierunkowe i zakazy skrętu sprawiają, że
A→B to nie B→A.

Odpowiedź (`RouteResponse`):

| Pole | Typ | Znaczenie |
|---|---|---|
| `kolejnosc` | lista int | numery przystanków (od 0, w kolejności z żądania) w kolejności przejazdu |
| `metoda` | string | `dokladna`, `przyblizona` albo `uzytkownika` |
| `dlugosc_m`, `czas_s` | liczba | długość (m) i czas przejazdu (s) całej trasy |
| `odcinki` | lista | odcinki między kolejnymi punktami: `dlugosc_m`, `czas_s`, `ulice` (nazwy kolejnych ulic), `geometria` (GeoJSON `LineString`, WGS 84) |
| `start`, `przystanki`, `koniec` | `{lon, lat, odleglosc_m}` | punkty przyciągnięte do dróg i ich odległość od punktów z żądania (`przystanki` w kolejności z żądania) |

| Kod | Kiedy | Treść |
|---|---|---|
| 200 | trasa wyznaczona | `RouteResponse` |
| 409 | trwa wyznaczanie innej trasy (aplikacja liczy naraz jedną – przy 25 przystankach kilka sekund) | `{"detail": "Trwa wyznaczanie innej trasy; spróbuj za chwilę."}` |
| 422 | punkt dalej niż 300 m od drogi, brak przejazdu, brak sieci drogowej w bazie, błędne żądanie | np. `{"detail": "Brak przejazdu: przystanek 1 → start."}` |
| 503 | baza nie odpowiada | `{"detail": "Baza danych nie odpowiada."}` |

W komunikatach błędów przystanki są numerowane od 1, jak na liście w interfejsie („Przystanek 1” to pierwszy
przystanek z żądania, w `kolejnosc` numer 0).

```bash
curl -X POST http://localhost:8000/api/route -H "Content-Type: application/json" \
  -d '{"start":{"lon":19.0965,"lat":50.8124},"przystanki":[{"lon":19.1236,"lat":50.8110}]}'
```

```json
{"kolejnosc":[0],"metoda":"dokladna","dlugosc_m":2988.6,"czas_s":253.9,
 "odcinki":[{"dlugosc_m":2988.6,"czas_s":253.9,"ulice":["…"],"geometria":{"type":"LineString","coordinates":[…]}}],
 "start":{"lon":19.0965,"lat":50.8124,"odleglosc_m":…},"przystanki":[…],"koniec":null}
```

Czas to suma długości odcinków dróg przez ich dopuszczalne prędkości – bez ruchu ulicznego, świateł i zatrzymań.

### GET /api/search

Wyszukiwanie szybkie. Wyniki mają wspólny model `SearchResultResponse`:

| Pole | Typ | Znaczenie |
|---|---|---|
| `kind` | string | `adres`, `dzialka`, `budynek`, `strefa`, `regulacja` |
| `label` | string | tekst do listy wyników, np. `Testowa 1, Częstochowa`, `Strefa 1SU` |
| `id` | string | identyfikator obiektu: `id_iip` adresu, `id_dzialki`, `id_budynku` albo `lokalny_id` obiektu planu |
| `lon`, `lat` | float | punkt w obiekcie (`ST_PointOnSurface`) do przybliżenia mapy |
| `id_dzialki`, `id_budynku` | string albo `null` | działka i budynek pod adresem (adres), działka (działka), budynek (budynek) |
| `symbol` | string albo `null` | symbol strefy lub regulacji (`SU`, `OUZ`) |

| Parametr | Domyślnie | Znaczenie |
|---|---|---|
| `q` | – | szukany tekst (do 200 znaków) |
| `kind` | brak | rodzaj obiektów: `adres`, `dzialka`, `budynek`, `pog`; bez parametru adres albo działka według postaci tekstu |
| `limit` | 10 | liczba wyników, 1–50 |

Postacie zapytania:

- bez `kind`: adres (ulica i numer, bez względu na wielkość liter i polskie znaki) albo działka (identyfikator
  `246401_1.0095.58/4` lub jego początek, obręb z numerem `95 58/4`);
- `kind=dzialka`: jak wyżej oraz sam numer działki we wszystkich obrębach (`58/4`, także jeden znak);
- `kind=budynek`: identyfikator budynku (także początek) albo adres – budynek, w którego obrysie leży punkt adresowy,
  a gdy takiego nie ma, najbliższy budynek do 15 m (ta sama reguła w wyszukiwaniu szczegółowym i w `adresy`
  budynku);
- `kind=pog`: oznaczenie strefy lub regulacji (początek, np. `1S`), symbol (`SU`) albo fragment nazwy
  z listy kodowej (`uslugowa`).

Zapytanie krótsze niż 2 znaki daje pustą listę (poza numerem działki). Przykład na próbkach z `tests/data` (współrzędne poglądowe):

```bash
curl "http://localhost:8000/api/search?q=1su&kind=pog"
```

```json
[{"kind":"strefa","label":"Strefa 1SU","id":"1POG-1SU","lon":19.1236,"lat":50.8121,
  "id_dzialki":null,"id_budynku":null,"symbol":"SU"}]
```

### Wyszukiwanie szczegółowe: GET /api/search/{adres,dzialka,budynek,pog}

Obiekty spełniające wszystkie wypełnione pola (AND); zapytanie bez pól daje pustą listę. Nieznany parametr
(np. literówka w nazwie pola) daje 422, żeby warunek nie został po cichu pominięty. Każdy endpoint przyjmuje
`limit` (domyślnie i najwyżej 50) i zwraca listę `SearchResultResponse`.

| Endpoint | Parametry |
|---|---|
| `/api/search/adres` | `miejscowosc` (identyfikator SIMC), `ulica` (nazwa albo fragment, bez polskich znaków też), `numer` (początek numeru porządkowego) |
| `/api/search/dzialka` | `id` (początek identyfikatora), `jednostka` (np. `246401_1`), `obreb` (np. `0095`), `numer` (bez ułamka także działki podzielone: `58` → `58`, `58/1`…) |
| `/api/search/budynek` | `id`, `jednostka`, `obreb`, `numer` (numer budynku w obrębie z identyfikatora `<jednostka>.<obręb>.<numer>_BUD`), `ulica`, `numer_adresu`, `rodzaj` (kod KŚT, np. `m`) |
| `/api/search/pog` | `obiekt` (`strefa` domyślnie albo `regulacja`), `oznaczenie` (początek); dla stref: `symbol`, `profil_podstawowy`, `profil_dodatkowy` (kody, np. `KPT-MPZP-U`), zakresy `wysokosc_od/_do` (m), `intensywnosc_od/_do`, `zabudowa_od/_do` i `pbc_od/_do` (%, 0–100); dla regulacji: `rodzaj` |

Zakresy są włączne; strefa bez wartości parametru nie spełnia zakresu tego parametru.

```bash
curl "http://localhost:8000/api/search/pog?symbol=SU&wysokosc_od=12&wysokosc_do=25"
curl "http://localhost:8000/api/search/pog?profil_podstawowy=KPT-MPZP-UHD"
```

### GET /api/dictionary/{name}

Wartości pola wyszukiwania szczegółowego z liczbą obiektów (najwyżej 2000), lista `{value, label, count}`.

| `name` | Wartości | `parent` |
|---|---|---|
| `miejscowosci` | identyfikatory SIMC z nazwą miejscowości | – |
| `ulice` | nazwy ulic | miejscowość (SIMC) |
| `jednostki` | jednostki ewidencyjne z nazwą gminy | – |
| `obreby` | numery obrębów z nazwą | jednostka |
| `symbole_stref` | symbole stref | – |
| `profile_podstawowe`, `profile_dodatkowe` | kody profili funkcjonalnych z nazwą | – |
| `rodzaje_regulacji` | rodzaje regulacji | – |
| `rodzaje_budynkow` | kody rodzajów budynków z danych z nazwą KŚT, np. `mieszkalny (m)` (kod spoza słownika – sam kod) | – |

```json
[{"value":"KPT-MPZP-UHD","label":"teren usług handlu detalicznego","count":1}]
```

### GET /api/parcels/at i GET /api/buildings/at

Działka (`ParcelResponse`) albo budynek (`BuildingResponse`) zawierający punkt `lon`, `lat` (WGS 84), np. kliknięty
na mapie; 404, gdy w punkcie nie ma obiektu.

### GET /api/parcel?id=

Działka z budynkami, częściami według stref planu ogólnego i regulacjami (`ParcelDetailsResponse`); 404 dla
nieznanej działki.

| Pole | Zawartość |
|---|---|
| `parcel` | `id_dzialki`, `numer_dzialki`, `numer_obrebu`, `nazwa_obrebu`, `numer_jednostki`, `nazwa_gminy`, `data`, `pole_m2`, `geometry` (GeoJSON) |
| `buildings` | budynki przecinające działkę: `id_budynku`, `rodzaj`, `rodzaj_nazwa`, `kondygnacje_nadziemne`, `pole_m2`, `wysokosc_m`, `zrodlo_wysokosci` |
| `zones` | części działki w strefach: `oznaczenie`, `symbol`, `nazwa`, `lokalny_id`, `pole_m2` i `udzial` części, parametry zabudowy strefy, `profile_podstawowe` i `profile_dodatkowe` (nazwy profili), `akt_tytul`, `dane_badawcze` |
| `regulations` | regulacje przecinające działkę: `rodzaj`, `oznaczenie`, `nazwa`, `lokalny_id`, `pole_m2` części wspólnej, `dane_badawcze` |

Części mniejsze niż 0,5 m² (styki granic) są pomijane. `dane_badawcze: true` oznacza plan nieobowiązujący, który
nie jest stanem prawnym.

### GET /api/parcel/compliance?id=

Zgodność istniejącej zabudowy z parametrami stref planu (`ParcelComplianceResponse`) dla każdej części działki
w strefie; budynki są przycinane do części. Części są te same co `zones` w `/api/parcel` (bez części poniżej
0,5 m²). 404 dla nieznanej działki, 503 przy niedostępnej bazie.

| Pole | Zawartość |
|---|---|
| `id_dzialki` | identyfikator działki |
| `wysokosc_kondygnacji_m` | wysokość kondygnacji przy szacowaniu kondygnacji z wysokości budynku (3,0 m) |
| `strefy` | części działki: `oznaczenie`, `symbol`, `lokalny_id`, `pole_m2` części, `budynki` (liczba budynków w części), `dane_badawcze`, `wskazniki` |
| `wskazniki` | po jednym na parametr: `parametr` (nazwa kolumny strefy), `limit` strefy, `wartosc` z zabudowy, `status`, `szacowana` |

| `parametr` | `wartosc` |
|---|---|
| `maks_wysokosc_zabudowy` | wysokość najwyższego budynku w części (m) |
| `maks_udzial_powierzchni_zabudowy` | suma obrysów budynków przyciętych do części przez pole części (%) |
| `maks_nadziemna_intensywnosc_zabudowy` | suma obrysów razy kondygnacje nadziemne przez pole części; bez kondygnacji w EGiB – kondygnacje z wysokości (`round(wysokość / 3 m)`, co najmniej 1) |
| `min_udzial_powierzchni_biologicznie_czynnej` | zawsze `null` – wymaganie bez oceny |

`status`: `zgodny` (wartość nie większa od limitu po zaokrągleniu do 2 miejsc), `przekroczony`, `brak_limitu`
(strefa nie określa parametru), `brak_danych` (np. budynek w części bez wysokości), `nie_oceniany` (powierzchnia
biologicznie czynna). `szacowana: true` – wartość z wysokości szacowanej (`zrodlo_wysokosci: domyslna`) albo
z kondygnacji liczonych z wysokości.

```json
{"id_dzialki":"246401_1.0095.58/4","wysokosc_kondygnacji_m":3.0,
 "strefy":[{"oznaczenie":"345SJ","symbol":"SJ","pole_m2":553.5,"budynki":1,"dane_badawcze":true,
   "wskazniki":[
     {"parametr":"maks_wysokosc_zabudowy","limit":10.0,"wartosc":5.2,"status":"zgodny","szacowana":false},
     {"parametr":"maks_udzial_powierzchni_zabudowy","limit":30.0,"wartosc":29.68,"status":"zgodny","szacowana":false},
     {"parametr":"maks_nadziemna_intensywnosc_zabudowy","limit":0.6,"wartosc":0.594,"status":"zgodny","szacowana":true},
     {"parametr":"min_udzial_powierzchni_biologicznie_czynnej","limit":30.0,"wartosc":null,"status":"nie_oceniany","szacowana":false}],
   "...":"..."}]}
```

(wartości skrócone; pełne liczby i `lokalny_id` są w odpowiedzi)

### GET /api/parcel/envelope?id=

Bryła dopuszczalnej zabudowy działki (`EnvelopeResponse`, GeoJSON `FeatureCollection`): każda część działki
w strefie jako `Feature` z geometrią części (`MultiPolygon`, WGS 84) i właściwościami do wyciągnięcia bryły w 3D.
Plan ogólny nie określa kształtu zabudowy, więc bryła to cała część do limitu wysokości strefy. 404 dla nieznanej
działki, 503 przy niedostępnej bazie.

| Właściwość | Zawartość |
|---|---|
| `oznaczenie`, `symbol`, `lokalny_id`, `dane_badawcze` | strefa |
| `pole_m2` | pole części działki w strefie |
| `wysokosc_m` | maksymalna wysokość zabudowy strefy; `null` – strefa bez limitu (bez bryły) |
| `maks_pole_zabudowy_m2` | maksymalny udział powierzchni zabudowy × pole części |
| `maks_powierzchnia_kondygnacji_m2` | maksymalna intensywność nadziemna × pole części (suma pól kondygnacji nadziemnych) |
| `min_pole_biologicznie_czynne_m2` | minimalny udział powierzchni biologicznie czynnej × pole części |

Pola dopuszczalne są `null`, gdy strefa nie określa parametru.

```json
{"type":"FeatureCollection","id_dzialki":"246401_1.0095.58/4",
 "features":[{"type":"Feature","geometry":{"type":"MultiPolygon","coordinates":["..."]},
   "properties":{"oznaczenie":"345SJ","symbol":"SJ","pole_m2":553.5,"wysokosc_m":10.0,
     "maks_pole_zabudowy_m2":166.06,"maks_powierzchnia_kondygnacji_m2":332.1,"...":"..."}}]}
```

### GET /api/building?id=

Budynek EGiB (`BuildingResponse`): `id_budynku`, `rodzaj` (kod KŚT), `rodzaj_nazwa` (nazwa ze słownika
`spacerownik.rodzaj_budynku`, `null` dla kodu spoza słownika), kondygnacje nadziemne i podziemne, `data`, `pole_m2`,
`adresy` (punkty adresowe w obrysie oraz te poza obrysami, dla których to najbliższy budynek do 15 m), `geometry`,
`wysokosc_m` i `zrodlo_wysokosci`; 404 dla nieznanego budynku.

`zrodlo_wysokosci` to `lod1` (wysokość dopasowanej bryły LoD1 GUGiK) albo `domyslna` (szacowana: mediana wysokości
dopasowanych budynków tego samego rodzaju, bez nich – mediana wszystkich dopasowanych, a bez żadnej bryły w bazie
3 m); obie wysokości są `null`, dopóki po imporcie budynków nie przeliczono wysokości.

```json
{"id_budynku":"246401_1.9999.1_BUD","rodzaj":"m","rodzaj_nazwa":"mieszkalny","kondygnacje_nadziemne":2,"pole_m2":100.0,
 "adresy":["Testowa 1"],"wysokosc_m":6.5,"zrodlo_wysokosci":"lod1", "...": "..."}
```

### GET /api/zone?id= i GET /api/regulation?id=

Strefa (`ZoneResponse`) albo regulacja (`RegulationResponse`) po identyfikatorze lokalnym z planu (np. `1POG-1SU`,
`1POG-1OUZ`), z geometrią, aktem planowania, statusem i datą obowiązywania. Strefa ma też parametry zabudowy
i listy nazw profili. 404 z komunikatem „Brak strefy …” albo „Brak regulacji …”.

```json
{"lokalny_id":"1POG-1SU","oznaczenie":"1SU","symbol":"SU","nazwa":"StrefaUslugowa",
 "profile_podstawowe":["teren usług handlu detalicznego","teren zabudowy usługowej"],
 "profile_dodatkowe":["teren zieleni urządzonej"],"dane_badawcze":true, "...": "..."}
```

### GET /api/tiles/{layer}/{z}/{x}/{y}.pbf

Kafelek Mapbox Vector Tile (schemat XYZ, Web Mercator, `ST_AsMVT`) z obiektami warstwy; nazwa warstwy w kafelku
jest taka sama jak `layer`.

| `layer` | Od poziomu | Atrybuty |
|---|---|---|
| `dzialki` | 14 | `id_dzialki`, `numer_dzialki` |
| `budynki` | 14 | `id_budynku`, `rodzaj`, `kondygnacje_nadziemne`, `wysokosc` (m, liczba), `zrodlo_wysokosci` (`lod1`, `domyslna`) – wysokość i kolor brył w widoku 3D; `maks_wysokosc_strefy` (limit strefy w punkcie wewnętrznym budynku, przy granicy stref niższy) i `przekroczona_wysokosc` (logiczny; brak – bez strefy, limitu albo wysokości) – warstwa przekroczeń wysokości |
| `strefy` | 10 | `oznaczenie`, `symbol`, `nazwa`, `maks_wysokosc_zabudowy`, `dane_badawcze` |
| `regulacje` | 12 | `rodzaj`, `oznaczenie`, `dane_badawcze` |

| Kod | Kiedy |
|---|---|
| 200 | kafelek z obiektami (`application/vnd.mapbox-vector-tile`) |
| 204 | brak obiektów albo poziom poniżej minimalnego dla warstwy |
| 422 | nieznana warstwa albo współrzędne poza siatką poziomu (`z` do 22) |

Odpowiedzi mają `Cache-Control: public, max-age=3600` – dane zmieniają się tylko przy imporcie. Interfejs pobiera
kafelki do poziomu 16 i powyżej go powiększa. Do adresu kafelka interfejs dopisuje wersję (`?v=2`, stała
`TILE_VERSION` w `web/app.js`, podbijana przy zmianie atrybutów warstw), a po zasileniu bazy także znacznik czasu
(`&t=…`): nowy adres omija kafelki z pamięci przeglądarki. Serwer te parametry pomija.

## Używane otwarte API

| Usługa | Standard | Zastosowanie |
|---|---|---|
| WFS EGiB powiatu częstochowskiego (`geoportal.czestochowa.pl/wfs2464_egib`) | WFS 2.0.0, GML 3.2 | działki i budynki |
| WFS EMUiA gminy Częstochowa (`geoportal.czestochowa.pl/wfs2464011_emuia`) | WFS 2.0.0, GML 3.2 | punkty adresowe i miejscowości (wyszukiwanie budynku po adresie) |
| Modele 3D budynków GUGiK (`opendata.geoportal.gov.pl`, WMS `ModeleBudynkow3D`) | CityGML 2.0 (paczka ZIP LoD1), WMS 1.3.0 (adres paczki) | wysokości i bryły budynków |
| OpenStreetMap | kafelki mapy | podkład mapy |
| Overpass API (`overpass-api.de`) – dane OpenStreetMap | Overpass QL, JSON | sieć drogowa tras (`spacerownik-import osm-download`; jedno zapytanie dla całego miasta) |

Szczegóły źródeł: [Źródła danych](data-sources.md). Klasy i funkcje pakietu: [Referencja API](reference.md).
