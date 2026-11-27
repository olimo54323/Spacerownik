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
| Własne tabele Spacerownika | (wysokości budynków, dane OSM – w przygotowaniu) | `spacerownik` | CityGML GUGiK, OSM |

Tabele zgodne z GeoBench są zawsze w `public` (skrypt ustawia `SET search_path TO public`), a własne tabele
Spacerownika w osobnym schemacie `spacerownik`, więc baza pozostaje czytelna dla narzędzi GeoBench.

```mermaid
erDiagram
    akt_planowania ||--o{ strefa_planistyczna : "akt_planowania_oid (CASCADE)"
    akt_planowania ||--o{ regulacja : "akt_planowania_oid (CASCADE)"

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
```

## 2. Geometria

- Typ kolumn: `geometry(MultiPolygon,2180)` – PL-1992 (EPSG:2180), kolejność współrzędnych (wschód, północ).
- Każda kolumna geometrii ma ograniczenie `CHECK (ST_SRID(...) = 2180)`.
- Importery przeliczają dane do EPSG:2180 i zapisują wyłącznie poprawne geometrie (`ST_IsValid`), zawsze jako
  `MultiPolygon`; pojedynczy poligon jest opakowywany w kolekcję. Patrz [Źródła danych](data-sources.md).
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
| `rodzaj` | `varchar(64)` | kod rodzaju budynku z EGiB |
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

## 4. Klucze i indeksy

| Indeks | Tabela | Kolumny |
|---|---|---|
| `ix_dzialka_id_dzialki` (unikalny) | `dzialka` | `id_dzialki` |
| `ix_budynek_id_budynku` (unikalny) | `budynek` | `id_budynku` |
| `ix_akt_planowania_przestrzen_nazw_lokalny_id` (unikalny) | `akt_planowania` | `przestrzen_nazw`, `lokalny_id` |
| `ix_strefa_planistyczna_akt_planowania_oid_oznaczenie` (unikalny) | `strefa_planistyczna` | `akt_planowania_oid`, `oznaczenie` |
| `ix_regulacja_akt_planowania_oid_oznaczenie` (unikalny) | `regulacja` | `akt_planowania_oid`, `oznaczenie` |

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
