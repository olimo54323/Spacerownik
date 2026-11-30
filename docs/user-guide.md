# Instrukcja użytkownika

Spacerownik pokazuje w przeglądarce mapę Częstochowy z działkami i budynkami z ewidencji (EGiB), adresami
(EMUiA) i strefami planu ogólnego. Po kliknięciu działki panel pokazuje jej dane, budynki i części działki
w strefach planu z parametrami zabudowy i oceną zgodności zabudowy ze strefą. W widoku 3D budynki są bryłami
o wysokości z modeli 3D GUGiK, a wybrana działka – bryłą dopuszczalnej zabudowy. W trybie spaceru można przejść
się ulicami na wysokości oczu przechodnia.

!!! warning "Plan ogólny to dane badawcze"
    Plan ogólny Częstochowy w bazie jest nieobowiązujący. Parametry stref i profile służą do analiz i nie są
    stanem prawnym; interfejs przypomina o tym na banerze i w panelu.

## 1. Uruchomienie

Po uruchomieniu aplikacji (patrz [Szybki start](https://github.com/olimo54323/Spacerownik#szybki-start)) interfejs
jest pod adresem <http://localhost:8000/>.

Wymagania przeglądarki:

- obsługa WebGL2 (aktualny Chrome, Edge, Firefox lub Safari); bez niego zamiast mapy pojawia się komunikat
  „Nie można wyświetlić mapy”;
- strona otwierana przez serwer aplikacji (`http://`), a nie jako plik z dysku – mapa ładuje swoje moduły z serwera;
- dostęp do internetu dla podkładu OpenStreetMap (warstwy Spacerownika pochodzą z aplikacji).

![Mapa ze strefami planu ogólnego i legendą](img/mapa.png)

Ekran składa się z:

| Część | Zawartość |
|---|---|
| pasek górny | nazwa aplikacji, przycisk **Szukaj**, na środku przyciski trybów **Mapa**, **Spacer ▾** i **Trasa**, po prawej **⚙ Ustawienia** (rozdział 9) |
| baner (pod paskiem) | stan danych: pusta baza z przyciskiem **Zasil bazę**, postęp zasilenia albo ostrzeżenie o danych badawczych |
| mapa | podkład OpenStreetMap, warstwy Spacerownika, przyciski powiększenia i kompas (lewy górny róg) oraz skala (prawy dolny róg) |
| panel po prawej | dane wskazanego obiektu; na początku podpowiedź „Kliknij działkę lub budynek na mapie albo wyszukaj adres.” |
| okienko **Warstwy** | przełączniki podkładu i warstw, przełączniki **Widok 3D budynków**, **Bryła dopuszczalnej zabudowy** i **Przekroczenia wysokości** oraz legendy |

Na telefonie panel i okienko warstw układają się pod mapą.

**Tryby.** Przyciski na środku paska przełączają tryb pracy; wciśnięty jest przycisk bieżącego trybu:

| Przycisk | Tryb |
|---|---|
| **Mapa** | przeglądanie mapy: kliknięcie otwiera działkę albo budynek; kończy spacer, jazdę i tryb trasy |
| **Spacer ▾** | otwiera dymek z wyborem miejsca startu spaceru (rozdział 2.4) |
| **Trasa** | edytor trasy samochodowej (rozdział 2.5); jazda trasą też należy do tego trybu |

Przyciski są aktywne po wczytaniu mapy.

## 2. Mapa i warstwy

Mapę przesuwa się myszą (przeciągnięcie) lub palcem, powiększa kółkiem, przyciskami **+**/**−** albo gestem
rozsunięcia palców. Mapa startuje nad centrum Częstochowy.

Warstwy pojawiają się od określonego powiększenia, żeby przy widoku całego miasta nie pobierać setek tysięcy obiektów:

| Warstwa | Wygląd | Widoczna od poziomu |
|---|---|---|
| Strefy planu ogólnego | wypełnienie w kolorze strefy (legenda) | 10 (całe miasto) |
| Regulacje | granatowa linia przerywana (obszary uzupełnienia zabudowy, obszary zabudowy śródmiejskiej) | 12 |
| Działki | szare granice | 14 (osiedle) |
| Budynki | brązowe obrysy | 14 |

W okienku **Warstwy** każdą warstwę można ukryć odznaczeniem pola. Pierwsze pole, **Podkład OSM**, ukrywa podkład
OpenStreetMap na mapie i na mini-mapie spaceru: zamiast niego widać jednolite tło w kolorze motywu, a przeglądarka
nie pobiera kafelków podkładu (mniej danych i pracy dla karty graficznej). Stan podkładu przeglądarka zapamiętuje.
**Legenda stref** (rozwijana) podaje symbole
stref z nazwami i kolorami, np. `SU – Strefa usługowa`, `SW – Strefa wielofunkcyjna z zabudową mieszkaniową
wielorodzinną`.

Wybrany obiekt (działka, budynek, strefa, regulacja) jest podświetlony na czerwono.

### 2.1. Widok 3D budynków

![Widok 3D budynków z legendą źródeł wysokości](img/widok-3d.png)

Zaznaczenie **Widok 3D budynków** w okienku **Warstwy** pochyla mapę i zamienia płaskie obrysy budynków na bryły
o wysokości budynku. Odznaczenie wraca do mapy 2D: prostuje pochylenie i obraca mapę północą do góry. Wybrany widok
przeglądarka zapamiętuje do następnej wizyty.

- **Obracanie i pochylanie:** przeciągnięcie prawym przyciskiem myszy (albo z wciśniętym `Ctrl`), na telefonie
  dwoma palcami. Kliknięcie kompasu (lewy górny róg, pod przyciskami powiększenia) ustawia północ u góry.
- **Kolor bryły** mówi, skąd jest wysokość (legenda pod przełącznikiem):

| Kolor | Źródło wysokości |
|---|---|
| brązowy | model 3D LoD1 GUGiK – wysokość zmierzona |
| pomarańczowy | szacowana (budynek bez bryły LoD1): mediana wysokości budynków tego samego rodzaju z bryłą, bez nich – wszystkich budynków z bryłą, a gdy w bazie nie ma żadnej bryły – 3 m |
| szary | brak przeliczonej wysokości – bryła ma umownie 3 m |

- **Wybrany budynek** jest czerwoną bryłą (płaskie podświetlenie chowałoby się pod budynkami). Działki, strefy
  i regulacje są podświetlane na ziemi jak w 2D.
- Budynki, jak w 2D, pojawiają się od poziomu 14. Odznaczenie warstwy **Budynki** ukrywa też bryły.
- Bryły stoją na poziomie mapy, bez rzeźby terenu; wysokość to wysokość budynku nad terenem, nie n.p.m.

### 2.2. Bryła dopuszczalnej zabudowy

![Zgodność ze strefą w panelu działki i bryła dopuszczalnej zabudowy](img/zgodnosc-bryla.png)

Po wybraniu działki widok 3D pokazuje jej **bryłę dopuszczalnej zabudowy**: każdą część działki leżącą w strefie
planu wyciągniętą do maksymalnej wysokości zabudowy tej strefy, jako półprzezroczystą niebieską bryłę z przerywanym
obrysem. Działka w kilku strefach ma kilka brył o różnych wysokościach. Część w strefie bez limitu wysokości ma
tylko obrys na ziemi.

- Przełącznik **Bryła dopuszczalnej zabudowy** (pod **Widok 3D budynków**) działa tylko w widoku 3D, w 2D jest
  nieaktywny. Domyślnie jest włączony; przeglądarka zapamiętuje wybór.
- Bryła pokazuje tylko limit wysokości: plan ogólny nie określa kształtu ani położenia budynku na działce.
  Dopuszczalne pole zabudowy i powierzchnię kondygnacji podaje panel działki (rozdział 4).
- Bryła znika przy wyborze innego obiektu (budynku, strefy, regulacji) i przy wyborze innej działki zostaje
  zastąpiona jej bryłą.

### 2.3. Przekroczenia wysokości

Zaznaczenie **Przekroczenia wysokości** koloruje budynki w 2D i w 3D według wysokości wobec limitu strefy planu
(legenda pod przełącznikami):

| Kolor | Znaczenie |
|---|---|
| fioletowy | wysokość budynku ponad maksymalną wysokość zabudowy strefy |
| zielony | wysokość w limicie strefy (równa limitowi po zaokrągleniu do 0,01 m też) |
| szary | bez oceny: budynek poza strefą planu, strefa bez limitu wysokości albo budynek bez wysokości |

- Strefą budynku jest strefa, w której leży punkt wewnątrz jego obrysu; punkt na granicy dwóch stref daje strefę
  z niższym limitem. To przegląd całego miasta: dokładną ocenę części działki w strefie, z budynkami przyciętymi
  do tej części, daje panel działki.
- Wysokość jest z modeli LoD1 albo szacowana (pomarańczowe bryły w zwykłym widoku 3D) – przy szacowanej wynik
  jest orientacyjny.
- Wybrany budynek zostaje czerwony. Przeglądarka zapamiętuje wybór przełącznika.

### 2.4. Tryb spaceru

![Tryb spaceru z paskiem sterowania i mini-mapą](img/spacer.png)

Spacer ustawia kamerę na wysokości oczu (1,7 m nad ziemią) i pozwala chodzić między bryłami budynków klawiaturą.
Spacer zawsze odbywa się w widoku 3D: włącza go sam, a przełącznik **Widok 3D budynków** jest na czas spaceru
zablokowany.

**Rozpoczęcie spaceru:**

Przycisk **Spacer ▾** w górnym pasku otwiera dymek z trzema opcjami (strzałki w górę i w dół przechodzą między
opcjami, `Esc` albo kliknięcie obok zamyka dymek):

| Opcja | Miejsce startu |
|---|---|
| **Ostatnie miejsce** | miejsce, kierunek i pochylenie wzroku z ostatniego spaceru (wyszarzona, gdy przeglądarka nie ma zapisanego spaceru) |
| **Wskaż na mapie** | kursor zmienia się w krzyżyk, a następne kliknięcie mapy zaczyna spacer w tym miejscu; kliknięcie w budynek – 5 m przed nim, od strony kliknięcia, z widokiem na budynek; `Esc` przerywa wskazywanie |
| **Środek widoku** | środek mapy, w kierunku, w którym obrócona jest mapa |

Spacer można też zacząć z paneli:

| Przycisk | Gdzie | Miejsce startu |
|---|---|---|
| **Spacer przed budynkiem** | panel budynku | 5 m przed obrysem budynku, od strony, z której patrzy mapa, z widokiem na budynek |
| **Spacer przed budynkiem** | panel działki wybranej po adresie | 5 m przed budynkiem pod adresem, od strony punktu adresowego (zwykle od ulicy), z widokiem na budynek |
| **Spacer stąd** | panel działki | środek działki |

W czasie spaceru wciśnięty jest przycisk **Spacer**; spacer kończy przycisk **Mapa**, `Esc` albo przycisk na pasku
spaceru.

**Sterowanie:**

| Klawisz / mysz | Działanie |
|---|---|
| `W` / `S` | krok do przodu / do tyłu |
| `A` / `D` | krok w lewo / w prawo |
| `←` / `→` | obrót w lewo / w prawo |
| `↑` / `↓` | wzrok w górę / w dół (od 60° do 89° pochylenia kamery, w grafice oszczędnej do 80°; 90° to patrzenie w poziom) |
| `Shift` | szybszy ruch (bieg) |
| przeciągnięcie lewym przyciskiem | rozglądanie się (obrót i wzrok) |
| kliknięcie działki lub budynku | panel obiektu, jak poza spacerem |
| `Esc` albo **Zakończ spacer** | koniec spaceru: mapa wraca do widoku 3D nad miejscem, w którym stał spacerowicz |

Prędkość chodu i biegu, czułość myszy i prędkość obrotu strzałkami ustawia się w zakładce **Ruch** okna ustawień
(rozdział 9). Pasek u góry mapy przypomina klawisze i podaje kierunek patrzenia (stopnie i strona świata).
Przeglądarka co 2 sekundy zapisuje miejsce spaceru, więc po zamknięciu strony można do niego wrócić.

**Mini-mapa** w prawym dolnym rogu mapy pokazuje okolicę z góry, z północą u góry, i czerwoną strzałkę
spacerowicza zwróconą w kierunku patrzenia:

- **kliknięcie** w mini-mapę przenosi spacerowicza w to miejsce (z tym samym kierunkiem patrzenia);
- **przeciągnięcie** przesuwa mini-mapę – przestaje ona wtedy podążać za spacerowiczem, a przycisk centrowania
  (celownik) robi się czerwony; jego kliknięcie wraca na spacerowicza i włącza podążanie;
- przyciski **+** / **−** i kółko myszy przybliżają i oddalają mini-mapę;
- **uchwyt w lewym górnym rogu** zmienia rozmiar: szerokość i wysokość osobno, od rozmiaru podstawowego do
  dwukrotności, nie więcej niż pozwala okno przeglądarki;
- przeglądarka zapamiętuje rozmiar i przybliżenie; mini-mapę można wyłączyć w ustawieniach.

**Ściany budynków zatrzymują** spacerowicza 0,4 m przed ścianą. Przy skośnym podejściu spacerowicz ślizga się
wzdłuż ściany. Spacer rozpoczęty w środku budynku (np. **Spacer stąd** na działce zajętej przez budynek) albo
przeniesiony tam z mini-mapy pozwala swobodnie wyjść. Kolizję można wyłączyć w ustawieniach – wtedy przechodzi się
przez ściany.

!!! note "Ograniczenia spaceru"
    - Teren jest płaski: bryły budynków stoją na poziomie mapy, bez rzeźby terenu.
    - Budynki mają płaskie dachy (modele LoD1); kolizja dotyczy tylko obrysów budynków z EGiB, nie płotów ani drzew.
    - Podkład OpenStreetMap jest z bliska rozmyty – to obraz mapy rozciągnięty na ziemi, nie zdjęcie.
    - Bardzo dalekie budynki znikają przy horyzoncie (mapa nie pobiera budynków poniżej poziomu 14).

### 2.5. Trasa samochodowa

Trasa prowadzi samochodem ze startu przez przystanki po drogach OpenStreetMap z kierunkami jazdy (drogi
jednokierunkowe, ronda) i zakazami skrętu. Kolejność przystanków aplikacja może ułożyć sama, tak żeby trasa była
najszybsza albo najkrótsza. Wymaga sieci drogowej w bazie (import dróg OSM – [Import danych](import.md)).

Przycisk **Trasa** w górnym pasku włącza tryb trasy (przycisk jest wtedy wciśnięty, a kursor nad mapą zmienia
się w krzyżyk) i otwiera w panelu edytor trasy. Przycisk **Mapa** albo **Zamknij** w panelu wyłącza tryb; linia
trasy znika, a lista punktów zostaje zapamiętana.

**Punkty trasy:**

- **kliknięcie mapy** dodaje punkt (w trybie trasy kliknięcie nie otwiera panelu działki ani budynku);
- **wynik wyszukiwarki** (rozdział 6) dodaje punkt z etykietą adresu albo obiektu, a mapa przelatuje w to miejsce;
- pierwszy punkt listy to **start (S)**, kolejne to **przystanki** (numery), a przy stałym końcu trasy ostatni punkt
  to **koniec (K)**;
- przyciski **↑** / **↓** przestawiają punkt na liście, **×** go usuwa, **Wyczyść** usuwa wszystkie;
- znaczniki punktów na mapie można **przeciągać** – punkt dostaje wtedy współrzędne zamiast adresu;
- najwyżej 25 przystanków.

Przeglądarka zapamiętuje listę punktów i opcje, więc po odświeżeniu strony wracają.

**Opcje:**

| Opcja | Wartości |
|---|---|
| **Koniec trasy** | **na ostatnim przystanku**; **w ostatnim punkcie listy** (stały koniec – ostatni punkt nie bierze udziału w układaniu kolejności); **powrót na start** |
| **Trasa** | **najszybsza** (najkrótszy czas przy dopuszczalnych prędkościach) albo **najkrótsza** (najmniej kilometrów) |
| **Optymalizuj kolejność przystanków** | włączone: aplikacja układa kolejność; wyłączone: przystanki w kolejności z listy |

**Wyznacz trasę** liczy trasę (przy 25 przystankach do kilku sekund; w tym czasie panel pokazuje „Wyznaczanie…”).
Mapa rysuje linię trasy i dopasowuje widok do całości. Wynik w panelu:

- **Długość** i **Czas przejazdu** całej trasy;
- **Kolejność**: **optymalna** (do 10 przystanków – najlepsza możliwa), **przybliżona** (powyżej 10 – bardzo dobra,
  ale bez gwarancji najlepszej) albo **z listy**;
- numery na znacznikach i na liście to kolejność przejazdu; **Przyjmij kolejność** przestawia listę według wyniku;
- odcinki (np. „S → 1: 2,4 km, 4 min”) – po rozwinięciu lista ulic odcinka;
- **Jedź trasą** rozpoczyna jazdę (rozdział 2.6).

Każda zmiana listy albo opcji kasuje wynik – trasę trzeba wyznaczyć ponownie.

| Komunikat | Znaczenie |
|---|---|
| „Przystanek 2: Punkt jest 450 m od najbliższej drogi (najwyżej 300 m).” | punkt za daleko od dróg – przesuń go bliżej ulicy |
| „Brak przejazdu: przystanek 1 → start.” | w kolejności z listy nie da się przejechać tego odcinka (drogi jednokierunkowe, zakazy skrętu) |
| „Nie da się przejechać przez wszystkie przystanki …” | żadna kolejność nie łączy wszystkich punktów |
| „Brak sieci drogowej w bazie …” | w bazie nie ma dróg OSM – zaimportuj je (rozdział 9, zakładka **Dane**) |
| „Trwa wyznaczanie innej trasy …” | aplikacja liczy naraz jedną trasę; spróbuj za chwilę |

!!! note "Czas przejazdu"
    Czas to jazda z dopuszczalną prędkością na każdej drodze (z oznakowania w OSM albo domyślną dla rodzaju drogi i
    obszaru), bez ruchu ulicznego, świateł i zatrzymań. Rzeczywisty przejazd po mieście trwa zwykle dłużej.

### 2.6. Jazda trasą

**Jedź trasą** w wyniku trasy przenosi kamerę na wysokość oczu kierowcy (1,2 m) w punkcie startu i prowadzi ją
wzdłuż trasy ze stałą prędkością. Jazda działa jak spacer (widok 3D, mini-mapa, pasek u góry mapy), ale położenie
wyznacza trasa: kamera patrzy przed siebie wzdłuż drogi i płynnie skręca na zakrętach. Na każdym przystanku jazda
zatrzymuje się na chwilę (postój), a na końcu trasy staje z komunikatem „Koniec trasy”.

| Klawisz / mysz | Działanie |
|---|---|
| `Spacja` albo **Pauza** / **Jedź dalej** | zatrzymanie i wznowienie jazdy |
| `+` / `-` | prędkość o 10 km/h więcej / mniej (od 10 do 300 km/h) |
| `←` / `→`, przeciągnięcie myszą | rozglądanie się na boki względem kierunku jazdy |
| `↑` / `↓` | wzrok w górę / w dół |
| `Esc` albo **Zakończ jazdę** | koniec jazdy: mapa wraca do widoku 3D nad miejscem, w którym stał samochód |

Pasek pokazuje prędkość, następny przystanek (albo trwający postój) z adresem i drogę pozostałą do końca trasy.
Prędkość jazdy i długość postoju ustawia się w zakładce **Ruch** (rozdział 9). W czasie jazdy kliknięcie mapy
i mini-mapy nie przenosi kamery ani nie dodaje punktów trasy.

!!! note "Ograniczenia jazdy"
    Jazda ma jedną prędkość na całej trasie – nie zwalnia na wąskich ulicach ani nie przyspiesza na drogach szybkiego
    ruchu. Kamera jedzie po osi drogi (bez pasów ruchu) i przez budynki nad tunelami, bo teren jest płaski.

## 3. Wskazywanie obiektów na mapie

W trybie trasy (rozdział 2.5) kliknięcie mapy dodaje punkt trasy. Poza nim kliknięcie mapy:

- **w budynek** (kursor zmienia się w rączkę; w widoku 3D także w ścianę bryły) – panel budynku;
- **poza budynkiem** – panel działki w tym punkcie;
- przy ukrytej warstwie budynków kliknięcie zawsze otwiera działkę.

Jeśli w klikniętym miejscu nie ma działki, panel pokazuje komunikat „Brak działki w tym punkcie.”

## 4. Panel działki

![Panel działki z częścią w strefie planu i budynkiem](img/panel-dzialki.png)

Panel działki zawiera:

1. **Dane działki:** identyfikator EGiB, obręb (numer i nazwa), gmina, pole obliczone z geometrii i data danych EGiB.
   Przy działce znalezionej po adresie nad nagłówkiem jest ten adres.
2. **Plan ogólny:** dla każdej strefy, w której leży działka – oznaczenie (np. `1SU`) z nazwą i kolorem strefy,
   część działki w strefie (pole i udział procentowy) oraz parametry strefy:
    - maksymalna wysokość zabudowy (m),
    - maksymalna nadziemna intensywność zabudowy,
    - maksymalny udział powierzchni zabudowy (%),
    - minimalny udział powierzchni biologicznie czynnej (%),
    - profil podstawowy i profil dodatkowy (funkcje terenu, np. „teren zabudowy usługowej”; wiersz pojawia się,
      gdy strefa ma profile),
    - akt planowania.

    Brak wartości parametru oznacza „—”. Działka poza planem ma komunikat „Działka nie leży w żadnej strefie planu.”

    Pod parametrami każdej strefy jest sekcja **Zgodność ze strefą** (opis niżej).
3. **Regulacje:** obszary regulacji przecinające działkę z polem części wspólnej.
4. **Budynki:** budynki na działce z polem obrysu, rodzajem KŚT (np. „mieszkalny (m)”), liczbą kondygnacji
   nadziemnych i wysokością (dopisek „(szacowana)” przy wysokości domyślnej).

Oznaczenie strefy, oznaczenie regulacji i identyfikator budynku są odnośnikami – otwierają panel tego obiektu.
Przyciski **Spacer stąd** i (przy działce znalezionej po adresie) **Spacer przed budynkiem** rozpoczynają spacer
(rozdział 2.4).

### 4.1. Zgodność ze strefą

Sekcja ocenia istniejącą zabudowę części działki w strefie wobec parametrów tej strefy. Działka w kilku strefach
jest oceniana osobno w każdej części, a budynki są przycinane do części (budynek na granicy stref liczy się
w każdej części tylko swoim kawałkiem). Tabela ma kolumny **Parametr**, **Limit**, **Stan** i **Wynik**:

| Parametr | Stan (z zabudowy części działki) | Limit strefy |
|---|---|---|
| Wysokość zabudowy | wysokość najwyższego budynku w części (m) | ≤ maksymalna wysokość zabudowy |
| Udział powierzchni zabudowy | suma obrysów budynków w części przez pole części (%) | ≤ maksymalny udział |
| Nadziemna intensywność zabudowy | suma obrysów razy liczba kondygnacji nadziemnych przez pole części | ≤ maksymalna intensywność |
| Powierzchnia biologicznie czynna | – (wymaganie pokazywane bez oceny) | ≥ minimalny udział |

Wynik:

- **zgodny** (zielony) – stan nie przekracza limitu; wartość równa limitowi po zaokrągleniu do dwóch miejsc
  po przecinku jest zgodna;
- **przekroczony** (czerwony) – stan ponad limit;
- **brak limitu** – strefa nie określa tego parametru;
- **brak danych** – nie da się policzyć stanu, np. budynek w części nie ma wysokości;
- **nie oceniany** – powierzchnia biologicznie czynna: w danych nie ma powierzchni utwardzonych, więc pokazujemy
  tylko wymagane minimum.

Gwiazdka `*` przy stanie oznacza wartość szacowaną: z wysokości szacowanej budynku albo z liczby kondygnacji
policzonej z wysokości (3 m na kondygnację). Dane EGiB Częstochowy nie podają kondygnacji, więc intensywność jest
w praktyce zawsze szacowana.

Pod tabelą:

- **Dopuszczalna zabudowa** – maksymalny udział powierzchni zabudowy razy pole części, w nawiasie obecne pole
  zabudowy (np. „166 m² (jest 164 m²)”);
- **Dopuszczalna powierzchnia kondygnacji** – maksymalna intensywność razy pole części (suma pól kondygnacji
  nadziemnych);
- **Bryła dopuszczalnej zabudowy** – limit wysokości bryły widocznej w widoku 3D (rozdział 2.2).

Jeśli ocena się nie wczyta, sekcja podaje „Nie udało się wczytać oceny zgodności.”, a reszta panelu działa.

!!! note "Ocena orientacyjna"
    Ocena liczy wskaźniki z geometrii EGiB i wysokości z modeli 3D na nieobowiązującym planie (dane badawcze).
    Nie uwzględnia sposobu liczenia wskaźników z przepisów (np. kondygnacji w poddaszu ani powierzchni
    biologicznie czynnej) i nie zastępuje analizy urbanistycznej.

## 5. Panel budynku, strefy i regulacji

**Budynek:** identyfikator EGiB, rodzaj według Klasyfikacji Środków Trwałych z kodem z EGiB (np. „Rodzaj (kod KŚT):
mieszkalny (m)”; kod spoza słownika pokazuje się sam), kondygnacje nadziemne i podziemne, **wysokość** i **źródło
wysokości** („model 3D LoD1 (GUGiK)” albo „szacowana (mediana podobnych budynków albo 3 m)”), pole obrysu, data danych
oraz adresy, których punkty leżą w obrysie budynku. Przycisk na dole panelu:

- **Wróć do działki** – gdy budynek otwarto z listy budynków działki (wraca do tej działki);
- **Działka pod budynkiem** – gdy budynek kliknięto na mapie albo wybrano w wyszukiwarce.

Przycisk **Spacer przed budynkiem** rozpoczyna spacer przed tym budynkiem (rozdział 2.4).

**Strefa:** oznaczenie, nazwa strefy, symbol, nazwa w planie, pole całej strefy, parametry zabudowy, profile,
akt planowania, status, data obowiązywania i identyfikator lokalny. Mapa dopasowuje widok do obrysu strefy.

**Regulacja:** oznaczenie, nazwa lub rodzaj, symbol, pole, akt planowania, status, data obowiązywania
i identyfikator lokalny.

Strefa i regulacja otwarte z panelu działki mają przycisk **Wróć do działki**.

## 6. Wyszukiwanie

Przycisk **Szukaj** (albo klawisz `/`, gdy kursor nie stoi w polu formularza) otwiera okienko wyszukiwania.
Zamyka je `Esc`, ponowne kliknięcie **Szukaj** albo kliknięcie poza okienkiem.

### 6.1. Zakładki i wyszukiwanie szybkie

Zakładka wybiera rodzaj obiektów; aplikacja pamięta ostatnio wybraną zakładkę. Wyniki pojawiają się w trakcie
pisania (od 2 znaków, numer działki od 1 znaku). Wielkość liter i polskie znaki nie mają znaczenia.

| Zakładka | Co wpisać | Przykłady |
|---|---|---|
| **Adres** | ulica i numer porządkowy | `najświętszej maryi panny 1`, `kopernika 10` |
| **Działka** | identyfikator, obręb i numer albo sam numer (we wszystkich obrębach) | `246401_1.0095.58/4`, `95 58/4`, `58/4` |
| **Budynek** | identyfikator EGiB (także początek) albo adres – budynek z tym adresem | `246401_1.0095.`, `najświętszej maryi panny 64` |
| **POG** | oznaczenie strefy lub regulacji, symbol albo fragment nazwy | `1SU`, `12OUZ`, `SU`, `usługowa` |

Wynik wybiera się kliknięciem albo strzałkami `↑`/`↓` i `Enter` (sam `Enter` wybiera pierwszy wynik). Po wyborze:

- adres i działka – mapa przelatuje do obiektu, panel pokazuje działkę;
- budynek – panel budynku;
- strefa i regulacja – panel obiektu, mapa dopasowuje się do jego obrysu.

### 6.2. Wyszukiwanie szczegółowe

![Wyszukiwanie szczegółowe w zakładce POG](img/wyszukiwarka.png)

Rozwinięcie **Szczegółowe** zastępuje pole szybkie formularzem z polami zakładki. Wypełnione pola łączy warunek
„i” (wszystkie muszą być spełnione); puste pola są pomijane. Wyniki odświeżają się po każdej zmianie, a wartości
pól każdej zakładki zostają przy przełączaniu zakładek.

| Zakładka | Pola |
|---|---|
| **Adres** | miejscowość (lista), ulica (podpowiedzi z bazy dla wybranej miejscowości, można wpisać fragment), numer (początek, np. `12` znajduje też `12A` i `12/14`) |
| **Działka** | początek identyfikatora, jednostka ewidencyjna (lista), obręb (lista obrębów wybranej jednostki), numer działki (`58` znajduje też `58/1`, `58/4` tylko tę działkę) |
| **Budynek** | początek identyfikatora, jednostka, obręb, numer budynku w obrębie (z identyfikatora), ulica i numer adresu, rodzaj KŚT (lista, np. `mieszkalny (m)`) |
| **POG** | obiekt (strefy albo regulacje), początek oznaczenia; dla stref: strefa (symbol z listy), profil podstawowy, profil dodatkowy i zakresy parametrów; dla regulacji: rodzaj regulacji |

Listy wartości pokazują w nawiasie liczbę obiektów, np. `SU – Strefa usługowa (…)` z liczbą stref o tym symbolu.

**Zakresy parametrów stref (POG):** każdy parametr ma pola **od** i **do** (włącznie); wystarczy jedno z nich.
Przykład: wysokość od `12` do `25` znajduje strefy z maksymalną wysokością zabudowy od 12 do 25 m. Strefa bez
wartości parametru nie spełnia zakresu tego parametru. Udziały podaje się w procentach (0–100).

Wyszukiwanie szczegółowe zwraca najwyżej 50 wyników; przy większej liczbie lista kończy się komunikatem
„Pokazano pierwsze 50 wyników – zawęź wyszukiwanie.”

## 7. Pusta baza i inicjalne zasilenie

Gdy baza nie ma danych, baner pokazuje „Baza danych jest pusta” z przyciskiem **Zasil bazę**. Przycisk uruchamia
w tle import działek, budynków i adresów (z cache albo pobranych z usług WFS), modeli 3D budynków (paczka LoD1 GUGiK)
i dróg OpenStreetMap (z dysku albo pobranych), planu ogólnego (z pliku, jeśli go podano) oraz przeliczenie wysokości
budynków. Gdy dróg nie da się pobrać (np. serwer
Overpass jest przeciążony), zasilenie kończy się bez nich z uwagą na banerze – drogi można potem zaimportować z pliku
w zakładce **Dane** ustawień (rozdział 9). Baner pokazuje
bieżący krok i postęp stron, a po zakończeniu liczbę zapisanych obiektów i osobno liczbę budynków z wysokością,
np. „Baza zasilona: 125 430 obiektów, wysokości 62 240 budynków.”; mapa sama odświeża wtedy warstwy.
Szczegóły i konfiguracja: [Import danych](import.md).

Jeśli zasilenie się nie powiedzie, baner podaje przyczynę i przycisk pozwala spróbować ponownie.

## 8. Opis API w przeglądarce

| Adres | Zawartość |
|---|---|
| <http://localhost:8000/docs> | interaktywny opis API (Swagger UI): lista endpointów, przycisk **Try it out** wysyła zapytanie |
| <http://localhost:8000/redoc> | ten sam opis API w układzie do czytania (ReDoc) |
| <http://localhost:8000/api/health> | stan serwera i bazy danych w JSON |

Endpointy używane przez mapę opisuje [Opis API](api.md).

## 9. Ustawienia

Przycisk **⚙ Ustawienia** po prawej stronie górnego paska otwiera okno ustawień. Zamyka je **Zamknij**, `Esc`
albo kliknięcie obok okna. Ustawienia działają od razu i przeglądarka je zapamiętuje (bez konta – w tej
przeglądarce na tym komputerze); okno pamięta też ostatnio otwartą zakładkę.

| Zakładka | Ustawienie | Domyślnie | Zakres |
|---|---|---|---|
| **Ogólne** | Pokazuj informację, że plan ogólny to dane badawcze (baner i ramki w panelach) | włączone | – |
| **Ogólne** | Motyw | według systemu | według systemu, jasny, ciemny |
| **Ogólne** | Grafika | pełna | pełna, oszczędna |
| **Ruch** | Prędkość chodu | 10 m/s | 1–50 m/s |
| **Ruch** | Prędkość z Shift | 30 m/s | 2–100 m/s |
| **Ruch** | Czułość myszy (skala jak w grach) | 20 | 5–100 |
| **Ruch** | Obrót strzałkami | 60°/s | 15–180°/s |
| **Ruch** | Prędkość jazdy (jazda trasą) | 50 km/h | 10–300 km/h |
| **Ruch** | Postój na przystanku (jazda trasą) | 3 s | 0–30 s |
| **Ruch** | Pokazuj mini-mapę w spacerze | włączone | – |
| **Ruch** | Zatrzymuj na ścianach budynków | włączone | – |
| **Kolorystyka** | kolory i krycie (tabela niżej) | jak na mapie domyślnie | krycie 0–100% |
| **Dane** | zbiory w bazie i import z pliku (opis niżej) | – | – |
| **O programie** | wersja, opis, instrukcja, autor i źródła danych (opis niżej) | – | – |

Wartości ruchu i krycia ustawia się suwakiem albo wpisuje w pole obok; wartość spoza zakresu jest przycinana do
najbliższej granicy. **Przywróć domyślne** w zakładkach **Ruch** i **Kolorystyka** przywraca wartości domyślne tej
zakładki. Górny kąt wzroku w spacerze (89°, w grafice oszczędnej 80°) nie jest ustawieniem: przy większym MapLibre
nie potrafi poprawnie narysować widoku.

**Grafika:** **oszczędna** jest dla słabszych komputerów, gdy mapa, spacer albo jazda się zacinają:

- mapa i mini-mapa rysowane z gęstością 1 piksel na piksel ekranu – na ekranach o dużej gęstości (laptopy,
  monitory 4K ze skalowaniem) obraz jest mniej ostry, ale karta graficzna rysuje kilka razy mniej pikseli;
- spacer i jazda do 30 klatek na sekundę (prędkość ruchu się nie zmienia);
- górny kąt wzroku w spacerze i jeździe 80° zamiast 89° – mniej kafelków przy horyzoncie;
- bryły budynków w widoku 3D od poziomu 15 zamiast 14 (przy poziomie 14 budynków w widoku 3D nie widać);
- przeglądarka trzyma mniej kafelków spoza widoku – to działa dopiero po odświeżeniu strony, reszta od razu.

Dodatkowo można wyłączyć podkład OpenStreetMap (rozdział 2) i mini-mapę spaceru (zakładka **Ruch**).

**Motyw:** **ciemny** zmienia tło paneli, okien i przycisków mapy na ciemne oraz przyciemnia podkład OpenStreetMap
(granice działek są wtedy jaśniejsze); **według systemu** idzie za ustawieniem motywu w systemie, także gdy zmieni
się ono w trakcie pracy. Kolory budynków ustawia zakładka **Kolorystyka** niezależnie od motywu.

**Kolorystyka:** kolor wybiera się próbnikiem, a zmianę od razu widać na mapie, w legendzie i na mini-mapie spaceru.
Kolory stref planu wynikają z legendy symboli i nie są ustawieniem.

| Ustawienie | Domyślnie |
|---|---|
| Budynki 2D (kolor i krycie) | brązowy `#9c7b62`, 60% |
| Bryły 3D – wysokość z LoD1 / szacowana / brak wysokości | `#9c7b62` / `#e08a3c` / `#a0a0a0` |
| Bryły 3D – krycie | 85% |
| Przekroczenia – ponad limit / w limicie / bez oceny | `#8e44ad` / `#5b9b6b` / `#bdbdbd` |
| Wybrany obiekt | `#d1495b` |
| Bryła dopuszczalnej zabudowy (kolor i krycie) | `#2f7dd1`, 25% |
| Trasa samochodowa | `#1f6feb` |

**Dane:** tabela zbiorów z liczbą obiektów w bazie – działki, budynki, punkty adresowe, plan ogólny (liczba aktów),
bryły LoD1 i drogi OSM (liczba krawędzi sieci). Zbiór z pliku, którego w bazie jeszcze nie ma, ma pole wyboru pliku
i przycisk **Importuj**:

| Zbiór | Plik | Skąd go wziąć |
|---|---|---|
| Plan ogólny | GML planu ogólnego (`.gml`) | [Źródła danych](data-sources.md#10-pobieranie-plikow-danych) |
| Bryły LoD1 | paczka powiatu (`.zip`) albo arkusz CityGML (`.gml`) | jw. |
| Drogi OSM | JSON z Overpass (`.json`), np. eksport „raw OSM data” z Overpass Turbo | jw. |

Baner pokazuje postęp wysyłania pliku, potem postęp importu i wynik, np. „Zaimportowano drogi OSM: 15 076 obiektów.”
Import z pliku działa tylko do pustego zbioru – dane w bazie nie są nadpisywane (aktualizacja istniejących danych:
`spacerownik-import`, [Import danych](import.md)). Warstwy WFS (działki, budynki, adresy) pobiera tylko zasilenie
pustej bazy. Wielkość pliku ogranicza ustawienie serwera (domyślnie 512 MB).

**O programie:** wersja programu (z serwera; „—”, gdy serwer nie odpowiada), krótki opis i link do kodu
źródłowego na GitHubie, link do tej instrukcji (otwiera się w nowej karcie), autor – Grzegorz Urbański – oraz źródła
danych.

## Dane w aplikacji

- Działki i budynki pochodzą z publicznej usługi WFS Ewidencji Gruntów i Budynków: to geometria i podstawowe
  atrybuty, bez danych właścicieli.
- Adresy pochodzą z publicznej usługi WFS EMUiA (ewidencja miejscowości, ulic i adresów) gminy Częstochowa.
- Wysokości budynków pochodzą z modeli 3D LoD1 GUGiK (2024). Modele nie mają identyfikatora EGiB, więc budynek
  dostaje wysokość bryły, która najbardziej się z nim pokrywa; budynek bez takiej bryły ma wysokość szacowaną
  (w Częstochowie ok. 13 tys. z 62 tys.).
- Sieć drogowa tras pochodzi z OpenStreetMap (drogi dla samochodów w granicach gminy, z kierunkami jazdy,
  dopuszczalnymi prędkościami i zakazami skrętu), © współtwórcy OpenStreetMap, licencja ODbL.
- Plan ogólny Częstochowy jest nieobowiązujący i służy wyłącznie jako dane badawcze.
- Zgodność ze strefą, bryła dopuszczalnej zabudowy i przekroczenia wysokości są wyliczane z tych danych i są
  orientacyjne (rozdział 4.1).
- Podkład mapy: © współtwórcy OpenStreetMap.

Szczegóły: [Źródła danych](data-sources.md).
