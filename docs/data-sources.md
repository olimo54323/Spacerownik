# Źródła danych

Spacerownik łączy cztery publiczne źródła danych o Częstochowie (powiat 2464) i sprowadza je do wspólnego układu
bazy: EPSG:2180 (PL-1992), kolejność (wschód, północ); powierzchnie jako `MultiPolygon`, adresy jako `Point`.
Pobieranie i import opisuje [Import danych](import.md).

| Źródło | Format | Układ w pliku | Kolejność osi w pliku | Tabele |
|---|---|---|---|---|
| WFS EGiB powiatu 2464 | WFS 2.0.0, GML 3.2 | `urn:ogc:def:crs:EPSG::2180` | (północ, wschód) | `dzialka`, `budynek` |
| WFS EMUiA gminy 2464011 | WFS 2.0.0, GML 3.2 | `urn:ogc:def:crs:EPSG::2180` (żądany; domyślnie 2177) | (północ, wschód) | `spacerownik.adres_punkt`, `spacerownik.miejscowosc` |
| Plan ogólny gminy | GML 3.2, schemat APP 2.0 | `http://www.opengis.net/def/crs/EPSG/0/2177` (PL-2000 strefa 6) | (północ, wschód) | `akt_planowania`, `strefa_planistyczna`, `regulacja` |
| Modele 3D budynków GUGiK (LoD1 2024, LoD2 2017) | CityGML 2.0 (GML 3.1) | `urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651` (układ złożony: PL-1992 + wysokości PL-EVRF2007-NH) | **(wschód, północ, Z) mimo zapisu URN** | `spacerownik.budynek_lod1` (LoD1), `spacerownik.budynek_wysokosc` (wysokości budynków EGiB) |

## 1. Kolejność osi deklarowana dla każdego źródła

Według konwencji OGC zapis URN (`urn:ogc:def:crs:EPSG::2180`) i URL (`http://www.opengis.net/def/crs/EPSG/0/...`)
oznacza kolejność osi z definicji EPSG, dla układów polskich (północ, wschód). Dane tę regułę łamią: WFS EGiB i plan
ogólny ją spełniają, ale CityGML GUGiK z zapisem URN podaje (wschód, północ). Reguła „URN = kolejność EPSG” dałaby
więc zamienione osie dla budynków 3D.

Dlatego **kolejności osi nie wyprowadza się z `srsName`**. Każde źródło deklaruje ją jawnie (`AxisOrder.NORTH_EAST`
lub `AxisOrder.EAST_NORTH`), a deklaracja jest sprawdzana testem na próbce: współrzędne po przeliczeniu muszą leżeć
w zasięgu Częstochowy w EPSG:2180 (wschód 500–516,5 tys., północ 318–335,5 tys.).

Kod EPSG odczytywany z `srsName` (moduł `spacerownik.importers.crs`):

| Zapis | Przykład | Kod |
|---|---|---|
| URN | `urn:ogc:def:crs:EPSG::2180`, `urn:ogc:def:crs:EPSG:6.9:2180` | 2180 |
| URL | `http://www.opengis.net/def/crs/EPSG/0/2177` | 2177 |
| skrót | `EPSG:2180` | 2180 |
| dawny URL | `http://www.opengis.net/gml/srs/epsg.xml#2180` | 2180 |
| URN złożony | `urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651` | 2180 (część pozioma) |

Przeliczenie wykonuje pyproj (`Transformer` z `always_xy=True`, czyli wejście i wyjście zawsze w kolejności
(wschód, północ)); obiekt przeliczenia jest zapamiętywany dla każdego układu źródłowego.

## 2. Droga geometrii ze źródła do bazy

1. **Odczyt obiektów** (`gml_features.read_features`): strumieniowo przez `lxml.iterparse`, z czyszczeniem
   przetworzonych elementów, więc pamięć nie rośnie z rozmiarem pliku. Rozpoznawane kolekcje: `wfs:member`,
   `gml:featureMember`, `gml:featureMembers`. Bez rozwijania encji i bez dostępu do sieci (ochrona przed XXE).
   Wartości atrybutów są czytane także z elementów z atrybutami (np. `uom="m"`), a odnośniki `xlink:href`
   i `xlink:title` zachowywane.
2. **Parser geometrii** (`gml_geometry.parse_surface`): Polygon, Surface z PolygonPatch, MultiSurface,
   CompositeSurface, MultiPolygon (GML 2), pierścienie LinearRing i Ring z segmentami LineStringSegment, Arc,
   ArcString i Circle. Łuki są zamieniane na odcinki tak, by odchyłka od łuku nie przekraczała **5 mm**.
   Błąd geometrii jednego obiektu jest zapisywany przy obiekcie, a odczyt pliku trwa dalej.
3. **Przeliczenie** do EPSG:2180 z zadeklarowaną kolejnością osi.
4. **Normalizacja** (`geometry.normalize`): wynik zawsze `MultiPolygon` poprawny według OGC.

    | Status | Kiedy |
    |---|---|
    | `VALID` | geometria poprawna od razu |
    | `REPAIRED` | naprawiona przez `make_valid` (z zapisanym powodem z `is_valid_reason`) |
    | `REJECTED` | brak lub pusta geometria, brak części powierzchniowej po naprawie, brak lub nierozpoznany `srsName`, błąd przeliczenia |

## 3. WFS EGiB powiatu 2464

- Usługa: `https://geoportal.czestochowa.pl/wfs2464_egib/service.svc/get` (WFS 2.0.0), typy `gmgml:dzialki`
  i `gmgml:budynki`. Stronicowanie przez `STARTINDEX` i `COUNT` z sortowaniem po identyfikatorze.
- Skala: ok. 83,6 tys. działek i 62,2 tys. budynków; geometrie bez łuków.
- Usługa nie podaje pola ewidencyjnego, klasoużytków, grupy rejestrowej ani liczby kondygnacji: pole działki
  liczymy z geometrii (pole geometryczne, nie ewidencyjne), a wysokość budynku bierzemy z modeli 3D.
- Dane zawierają tylko geometrię i atrybuty ewidencyjne, bez danych właścicieli.
- Geometria odrzucona przy normalizacji nie usuwa obiektu: działka lub budynek jest zapisywany z `geom = NULL`
  i ostrzeżeniem w raporcie importu.

## 4. WFS EMUiA gminy 2464011

Ewidencja miejscowości, ulic i adresów; w Spacerowniku podstawa wyszukiwania budynku po adresie.

- Usługa: `https://geoportal.czestochowa.pl/wfs2464011_emuia/Service.svc/get` (WFS 2.0.0), z prefiksem `gmgml`
  deklarowanym w parametrze `NAMESPACES`.
- Warstwy: `gmgml:punkty_adresowe` (ok. 31,4 tys. punktów, sortowanie po `ID_IIP`) i `gmgml:miejscowosci`
  (1 obiekt, sortowanie po `ID_MIEJSCOWOSCI`). Ulic i placów nie importujemy: nazwa ulicy jest w punkcie adresowym.
- Domyślny układ usługi to EPSG:2177; żądamy EPSG:2180 (`SRSNAME`), jak dla EGiB. Kolejność osi w GML to
  (północ, wschód), np. `gml:pos` „324683.46 507749.86”.
- Geometria punktu to `gml:Point` albo `gml:MultiPoint` z dokładnie jednym punktem.
- Punkt bez numeru porządkowego albo bez położenia jest odrzucany; identyfikator `ID_IIP` (UUID) zapisany innymi
  literami jest tym samym punktem (duplikat).
- W punktach adresowych nazwa miejscowości ma literówkę („Cęstochowa”), dlatego nazwę bierzemy z tabeli
  `spacerownik.miejscowosc` przez kod TERYT SIMC (`id_miejscowosci`).
- 98% punktów leży wewnątrz obrysu budynku EGiB (import z 2026-11-27); budynek dla pozostałych trzeba szukać
  w otoczeniu punktu.

## 5. Plan ogólny gminy

- Plik GML w schemacie APP 2.0 (`AktPlanowaniaPrzestrzennego`, `StrefaPlanistyczna`, `ObszarUzupelnieniaZabudowy`,
  `ObszarZabudowySrodmiejskiej`); ok. 2 tys. stref w 13 rodzajach i 457 regulacji. Plik zaczyna się od BOM UTF-8.
- Układ PL-2000 strefa 6 (EPSG:2177) przeliczany do EPSG:2180.
- Maksymalna wysokość zabudowy jest podana dla ok. 82% stref – podstawa bryły dopuszczalnej zabudowy.
- Plan ogólny Częstochowy jest **nieobowiązujący**: w bazie oznaczony `dane_badawcze = true` i traktowany wyłącznie
  jako dane badawcze. Import: `spacerownik-import plan <plik> --dane-badawcze`.
- Plik zawiera dokładnie jeden akt; strefy i regulacje muszą do niego należeć (pole `plan`), a ich oznaczenia są
  unikalne w obrębie aktu. Rodzaj strefy jest zapisywany jak w GeoBench (`StrefaUslugowa`), rodzaj regulacji jako
  nazwa typu (`ObszarUzupelnieniaZabudowy`). Dokumenty formalne są pomijane.

## 6. Modele 3D budynków GUGiK

- Paczki powiatowe z `opendata.geoportal.gov.pl`; wzorzec adresu LoD1:
  `https://opendata.geoportal.gov.pl/InneDane/Budynki3D/LOD1/<rok>/<województwo>/<teryt>.zip`.
- LoD1 2024 dla powiatu 2464: ok. 48,3 tys. budynków, każdy z atrybutem `measuredHeight` (wysokość względna w m).
  LoD2 2017: ok. 43,8 tys. budynków z połaciami dachów.
- Współrzędne Z są wysokościami bezwzględnymi (m n.p.m.); na mapie używamy wysokości względnej
  (`measuredHeight` albo różnicy Z dachu i podstawy).
- Dane udostępniane bezpłatnie do dowolnego wykorzystania.

Spacerownik importuje LoD1 (LoD2 jest opcją na później). Paczkę 2464.zip (ok. 14 MB, 44 arkusze 1:10 000) pobiera
`spacerownik-import citygml-download` do `data/citygml/`; katalog nie trafia do repozytorium.

**Struktura pliku.** Budynki leżą w elementach `cityObjectMember` (CityGML 2.0), atrybuty GUGiK są atrybutami
ogólnymi `gen:stringAttribute name="…"` z wartością w `gen:value`, a bryła to `bldg:lod1Solid` → `gml:Solid` →
`exterior` → `CompositeSurface` ze ścian i poziomych powierzchni dachu i podstawy. Wszystkie budynki LoD1 mają
`roofType` 1000 (dach płaski); część ma dziedzińce (otwory w podstawie).

**Obrys i wysokość.** Obrys bryły to suma rzutów jej niepionowych powierzchni (ściany dają rzut o zerowym polu
i są pomijane), więc zachowuje dziedzińce. Wysokość to `measuredHeight`, a bez niego różnica największej
i najmniejszej współrzędnej Z bryły. Budynek bez identyfikatora `gml:id`, bez wysokości albo z wysokością ≤ 0 jest
odrzucany z wpisem w raporcie.

**Dopasowanie do budynków EGiB.** Budynki LoD1 (BDOT10k) nie mają identyfikatora EGiB, więc łączy je przecięcie
obrysów. Budynek EGiB dostaje wysokość bryły o największym polu wspólnym, jeśli część wspólna to co najmniej połowa
pola budynku albo połowa pola bryły; drugi warunek obejmuje bryłę złożoną z kilku budynków EGiB (np. z przybudówką).
Budynek bez dopasowania dostaje wysokość domyślną: medianę wysokości dopasowanych budynków tego samego rodzaju
(kod KŚT), a bez nich – medianę wszystkich dopasowanych; bez żadnej bryły w bazie – 3 m. Wynik trafia do
`spacerownik.budynek_wysokosc` z kolumną `zrodlo` (`lod1` albo `domyslna`), którą pokazuje panel budynku i kolor
bryły w widoku 3D.

**Wyniki dla Częstochowy (2026-11-28).**

| Wielkość | Wartość |
|---|---|
| bryły LoD1 zapisane | 48 301 (import 41,5 s) |
| budynki EGiB z wysokością z LoD1 | 49 060 |
| budynki EGiB z wysokością domyślną | 13 180 (przeliczenie 6,8 s) |
| dopasowania z pokryciem ≥ 0,9 | 96% (poniżej 0,5 tylko 35) |
| największa wysokość LoD1 | 59,1 m |

Wysokości domyślne według rodzaju: `i` 3,73 m, `t` 3,13 m, `m` 6,85 m (1 159 budynków), `g` 4,46 m, `p` 5,45 m,
`h` 4,93 m, `s` 5,00 m, `b` 7,65 m, `k` 8,73 m, `z` 8,10 m. Budynków mieszkalnych z wysokością szacowaną jest
ponad tysiąc, dlatego interfejs zawsze pokazuje źródło wysokości.

## 7. Dane testowe

Pliki w `tests/data/` są **syntetyczne**: mają strukturę, przestrzenie nazw, zapis układów i kolejność osi
prawdziwych źródeł, ale obiekty są wymyślone (obręb `9999`, przestrzeń nazw planu `PL.ZIPPZP.0000`), żeby testy nie
zależały od licencji ani dostępności publicznych usług.

| Plik | Odpowiada | Zawartość |
|---|---|---|
| `wfs_dzialki.gml` | odpowiedź WFS EGiB, typ `gmgml:dzialki` | działki z atrybutami, w tym z otworem |
| `wfs_budynki.gml` | odpowiedź WFS EGiB, typ `gmgml:budynki` | budynki, w tym `MultiSurface` |
| `plan_ogolny.gml` | plik planu ogólnego APP 2.0 (z BOM) | akt, strefy z parametrami (`uom`), regulacja OUZ |
| `wfs_punkty_adresowe.gml` | odpowiedź WFS EMUiA, typ `gmgml:punkty_adresowe` | 4 punkty: wewnątrz budynku 1, `MultiPoint`, bez numeru (odrzucany), duplikat identyfikatora małymi literami |
| `wfs_miejscowosci.gml` | odpowiedź WFS EMUiA, typ `gmgml:miejscowosci` | miejscowość |
| `citygml_lod1.gml` | arkusz LoD1 GUGiK (CityGML 2.0) | 4 bryły: A o obrysie budynku 1 (6,5 m), B zachodząca na część budynku 2 (3,2 m), C bez budynku EGiB (9,75 m), D z dziedzińcem i bez `measuredHeight` (12,4 m z Z) |

Test `tests/test_sample_sources.py` przeprowadza próbki przez cały łańcuch (odczyt, parser, przeliczenie,
normalizacja) i sprawdza, że geometrie trafiają w zasięg Częstochowy oraz że zapisują się w PostGIS.
`tests/test_load_db.py` importuje próbki do bazy, a test e2e `tests/e2e/test_import.py` robi to samo komendą
`spacerownik-import` w kontenerze aplikacji.

## 8. Plik sources.toml

Źródła importerów opisuje plik `sources.toml` w katalogu repozytorium (odpowiednik `sources.json` z GeoBench).
Jest sprawdzany przy wczytaniu: nieznany klucz (literówka), brak wymaganego pola, nierozpoznany układ albo
powtórzona nazwa źródła lub warstwy to błąd ze wskazaniem pliku i pola.

```toml
[[wfs]]
name = "powiat-2464"                # nazwa źródła i katalogu w cache (małe litery, cyfry, - i _)
title = "Powiat 2464 (m. Częstochowa), WFS EGiB"
url = "https://geoportal.czestochowa.pl/wfs2464_egib/service.svc/get"
version = "2.0.0"
srs_name = "urn:ogc:def:crs:EPSG::2180"
axis_order = "north_east"           # wymagane: north_east albo east_north
page_size = 5000                    # obiekty na stronę (domyślnie 1000)
max_parallel_requests = 2           # równoczesne żądania (domyślnie 2)
namespaces = "xmlns(gmgml,http://www.intergraph.com/geomedia/gml)"

[[wfs.layers]]
name = "dzialki"
type_name = "gmgml:dzialki"
target = "dzialka"                  # dzialka, budynek, adres_punkt albo miejscowosc
sort_by = "ID_DZIALKI"              # wymagane: stała kolejność stronicowania

[plan]
axis_order = "north_east"           # ścieżkę pliku planu podaje się przy imporcie

[citygml]
axis_order = "east_north"           # CityGML GUGiK: wschód, północ, Z
# Paczka powiatu; plik trafia do data/citygml/<nazwa z adresu>. Bez adresu import przyjmuje tylko podaną ścieżkę
url = "https://opendata.geoportal.gov.pl/InneDane/Budynki3D/LOD1/2024/24/2464.zip"
```

Opcjonalne pole `extra_query` dopisuje parametry do każdego żądania (np. `BBOX=...` dla wycinka obszaru).
