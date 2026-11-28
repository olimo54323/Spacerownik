# Import danych

Dane trafiają do bazy w dwóch krokach. Najpierw **pobranie** warstw WFS stronami do cache na dysku, potem **import**
z cache do PostGIS. Import nie korzysta z sieci, więc da się go powtórzyć (np. po odtworzeniu bazy) w kilkadziesiąt
sekund. Plan ogólny jest plikiem GML, więc importuje się go od razu z pliku. Aplikacja czyta dane wyłącznie z bazy.

```mermaid
flowchart LR
    wfs[Usługi WFS<br/>EGiB, EMUiA] -- download --> cache[(data/cache<br/>strony GML + manifest)]
    cache -- load --> db[(PostGIS)]
    plan[Plik GML<br/>planu ogólnego] -- plan --> db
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
| `sources` | wypisuje źródła WFS z warstwami i tabelami docelowymi oraz kolejność osi planu |
| `download <źródło>` | pobiera warstwy źródła do cache, pokazując postęp stron na stderr |
| `load <źródło>` | importuje warstwy z cache do bazy, każdą w osobnej transakcji, z raportem każdej warstwy |
| `plan <plik>` | importuje akt planowania ze strefami i regulacjami z pliku GML |

| Opcja | Komendy | Znaczenie |
|---|---|---|
| `--sources PLIK` | wszystkie | plik konfiguracji źródeł (domyślnie `sources.toml` w katalogu roboczym) |
| `--layer WARSTWA` | `download`, `load` | tylko ta warstwa; można podać kilka razy (domyślnie wszystkie) |
| `--cache-dir KATALOG` | `download`, `load` | katalog cache (domyślnie `data/cache`) |
| `--refresh` | `download` | pobiera wszystkie strony od nowa (nowy manifest i nowa data pobrania) |
| `--details N` | `load`, `plan` | ile odrzuconych obiektów i ostrzeżeń wypisać (domyślnie 10) |
| `--dane-badawcze` | `plan` | oznacza plan jako nieobowiązujący, używany wyłącznie jako dane badawcze |

| Kod wyjścia | Znaczenie |
|---|---|
| 0 | komenda wykonana |
| 1 | błąd konfiguracji, usługi WFS, niekompletny cache, błędny plik planu albo brak połączenia z bazą; wypisany sam komunikat |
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

Liczby EGiB rosną z czasem, bo usługa udostępnia bieżący stan ewidencji.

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

## 7. Inicjalne zasilenie z aplikacji

Pustą bazę może zasilić sama aplikacja: pobiera warstwy WFS, których brak w cache (warstwy z kompletnym cache
importuje bez sieci), importuje je i na końcu plan ogólny z pliku, jeśli go podano. To te same kroki co
`download`, `load` i `plan` z wiersza poleceń.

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
| `running` | trwa; `step` to bieżący krok (np. `pobieranie powiat-2464/dzialki`), `pages_done`/`pages_total` – postęp pobierania stron |
| `done` | zakończone; `results` – wynik każdej warstwy i planu (odczytane, zapisane, odrzucone, ostrzeżenia, czas) |
| `skipped` | baza miała dane albo zasila ją inny proces aplikacji; nic nie zmieniono, powód w `message` |
| `failed` | błąd (np. brak pliku planu, usługa WFS, baza); komunikat w `message`, szczegóły w logu kontenera |

Ustawienia w `.env` (Docker Compose przekazuje je do kontenera aplikacji):

| Zmienna | Domyślnie | Znaczenie |
|---|---|---|
| `SPACEROWNIK_INITIAL_IMPORT` | `false` | zasilenie przy starcie aplikacji |
| `SPACEROWNIK_PLAN_FILE` | brak | plik GML planu ogólnego; brak – zasilenie tylko z usług WFS |
| `SPACEROWNIK_PLAN_DANE_BADAWCZE` | `true` | plan zapisywany jako dane badawcze (plan nieobowiązujący) |
| `SPACEROWNIK_CACHE_DIR` | `data/cache` | katalog cache WFS |
| `SPACEROWNIK_SOURCES` | `sources.toml` | plik konfiguracji źródeł |

Ścieżki są względne do katalogu roboczego aplikacji: w kontenerze `/app`, więc plik planu musi leżeć w `data/`
(podmontowanym katalogu), np. `SPACEROWNIK_PLAN_FILE='data/raw/planOgolnyGminy.gml'` dla pliku
`data\raw\planOgolnyGminy.gml` w repozytorium. Ścieżka do pliku poza `data/` w kontenerze nie istnieje.
Apostrofy wokół wartości w `.env` są dopuszczalne.

- Dwa zasilenia naraz wyklucza stan przebiegu w aplikacji i blokada doradcza PostgreSQL
  (`pg_try_advisory_lock`), także między procesami.
- Każda warstwa jest zatwierdzana osobno; po błędzie w połowie baza ma już część danych, więc ponowne zasilenie
  się nie uruchomi – dokończ komendami `spacerownik-import load` i `plan`.
- W Linuksie pobieranie w kontenerze może nie mieć prawa zapisu do `./data` (patrz [Szybki przebieg](#1-szybki-przebieg));
  wtedy pobierz cache z komputera (`spacerownik-import download`), a zasilenie zaimportuje go bez sieci.

## 8. Konfiguracja źródeł

Źródła opisuje plik `sources.toml` (pola i walidacja: [Źródła danych](data-sources.md#8-plik-sourcestoml)).
Nowa warstwa albo usługa innego powiatu to wpis w tym pliku, bez zmian w kodzie, o ile tabela docelowa
(`target`) jest jedną z obsługiwanych: `dzialka`, `budynek`, `adres_punkt`, `miejscowosc`.
