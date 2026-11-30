# Spacerownik

Aplikacja webowa w Pythonie (FastAPI, PostgreSQL + PostGIS, MapLibre) pokazująca miasto jako interaktywny model 3D:
działki i budynki z usługi WFS EGiB, strefy i regulacje planu ogólnego gminy (GML, schemat APP 2.0) oraz wysokości
budynków z modeli 3D GUGiK (CityGML). Miasto testowe: Częstochowa (powiat 2464). Schemat bazy jest zgodny
z projektem [GeoBench](https://github.com/olimo54323/GeoBench-Projekt).

Po uruchomieniu aplikacji mapa jest pod <http://localhost:8000/>: działki, budynki i strefy planu na mapie, panel
działki z częściami w strefach i parametrami zabudowy oraz wyszukiwarka adresów, działek, budynków i obiektów planu.
Przełącznik widoku 3D zamienia obrysy budynków na bryły o wysokości z modeli 3D LoD1 GUGiK (albo szacowanej, gdy
budynek nie ma bryły), w kolorze według źródła wysokości. Panel działki ocenia zgodność zabudowy z parametrami
strefy planu (wysokość, udział powierzchni zabudowy, intensywność), a w widoku 3D pokazuje bryłę dopuszczalnej
zabudowy; warstwa przekroczeń wysokości wyróżnia budynki wyższe niż limit strefy. Tryb spaceru pozwala przejść się
między budynkami na wysokości oczu, z mini-mapą i zatrzymywaniem na ścianach budynków.

![Mapa ze strefami planu ogólnego](img/mapa.png)

Kod źródłowy: [github.com/olimo54323/Spacerownik](https://github.com/olimo54323/Spacerownik)

!!! warning "Plan ogólny jako dane badawcze"
    Plan ogólny Częstochowy jest nieobowiązujący, więc w projekcie służy wyłącznie jako dane badawcze
    i nie może być podstawą rozstrzygnięć.

## Dokumentacja

- [Instrukcja programisty](developer.md) – wymagania, konfiguracja, Docker, środowisko Pythona, testy, lint.
- [Import danych](import.md) – pobieranie WFS do cache, import do bazy, planu ogólnego i modeli 3D LoD1, wysokości
  budynków, raport, kontrola wyników, inicjalne zasilenie pustej bazy z aplikacji.
- [Instrukcja użytkownika](user-guide.md) – mapa 2D i widok 3D budynków, bryła dopuszczalnej zabudowy, przekroczenia
  wysokości, warstwy, tryb spaceru z mini-mapą, panel działki ze zgodnością ze strefą, panel budynku z rodzajem KŚT
  i strefy, wyszukiwarka szybka i szczegółowa, zasilenie pustej bazy, ustawienia (motyw, ruch, kolorystyka).
- [Opis API](api.md) – endpointy HTTP (stan, import, wyszukiwanie, działka, zgodność i bryła działki, budynek, plan,
  słowniki, kafelki), kody odpowiedzi, plik OpenAPI.
- [Referencja API](reference.md) – moduły, klasy i funkcje pakietu `spacerownik` generowane z docstringów.
- [Architektura bazy danych](database.md) – tabele zgodne z GeoBench, tabele brył LoD1 i wysokości, słownik rodzajów
  budynków KŚT, klucze, indeksy, układ współrzędnych.
- [Źródła danych](data-sources.md) – WFS EGiB i EMUiA, plan ogólny, CityGML GUGiK, kolejność osi, dane testowe,
  `sources.toml`.
- [Biblioteki open source](open-source.md) – wykorzystane biblioteki, narzędzia i licencje.
- [CI/CD](ci.md) – GitHub Actions, publikacja dokumentacji.
