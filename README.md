# Spacerownik

[![CI](https://github.com/olimo54323/Spacerownik/actions/workflows/ci.yml/badge.svg)](https://github.com/olimo54323/Spacerownik/actions/workflows/ci.yml)
[![Dokumentacja](https://github.com/olimo54323/Spacerownik/actions/workflows/docs.yml/badge.svg)](https://olimo54323.github.io/Spacerownik/)
[![Wydanie](https://img.shields.io/github/v/release/olimo54323/Spacerownik)](https://github.com/olimo54323/Spacerownik/releases)

Aplikacja webowa w Pythonie (FastAPI, PostgreSQL + PostGIS, MapLibre), która pokazuje miasto jako interaktywny
model 3D: działki i budynki z usługi WFS Ewidencji Gruntów i Budynków, strefy i regulacje planu ogólnego gminy
(GML, schemat APP 2.0) oraz wysokości budynków z modeli 3D GUGiK (CityGML). Miastem testowym jest Częstochowa
(powiat 2464), ale źródła danych są konfigurowalne.

Schemat bazy jest zgodny z projektem [GeoBench](https://github.com/olimo54323/GeoBench-Projekt) (te same tabele,
kolumny, klucze i ograniczenia SRID), a importery są przeniesieniem na Pythona sposobu importu z GeoBencha.

> Plan ogólny Częstochowy jest w projekcie wyłącznie **danymi badawczymi**: plan nieobowiązujący
> nie może być podstawą rozstrzygnięć.

## Funkcje

- API HTTP (FastAPI) z automatycznym opisem OpenAPI i interaktywną dokumentacją pod `/docs`.
- Endpoint stanu `/api/health`: połączenie z bazą i wersja PostGIS, kod 503 przy niedostępnej bazie.
- Baza PostgreSQL 18 + PostGIS 3.7 w Dockerze ze schematem zgodnym z GeoBench, tworzonym skryptem SQL przy pierwszym starcie.
- Odczyt GML strumieniowo (`lxml.iterparse`): obiekty WFS 2.0 i GML 3.2, atrybuty, odnośniki `xlink`, geometrie
  powierzchniowe (Polygon, Surface, MultiSurface, MultiPolygon, łuki i okręgi linearyzowane z odchyłką 5 mm).
- Układ współrzędnych z `srsName` (URN, URL, złożone URN CityGML) i przeliczenie do EPSG:2180;
  kolejność osi deklarowana dla każdego źródła, a nie zgadywana.
- Normalizacja geometrii do poprawnego `MultiPolygon` (naprawa `make_valid` z powodem naprawy lub odrzucenia).
- Import do bazy komendą `spacerownik-import`: działki i budynki z WFS EGiB, punkty adresowe z WFS EMUiA (pobierane
  stronami do cache na dysku, z równoległymi żądaniami i ponawianiem) oraz plan ogólny z pliku GML; zapis przez
  `COPY` z odbudową indeksów GiST i raportem odrzuconych obiektów i naprawionych geometrii.
- Modele 3D budynków LoD1 GUGiK (CityGML 2.0): pobranie paczki powiatu (`citygml-download`), import obrysów
  i wysokości brył (`citygml`, paczka ZIP czytana bez rozpakowania) oraz wysokość każdego budynku EGiB –
  z dopasowanej bryły albo szacowana z mediany budynków tego samego rodzaju, ze źródłem wysokości.
- Inicjalne zasilenie pustej bazy przez samą aplikację: przy starcie (`SPACEROWNIK_INITIAL_IMPORT=true`) albo
  na żądanie (`POST /api/import/initial`), w tle, z postępem pod `GET /api/import/status`; także bryły LoD1
  (paczka pobierana, gdy jej brak) i wysokości budynków.
- Mapa 2D w przeglądarce (MapLibre GL JS, bez kroku budowania) pod <http://localhost:8000/>: podkład OpenStreetMap,
  kafelki wektorowe z PostGIS (`ST_AsMVT`) dla działek, budynków, stref planu ogólnego (kolory według symbolu,
  legenda) i regulacji, przełączniki warstw.
- Widok 3D budynków (`fill-extrusion` MapLibre): bryły o wysokości z LoD1 albo szacowanej, kolor według źródła
  wysokości z legendą, przełącznik 2D/3D zapamiętywany w przeglądarce, obracanie i kompas, wybrany budynek
  podświetlony w 3D.
- Panel działki po kliknięciu: dane EGiB, budynki, części działki w strefach planu z parametrami zabudowy
  i profilami funkcjonalnymi, regulacje; panele budynku (z adresami, rodzajem KŚT i wysokością ze źródłem), strefy
  i regulacji z powrotem do działki.
- Słownik rodzajów budynków według Klasyfikacji Środków Trwałych w bazie: „mieszkalny (m)” w panelu budynku
  i na liście budynków działki, wyszukiwanie budynków po rodzaju.
- Zgodność zabudowy ze strefą planu w panelu działki (`/api/parcel/compliance`): wysokość, udział powierzchni
  zabudowy i nadziemna intensywność dla każdej części działki w strefie, z budynkami przyciętymi do części,
  ze statusem (zgodny, przekroczony, brak limitu, brak danych) i oznaczeniem wartości szacowanych.
- Bryła dopuszczalnej zabudowy działki w widoku 3D (`/api/parcel/envelope`): części działki w strefach wyciągnięte
  do limitu wysokości strefy, z dopuszczalnym polem zabudowy i powierzchnią kondygnacji w panelu.
- Warstwa przekroczeń wysokości: budynki w 2D i 3D w kolorze według wysokości wobec limitu strefy, z legendą.
- Tryb spaceru: kamera na wysokości oczu (1,7 m) w MapLibre, chodzenie klawiszami `WASD` i rozglądanie myszą,
  start ze środka mapy, z działki albo przed budynkiem (z panelu budynku i od strony punktu adresowego), powrót do
  zapisanego miejsca, mini-mapa (przeniesienie kliknięciem, przeciąganie, przybliżanie, zmiana rozmiaru) i prosta
  kolizja ze ścianami budynków.
- Trasa samochodowa (`POST /api/route`) po drogach OpenStreetMap pobranych z Overpass API: ze startu przez
  przystanki (do 25) najszybsza albo najkrótsza, z jednokierunkowością, rondami i zakazami skrętu (wyszukiwanie po
  łukach grafu, A*), z kolejnością przystanków ułożoną dokładnie (Held–Karp, do 10 przystanków) albo przybliżoną
  (wyżarzanie z 2-opt), zakończeniem na ostatnim przystanku, w stałym punkcie albo powrotem na start. Panel Trasa:
  punkty z mapy i wyszukiwarki, przeciągane znaczniki, linia trasy, odcinki z ulicami.
- Jazda trasą: kamera na wysokości oczu kierowcy przejeżdża wyznaczoną trasę z zadaną prędkością, z postojami
  na przystankach, pauzą i rozglądaniem się.
- Tryby w górnym pasku: Mapa, Spacer (start z ostatniego miejsca, ze wskazanego na mapie albo ze środka widoku)
  i Trasa; podkład OSM do wyłączenia na liście warstw.
- Okno ustawień (zakładki Ogólne, Ruch, Kolorystyka, Dane) zapamiętywanych w przeglądarce: ciemny motyw (także według
  systemu, z przyciemnionym podkładem), grafika oszczędna dla słabszych komputerów (gęstość pikseli 1, spacer
  i jazda do 30 klatek/s, niższy kąt wzroku, bryły od zoomu 15, mniejsza pamięć kafelków), prędkości i czułość spaceru, prędkość jazdy i postój, mini-mapa, kolizja,
  informacja o danych badawczych, kolory i krycie budynków, wyboru, bryły dopuszczalnej zabudowy i trasy; stan
  zbiorów w bazie i import z pliku (plan, bryły LoD1, drogi OSM) do pustego zbioru.
- Wyszukiwarka z zakładkami Adres, Działka, Budynek i POG: wyszukiwanie szybkie (bez względu na wielkość liter
  i polskie znaki, `pg_trgm` + `unaccent`) oraz szczegółowe z polami zakładki, listami wartości z bazy
  i zakresami od–do parametrów stref.
- Profile funkcjonalne stref (podstawowe i dodatkowe) importowane z pliku planu.
- Konfiguracja źródeł w `sources.toml` (usługi, warstwy, układ, jawna kolejność osi).
- Testy jednostkowe, testy na bazie PostGIS i testy e2e aplikacji, importu, mapy i tras w Docker Compose
  uruchamiane w GitHub Actions.

Zmiany w kolejnych wersjach: [CHANGELOG.md](CHANGELOG.md); wydania z obrazem Dockera:
[Releases](https://github.com/olimo54323/Spacerownik/releases).

> **Uruchamiaj lokalnie.** Aplikacja nie ma logowania: import plików i wyznaczanie tras są dostępne dla każdego,
> kto do niej dotrze. Nie wystawiaj jej publicznie w internecie. Docker Compose publikuje porty aplikacji i bazy
> tylko na tym komputerze; dostęp z zaufanej sieci włącza `APP_HOST=0.0.0.0` w `.env`.

## Szybki start

Wymagany Docker z Docker Compose.

```bash
git clone https://github.com/olimo54323/Spacerownik.git
cd Spacerownik
copy .env.example .env      # ustaw POSTGRES_PASSWORD (Linux/macOS: cp .env.example .env)
docker compose up -d --build --wait
```

Aplikacja działa pod adresem <http://localhost:8000>: mapa `/`, stan serwera `/api/health`, opis API `/docs`.
Szczegóły (środowisko Pythona, testy, lint) są w [instrukcji dla programisty](docs/developer.md).

Bez budowania, z gotowego obrazu wydania: w `.env` ustaw też `SPACEROWNIK_VERSION=1.0.0`, potem
`docker compose pull` i `docker compose up -d --wait`
([Uruchomienie wydania](docs/developer.md#uruchomienie-wydania-bez-budowania)).

Import danych Częstochowy (pobranie do `data/cache`, potem zapis do bazy; kilka minut):

```bash
docker compose exec app spacerownik-import download powiat-2464
docker compose exec app spacerownik-import download emuia-2464011
docker compose exec app spacerownik-import load powiat-2464
docker compose exec app spacerownik-import load emuia-2464011
docker compose exec app spacerownik-import citygml-download
docker compose exec app spacerownik-import citygml
```

Dwie ostatnie komendy pobierają modele 3D budynków LoD1 GUGiK (ok. 14 MB do `data/citygml`) i liczą wysokości
budynków do widoku 3D. Sieć drogowa do tras (OpenStreetMap, jedno zapytanie do Overpass API; przy przeciążonym
serwerze plik można pobrać ręcznie – [Źródła danych](docs/data-sources.md#10-pobieranie-plikow-danych)):

```bash
docker compose exec app spacerownik-import osm-download
docker compose exec app spacerownik-import osm
```

Zamiast tych komend można ustawić w `.env` `SPACEROWNIK_INITIAL_IMPORT=true`: aplikacja przy starcie sama zasili
pustą bazę (postęp: <http://localhost:8000/api/import/status>). Plan ogólny i pozostałe opcje:
[Import danych](docs/import.md).

## Dokumentacja

| Dokument | Zawartość |
|---|---|
| [Instrukcja dla programisty](docs/developer.md) | Wymagania, konfiguracja, Docker, środowisko Pythona, testy, lint, dokumentacja |
| [Import danych](docs/import.md) | Pobieranie WFS do cache, import do bazy, planu ogólnego, modeli 3D LoD1 i dróg OSM, wysokości budynków, raport, kontrola wyników, import z pliku w aplikacji |
| [Instrukcja użytkownika](docs/user-guide.md) | Mapa, warstwy, widok 3D, bryła dopuszczalnej zabudowy, przekroczenia wysokości, tryb spaceru, trasa samochodowa i jazda, panel działki ze zgodnością, wyszukiwarka, zasilenie bazy, ustawienia |
| [Opis API](docs/api.md) | Endpointy HTTP (stan, import i import z pliku, trasa, mapa, zgodność i bryła działki, wyszukiwanie, kafelki), kody odpowiedzi, OpenAPI |
| [Architektura bazy danych](docs/database.md) | Tabele zgodne z GeoBench, sieć drogowa OSM, klucze, indeksy, układ współrzędnych |
| [Źródła danych](docs/data-sources.md) | WFS EGiB i EMUiA, plan ogólny, CityGML GUGiK, OpenStreetMap (Overpass), pobieranie plików danych, kolejność osi, dane testowe, `sources.toml` |
| [Biblioteki open source](docs/open-source.md) | Wykorzystane biblioteki, narzędzia i ich licencje |
| [CI/CD](docs/ci.md) | Workflowy GitHub Actions, publikacja dokumentacji, wydanie po tagu z obrazem Dockera |

Pełna dokumentacja z referencją API generowaną z docstringów (Zensical, mkdocstrings) jest publikowana na
[GitHub Pages](https://olimo54323.github.io/Spacerownik/).

## Zrzuty ekranu

Mapa ze strefami planu ogólnego i legendą:

![Mapa ze strefami planu ogólnego](docs/img/mapa.png)

Panel działki z częściami w strefach planu i budynkami:

![Panel działki](docs/img/panel-dzialki.png)

Wyszukiwanie szczegółowe stref po profilu i zakresie parametrów:

![Wyszukiwanie szczegółowe w zakładce POG](docs/img/wyszukiwarka.png)

Widok 3D budynków z kolorem według źródła wysokości:

![Widok 3D budynków](docs/img/widok-3d.png)

Zgodność działki ze strefą w panelu i bryła dopuszczalnej zabudowy w widoku 3D:

![Zgodność ze strefą i bryła dopuszczalnej zabudowy](docs/img/zgodnosc-bryla.png)

Tryb spaceru na wysokości oczu z mini-mapą:

![Tryb spaceru](docs/img/spacer.png)

## Licencja

Kod udostępniony na licencji [MIT](LICENSE). Licencje wykorzystanych bibliotek: [docs/open-source.md](docs/open-source.md).

## Struktura repozytorium

```
src/spacerownik/         pakiet Pythona
  api/                   aplikacja FastAPI (endpointy, modele odpowiedzi, pliki interfejsu pod /)
  db/                    pula połączeń, opis tabel importu, zapis masowy (COPY)
  importers/             odczyt GML, układy, geometria, klient i cache WFS, mappery, import, wiersz poleceń
  queries/               zapytania mapy: wyszukiwanie, działka, budynek, plan, słowniki, kafelki MVT, stan danych
  routing/               graf dróg OSM, wyszukiwanie trasy (A* po łukach), kolejność przystanków, pomiar wydajności
  config.py              konfiguracja ze zmiennych środowiskowych i pliku .env
web/                     interfejs w przeglądarce (index.html, app.js, style.css, MapLibre w vendor/)
sql/schema.sql           schemat bazy (tabele zgodne z GeoBench, adresy, profile stref, indeksy wyszukiwania)
sources.toml             źródła danych importerów (usługi WFS, warstwy, plan ogólny)
data/                    cache WFS i pliki do importu (poza gitem, podmontowany w kontenerze)
tests/                   testy pytest (jednostkowe, db, e2e) i syntetyczne próbki GML w tests/data/
docs/                    dokumentacja (markdown + Zensical), zrzuty ekranu w docs/img/
.github/workflows/       GitHub Actions (CI, dokumentacja, wydanie); skrypt notatek wydania w .github/scripts/
CHANGELOG.md             zmiany w kolejnych wersjach (notatki wydań)
Dockerfile               obraz aplikacji
docker-compose.yml       aplikacja i baza PostGIS
zensical.toml            konfiguracja strony dokumentacji
```
