# Architektura bazy danych

Baza Spacerownika to PostgreSQL 18 z rozszerzeniem PostGIS 3.7. Tabele danych są **zgodne ze schematem projektu
[GeoBench](https://github.com/olimo54323/GeoBench-Projekt)**: te same nazwy tabel i kolumn, typy, klucze i ograniczenia
SRID (migracje EF Core dla PostgreSQL wyeksportowane przez `dotnet ef migrations script`). Pominięto tabelę historii
migracji EF i tabele wyników scenariuszy GeoBench.

Schemat tworzy skrypt [`sql/schema.sql`](https://github.com/olimo54323/Spacerownik/blob/main/sql/schema.sql),
wykonywany przy pierwszym starcie kontenera bazy z pustym wolumenem.

## 1. Przegląd

| Grupa | Tabele | Schemat | Źródło |
|---|---|---|---|
| Ewidencja (EGiB) | `dzialka`, `budynek` | `public` | usługa WFS EGiB powiatu 2464 |
| Plan ogólny gminy | `akt_planowania`, `strefa_planistyczna`, `regulacja` | `public` | plik GML, schemat APP 2.0 |
| Adresy (EMUiA) | `adres_punkt`, `miejscowosc` | `spacerownik` | usługa WFS EMUiA gminy 2464011 |
| Profile stref planu | `strefa_profil` | `spacerownik` | plik GML planu (`profilPodstawowy`, `profilDodatkowy`) |
| Budynki 3D i wysokości | `budynek_lod1`, `budynek_wysokosc` | `spacerownik` | CityGML LoD1 GUGiK, przeliczenie z `budynek` |
| Słownik rodzajów budynków | `rodzaj_budynku` | `spacerownik` | Klasyfikacja Środków Trwałych (KŚT), lista w `sql/schema.sql` |
| Sieć drogowa (trasy samochodowe) | `droga_wezel`, `droga_krawedz`, `droga_zakaz` | `spacerownik` | OpenStreetMap przez Overpass API (ODbL) |

Tabele zgodne z GeoBench są zawsze w `public` (skrypt ustawia `SET search_path TO public`), a własne tabele
Spacerownika w osobnym schemacie `spacerownik`, więc baza pozostaje czytelna dla narzędzi GeoBench.

```mermaid
erDiagram
    akt_planowania ||--o{ strefa_planistyczna : "akt_planowania_oid (CASCADE)"
    akt_planowania ||--o{ regulacja : "akt_planowania_oid (CASCADE)"
    akt_planowania ||--o{ strefa_profil : "akt_planowania_oid (CASCADE)"

    dzialka {
        int oid PK
        string id_dzialki UK
        geometry geom
    }
    budynek {
        int oid PK
        string id_budynku UK
        geometry geom
    }
    akt_planowania {
        int oid PK
        string przestrzen_nazw UK
        string lokalny_id UK
        geometry zasieg
    }
    strefa_planistyczna {
        int oid PK
        int akt_planowania_oid FK
        string oznaczenie UK
        geometry geom
    }
    regulacja {
        int oid PK
        int akt_planowania_oid FK
        string oznaczenie UK
        geometry geom
    }
    adres_punkt {
        uuid id_iip PK
        string id_miejscowosci
        string numer_porzadkowy
        geometry geom
    }
    miejscowosc {
        string id_miejscowosci PK
        string nazwa_miejscowosci
        geometry geom
    }
    strefa_profil {
        int akt_planowania_oid PK
        string strefa_lokalny_id PK
        string rodzaj PK
        string kod PK
        string nazwa
    }
    budynek_lod1 {
        string id_lod1 PK
        decimal wysokosc_m
        geometry geom
    }
    budynek_wysokosc {
        string id_budynku PK
        decimal wysokosc_m
        string zrodlo
        string id_lod1
    }
    rodzaj_budynku {
        string kod PK
        string nazwa
        string nazwa_kst
    }
    droga_wezel {
        bigint id_wezla PK
        geometry geom
    }
    droga_krawedz {
        bigint id_drogi PK
        int czesc PK
        bigint wezel_od
        bigint wezel_do
        bool przod
        bool tyl
        int predkosc_kmh
        bool przejazd
        geometry geom
    }
    droga_zakaz {
        bigint id_relacji PK
        bigint droga_od PK
        bigint droga_do PK
        string rodzaj
        bigint via_wezel
        bigint_array via_drogi
    }
```

`adres_punkt` łączy się z `miejscowosc` przez `id_miejscowosci` (kod TERYT SIMC) bez klucza obcego, żeby warstwy
dało się importować w dowolnej kolejności, a z `budynek` przestrzennie: budynek, w którego obrysie leży punkt, a gdy
takiego nie ma – najbliższy budynek do 15 m (`NEAREST_BUILDING_M` w `spacerownik.queries.buildings`; tak samo
w wyszukiwaniu, przy starcie spaceru i na liście adresów budynku). `strefa_profil`
wskazuje strefę przez akt i jej `lokalny_id`. `budynek_wysokosc` wskazuje budynek EGiB przez `id_budynku`, a bryłę
LoD1 przez `id_lod1`; obie bez kluczy obcych, bo importy zastępują swoje tabele w całości (`TRUNCATE`). Z tego samego
powodu `budynek.rodzaj` wskazuje `rodzaj_budynku.kod` bez klucza obcego. Tabele sieci drogowej łączą się
identyfikatorami OSM bez kluczy obcych: `droga_krawedz.wezel_od` i `wezel_do` wskazują `droga_wezel.id_wezla`,
a `droga_zakaz.droga_od`, `droga_do` i `via_drogi` – `droga_krawedz.id_drogi` (zakaz może wskazywać drogę spoza
sieci, np. prywatną; wyszukiwanie tras go wtedy pomija).

## 2. Geometria

- Typ kolumn: `geometry(MultiPolygon,2180)` – PL-1992 (EPSG:2180), kolejność współrzędnych (wschód, północ);
  w tabelach adresów `geometry(Point,2180)`, w sieci drogowej `geometry(Point,2180)` (węzły)
  i `geometry(LineString,2180)` (krawędzie).
- Typ kolumny z SRID 2180 odrzuca geometrię w innym układzie. Tabele zgodne z GeoBench i tabele adresów mają
  dodatkowo ograniczenie `CHECK (ST_SRID(...) = 2180)`; tabele LoD1 i sieci drogowej – tylko typ kolumny.
- Importery przeliczają dane do EPSG:2180 i zapisują wyłącznie poprawne geometrie (`ST_IsValid`); warstwy
  powierzchniowe zawsze jako `MultiPolygon` – pojedynczy poligon jest opakowywany w kolekcję. Patrz
  [Źródła danych](data-sources.md).
  Obiekt EGiB, którego geometrii nie da się naprawić, jest zapisywany z `geom = NULL` (z ostrzeżeniem w raporcie).
- Indeksy przestrzenne GiST tworzą importery po zapisie danych (jak w GeoBench), nie skrypt schematu – indeks
  budowany raz na pełnych danych jest szybszy i lepiej zbalansowany niż aktualizowany przy każdym wierszu.

## 3. Tabele

### `dzialka` – działki ewidencyjne

| Kolumna | Typ | Uwagi |
|---|---|---|
| `oid` | `integer` identity | klucz techniczny, numerowany od nowa przy imporcie |
| `id_dzialki` | `varchar(250)` not null | identyfikator działki, np. `246401_1.0095.58/4`; unikalny |
| `numer_dzialki` | `varchar(200)` | |
| `numer_obrebu`, `nazwa_obrebu` | `varchar(200)` | |
| `numer_jednostki` | `varchar(50)` | |
| `nazwa_gminy` | `varchar(50)` | |
| `pole_ewidencyjne` | `numeric(12,4)` | w hektarach; usługa 2464 go nie podaje (zawsze `NULL`) |
| `klasouzytki_egib` | `varchar(250)` | usługa 2464 go nie podaje |
| `grupa_rejestrowa` | `varchar(50)` | usługa 2464 go nie podaje |
| `data` | `timestamp` | data z usługi |
| `geom` | `geometry(MultiPolygon,2180)` | |

### `budynek` – budynki

| Kolumna | Typ | Uwagi |
|---|---|---|
| `oid` | `integer` identity | klucz techniczny |
| `id_budynku` | `varchar(200)` not null | unikalny |
| `rodzaj` | `varchar(64)` | kod rodzaju budynku z EGiB według KŚT (nazwa w `spacerownik.rodzaj_budynku`) |
| `kondygnacje_nadziemne`, `kondygnacje_podziemne` | `integer` | usługa 2464 ich nie podaje |
| `data` | `timestamp` | |
| `geom` | `geometry(MultiPolygon,2180)` | obrys budynku |

### `akt_planowania` – akt planowania (plan ogólny)

| Kolumna | Typ | Uwagi |
|---|---|---|
| `oid` | `integer` identity | klucz techniczny |
| `przestrzen_nazw`, `lokalny_id` | `varchar(255)` not null | identyfikator IIP; para unikalna |
| `tytul` | `varchar(1000)` not null | |
| `tytul_alternatywny` | `varchar(1000)` | |
| `status` | `varchar(100)` | |
| `obowiazuje_od` | `date` | |
| `dane_badawcze` | `boolean` not null | `true` dla planu nieobowiązującego |
| `zasieg` | `geometry(MultiPolygon,2180)` | |

### `strefa_planistyczna` – strefy planu ogólnego

Strefy jednego aktu pokrywają gminę rozłącznie.

| Kolumna | Typ | Uwagi |
|---|---|---|
| `oid` | `integer` identity | klucz techniczny |
| `akt_planowania_oid` | `integer` not null | klucz obcy do `akt_planowania`, `ON DELETE CASCADE` |
| `oznaczenie` | `varchar(100)` not null | unikalne w obrębie aktu |
| `lokalny_id` | `varchar(255)` not null | |
| `symbol`, `nazwa` | `varchar(10)`, `varchar(100)` not null | rodzaj strefy (13 rodzajów) |
| `nazwa_alternatywna` | `varchar(1000)` | |
| `maks_nadziemna_intensywnosc_zabudowy` | `numeric(8,2)` | |
| `maks_udzial_powierzchni_zabudowy` | `numeric(5,2)` | % |
| `maks_wysokosc_zabudowy` | `numeric(8,2)` | m; podstawa bryły dopuszczalnej zabudowy |
| `min_udzial_powierzchni_biologicznie_czynnej` | `numeric(5,2)` | % |
| `status`, `charakter_ustalenia` | `varchar(100)` | |
| `obowiazuje_od` | `date` | |
| `poczatek_wersji_obiektu` | `timestamptz` | |
| `geom` | `geometry(MultiPolygon,2180)` | |

### `regulacja` – regulacje planu ogólnego (OUZ, OZS)

Nakładki, które mogą obejmować fragmenty wielu stref.

| Kolumna | Typ | Uwagi |
|---|---|---|
| `oid` | `integer` identity | klucz techniczny |
| `akt_planowania_oid` | `integer` not null | klucz obcy do `akt_planowania`, `ON DELETE CASCADE` |
| `rodzaj` | `varchar(100)` not null | obszar uzupełnienia zabudowy, obszar zabudowy śródmiejskiej |
| `oznaczenie` | `varchar(100)` not null | unikalne w obrębie aktu |
| `lokalny_id` | `varchar(255)` not null | |
| `symbol` | `varchar(10)` not null | |
| `nazwa` | `varchar(1000)` | |
| `status`, `charakter_ustalenia` | `varchar(100)` | |
| `obowiazuje_od` | `date` | |
| `poczatek_wersji_obiektu` | `timestamptz` | |
| `geom` | `geometry(MultiPolygon,2180)` | |

### `spacerownik.adres_punkt` – punkty adresowe (EMUiA)

| Kolumna | Typ | Uwagi |
|---|---|---|
| `id_iip` | `uuid` | klucz główny; identyfikator punktu w EMUiA |
| `id_gminy` | `varchar(7)` | kod TERYT gminy |
| `id_miejscowosci` | `varchar(7)` | kod TERYT SIMC; nazwa w `spacerownik.miejscowosc` |
| `id_ulicy` | `varchar(5)` | kod TERYT ULIC; `NULL` dla adresów bez ulicy |
| `nazwa_ulicy` | `text` | |
| `numer_porzadkowy` | `varchar(50)` not null | tekst, bo bywa `53/55` albo `12A` |
| `kod_pocztowy` | `varchar(20)` | |
| `data` | `date` | |
| `aktualnosc` | `timestamp` | |
| `pobrano` | `timestamptz` not null | czas pobrania danych z usługi (z manifestu cache), nie importu |
| `geom` | `geometry(Point,2180)` not null | |

### `spacerownik.miejscowosc` – miejscowości (EMUiA)

| Kolumna | Typ | Uwagi |
|---|---|---|
| `id_miejscowosci` | `varchar(7)` | klucz główny; kod TERYT SIMC |
| `nazwa_miejscowosci` | `varchar(100)` | poprawna nazwa (w punktach adresowych jest literówka) |
| `id_gminy` | `varchar(7)` | |
| `aktualnosc` | `timestamp` | |
| `pobrano` | `timestamptz` not null | |
| `geom` | `geometry(Point,2180)` | |

### `spacerownik.strefa_profil` – profile funkcjonalne stref

Profile podstawowe i dodatkowe stref z pliku planu (pola powtarzalne `profilPodstawowy`, `profilDodatkowy`
z odnośnikiem do ontologii KPT). GeoBench ich nie zapisuje, dlatego tabela jest w schemacie `spacerownik`.

| Kolumna | Typ | Uwagi |
|---|---|---|
| `akt_planowania_oid` | `integer` not null | klucz obcy do `akt_planowania`, `ON DELETE CASCADE` |
| `strefa_lokalny_id` | `varchar(255)` not null | `lokalny_id` strefy (`oid` strefy powstaje dopiero przy `COPY`) |
| `rodzaj` | `varchar(20)` not null | `podstawowy` albo `dodatkowy` (CHECK) |
| `kod` | `varchar(50)` not null | kod profilu z odnośnika po `#`, np. `KPT-MPZP-U` |
| `nazwa` | `varchar(200)` | nazwa z `xlink:title`, np. „teren zabudowy usługowej” |

Klucz główny: (`akt_planowania_oid`, `strefa_lokalny_id`, `rodzaj`, `kod`).

### `spacerownik.budynek_lod1` – budynki z modeli 3D LoD1 (CityGML GUGiK)

Obiekty BDOT10k z paczki LoD1 powiatu: obrys z rzutu bryły (z dziedzińcami) i wysokość nad terenem. Nie mają
identyfikatora EGiB; z tabelą `budynek` łączy je dopasowanie obrysów ([Źródła danych](data-sources.md#6-modele-3d-budynkow-gugik)).

| Kolumna | Typ | Uwagi |
|---|---|---|
| `id_lod1` | `varchar(100)` not null | `gml:id` budynku, klucz główny |
| `building_id` | `varchar(36)` | atrybut `buildingId` |
| `przestrzen_nazw` | `varchar(100)` | atrybut `przestNazw` |
| `wersja_id` | `timestamp` | atrybut `wersjaId` |
| `zrodlo_dach` | `varchar(20)` | atrybut `zrodloDach` |
| `rok` | `smallint` | atrybut `aktZrodla` |
| `wysokosc_m` | `numeric(6,2)` not null | `measuredHeight` albo różnica Z bryły; CHECK `> 0` |
| `geom` | `geometry(MultiPolygon,2180)` | obrys (suma rzutów niepionowych powierzchni bryły) |

### `spacerownik.budynek_wysokosc` – wysokości budynków EGiB

Jeden wiersz na budynek z `budynek`: wysokość do widoku 3D i jej źródło. Tabela jest przeliczana od nowa
(`spacerownik.db.heights`) po imporcie budynków WFS, po imporcie LoD1, komendą `spacerownik-import heights`
i w inicjalnym zasileniu.

| Kolumna | Typ | Uwagi |
|---|---|---|
| `id_budynku` | `varchar(200)` not null | identyfikator EGiB, klucz główny |
| `wysokosc_m` | `numeric(6,2)` not null | CHECK `> 0` |
| `zrodlo` | `varchar(20)` not null | `lod1` (dopasowana bryła) albo `domyslna` (mediana dopasowanych tego rodzaju, bez nich – wszystkich dopasowanych, bez żadnej bryły – 3 m); CHECK |
| `id_lod1` | `varchar(100)` | dopasowana bryła; pusta dla wysokości domyślnej |
| `pokrycie` | `numeric(5,4)` | udział części wspólnej w polu budynku (0–1); pusty dla wysokości domyślnej |

### `spacerownik.rodzaj_budynku` – słownik rodzajów budynków (KŚT)

Nazwy kodów `budynek.rodzaj` z usługi WFS EGiB według Klasyfikacji Środków Trwałych: panel budynku pokazuje
„mieszkalny (m)”, a wyszukiwanie szczegółowe ma listę rodzajów. Zawartość wstawia `sql/schema.sql`; kod spoza
słownika aplikacja pokazuje sam.

| Kolumna | Typ | Uwagi |
|---|---|---|
| `kod` | `varchar(10)` not null | kod z EGiB, klucz główny |
| `nazwa` | `varchar(100)` not null | nazwa do wyświetlenia, np. `mieszkalny` |
| `nazwa_kst` | `varchar(100)` not null | nazwa wartości w modelu EGiB, np. `produkcyjnyUslugowyIGospodarczy` |

| Kod | Nazwa |
|---|---|
| `m` | mieszkalny |
| `g` | produkcyjny, usługowy i gospodarczy |
| `t` | transportu i łączności |
| `k` | oświaty, nauki i kultury oraz sportu |
| `z` | szpitala i inne budynki opieki zdrowotnej |
| `b` | biurowy |
| `h` | handlowo-usługowy |
| `p` | przemysłowy |
| `s` | zbiornik, silos i budynek magazynowy |
| `i` | budynek niemieszkalny |

### `spacerownik.droga_wezel` – węzły sieci drogowej (OSM)

Skrzyżowania i końce dróg: węzły OSM, w których droga styka się z inną drogą albo się kończy. Węzły pośrednie
(kształt drogi) są tylko w geometrii krawędzi.

| Kolumna | Typ | Uwagi |
|---|---|---|
| `id_wezla` | `bigint` not null | identyfikator węzła OSM, klucz główny |
| `geom` | `geometry(Point,2180)` not null | położenie węzła |

### `spacerownik.droga_krawedz` – krawędzie sieci drogowej (OSM)

Odcinki dróg OSM (`way` z `highway` dla samochodów) między węzłami sieci. Droga dzielona jest w każdym węźle
wspólnym z inną drogą, więc jedna droga OSM ma jedną albo kilka części.

| Kolumna | Typ | Uwagi |
|---|---|---|
| `id_drogi` | `bigint` not null | identyfikator drogi OSM; klucz główny razem z `czesc` |
| `czesc` | `smallint` not null | numer części drogi od 0, w kolejności węzłów |
| `wezel_od`, `wezel_do` | `bigint` not null | węzły na początku i końcu części (`droga_wezel.id_wezla`) |
| `klasa` | `varchar(30)` not null | wartość `highway`, np. `primary`, `residential`, `motorway_link` |
| `nazwa`, `numer` | `varchar(255)`, `varchar(100)` | `name` i `ref` (numer drogi, np. `DK1`) |
| `przod`, `tyl` | `boolean` not null | dozwolona jazda od `wezel_od` do `wezel_do` i odwrotnie; CHECK `przod OR tyl` |
| `predkosc_kmh` | `smallint` not null | dopuszczalna prędkość; CHECK `> 0` |
| `zrodlo_predkosci` | `varchar(10)` not null | `maxspeed` (znak), `typ` (np. `PL:urban`) albo `klasa` (domyślna dla klasy drogi); CHECK |
| `przejazd` | `boolean` not null | `false` – zakaz ruchu samochodów (`access`, `motor_vehicle`, `vehicle` = `no`, `private` …); droga zostaje w bazie, ale trasy jej nie używają |
| `dlugosc_m` | `numeric(9,2)` not null | długość części w EPSG:2180; CHECK `> 0` |
| `geom` | `geometry(LineString,2180)` not null | przebieg części drogi |

Kierunek, prędkość i przejazd wylicza import z tagów OSM ([Źródła danych](data-sources.md#9-openstreetmap-overpass)).

### `spacerownik.droga_zakaz` – zakazy i nakazy skrętu (OSM)

Relacje OSM `type=restriction` dla samochodów. Relacja z kilkoma drogami `from` albo `to` ma wiersz na każdą parę.

| Kolumna | Typ | Uwagi |
|---|---|---|
| `id_relacji` | `bigint` not null | identyfikator relacji OSM; klucz główny razem z `droga_od` i `droga_do` |
| `rodzaj` | `varchar(20)` not null | `no_*` (zakaz, np. `no_left_turn`) albo `only_*` (nakaz, np. `only_straight_on`); CHECK |
| `droga_od`, `droga_do` | `bigint` not null | drogi `from` i `to` (`droga_krawedz.id_drogi`) |
| `via_wezel` | `bigint` | węzeł `via` (skrzyżowanie) |
| `via_drogi` | `bigint[]` | drogi `via` (np. łącznik między jezdniami); CHECK: wypełnione dokładnie jedno z `via_wezel` i `via_drogi` |

### Uzupełnienie istniejącej bazy

Skrypt schematu działa tylko przy pustym wolumenie, więc tabele dodane później trzeba w istniejącej bazie założyć
ręcznie. Są na końcu `sql/schema.sql`: ostatnie 48 linii to tabele sieci drogowej, ostatnie 69 – także słownik
rodzajów budynków, a ostatnie 99 – także tabele LoD1 i wysokości (każdy fragment od komentarza nad tabelą).
W Windows PowerShell 5.1 najpierw ustaw kodowanie potoku na UTF-8 – domyślne zamienia polskie znaki z nazw
słownika na `?`. Użytkownika i bazę bierze `psql` ze zmiennych kontenera bazy:

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Get-Content sql/schema.sql -Tail 48 -Encoding UTF8 | docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

Polecenie dla tabeli, która już istnieje, kończy się błędem `already exists` i niczego nie zmienia.

## 4. Klucze i indeksy

| Indeks | Tabela | Kolumny |
|---|---|---|
| `ix_dzialka_id_dzialki` (unikalny) | `dzialka` | `id_dzialki` |
| `ix_budynek_id_budynku` (unikalny) | `budynek` | `id_budynku` |
| `ix_akt_planowania_przestrzen_nazw_lokalny_id` (unikalny) | `akt_planowania` | `przestrzen_nazw`, `lokalny_id` |
| `ix_strefa_planistyczna_akt_planowania_oid_oznaczenie` (unikalny) | `strefa_planistyczna` | `akt_planowania_oid`, `oznaczenie` |
| `ix_regulacja_akt_planowania_oid_oznaczenie` (unikalny) | `regulacja` | `akt_planowania_oid`, `oznaczenie` |
| `ix_adres_punkt_id_ulicy_numer_porzadkowy` | `spacerownik.adres_punkt` | `id_ulicy`, `numer_porzadkowy` |
| `ix_<tabela>_geom` (GiST, tworzy import) | `dzialka`, `budynek`, `strefa_planistyczna`, `regulacja`, `adres_punkt`, `miejscowosc`, `budynek_lod1` | `geom` |
| `ix_adres_punkt_adres_trgm` (GIN, `pg_trgm`) | `spacerownik.adres_punkt` | `f_unaccent(lower(ulica ' ' numer))` – wyszukiwanie adresu |
| `ix_dzialka_id_dzialki_prefix` (`varchar_pattern_ops`) | `dzialka` | `id_dzialki` – wyszukiwanie po początku identyfikatora |
| `ix_budynek_id_budynku_prefix` (`varchar_pattern_ops`) | `budynek` | `id_budynku` |
| `ix_dzialka_jednostka_obreb_numer` | `dzialka` | `numer_jednostki`, `numer_obrebu`, `numer_dzialki` |
| `pk_strefa_profil` (klucz główny) | `spacerownik.strefa_profil` | `akt_planowania_oid`, `strefa_lokalny_id`, `rodzaj`, `kod` |
| `ix_strefa_profil_kod` | `spacerownik.strefa_profil` | `rodzaj`, `kod` – wyszukiwanie stref po profilu |
| `pk_budynek_lod1`, `pk_budynek_wysokosc` (klucze główne) | `spacerownik.budynek_lod1`, `spacerownik.budynek_wysokosc` | `id_lod1`; `id_budynku` – złączenie wysokości z budynkiem w kafelkach i panelu |
| `pk_droga_wezel`, `pk_droga_krawedz`, `pk_droga_zakaz` (klucze główne) | tabele sieci drogowej | `id_wezla`; `id_drogi`, `czesc`; `id_relacji`, `droga_od`, `droga_do` |
| `ix_droga_krawedz_wezel_od`, `ix_droga_krawedz_wezel_do` | `spacerownik.droga_krawedz` | `wezel_od`; `wezel_do` – krawędzie przy węźle |
| `ix_droga_wezel_geom`, `ix_droga_krawedz_geom` (GiST, tworzy import) | tabele sieci drogowej | `geom` |

Wyszukiwanie bez względu na wielkość liter i polskie znaki używa rozszerzeń `pg_trgm` i `unaccent`. `unaccent` jest
`STABLE`, więc nie nadaje się do indeksu; funkcja `spacerownik.f_unaccent(text)` ze słownikiem wskazanym wprost jest
`IMMUTABLE` i to ją stosują indeks i zapytania. Indeksy z `varchar_pattern_ops` obsługują `LIKE 'początek%'` także
przy kolacji innej niż `C`.

`oid` jest kluczem technicznym zmieniającym się przy ponownym imporcie, dlatego API i powiązania między źródłami
używają identyfikatorów biznesowych.

## 5. Przykładowe zapytania

Działka zawierająca punkt (współrzędne w EPSG:2180):

```sql
SELECT id_dzialki, numer_dzialki, nazwa_obrebu, ST_Area(geom) AS pole_m2
FROM public.dzialka
WHERE ST_Contains(geom, ST_SetSRID(ST_MakePoint(508000, 327000), 2180));
```

Strefy planu ogólnego przecinające działkę z polem części wspólnej:

```sql
SELECT s.oznaczenie, s.symbol, s.maks_wysokosc_zabudowy,
       ST_Area(ST_Intersection(s.geom, d.geom)) AS pole_m2
FROM public.dzialka d
JOIN public.strefa_planistyczna s ON ST_Intersects(s.geom, d.geom)
WHERE d.id_dzialki = '246401_1.0095.58/4';
```

Strefy z danym profilem podstawowym i maksymalną wysokością zabudowy od 12 do 25 m:

```sql
SELECT s.oznaczenie, s.symbol, s.maks_wysokosc_zabudowy
FROM public.strefa_planistyczna s
WHERE s.maks_wysokosc_zabudowy BETWEEN 12 AND 25
  AND EXISTS (
      SELECT 1 FROM spacerownik.strefa_profil p
      WHERE p.akt_planowania_oid = s.akt_planowania_oid AND p.strefa_lokalny_id = s.lokalny_id
        AND p.rodzaj = 'podstawowy' AND p.kod = 'KPT-MPZP-U'
  );
```

Budynek pod adresem z nazwą miejscowości – jak w aplikacji: budynek zawierający punkt adresowy, a gdy takiego nie
ma, najbliższy do 15 m:

```sql
SELECT m.nazwa_miejscowosci, a.nazwa_ulicy, a.numer_porzadkowy, b.id_budynku
FROM spacerownik.adres_punkt a
LEFT JOIN spacerownik.miejscowosc m USING (id_miejscowosci)
LEFT JOIN LATERAL (
    SELECT id_budynku FROM public.budynek
    WHERE ST_DWithin(geom, a.geom, 15)
    ORDER BY ST_Distance(geom, a.geom), id_budynku
    LIMIT 1
) b ON true
WHERE a.nazwa_ulicy ILIKE '%Maryi Panny%' AND a.numer_porzadkowy = '1';
```

Liczba budynków według źródła wysokości i wysokości domyślne według rodzaju:

```sql
SELECT zrodlo, count(*), round(avg(wysokosc_m), 2) AS srednia_m
FROM spacerownik.budynek_wysokosc
GROUP BY zrodlo;

SELECT b.rodzaj, count(*) AS budynki, min(w.wysokosc_m) AS wysokosc_m
FROM spacerownik.budynek_wysokosc w
JOIN public.budynek b USING (id_budynku)
WHERE w.zrodlo = 'domyslna'
GROUP BY b.rodzaj
ORDER BY budynki DESC;
```

Budynki wyższe niż maksymalna wysokość zabudowy strefy (ta sama reguła co warstwa przekroczeń wysokości: strefa
w punkcie wewnętrznym budynku, przy granicy stref niższy limit, porównanie po zaokrągleniu do 0,01 m):

```sql
SELECT b.id_budynku, w.wysokosc_m, w.zrodlo, s.oznaczenie, s.maks_wysokosc_zabudowy
FROM public.budynek b
JOIN spacerownik.budynek_wysokosc w USING (id_budynku)
CROSS JOIN LATERAL (
    SELECT z.oznaczenie, z.maks_wysokosc_zabudowy
    FROM public.strefa_planistyczna z
    WHERE ST_Intersects(z.geom, ST_PointOnSurface(b.geom))
    ORDER BY z.maks_wysokosc_zabudowy NULLS LAST, z.oznaczenie
    LIMIT 1
) s
WHERE round(w.wysokosc_m, 2) > round(s.maks_wysokosc_zabudowy, 2)
ORDER BY w.wysokosc_m - s.maks_wysokosc_zabudowy DESC;
```

Sieć drogowa: długość dróg według klasy, z udziałem jednokierunkowych i zamkniętych dla samochodów:

```sql
SELECT klasa, round(sum(dlugosc_m) / 1000, 1) AS km,
       count(*) FILTER (WHERE NOT (przod AND tyl)) AS jednokierunkowe,
       count(*) FILTER (WHERE NOT przejazd) AS bez_przejazdu
FROM spacerownik.droga_krawedz
GROUP BY klasa
ORDER BY km DESC;
```

Zakazy skrętu na skrzyżowaniu najbliższym punktowi (EPSG:2180), z nazwami dróg:

```sql
WITH w AS (
    SELECT id_wezla FROM spacerownik.droga_wezel
    ORDER BY geom <-> ST_SetSRID(ST_MakePoint(508000, 327000), 2180)
    LIMIT 1
)
SELECT z.id_relacji, z.rodzaj,
       (SELECT nazwa FROM spacerownik.droga_krawedz WHERE id_drogi = z.droga_od LIMIT 1) AS z_drogi,
       (SELECT nazwa FROM spacerownik.droga_krawedz WHERE id_drogi = z.droga_do LIMIT 1) AS na_droge
FROM spacerownik.droga_zakaz z
JOIN w ON z.via_wezel = w.id_wezla;
```

## 6. Zapis importu

Importer (`spacerownik.db.bulk`) zapisuje wiersze przez `COPY`, strumieniowo z mapperów, z geometrią jako EWKB
z SRID 2180. Cykl warstwy WFS, w jednej transakcji (jak w GeoBench):

1. usunięcie indeksu GiST `ix_<tabela>_geom`,
2. `TRUNCATE … RESTART IDENTITY` (klucze `oid` numerowane od nowa),
3. `COPY` wszystkich wierszy,
4. `CREATE INDEX … USING GIST` i `ANALYZE`.

Błąd w trakcie wycofuje całość, więc tabela ma albo poprzednie, albo nowe dane. Plan ogólny usuwa ten sam akt
(strefy, regulacje i profile stref znikają kaskadą), wstawia nowy i dopisuje jego strefy i regulacje z odbudową
indeksów oraz profile stref; inne akty zostają. Komendy importu: [Import danych](import.md).

Import LoD1 zastępuje `spacerownik.budynek_lod1` tym samym cyklem co warstwa WFS. Wysokości
(`spacerownik.budynek_wysokosc`) są przeliczane w osobnej transakcji: `TRUNCATE`, wstawienie dopasowań do brył,
wstawienie wysokości domyślnych dla pozostałych budynków i `ANALYZE`. Przeliczenie działa po każdym imporcie
budynków WFS i LoD1, więc wysokości nie rozjeżdżają się z obrysami.

Import dróg OSM (`spacerownik.db.bulk.replace_road_network`) zastępuje wszystkie trzy tabele sieci drogowej
w jednej transakcji: `TRUNCATE` węzłów, krawędzi i zakazów, `COPY` każdej tabeli, indeksy GiST geometrii węzłów
i krawędzi oraz `ANALYZE`. Sieć w bazie jest więc zawsze spójna – węzły, krawędzie i zakazy z jednego pliku.
Aplikacja trzyma graf tras w pamięci i porównuje przy każdym wyznaczaniu trasy sygnaturę sieci (liczbę krawędzi,
sumę ich identyfikatorów i liczbę zakazów); po imporcie wczytuje graf od nowa.

Bazę bez wierszy w `dzialka`, `budynek`, `spacerownik.adres_punkt` i `akt_planowania` uznaje się za pustą: tylko
taką może zasilić sama aplikacja ([inicjalne zasilenie](import.md#7-inicjalne-zasilenie-z-aplikacji)).
