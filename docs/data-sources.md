# Źródła danych

Spacerownik łączy pięć publicznych źródeł danych o Częstochowie (powiat 2464) i sprowadza je do wspólnego układu
bazy: EPSG:2180 (PL-1992), kolejność (wschód, północ); powierzchnie jako `MultiPolygon`, adresy jako `Point`, drogi
jako `LineString`.
Pobieranie i import opisuje [Import danych](import.md).

| Źródło | Format | Układ w pliku | Kolejność osi w pliku | Tabele |
|---|---|---|---|---|
| WFS EGiB powiatu 2464 | WFS 2.0.0, GML 3.2 | `urn:ogc:def:crs:EPSG::2180` | (północ, wschód) | `dzialka`, `budynek` |
| WFS EMUiA gminy 2464011 | WFS 2.0.0, GML 3.2 | `urn:ogc:def:crs:EPSG::2180` (żądany; domyślnie 2177) | (północ, wschód) | `spacerownik.adres_punkt`, `spacerownik.miejscowosc` |
| Plan ogólny gminy | GML 3.2, schemat APP 2.0 | `http://www.opengis.net/def/crs/EPSG/0/2177` (PL-2000 strefa 6) | (północ, wschód) | `akt_planowania`, `strefa_planistyczna`, `regulacja` |
| Modele 3D budynków GUGiK (LoD1 2024, LoD2 2017) | CityGML 2.0 (GML 3.1) | `urn:ogc:def:crs,crs:EPSG::2180,crs:EPSG::9651` (układ złożony: PL-1992 + wysokości PL-EVRF2007-NH) | **(wschód, północ, Z) mimo zapisu URN** | `spacerownik.budynek_lod1` (LoD1), `spacerownik.budynek_wysokosc` (wysokości budynków EGiB) |
| OpenStreetMap przez Overpass API | JSON Overpass | WGS 84 (EPSG:4326), pola `lon` i `lat` | nazwane pola (bez kolejności) | `spacerownik.droga_wezel`, `spacerownik.droga_krawedz`, `spacerownik.droga_zakaz` |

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
| `osm_drogi.json` | odpowiedź Overpass (JSON) | 11 dróg i 9 relacji w okolicy 19,12° E, 50,81° N: aleja z `maxspeed`, droga jednokierunkowa i „pod prąd” (`oneway=-1`), rondo bez `oneway`, droga prywatna, strefa 30, podjazd z `access=no` i `motor_vehicle=destination`, chodnik i obszar `area=yes` (pomijane), autostrada odcięta od reszty, droga z brakującym węzłem; zakaz i nakaz przez węzeł, zakaz przez drogę, zakaz z dwiema drogami `from`, wyjątki `bus` i `psv;motorcar`, zakaz warunkowy, dla ciężarówek i niekompletny |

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

[osm]
url = "https://overpass-api.de/api/interpreter"   # jeden serwer Overpass
area_relation = 2831099             # relacja granicy obszaru (gmina miejska Częstochowa)
# Klasy highway dla samochodów; warianty _link (np. primary_link) są dodawane automatycznie
highway = ["motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential", "service", "living_street"]
file_name = "drogi.json"            # plik w SPACEROWNIK_OSM_DIR (domyślnie data/osm/)
# timeout_s = 300                   # limit czasu zapytania po stronie serwera (domyślnie 300 s)
```

Opcjonalne pole `extra_query` dopisuje parametry do każdego żądania (np. `BBOX=...` dla wycinka obszaru).

## 9. OpenStreetMap (Overpass)

Sieć drogowa tras samochodowych pochodzi z OpenStreetMap. Dane pobiera jedno zapytanie do publicznego serwera
Overpass API o cały obszar gminy (relacja 2831099: gmina miejska Częstochowa, `admin_level=7`,
`teryt:terc=2464011`; powiat to relacja 2132438):

```text
[out:json][timeout:300];
area(3602831099)->.a;
way(area.a)["highway"~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|service|living_street)(_link)?$"]->.w;
rel(bw.w)["type"="restriction"]->.r;
(.w; .r;);
out body;
.w >;
out skel qt;
```

Obszar Overpass to 3 600 000 000 plus identyfikator relacji. Odpowiedź zawiera drogi z tagami, relacje zakazów
skrętu tych dróg i współrzędne ich węzłów.

!!! warning "Licencja i obciążenie serwera"
    Dane OpenStreetMap są dostępne na licencji [ODbL](https://opendatacommons.org/licenses/odbl/): można je
    swobodnie używać pod warunkiem podania atrybucji „© współtwórcy OpenStreetMap” (aplikacja pokazuje ją na mapie)
    i udostępniania zmienionej bazy na tej samej licencji. Plik dróg nie trafia do repozytorium (`data/osm/` jest
    w `.gitignore`). Publiczny serwer Overpass jest wspólny i bywa przeciążony: Spacerownik wysyła jedno zapytanie
    o całe miasto do jednego serwera, ponawia je najwyżej dwa razy z przerwami 60 i 120 s (dłużej, gdy serwer poda
    `Retry-After`) i nie pobiera pliku ponownie, jeśli już jest na dysku.

**Topologia.** Połączenia dróg wynikają z identyfikatorów węzłów OSM, a nie z porównywania współrzędnych. Droga
jest dzielona na krawędzie w każdym węźle wspólnym z inną drogą i na końcach. Te węzły trafiają do
`spacerownik.droga_wezel`, a węzły pośrednie tylko do geometrii krawędzi.

**Kierunek jazdy** (`przod`, `tyl` względem kolejności węzłów):

| Tagi | Kierunek |
|---|---|
| `oneway=yes` / `true` / `1` | tylko zgodnie z kolejnością węzłów |
| `oneway=-1` / `reverse` | tylko przeciwnie |
| `oneway=no` / `false` / `0` | w obie strony |
| bez `oneway`: `junction=roundabout` albo `circular`, `highway=motorway` albo `motorway_link` | tylko zgodnie z kolejnością węzłów |
| bez `oneway`, inne drogi | w obie strony |
| inna wartość `oneway` (np. `reversible`) | w obie strony, z ostrzeżeniem w raporcie |

**Prędkość** (`predkosc_kmh`, źródło w `zrodlo_predkosci`):

1. `maxspeed` – liczba km/h, `N mph` (przeliczane), typ albo strefa (jak niżej) → źródło `maxspeed`;
2. `maxspeed:type` albo `source:maxspeed` – `PL:urban` 50, `PL:rural` 90, `PL:expressway` 120, `PL:motorway` 140,
   `PL:living_street` 20, `PL:zoneN` N km/h → źródło `typ`;
3. domyślna dla klasy drogi → źródło `klasa`: `motorway` 140, `motorway_link` 60, `living_street` 20, `service` 20
   (`service=parking_aisle` i `driveway` 10), pozostałe 50 (teren zabudowany).

Wartości spoza zakresu 1–250 km/h są pomijane. W Częstochowie `maxspeed` ma ok. 19% dróg, więc większość prędkości
pochodzi z klasy drogi.

**Przejazd** (`przejazd`): rozstrzyga pierwszy obecny tag z `motorcar`, `motor_vehicle`, `vehicle`, `access`.
Wartości `no`, `private`, `agricultural`, `forestry` i `military` zamykają drogę dla tras (zostaje w bazie
z `przejazd = false`), a `destination`, `customers`, `delivery` i inne – przejazd dopuszczają. Pomijane w całości są
drogi z `area=yes` (place, parkingi jako obszar) i klasy spoza listy `highway` (chodniki, ścieżki).

**Zakazy skrętu** (`spacerownik.droga_zakaz`): relacje `type=restriction` z `restriction` (albo
`restriction:motorcar`, `restriction:motor_vehicle`) o wartości `no_left_turn`, `no_right_turn`, `no_straight_on`,
`no_u_turn`, `no_entry`, `no_exit` albo `only_left_turn`, `only_right_turn`, `only_straight_on`, `only_u_turn`,
z członem `via` jako węzłem albo drogami. Pomijane – z ostrzeżeniem w raporcie – są relacje:

- warunkowe (`restriction:conditional`, np. w godzinach) i dla innych pojazdów (np. `restriction:hgv`);
- z `except` zawierającym `motorcar` albo `motor_vehicle` (zakaz nie dotyczy samochodów osobowych); inne wyjątki
  (`bus`, `psv`) zakazu nie znoszą;
- niekompletne (człon poza obszarem albo poza drogami samochodowymi) i takie, w których drogi `from` i `to` nie
  stykają się z `via`.

**Wyszukiwanie tras** idzie po łukach (krawędź w dozwolonym kierunku), bo zakaz zależy od drogi, z której się
wjeżdża. Zakaz przez węzeł zabrania pary łuków, nakaz zostawia tylko łuki drogi `to`, a zakaz przez drogi jest
sprawdzany w trakcie jazdy drogami `via`. Zawracanie na tej samej drodze jest dozwolone tylko w ślepym końcu.
Punkty tras są przyciągane tylko do największej spójnej części sieci – drogi odcięte granicą gminy (np. parking
z wjazdem spoza miasta) nie dają tras nie do wyznaczenia.

**Wyniki dla Częstochowy (import z listopada 2026).**

| Wielkość | Wartość |
|---|---|
| drogi samochodowe (bez `trunk`; autostrada A1 to `motorway`) | ok. 9,1 tys. |
| drogi i relacje odczytane | 9 524 |
| węzły / krawędzie sieci | 12 440 / 15 076 |
| zakazy skrętu zapisane (wiersze par from–to) | 390 |
| drogi jednokierunkowe (`oneway=yes`) | 2 090 |
| ronda | 233 (169 bez tagu `oneway`) |
| spójność | 99,1% węzłów w jednej części, 29 małych wysp |

Pobranie i import: [Import danych](import.md#8-drogi-openstreetmap).

## 10. Pobieranie plików danych

Działki, budynki i adresy pobiera aplikacja z usług WFS (zasilenie pustej bazy albo `spacerownik-import download`).
Pozostałe zbiory to pliki, które można pobrać ręcznie i wgrać w zakładce **Dane** ustawień aplikacji (do pustego
zbioru) albo położyć w katalogu danych i zaimportować komendą.

| Zbiór | Skąd | Plik | Katalog / komenda |
|---|---|---|---|
| Drogi OSM | Overpass (jak niżej) | `drogi.json` | `data/osm/drogi.json`; `spacerownik-import osm` |
| Bryły LoD1 | <https://opendata.geoportal.gov.pl/InneDane/Budynki3D/LOD1/2024/24/2464.zip> | `2464.zip` (ok. 14 MB) | `data/citygml/`; `spacerownik-import citygml data/citygml/2464.zip` |
| Plan ogólny | plik GML planu ogólnego gminy (APP 2.0) udostępniony przez gminę | np. `planOgolnyGminy.gml` | `data/raw/`; `spacerownik-import plan <plik> --dane-badawcze` |

**Drogi OSM – trzy sposoby:**

1. **Komendą** (zalecane): `spacerownik-import osm-download` (w kontenerze:
   `docker compose exec app spacerownik-import osm-download`) wysyła zapytanie z `sources.toml` i zapisuje
   `data/osm/drogi.json`. Gotowego pliku nie pobiera ponownie; `--refresh` wymusza pobranie.
2. **Przez Overpass Turbo** (gdy serwer odrzuca zapytania komendy albo nie ma dostępu do sieci z kontenera):
    1. otwórz <https://overpass-turbo.eu/>, wklej zapytanie z rozdziału 9 i uruchom je przyciskiem **Run**
       (w polskiej wersji interfejsu nazwy przycisków są przetłumaczone; przy przeciążeniu serwera spróbuj później);
    2. **Export** → **raw OSM data** (surowe dane OSM) – plik JSON w tym samym formacie co odpowiedź Overpass.
       Eksport **GeoJSON się nie nadaje**: nie ma identyfikatorów węzłów, z których wynika topologia sieci;
    3. zapisz plik jako `data/osm/drogi.json` i zaimportuj (`spacerownik-import osm`) albo wgraj go w zakładce
       **Dane**.
3. **Przy zasileniu pustej bazy** aplikacja pobiera drogi sama; gdy serwer nie odpowiada, kończy zasilenie bez dróg
   z uwagą w wyniku.

**Bryły LoD1:** `spacerownik-import citygml-download` pobiera paczkę z adresu w `sources.toml` do `data/citygml/`.
Ręcznie: pobierz paczkę z adresu z tabeli (inne powiaty: wzorzec adresu w rozdziale 6) i wgraj ją w zakładce
**Dane** albo zaimportuj komendą.

**Plan ogólny:** plik GML planu przekazuje gmina (dla Częstochowy plan jest nieobowiązujący i służy jako dane
badawcze). Wgrany w zakładce **Dane** plan jest oznaczany jako dane badawcze według `SPACEROWNIK_PLAN_DANE_BADAWCZE`.
