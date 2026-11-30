# Zmiany

Wszystkie istotne zmiany Spacerownika. Układ według [Keep a Changelog](https://keepachangelog.com/pl/1.1.0/),
numeracja według [wersjonowania semantycznego](https://semver.org/lang/pl/). Sekcja wersji jest treścią wydania
na GitHubie (workflow `release.yml`), więc każda wersja z `pyproject.toml` musi mieć tu swoją sekcję z datą.

## [1.0.0] – 2026-11-30

Pierwsze wydanie: interaktywny model 3D Częstochowy z danych publicznych.

### Dane i import

- Import działek i budynków z usługi WFS EGiB powiatu oraz punktów adresowych i miejscowości z WFS EMUiA
  (`spacerownik-import download` i `load`): pobieranie stron do cache, ponawianie, raport importu.
- Import planu ogólnego gminy z pliku GML (schemat APP 2.0) jako danych badawczych: akt, strefy z parametrami
  zabudowy i profilami, regulacje.
- Import modeli 3D budynków LoD1 GUGiK (CityGML) i wysokości budynków EGiB z dopasowania brył; budynki bez bryły
  dostają wysokość szacowaną.
- Import sieci drogowej OpenStreetMap z Overpass API: kierunki jazdy, prędkości, zakazy skrętu.
- Inicjalne zasilenie pustej bazy z poziomu aplikacji (przycisk na banerze albo przy starcie) i import z pliku
  do pustego zbioru w zakładce **Dane** (plan, bryły LoD1, drogi).

### Mapa i widok 3D

- Mapa MapLibre GL JS z kafelkami wektorowymi z PostGIS: strefy, regulacje, działki, budynki; wyłączany podkład
  OpenStreetMap.
- Widok 3D budynków z kolorem według źródła wysokości, bryła dopuszczalnej zabudowy działki i warstwa przekroczeń
  wysokości strefy.
- Wyszukiwarka szybka i szczegółowa: adresy, działki, budynki (także po rodzaju KŚT) i obiekty planu.
- Panele działki, budynku, strefy i regulacji; ocena zgodności zabudowy działki z parametrami strefy.

### Spacer, trasy i jazda

- Tryby **Mapa**, **Spacer** i **Trasa** w górnym pasku.
- Spacer na wysokości oczu: start z ostatniego miejsca, ze wskazanego na mapie albo ze środka widoku, mini-mapa,
  zatrzymywanie na ścianach budynków.
- Trasa samochodowa przez do 25 przystanków (`POST /api/route`): najszybsza albo najkrótsza, z jednokierunkowością
  i zakazami skrętu, kolejność przystanków dokładna (do 10) albo przybliżona; jazda trasą z kamerą kierowcy.

### Ustawienia

- Okno ustawień z zakładkami **Ogólne** (motyw jasny, ciemny albo według systemu; grafika pełna albo oszczędna dla
  słabszych komputerów), **Ruch**, **Kolorystyka**, **Dane** i **O programie** (wersja, instrukcja, autor).

### Uruchamianie

- Docker Compose: aplikacja i PostgreSQL 18 z PostGIS 3.7; porty publikowane tylko na tym komputerze
  (`APP_HOST` otwiera dostęp z sieci).
- Obraz aplikacji w GitHub Container Registry: `ghcr.io/olimo54323/spacerownik`.

### Dokumentacja i CI

- Dokumentacja na GitHub Pages: instrukcje użytkownika i programisty, import, opis API i referencja z docstringów,
  baza danych, źródła danych, licencje.
- GitHub Actions: lint, testy z bazą PostGIS, testy e2e w Docker Compose, publikacja dokumentacji, wydanie po tagu.

[1.0.0]: https://github.com/olimo54323/Spacerownik/releases/tag/v1.0.0
