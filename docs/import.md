# Import danych

Dane trafiają do bazy w dwóch krokach. Najpierw **pobranie** warstw WFS stronami do cache na dysku, potem **import**
z cache do PostGIS. Import nie korzysta z sieci, więc da się go powtórzyć (np. po odtworzeniu bazy) w kilkadziesiąt
sekund. Plan ogólny jest plikiem GML, więc importuje się go od razu z pliku. Modele 3D budynków LoD1 GUGiK to
paczka ZIP: pobranie do `data/citygml/`, potem import; po imporcie budynków i LoD1 przeliczane są wysokości budynków.
Drogi OpenStreetMap to jeden plik JSON z Overpass API: pobranie do `data/osm/`, potem import sieci drogowej.
Aplikacja czyta dane wyłącznie z bazy. Plan, bryły LoD1 i drogi można też wgrać jako plik w aplikacji (zakładka
**Dane** ustawień) do pustego zbioru.

```mermaid
flowchart LR
    wfs[Usługi WFS<br/>EGiB, EMUiA] -- download --> cache[(data/cache<br/>strony GML + manifest)]
    cache -- load --> db[(PostGIS)]
    plan[Plik GML<br/>planu ogólnego] -- plan --> db
    gugik[Paczka LoD1<br/>opendata GUGiK] -- citygml-download --> citygml[(data/citygml<br/>2464.zip)]
    citygml -- citygml --> db
    overpass[Overpass API<br/>OpenStreetMap] -- osm-download --> osm[(data/osm<br/>drogi.json)]
    osm -- osm --> db
    db --> app[Aplikacja]
```

## 1. Szybki przebieg

Z katalogu repozytorium, z działającą bazą (`docker compose up -d db`) i zainstalowanym pakietem
(`pip install -e ".[dev]"`):

```powershell
spacerownik-import download powiat-2464
spacerownik-import download emuia-2464011
spacerownik-import load powiat-2464
spacerownik-import load emuia-2464011
spacerownik-import plan <ścieżka>\planOgolnyGminy.gml --dane-badawcze
spacerownik-import citygml-download
spacerownik-import citygml
spacerownik-import osm-download
spacerownik-import osm
```

`spacerownik-import` to skrót do `python -m spacerownik.importers`; obie postacie działają tak samo.

W kontenerze aplikacji (konfiguracja źródeł jest w obrazie, katalog `./data` jest podmontowany jako `/app/data`):

```powershell
docker compose exec app spacerownik-import download powiat-2464
docker compose exec app spacerownik-import load powiat-2464
```

Plik planu trzeba wtedy położyć w `data/` (np. `data/raw/`), bo kontener widzi tylko ten katalog:
`docker compose exec app spacerownik-import plan data/raw/planOgolnyGminy.gml --dane-badawcze`.

W Linuksie kontener działa jako użytkownik `spacerownik` (inny niż właściciel `./data` na komputerze), więc
`download` w kontenerze może nie mieć prawa zapisu do cache; wtedy pobieraj z komputera. Docker Desktop w Windows
tego ograniczenia nie ma.

## 2. Komendy

| Komenda | Działanie |
|---|---|
| `sources` | wypisuje źródła WFS z warstwami i tabelami docelowymi, kolejność osi planu i CityGML oraz obszar i plik dróg OSM |
| `download <źródło>` | pobiera warstwy źródła do cache, pokazując postęp stron na stderr |
| `load <źródło>` | importuje warstwy z cache do bazy, każdą w osobnej transakcji, z raportem każdej warstwy; po imporcie budynków przelicza wysokości |
| `plan <plik>` | importuje akt planowania ze strefami i regulacjami z pliku GML |
| `citygml-download` | pobiera paczkę LoD1 z adresu `[citygml].url` do `data/citygml/`, pokazując postęp w MB; istniejącą paczkę zostawia |
| `citygml [ścieżka]` | importuje bryły LoD1 z pliku `.gml`, katalogu arkuszy albo paczki `.zip` (domyślnie paczka z `citygml-download`) i przelicza wysokości |
| `heights` | tylko przelicza wysokości budynków EGiB z brył LoD1 (np. po ręcznej zmianie danych) |
| `osm-download` | pobiera drogi OSM obszaru z `[osm]` jednym zapytaniem do Overpass do `data/osm/<file_name>`, pokazując postęp w MB; istniejący plik zostawia |
| `osm [plik]` | importuje drogi z pliku JSON Overpass (domyślnie plik z `osm-download`; może to być eksport „raw OSM data” z Overpass Turbo) i zastępuje sieć drogową |

| Opcja | Komendy | Znaczenie |
|---|---|---|
| `--sources PLIK` | wszystkie | plik konfiguracji źródeł (domyślnie `sources.toml` w katalogu roboczym) |
| `--layer WARSTWA` | `download`, `load` | tylko ta warstwa; można podać kilka razy (domyślnie wszystkie) |
| `--cache-dir KATALOG` | `download`, `load` | katalog cache (domyślnie `data/cache`) |
| `--refresh` | `download`, `citygml-download`, `osm-download` | pobiera wszystkie strony (paczkę, plik dróg) od nowa (nowy manifest i nowa data pobrania) |
| `--dir KATALOG` | `citygml-download`, `citygml`, `osm-download`, `osm` | katalog paczek LoD1 (domyślnie `data/citygml`) albo danych OSM (domyślnie `data/osm`) |
| `--details N` | `load`, `plan`, `citygml`, `osm` | ile odrzuconych obiektów i ostrzeżeń wypisać (domyślnie 10) |
| `--dane-badawcze` | `plan` | oznacza plan jako nieobowiązujący, używany wyłącznie jako dane badawcze |

| Kod wyjścia | Znaczenie |
|---|---|
| 0 | komenda wykonana |
| 1 | błąd konfiguracji, usługi WFS, niekompletny cache, błędny plik planu, brak plików CityGML albo uszkodzona paczka, błędny albo brakujący plik dróg OSM, przeciążony serwer Overpass, brak połączenia z bazą; wypisany sam komunikat |
| 2 | błędne argumenty wywołania |
| 130 | przerwano (Ctrl+C); ponowny `download` dociągnie tylko brakujące strony |

## 3. Pobieranie do cache

- Liczba obiektów (`numberMatched`) pochodzi z żądania o jeden obiekt; z niej wynika liczba stron
  (`page_size` z konfiguracji, dla Częstochowy 5000).
- Strony są pobierane równolegle, najwyżej `max_parallel_requests` naraz, z sortowaniem `sort_by`: bez stałej
  kolejności stronicowanie `STARTINDEX` może gubić albo powtarzać obiekty.
- Błędy sieci, 5xx, 408 i 429 oraz obcięte odpowiedzi są ponawiane po 2, 5 i 15 s. Błąd zgłoszony przez usługę
  (`ows:ExceptionReport`) kończy pobieranie z jej komunikatem.
- Strona trafia na dysk przez plik tymczasowy i jest sprawdzana (liczba obiektów, kompletność XML) przed podmianą.

Układ cache:

```
data/cache/<źródło>/<warstwa>/
  manifest.json        źródło, warstwa, typ, układ, sortowanie, numberMatched, rozmiar strony, czas pobrania (UTC)
  page_00000.gml       kolejne strony odpowiedzi GetFeature
  page_00001.gml
```

Ponowny `download` bez `--refresh` dociąga tylko brakujące strony. Gdy konfiguracja warstwy różni się od manifestu
(typ, układ, sortowanie, rozmiar strony), warstwa jest pobierana od nowa.

## 4. Import do bazy

- `load` najpierw sprawdza, czy w cache są wszystkie wybrane warstwy, i dopiero wtedy łączy się z bazą, więc brak
  jednej warstwy nie zostawia importu w połowie.
- Warstwa WFS **zastępuje całą tabelę** docelową (cykl opisany w [Bazie danych](database.md#6-zapis-importu)).
  Kolumna `pobrano` w tabelach adresów to czas pobrania z manifestu, a nie czas importu.
- Plan **zastępuje tylko ten sam akt** (ta sama para `przestrzen_nazw`, `lokalny_id`); inne akty zostają.
- Plan zapisuje też **profile funkcjonalne stref** (`profilPodstawowy`, `profilDodatkowy`) do
  `spacerownik.strefa_profil`: kod profilu z odnośnika (`…/KPT#KPT-MPZP-U` → `KPT-MPZP-U`) i nazwę z `xlink:title`;
  powtórzony profil strefy jest pomijany. Profile nie wchodzą do liczby „zapisane” w raporcie.
- Obiekty innych typów są pomijane, obiekt bez wymaganego pola jest odrzucany z powodem, a powtórzony identyfikator
  (np. na styku stron) pomijany jako duplikat – wygrywa pierwszy.
- `citygml` **zastępuje całą tabelę** `spacerownik.budynek_lod1`. Paczka ZIP jest czytana strumieniowo, bez
  rozpakowania, arkusz po arkuszu; ścieżka bez plików `.gml` jest błędem jeszcze przed połączeniem z bazą.
  Budynek bez `gml:id` albo bez dodatniej wysokości jest odrzucany.
- Po imporcie budynków (`load` warstwy z `target = "budynek"`) i po `citygml` **wysokości budynków są przeliczane**
  od nowa (`spacerownik.budynek_wysokosc`; reguły dopasowania w [Źródłach danych](data-sources.md#6-modele-3d-budynkow-gugik)).
  Wynik pod raportem: `wysokości budynków: z LoD1 49060, domyślne 13180; czas 6.8 s`.
- `citygml-download` zapisuje paczkę przez plik tymczasowy i przed podmianą sprawdza, że jest archiwum ZIP
  z arkuszami `.gml`; strona błędu serwera nie nadpisze poprzedniej paczki. Katalog `data/citygml/` jest w
  `.gitignore` – paczek nie dodaje się do repozytorium.

Raport każdej warstwy:

```
powiat-2464/dzialki: odczytane 83647, zapisane 83647, odrzucone 0, pominięte 0; geometrie: poprawne 83647,
naprawione 0, odrzucone 0, łuki 0; czas 19.4 s
```

| Pole | Znaczenie |
|---|---|
| odczytane | wszystkie obiekty ze źródła |
| zapisane | wiersze zapisane w bazie |
| odrzucone | obiekty niezapisane (brak wymaganego pola, nieznany rodzaj strefy, obiekt innego aktu, powtórzone oznaczenie); lista `odrzucony …` pod raportem |
| pominięte | obiekty typów, których import nie obsługuje (np. `DokumentFormalny` w planie) |
| duplikaty | obiekty o identyfikatorze już przyjętym (pokazywane, gdy są) |
| geometrie naprawione | geometria poprawiona przez `make_valid`; ostrzeżenie `uwaga … Geometria naprawiona` z powodem |
| geometrie odrzucone | obiekt zapisany **bez geometrii**; ostrzeżenie `uwaga … Zapisano bez geometrii` z powodem |
| łuki | łuki zamienione na odcinki (odchyłka do 5 mm) |

## 5. Wyniki dla Częstochowy (2026-11-27)

| Źródło | Odczytane | Zapisane | Uwagi | Czas importu |
|---|---|---|---|---|
| EGiB: działki | 83 647 | 83 647 | | 19,4 s |
| EGiB: budynki | 62 240 | 62 240 | | 13,7 s |
| EMUiA: punkty adresowe | 31 365 | 31 365 | 30 749 (98%) leży wewnątrz obrysu budynku | 5,9 s |
| EMUiA: miejscowości | 1 | 1 | | – |
| Plan ogólny | 2 498 | 2 497 | 1 akt, 2 039 stref, 457 regulacji; pominięty 1 dokument formalny; 3 strefy z naprawionym samoprzecięciem; profile stref: 11 476 podstawowych i 1 645 dodatkowych | 2,1 s |

| LoD1 2024 (44 arkusze) | 48 301 | 48 301 | wysokości: 49 060 budynków EGiB z LoD1, 13 180 domyślnych (przeliczenie 6,8 s) | 41,5 s |
| Drogi OSM | 9 524 | 15 076 | odczytane to drogi i relacje zakazów, zapisane to krawędzie; 12 440 węzłów, 390 zakazów skrętu; 3 pominięte, 24 ostrzeżenia | – |

Liczby EGiB rosną z czasem, bo usługa udostępnia bieżący stan ewidencji. Wiersz LoD1 pochodzi z importu z
2026-11-28, wiersz dróg OSM – z importu z listopada 2026 (dane OSM też się zmieniają).

## 6. Kontrola w bazie

Polecenia `psql` w kontenerze bazy, z użytkownikiem i bazą z `.env` (zmienne są ustawione w kontenerze):

```powershell
docker compose exec db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

Liczba wierszy, geometrie puste i niepoprawne oraz zasięg (Częstochowa w EPSG:2180: wschód ok. 500–516,5 tys.,
północ ok. 318–335,5 tys.; zamienione wartości oznaczają złą kolejność osi źródła):

```sql
SELECT count(*),
       count(*) FILTER (WHERE geom IS NULL) AS bez_geometrii,
       count(*) FILTER (WHERE NOT ST_IsValid(geom)) AS niepoprawne,
       ST_Extent(geom) AS zasieg
FROM public.dzialka;
```

Indeksy przestrzenne utworzone przez import:

```sql
SELECT schemaname, indexname FROM pg_indexes WHERE indexdef ILIKE '%USING gist%' ORDER BY 1, 2;
```

Profile stref planu (liczba według rodzaju i najczęstsze profile podstawowe):

```sql
SELECT rodzaj, count(*) FROM spacerownik.strefa_profil GROUP BY rodzaj;
SELECT kod, max(nazwa), count(*) FROM spacerownik.strefa_profil
WHERE rodzaj = 'podstawowy' GROUP BY kod ORDER BY 3 DESC LIMIT 10;
```

Wysokości budynków: liczba według źródła, jakość dopasowania do brył LoD1 i najwyższe bryły:

```sql
SELECT zrodlo, count(*) FROM spacerownik.budynek_wysokosc GROUP BY zrodlo;
SELECT count(*) FILTER (WHERE pokrycie >= 0.9) AS pokrycie_od_0_9,
       count(*) FILTER (WHERE pokrycie < 0.5) AS pokrycie_ponizej_0_5
FROM spacerownik.budynek_wysokosc WHERE zrodlo = 'lod1';
SELECT id_lod1, wysokosc_m FROM spacerownik.budynek_lod1 ORDER BY wysokosc_m DESC LIMIT 5;
```

Wysokość jest dopasowana także przy pokryciu poniżej 0,5 budynku, gdy część wspólna to co najmniej połowa bryły.

Sieć drogowa: liczby wierszy, źródła prędkości i rodzaje zakazów skrętu:

```sql
SELECT (SELECT count(*) FROM spacerownik.droga_wezel) AS wezly,
       (SELECT count(*) FROM spacerownik.droga_krawedz) AS krawedzie,
       (SELECT count(*) FROM spacerownik.droga_krawedz WHERE NOT przejazd) AS bez_przejazdu,
       (SELECT count(*) FROM spacerownik.droga_zakaz) AS zakazy;
SELECT zrodlo_predkosci, count(*) FROM spacerownik.droga_krawedz GROUP BY 1;
SELECT rodzaj, count(*) FROM spacerownik.droga_zakaz GROUP BY 1 ORDER BY 2 DESC;
```

## 7. Inicjalne zasilenie z aplikacji

Pustą bazę może zasilić sama aplikacja. Kolejne kroki:

1. warstwy WFS – pobiera te, których brak w cache (warstwy z kompletnym cache importuje bez sieci), i importuje;
2. bryły LoD1, gdy `sources.toml` ma sekcję `[citygml]` – z katalogu `SPACEROWNIK_CITYGML_DIR`: paczka
   `2464.zip`, jeśli jest; inaczej arkusze `.gml` z katalogu; inaczej pobiera paczkę z `[citygml].url`;
3. wysokości budynków – zawsze, także bez LoD1 (wtedy każdy budynek dostaje 3 m);
4. drogi OSM, gdy `sources.toml` ma sekcję `[osm]` – z pliku `SPACEROWNIK_OSM_DIR/<file_name>`, a bez niego
   pobrane z Overpass. Nieudane pobranie (np. przeciążony serwer) **nie przerywa** zasilenia: kończy się ono stanem
   `done` bez dróg, z uwagą w `message` („Drogi OSM pominięte – nie udało się ich pobrać …”). Drogi można potem
   zaimportować komendą albo wgrać plik w zakładce **Dane**;
5. plan ogólny z pliku, jeśli go podano.

To te same kroki co `download`, `load`, `citygml-download`, `citygml`, `osm-download`, `osm` i `plan` z wiersza
poleceń. Sekcja `[citygml]` bez adresu i bez arkuszy w katalogu to błąd zgłaszany przed połączeniem z bazą.

Zasilenie działa **tylko na pustej bazie** – bez wierszy w `dzialka`, `budynek`, `spacerownik.adres_punkt`
i `akt_planowania`. Nie nadpisze więc danych i nie wymaga uprawnień administratora. Aktualizacja zasilonej bazy
to zawsze `spacerownik-import`.

Dwa sposoby uruchomienia:

- **przy starcie aplikacji** – `SPACEROWNIK_INITIAL_IMPORT=true` w `.env`. Zasilenie idzie w tle (serwer od razu
  przyjmuje żądania) i czeka na bazę do 60 s. Przy bazie z danymi kończy się stanem `skipped` bez zmian, więc
  ustawienie można zostawić włączone;
- **na żądanie** – `POST /api/import/initial` (np. przycisk w interfejsie przy pustej bazie), opis w
  [Opisie API](api.md#post-apiimportinitial).

Postęp: `GET /api/import/status`.

```powershell
curl.exe -X POST http://localhost:8000/api/import/initial
curl.exe http://localhost:8000/api/import/status
```

| Stan | Znaczenie |
|---|---|
| `idle` | zasilenia nie uruchamiano od startu aplikacji |
| `running` | trwa; `step` to bieżący krok (np. `pobieranie powiat-2464/dzialki`, `pobieranie citygml 2464.zip`, `wysokości budynków`, `import osm drogi.json`), `pages_done`/`pages_total` – postęp pobierania stron WFS |
| `done` | zakończone; `results` – wynik każdej warstwy, LoD1 (`citygml 2464.zip`), wysokości (`wysokości budynków`), dróg (`osm drogi.json`) i planu (odczytane, zapisane, odrzucone, ostrzeżenia, czas); `message` – uwagi, np. o pominiętych drogach |
| `skipped` | baza miała dane albo zasila ją inny proces aplikacji; nic nie zmieniono, powód w `message` |
| `failed` | błąd (np. brak pliku planu, usługa WFS, baza); komunikat w `message`, szczegóły w logu kontenera |

Ustawienia w `.env` (Docker Compose przekazuje je do kontenera aplikacji):

| Zmienna | Domyślnie | Znaczenie |
|---|---|---|
| `SPACEROWNIK_INITIAL_IMPORT` | `false` | zasilenie przy starcie aplikacji |
| `SPACEROWNIK_PLAN_FILE` | brak | plik GML planu ogólnego; brak – zasilenie tylko z usług WFS |
| `SPACEROWNIK_PLAN_DANE_BADAWCZE` | `true` | plan zapisywany jako dane badawcze (plan nieobowiązujący) |
| `SPACEROWNIK_CACHE_DIR` | `data/cache` | katalog cache WFS |
| `SPACEROWNIK_CITYGML_DIR` | `data/citygml` | katalog paczki LoD1 (pobieranej, gdy jej brak) albo arkuszy `.gml` |
| `SPACEROWNIK_OSM_DIR` | `data/osm` | katalog pliku dróg OSM (pobieranego, gdy go brak) |
| `SPACEROWNIK_UPLOAD_DIR` | `data/upload` | katalog planów wgranych w zakładce **Dane** (bryły i drogi trafiają do swoich katalogów) |
| `SPACEROWNIK_UPLOAD_MAX_MB` | `512` | największy plik wgrywany w zakładce **Dane** |
| `SPACEROWNIK_SOURCES` | `sources.toml` | plik konfiguracji źródeł |

Ścieżki są względne do katalogu roboczego aplikacji: w kontenerze `/app`, więc plik planu musi leżeć w `data/`
(podmontowanym katalogu), np. `SPACEROWNIK_PLAN_FILE='data/raw/planOgolnyGminy.gml'` dla pliku
`data\raw\planOgolnyGminy.gml` w repozytorium. Ścieżka do pliku poza `data/` w kontenerze nie istnieje.
Apostrofy wokół wartości w `.env` są dopuszczalne.

- Dwa zasilenia naraz wyklucza stan przebiegu w aplikacji i blokada doradcza PostgreSQL
  (`pg_try_advisory_lock`), także między procesami.
- Każda warstwa jest zatwierdzana osobno; po błędzie w połowie baza ma już część danych, więc ponowne zasilenie
  się nie uruchomi – dokończ komendami `spacerownik-import load`, `citygml` i `plan`.
- Banner „Baza zasilona” w interfejsie sumuje pole „zapisane” wszystkich kroków, więc liczy też bryły LoD1
  i wiersze wysokości (budynki drugi raz).
- W Linuksie pobieranie w kontenerze może nie mieć prawa zapisu do `./data` (patrz [Szybki przebieg](#1-szybki-przebieg));
  wtedy pobierz cache z komputera (`spacerownik-import download`), a zasilenie zaimportuje go bez sieci.

### Import z pliku w aplikacji

Zakładka **Dane** okna ustawień pokazuje zbiory w bazie, a przy pustym zbiorze z pliku (plan ogólny, bryły LoD1,
drogi OSM) – wybór pliku i przycisk **Importuj**. Plik idzie do `PUT /api/import/file/{zbior}`
([Opis API](api.md#put-apiimportfilezbior)), aplikacja zapisuje go w katalogu zbioru i importuje w tle tym samym
kodem co komendy `plan`, `citygml` (z przeliczeniem wysokości) i `osm`. Postęp i wynik pokazuje baner, a stan –
`GET /api/import/status` z `kind` równym nazwie zbioru.

- Import z pliku działa **tylko do pustego zbioru** (bez aktu planowania, bez brył LoD1, bez krawędzi dróg) –
  sprawdzane przed zapisem pliku i jeszcze raz pod blokadą tuż przed importem. Wymiana danych w zbiorze to
  `spacerownik-import`.
- Zasilenie i import z pliku wykluczają się wzajemnie (ten sam stan przebiegu i blokada doradcza).
- W Linuksie aplikacja w kontenerze potrzebuje prawa zapisu do katalogu zbioru w `./data` (patrz
  [Szybki przebieg](#1-szybki-przebieg)).

## 8. Drogi OpenStreetMap

Sieć drogowa tras samochodowych ([Instrukcja użytkownika](user-guide.md#25-trasa-samochodowa)) pochodzi
z OpenStreetMap. Pobranie, zapytanie Overpass i reguły przetwarzania tagów (kierunki, prędkości, przejazd, zakazy
skrętu) opisują [Źródła danych](data-sources.md#9-openstreetmap-overpass); ręczne pobranie przez Overpass Turbo –
[Pobieranie plików danych](data-sources.md#10-pobieranie-plikow-danych).

```powershell
docker compose exec app spacerownik-import osm-download
docker compose exec app spacerownik-import osm
```

- `osm-download` zapisuje odpowiedź przez plik tymczasowy i przed podmianą sprawdza, że to JSON Overpass z drogami;
  odpowiedź przerwana przez serwer (pole `remark` z błędem limitu czasu albo pamięci) albo strona błędu nie
  nadpisze poprzedniego pliku. Przy kodach 429, 502, 503 i 504 oraz przerwanym zapytaniu ponawia je najwyżej dwa
  razy, po 60 i 120 s (albo po czasie z `Retry-After`, do 10 min). Katalog `data/osm/` jest w `.gitignore`.
- `osm` czyta i sprawdza plik **przed** połączeniem z bazą, potem zastępuje w jednej transakcji wszystkie trzy
  tabele sieci drogowej ([Baza danych](database.md#6-zapis-importu)). Uruchomiona aplikacja wczyta nową sieć przy
  następnym wyznaczaniu trasy – restart nie jest potrzebny.

Raport importu:

```
osm drogi.json: odczytane 9524, zapisane 15076, odrzucone …, pominięte 3; …
sieć drogowa: węzły 12440, krawędzie 15076, zakazy skrętu 390
```

| Pole | Znaczenie przy drogach |
|---|---|
| odczytane | drogi i relacje zakazów skrętu z pliku |
| zapisane | krawędzie sieci (drogi podzielone na skrzyżowaniach) |
| odrzucone | drogi bez geometrii (np. węzły poza plikiem) |
| pominięte | drogi klas spoza `[osm].highway`, obszary `area=yes` i zakazy z wyjątkiem dla samochodów, z powodem (np. `highway=footway`) |
| ostrzeżenia (`uwaga …`) | nieznana wartość `oneway` (droga dwukierunkowa), odcinek zerowej długości, zakaz warunkowy, nie dla samochodów, nieznanego rodzaju, niekompletny albo z drogami niestykającymi się z `via` |

Ostrzeżenia o zakazach są zwykłe dla prawdziwych danych: zakaz przy granicy gminy ma człon poza obszarem zapytania.

## 9. Konfiguracja źródeł

Źródła opisuje plik `sources.toml` (pola i walidacja: [Źródła danych](data-sources.md#8-plik-sourcestoml)).
Nowa warstwa albo usługa innego powiatu to wpis w tym pliku, bez zmian w kodzie, o ile tabela docelowa
(`target`) jest jedną z obsługiwanych: `dzialka`, `budynek`, `adres_punkt`, `miejscowosc`.
