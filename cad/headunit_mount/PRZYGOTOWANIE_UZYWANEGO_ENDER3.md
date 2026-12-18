# Używany Ender-3: przegląd i powrót do ustawień fabrycznych

Drukarka z drugiej ręki może mieć zmienione ustawienia w pamięci (kroki silników, offsety,
temperatury), zużytą dyszę albo poluzowaną mechanikę. Zanim wydrukujesz pierwszą część
obudowy, przejdź ten rozdział **raz, od góry do dołu**. Zajmie to ok. 1–2 h.

Poradnik dotyczy **Ender-3 i Ender-3 Pro** (wyświetlacz z pokrętłem, menu po angielsku).
Na Ender-3 V2 (kolorowy ekran z pokrętłem) nazwy w menu są trochę inne, ale kroki te same.
Pliki `.gcode` z katalogu [`kalibracja/`](kalibracja/) działają na wszystkich: kopiujesz je
na kartę i „drukujesz” jak zwykły plik.

Kolejność ma znaczenie: najpierw bezpieczeństwo i mechanika, potem reset pamięci, potem
kalibracja. Reset po kalibracji skasowałby kalibrację.

---

## 1. Bezpieczeństwo (przed pierwszym włączeniem)

1. **Przełącznik napięcia w zasilaczu.** Na boku zasilacza (czarna/srebrna skrzynka pod
   ramą, z tyłu) może być czerwony suwak **115 / 230 V**. W Polsce musi stać na **230 V**.
   Jeśli stoi na 115 V, **nie włączaj** drukarki, przestaw suwak (wyłączona z gniazdka).
   Nowsze zasilacze nie mają suwaka, to też dobrze.
2. **Przewody do stołu i głowicy:** obejrzyj wiązkę pod stołem (tam, gdzie wychodzi ze
   stołu) i przy głowicy. Przetarta izolacja, nadtopione wtyczki, przypalone złącza =
   wymiana przed drukiem. Wiązka stołu zgina się przy każdym ruchu i to najczęstsze miejsce
   uszkodzeń.
3. **Test zabezpieczenia temperatury** zrobisz przy pierwszym grzaniu (rozdział 4): jeśli
   dysza się nie grzeje albo temperatura „skacze”, nie zostawiaj drukarki samej.
4. Przy pierwszych wydrukach **bądź w pobliżu**, a drukarkę postaw na niepalnym podłożu,
   z dala od zasłon. To zasada dla każdej drukarki, nie tylko używanej.

---

## 2. Przegląd mechaniki (drukarka wyłączona)

| Co | Jak sprawdzić | Co zrobić, gdy źle |
|---|---|---|
| **Śruby ramy** | Chwyć górną belkę i spróbuj poruszyć ramą. Nic nie może skrzypieć ani się giąć. | Dokręć śruby imbusem z zestawu (bez siłowania, to aluminium). |
| **Kółka wózków** (stół, głowica, belka X) | Wózek nie może się kiwać, a każde kółko da się obrócić palcem z lekkim oporem. | Obróć **nakrętkę mimośrodową** (ta z kreską, pod jednym z kółek) kluczem 10: aż luz zniknie, ale kółko jeszcze się obraca. Kółka z płaskimi miejscami („kanciaste”) wymień. |
| **Paski X i Y** | Naciśnięty palcem pasek ugina się lekko i „brzęczy” jak gruba struna. Bez pękniętych zębów. | Napnij śrubą napinacza (albo przełóż pasek w uchwycie). |
| **Oś Z** | Wyłączona drukarka: obróć ręką śrubę trapezową (pręt z gwintem po lewej). Belka X ma jechać równo, bez zacięć. Zmierz od belki X do górnej belki ramy po lewej i prawej: ma być tak samo (± 1 mm). | Zacięcia: poluzuj 2 śruby mocowania silnika Z, uruchom oś do góry i w dół, dokręć. Belka krzywo: podnieś ręką niższą stronę. |
| **Ramię podajnika** (plastikowa dźwignia przy silniku na ramie) | Obejrzyj z bliska okolice osi obrotu: fabryczne ramię często **pęka** (cienka rysa). | Pęknięte: wymień na metalowe (kilkadziesiąt zł). Objaw: filament „przeskakuje”, klika. |
| **Rurka PTFE** (biała, od podajnika do głowicy) | Oba końce siedzą w szybkozłączkach, rurka nie wyskakuje przy pociągnięciu. | Wyskakuje: wymień złączkę albo dociśnij rurkę i zabezpiecz klipsem. |
| **Dysza** | Zdejmij silikonową osłonkę (jeśli jest). Dysza czysta, otwór okrągły, nie rozbity, brak wycieków plastiku wokół bloku grzewczego. | **Wymień dyszę** na nową **MK8 0,4 mm** (kilka zł). W używanej drukarce to najtańsza i najczęstsza poprawka (rozdział 3). |
| **Sprężyny stołu** | 4 pokrętła pod stołem kręcą się, sprężyny nie są skrajnie ściśnięte ani luźne. | Ustaw pokrętła tak, żeby każda sprężyna była ściśnięta mniej więcej do połowy. |
| **Wentylatory** | Obróć łopatki palcem: kręcą się lekko, bez zgrzytania. | Głośny/zablokowany: wymień (to ten sam rozmiar 40 mm, kosztuje kilkanaście zł). |
| **Stół / mata** | Mata czysta, bez głębokich rys i wgnieceń, przylega płasko. | Przetrzyj IPA. Zniszczona: nowa mata magnetyczna 235 × 235. |

---

## 3. Wymiana dyszy (zalecane w używanej drukarce)

Potrzebujesz: nowa dysza **MK8 0,4 mm**, klucz 6 mm (jest w zestawie), klucz 8 mm albo
regulowany do bloku grzewczego (też w zestawie: płaski klucz z kilkoma otworami).

1. Włącz drukarkę: `Control → Temperature → Nozzle` → **230 °C**. Plastik w środku musi być
   miękki, inaczej dyszy nie odkręcisz albo zniszczysz gwint.
2. Wyciągnij filament (ściśnij dźwignię podajnika, pociągnij).
3. **Przytrzymaj blok grzewczy** kluczem (żeby się nie obrócił i nie urwał przewodów)
   i odkręć dyszę kluczem 6 mm w lewo. **Uwaga: wszystko jest gorące (230 °C).**
4. Wkręć nową dyszę ręką do oporu, potem **dokręć na gorąco** lekko (ćwierć obrotu
   po oporze), przytrzymując blok. Bez siły: gwint w bloku jest z aluminium.
5. Załaduj filament (poradnik PLA, rozdział 4), aż wypływa równo.

---

## 4. Reset ustawień do fabrycznych (pamięć EEPROM)

Drukarka trzyma ustawienia w pamięci (EEPROM): kroki silników na milimetr, przesunięcia
osi, temperatury PID, prędkości. Poprzedni właściciel mógł coś zmienić. Reset przywraca
wartości **zapisane w firmware** drukarki.

### 4.1 Sprawdź, jaki masz firmware

Przy włączaniu drukarka pokazuje na chwilę ekran startowy (logo Creality / Marlin i numer
wersji). Zapamiętaj albo zrób zdjęcie. Typowo:

- **Creality / Marlin 1.1.x** (fabryczny Ender-3 / Pro): wszystko poniżej działa wprost.
- **Marlin 2.x, TH3D, „Jyers”, Klipper** albo napis typu „BLTouch”: poprzedni właściciel
  wgrał inne oprogramowanie. Reset wróci do ustawień **tego** oprogramowania (nie do
  oryginału Creality), co zwykle jest w porządku. Jeśli na stole jest **czujnik
  poziomowania** (mały biały/czarny trzpień przy głowicy), dopisz to do wątku, dopasuję
  instrukcję (dochodzi wtedy `Z-Offset` zamiast kręcenia 4 pokrętłami).

### 4.2 Reset z menu (Ender-3 / Pro)

1. Pokrętłem: `Control → Restore failsafe` (w niektórych wersjach `Initialize EEPROM`
   albo `Reset to defaults`). Potwierdź, jeśli pyta.
2. Od razu potem: `Control → Store settings` (albo `Store memory`). **Bez tego kroku reset
   zniknie po wyłączeniu drukarki.**

**Ender-3 V2:** `Control → Restore Defaults` (w części wersji `Reset Settings`), potem `Control → Store Settings`.

### 4.3 Reset z karty (gdy menu nie ma takiej opcji)

Skopiuj na kartę plik [`kalibracja/RESET.gcode`](kalibracja/RESET.gcode) i uruchom go jak
wydruk (`Print from TF` → `RESET.gcode`). Plik wykonuje te same dwa polecenia (`M502`
= wartości z firmware, `M500` = zapis). Nic się nie rusza, trwa sekundę.

### 4.4 Sprawdź wartości po resecie

`Control → Motion → Steps/mm` (albo `Control → Motion` i pozycje `Xsteps/mm` …). Fabryczny
Ender-3 / Pro / V2:

| Oś | Wartość fabryczna |
|---|---|
| `Xsteps/mm` | **80** |
| `Ysteps/mm` | **80** |
| `Zsteps/mm` | **400** |
| `Esteps/mm` | **93** |

Jeśli po resecie widzisz inne liczby (np. E 130–140, X/Y 160), firmware jest
przerobiony albo ktoś wymienił podajnik / silniki. Zapisz te liczby i daj znać w wątku,
zanim zmienisz je ręcznie.

---

## 5. Kalibracja podajnika (e-steps), 10 minut

Sprawdza, czy drukarka podaje tyle filamentu, ile myśli. Zła wartość = za cienkie albo za
grube ścianki i złe pasowania (pióra, wpusty, otwory). Rób z filamentem, którym będziesz
drukować (tu: PLA).

1. Załaduj filament PLA.
2. Zmierz **120 mm** od wejścia filamentu do podajnika (tam, gdzie wchodzi w metalowy /
   plastikowy otwór przy silniku na ramie) w górę, wzdłuż filamentu, i zrób kreskę
   markerem.
3. Skopiuj na kartę [`kalibracja/ESTEPS_PLA.gcode`](kalibracja/ESTEPS_PLA.gcode) i uruchom
   go. Drukarka sama zbazuje osie i **podniesie głowicę 50 mm nad stół**, nagrzeje dyszę do
   205 °C (1–3 min) i powoli wypchnie **100 mm** filamentu (ok. 1 minuta). Plastik wypływa
   z dyszy w powietrze, tak ma być. Razem 2–4 minuty.
4. Zmierz, ile zostało od wejścia do podajnika do kreski:
   - **20 mm** (± 1) → podajnik jest dobry, nic nie zmieniasz,
   - inna wartość → policz nowe `Esteps`:

   ```
   wypchnięte = 120 − zmierzone
   nowe Esteps = stare Esteps × 100 / wypchnięte
   ```

   Przykład: zostało 25 mm → wypchnięte 95 mm → 93 × 100 / 95 = **97,9**.
5. Wpisz wynik: `Control → Motion → Steps/mm → Esteps/mm` (pokrętłem), potem
   **`Control → Store settings`**.
6. Powtórz test raz (zrób nową kreskę 120 mm). Ma wyjść 20 mm (± 1).

Jeśli wypchnięte jest dużo mniej niż 100 mm (np. 80) i słychać klikanie podajnika, to nie
wina ustawień: sprawdź pęknięte ramię podajnika (rozdział 2) i zatkaną dyszę (wymień).

---

## 6. Strojenie temperatury dyszy (PID), 10 minut, opcjonalnie

Po resecie drukarka ma fabryczne nastawy grzania. Jeśli przy druku temperatura dyszy na
wyświetlaczu „pływa” o więcej niż ± 2 °C, albo wymieniałeś grzałkę / termistor, zrób
strojenie:

1. Skopiuj na kartę [`kalibracja/PID_DYSZA_PLA.gcode`](kalibracja/PID_DYSZA_PLA.gcode)
   i uruchom go. Dysza kilka razy nagrzeje się do 205 °C i ostygnie (5–10 min), wentylator
   części kręci się jak przy druku.
2. Na końcu na wyświetlaczu pojawi się `PID zapisany`. Nastawy są już zapisane w pamięci.

Do PETG zrób to samo później z 240 °C (w pliku zmień `S205` na `S240`).

---

## 7. Cura i stół

1. W Curze dodaj **świeżą** drukarkę z listy (`Creality Ender-3` / `Ender-3 Pro` / `Ender-3
   v2`) i **nie kopiuj** profili ani plików `.gcode` od poprzedniego właściciela. Pliki na
   jego karcie usuń (mogły być cięte pod inne ustawienia).
2. **Wypoziomuj stół** kartką papieru na ciepło ([poradnik PLA](DRUK_PLA_PRZYMIARKA.md), rozdział 9.2). Po resecie
   i nowej dyszy to obowiązkowe.
3. **Pierwszy wydruk próbny:** łapacze 02 + tulejki 04 (wydruk nr 1 z poradnika). Drukują
   się ok. godziny i od razu pokażą, czy wszystko działa.

---

## 8. Ściąga: co było zrobione

Wydrukuj albo przepisz i odhacz:

- [ ] Zasilacz na 230 V, przewody bez uszkodzeń
- [ ] Rama, kółka, paski, oś Z, ramię podajnika, rurka PTFE sprawdzone
- [ ] Nowa dysza MK8 0,4 mm
- [ ] Reset pamięci + `Store settings`, kroki 80 / 80 / 400 / 93
- [ ] E-steps sprawdzone (zostaje 20 mm), wpisane, zapisane
- [ ] (opcjonalnie) PID dyszy dla 205 °C
- [ ] Nowa drukarka w Curze, stara karta wyczyszczona
- [ ] Stół wypoziomowany, wydruk próbny nr 1 udany
