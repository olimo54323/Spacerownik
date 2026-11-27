# Instrukcja użytkownika

!!! info "W przygotowaniu"
    Interfejs w przeglądarce (mapa 2D, widok 3D, panel informacji) jest w budowie. Ta instrukcja zostanie
    uzupełniona razem z nim: wyszukiwanie, wskazywanie obiektów na mapie, przełączanie widoku 2D i 3D,
    strefy planu ogólnego i tryb spaceru.

## Co jest dostępne teraz

Po uruchomieniu aplikacji (patrz [Szybki start](https://github.com/olimo54323/Spacerownik#szybki-start)):

| Adres | Zawartość |
|---|---|
| <http://localhost:8000/docs> | interaktywny opis API (Swagger UI): lista endpointów, przycisk **Try it out** wysyła zapytanie |
| <http://localhost:8000/redoc> | ten sam opis API w układzie do czytania (ReDoc) |
| <http://localhost:8000/api/health> | stan serwera i bazy danych w JSON |

Znaczenie odpowiedzi `/api/health` opisuje [Opis API](api.md#get-apihealth).

## Dane w aplikacji

- Działki i budynki pochodzą z publicznej usługi WFS Ewidencji Gruntów i Budynków: to geometria i podstawowe
  atrybuty, bez danych właścicieli.
- Adresy pochodzą z publicznej usługi WFS EMUiA (ewidencja miejscowości, ulic i adresów) gminy Częstochowa
  i posłużą do wyszukiwania budynku po adresie.
- Plan ogólny Częstochowy jest nieobowiązujący i służy wyłącznie jako dane badawcze.
- Wysokości budynków pochodzą z modeli 3D GUGiK (LoD1) i są przybliżone.

Szczegóły: [Źródła danych](data-sources.md).
