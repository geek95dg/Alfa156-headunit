# Wydruki PETG: lista do odhaczania

Gotowe G-code na Creality Ender-3 z **lustrem 200 × 200 × 4 mm** w lewym przednim rogu stołu (Bowden, dysza 0,4, filament 1,75 mm).
Komplet z wkładką 01A–01E (uszy kołnierza wg pomiaru kieszeni 1DIN z 2026-12-20).
Razem ok. 61 h i 775 g PETG.

**Zmiana 2026-12-28 (01A):** poprzedni plik nie miał podpór pod przerwami w czole, a słupek na środku
stał sam na małym brimie i się odrywał. Nowy plik ma tam podpory, które po druku trzeba wyłamać.
Starej wersji 01A już nie drukuj.

**Zmiana 2026-12-22 (gniazdo na wybrzuszenie panelu przy pokrętle):** nowe pliki mają 01A, 03A, 03B, 03C,
05A, 05B i 05C, starych wersji już nie drukuj. Wydrukowana wcześniej 03A nie pasuje do nowej ramy,
dlatego jest znów nieodhaczona. Wydrukowane 01E, 02L, 02P i 06 zostają dobre.
Zacznij od **03B**: ma całe gniazdo na wybrzuszenie i miejsce na wtyk USB-C, więc od razu sprawdzisz
na niej panel.

## Zanim puścisz pierwszy plik na lustrze

> **Najpierw podnieś krańcówkę Z i wypoziomuj stół.** Lustro jest o 4 mm wyższe od stołu. Bez tego
> dysza uderzy w szkło już przy bazowaniu.

1. Zamocuj lustro, podnieś krańcówkę i wypoziomuj stół:
   [DRUK_KROK_PO_KROKU.md, rozdział 10.0](../../DRUK_KROK_PO_KROKU.md#100-lustro-20--20-cm-na-stole).
2. Puść **00_proba_lustra** (2 min, bez grzania i bez plastiku). Dysza pokaże rogi obszaru druku
   i podjedzie tam, gdzie najbardziej zbliża się do klipsów.
3. Dopiero potem drukuj. Każdy plik po nagrzaniu stołu czeka 10 minut, aż nagrzeje się lustro.

**Klipsy:** najwyżej 2, tylko na **lewej** krawędzi, od 10 do 14 cm od przodu. Pozostałe krawędzie
przyklej taśmą kaptonową, najwyżej 3 mm na lustro.

**Ramę 03A/03B drukuj tylko z tych plików.** W poprzedniej wersji krążki na rogach zabrały miejsce
części podpór. Teraz rama ma sam brim, a krążki (0,5 mm, do odcięcia razem z brimem) ma tylko
pokrywa 05A–05C.

**Co odciąć, a czego nie ruszać, i jak to poskładać:** [SKLADANIE.md](../../SKLADANIE.md) (obrazek do każdej części).

Jak odhaczać: na GitHubie otwórz ten plik, kliknij ołówek (Edit), zmień `[ ]` na `[x]` i zapisz
(Commit changes). Obrazek o tej samej nazwie co G-code pokazuje część tak, jak leży na lustrze: z lewej widok od przodu, z prawej z góry (dół obrazka = przód drukarki).

## Wkładka 1DIN (01)

- [ ] **01A_wkladka_czolo** · 6 h 5 min · 66 g · 4 obrysy / 20 %, brim 8 mm, podpory przy krawędzi z przerwami<br>
  <img src="01A_wkladka_czolo.png" width="600" alt="01A_wkladka_czolo">

- [x] **01B_wkladka_kolnierz** · 6 h 30 min · 71 g · 4 obrysy / 20 %, brim 8 mm<br>
  <img src="01B_wkladka_kolnierz.png" width="600" alt="01B_wkladka_kolnierz">

- [x] **01C_wkladka_tuleja_przod** · 6 h 30 min · 78 g · 4 obrysy / 20 %, brim 8 mm<br>
  <img src="01C_wkladka_tuleja_przod.png" width="600" alt="01C_wkladka_tuleja_przod">

- [x] **01D_wkladka_lapacze** · 5 h 50 min · 63 g · 4 obrysy / 20 %, brim 8 mm<br>
  <img src="01D_wkladka_lapacze.png" width="600" alt="01D_wkladka_lapacze">

- [x] **01E_wkladka_tyl** · 3 h 50 min · 45 g · 4 obrysy / 20 %, brim 8 mm<br>
  <img src="01E_wkladka_tyl.png" width="600" alt="01E_wkladka_tyl">

## Łapacze (02)

- [x] **02L_lapacz_lewy** · 30 min · 3 g · 6 obrysów / 100 %, brim 3 mm<br>
  <img src="02L_lapacz_lewy.png" width="600" alt="02L_lapacz_lewy">

- [x] **02P_lapacz_prawy** · 30 min · 3 g · 6 obrysów / 100 %, brim 3 mm<br>
  <img src="02P_lapacz_prawy.png" width="600" alt="02P_lapacz_prawy">

## Rama (03)

Cienkie ścianki i kratki wewnątrz ramy to **podpory do druku, nie wzmocnienia**. Wyłam je wszystkie
przed przymiarką (pomarańczowe na obrazku):

<img src="03_podpory_do_wylamania.png" width="600" alt="Podpory do wyłamania">

- [x] **03A_rama_lewa** · 5 h 5 min · 81 g · warstwa 0,25, 4 obrysy / 20 %, brim 7 mm, podpory od stołu<br>
  <img src="03A_rama_lewa.png" width="600" alt="03A_rama_lewa">

- [x] **03B_rama_prawa** · 7 h · 115 g · warstwa 0,25, 4 obrysy / 20 %, brim 7 mm, podpory od stołu<br>
  <img src="03B_rama_prawa.png" width="600" alt="03B_rama_prawa">

- [z] **03C_listwa_gorna** · 40 min · 8 g · 6 obrysów / 30 %, brim 1 mm<br>
  <img src="03C_listwa_gorna.png" width="600" alt="03C_listwa_gorna">

## Tulejki (04)

- [x] **04_tulejka** · 20 min · 2 g · **4 szt. w jednym pliku**, 6 obrysów / 100 %, brim 3 mm<br>
  <img src="04_tulejka.png" width="600" alt="04_tulejka">

## Pokrywa (05)

- [x] **05A_pokrywa_lewa** · 5 h 40 min · 70 g · 6 obrysów / 30 %, brim 4 mm + krążki<br>
  <img src="05A_pokrywa_lewa.png" width="600" alt="05A_pokrywa_lewa">

- [x] **05B_pokrywa_srodek** · 5 h 50 min · 75 g · 6 obrysów / 30 %, brim 4 mm + krążki<br>
  <img src="05B_pokrywa_srodek.png" width="600" alt="05B_pokrywa_srodek">

- [x] **05C_pokrywa_prawa** · 5 h 5 min · 61 g · 6 obrysów / 30 %, brim 4 mm + krążki<br>
  <img src="05C_pokrywa_prawa.png" width="600" alt="05C_pokrywa_prawa">

## Nośnik paska (06)

- [x] **06_nosnik_paska** · 3 h 30 min · 43 g · 6 obrysów / 30 %, brim 4 mm<br>
  <img src="06_nosnik_paska.png" width="600" alt="06_nosnik_paska">

## Zaślepka gniazda USB-C (08, tylko do okleiny)

Wklejana na stałe zakrywa otwór pod wtyk ładowania, a lico oklejasz jednym kawałkiem. Po co i jak: [FORNIR.md](../../FORNIR.md).

- [ ] **08_zaslepka_usb** · 10 min · 1,5 g · 6 obrysów / 100 %, brim 3 mm<br>
  <img src="08_zaslepka_usb.png" width="600" alt="08_zaslepka_usb">

## Ustawienia wspólne

- Dysza 240 °C, stół 85 °C (powierzchnia lustra jest o kilka stopni chłodniejsza), warstwa 0,2 mm (rama 03A/03B 0,25; pierwsza 0,28), wiatrak 20 % od 6. warstwy (mosty 60 %).
- Retrakcja 5,5 mm / 30 mm/s, Z-hop 0,2, przyspieszenia 500.
- Start: nagrzanie stołu, 10 min na lustro, głowica 2 cm w górę, G28, 2 linie czyszczące przy prawej krawędzi lustra.
  Koniec: stół do przodu, grzanie wyłączone.

## Uwagi

- Czasy z PrusaSlicera; drukarka może pokazać trochę inne.
- Wkładka 01: części skleja się kolejno (pióro we wpust), patrz
  [DRUK_KROK_PO_KROKU.md](../../DRUK_KROK_PO_KROKU.md).
- Na kartę zapisz z krótką nazwą, jeśli wyświetlacz nie pokazuje długich (np. 03A.gcode).
- Rama 03A/03B leży TYŁEM na lustrze (lico do góry); podpory są w środku ramy. Odłam je
  szczypcami, wyczyść otwory na wtopki w tylnej ścianie półki (wiertło Ø3).
- Stary Ender-3 (bez nowego firmware) ma limit 250–260 °C, więc 240 °C jest bezpieczne.

Przegenerowanie (po zmianie `params.py`), z katalogu `cad/headunit_mount`:

```
python build.py && python fornir.py && python testy_pasowania.py && bash slicer/gcode.sh
python slicer/rendery.py && python slicer/podpory.py && python slicer/co_usunac.py && python skladanie.py
```
