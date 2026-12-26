# Okleina z forniru: kawałki, szablony i zaślepka gniazda USB-C

**Potrzebujesz 4 kawałków:** lico (jeden na cały przód, razem z zaślepką USB-C), góra i dwa boki.
Wystarczy arkusz 30 × 35 cm albo dwa arkusze A4.

**Szablony 1:1 do wydruku:** [`SZABLONY_FORNIR_A4.pdf`](out/fornir/SZABLONY_FORNIR_A4.pdf).
Drukuj w skali **100 %** (bez „dopasuj do strony”) i sprawdź linijką, czy podziałka ma 100 mm.
Do lasera lub plotera są pliki DXF w [`out/fornir/`](out/fornir/).

> **Ładowanie panelu działa dalej.** Otwór USB-C z przodu znika na stałe pod fornirem, a wtyk
> wpinasz od dołu, przez otwór w spodzie ramy. Zobacz
> [Zaślepka i otwór na wtyk](#zaślepka-08-i-otwór-na-wtyk-od-dołu).

## Lista kawałków

| Nr | Gdzie | Szt. | Wymiar gotowy | Utnij z zapasem | Kierunek słoja |
|---|---|---|---|---|---|
| 1 | **Lico** ramy (03A + 03B + zaślepka 08) | 1 | 262,9 × 175,0 mm | 275 × 187 mm | poziomo |
| 2 | **Góra** ramy razem z listwą 03C, 3 otwory Ø7 | 1 | 257,9 × 41,0 mm | 270 × 50 mm | wzdłuż |
| 3 | **Bok lewy** | 1 | 170,0 × 31,0 mm | 180 × 40 mm | wzdłuż |
| 4 | **Bok prawy** | 1 | 170,0 × 31,0 mm | 180 × 40 mm | wzdłuż |

![Kawałki forniru na ramie](out/skladanie/5_fornir.png)

Wymiary pochodzą z modelu. Po sklejeniu ramy przyłóż szablon i sprawdź go na swoim wydruku.

**Czego nie oklejać:**

- **Skosów, zaokrąglonych narożników i podcięcia przy pokrętle.** Naturalny fornir pęka na tak małych łukach.
  Pomaluj je na czarny mat: wyjdzie cienka czarna ramka między licem a bokami, która zakryje też krawędź forniru.
- **Wnętrza otworu na panel.** Luz wynosi tam 0,3 mm na stronę i fornir by go zabrał.
- **Spodu ramy i dwóch uszu 01B.** Widać je tylko od dołu, wystarczy czarny mat. W spodzie są też
  wkręty, które muszą zostać dostępne.
- **Pokrywy 05 i kieszeni 01.** Są z tyłu, zasłonięte.

## Jak zakryć pozostałe otwory

| Otwór | Rozwiązanie |
|---|---|
| Gniazdo USB-C pod panelem, 28 × 8,5 mm | Sam fornir się tam nie utrzyma. **Zaślepka 08** wklejona na stałe, na niej to samo lico z jednego kawałka |
| Styk połówek 03A/03B | Szpachlówka i fornir na wierzch, nie będzie widoczny |
| Rowek między ramą a listwą 03C | Wklej 03C na stałe, szpachlówka i fornir na wierzch |
| Mały otwór Ø2,5 na górze przy styku połówek | Szpachlówka i fornir na wierzch |
| 3 śruby M3 na górze | Zostaw dostępne: [trzymają pokrywę](#do-czego-są-otwory-na-górze-ramy). Czarne łby w otworach Ø7 |
| Szczelina wokół pokrętła | Zostaw: to miejsce na palce i luz pokrętła |

### Zaślepka 08 i otwór na wtyk od dołu

![Zaślepka na lustrze](out/gcode_petg/08_zaslepka_usb.png)

Dziś panel wsuwa się od przodu z wpiętym wtykiem, a wtyk przechodzi właśnie tym otworem w licu. Po
zaklejeniu lica nie przejdzie, dlatego dostaje drogę od dołu.

1. **Wytnij otwór 16 × 23 mm w spodzie ramy 03B**, na wylot do kanału pod panelem. Szablon jest na
   3. stronie PDF, widok od dołu. Bez szablonu: od lica 6,5–29,5 mm, od prawego boku (patrząc
   z przodu) 97,5–113,5 mm. Rób to, zanim wkleisz zaślepkę: nawierć narożniki i środek wiertłem Ø5
   na wolnych obrotach, resztę wytnij nożykiem i pilnikiem.
2. **Przymierz panel z wtykiem.** Miejsca gniazda w głąb nie mierzyliśmy, więc gdy wtyk nie trafia,
   podpiłuj otwór.
3. **Wydrukuj [`08_zaslepka_usb.gcode`](out/gcode_petg/08_zaslepka_usb.gcode)** (ok. 10 min, 1,5 g, bez podpór).
4. **Wklej zaślepkę na stałe** epoksydem. Połóż ramę licem na płaskiej płycie przez papier do
   pieczenia, wtedy zaślepka wyjdzie równo z licem. Szczeliny zaszpachluj.

**Montaż panelu po oklejeniu** (zamiast wpinania wtyku przed wsunięciem):

1. Kabel poprowadź kanałem pod panelem i wystaw wtyk przez otwór w dół.
2. Wsuń panel z nośnikiem 06 od przodu, **bez wtyku**, i przykręć od spodu.
3. Wepnij wtyk od dołu w gniazdo. Przy wyjmowaniu panelu najpierw go wypnij.

Otwór widać tylko od spodu. Możesz go zakleić czarną taśmą. W tym miejscu spód ramy jest słabszy,
dlatego nie powiększaj go bardziej, niż trzeba.

### Do czego są otwory na górze ramy

![Przekrój przez śrubę M3](out/skladanie/6_otwory_gora.png)

- **3 otwory Ø3,4** (na środku i 80 mm w obie strony): śruby M3×8 z góry łączą ramę z pokrywą 05.
  Ekran wisi na pokrywie i szynach, a rama jest przed nimi. Bez tych śrub góra ramy odchylałaby się
  do przodu. Są z tyłu górnej ścianki, 38 mm za licem, więc od przodu ich nie widać.
- **4 wycięcia przy tylnej krawędzi:** gniazda na ogony listwy 03C. Po jej wklejeniu znikają.
- **1 mały otwór Ø2,5** przy styku 03A/03B: opcjonalny wkręt 3×4 wzmacniający klejenie. Możesz go
  pominąć i zaszpachlować.

## Materiały

- **Fornir naturalny 0,5–0,6 mm**, najlepiej na fizelinie: boczne paski lica mają tylko 2,7 mm
  szerokości i bez podkładu łatwo się wykruszą.
- **Klej: epoksyd o dłuższym czasie wiązania** (30 min lub więcej), cienko wałkiem. Klej kontaktowy też
  się nadaje, ale nie pozwala na poprawki. Sprawdź na opakowaniu odporność na temperaturę: przyjmij
  co najmniej 80 °C, bo auto stoi w słońcu.
- **Nie używaj** kleju do drewna (wikolu), bo słabo trzyma się plastiku, ani forniru naprasowywanego
  żelazkiem, bo ciepło wykrzywi PETG.
- Szpachlówka do tworzyw, papier 120, 180 i 240, ostry nożyk z nowymi ostrzami, czarny mat w sprayu,
  lakier bezbarwny z filtrem UV.

**Najpierw próba:** przyklej skrawek do nieudanego wydruku, odczekaj dobę, połóż go na godzinę
w miejscu o temperaturze ok. 70 °C i spróbuj oderwać. Klejenia forniru do Twojego PETG nie testowałem.

## Kolejność pracy

1. Oczyść i **sklej ramę** 03A + 03B, wklej **03C** na stałe, wytnij otwór na wtyk i wklej **zaślepkę 08**, wtop wtopki ([SKLADANIE.md](SKLADANIE.md)).
   Fornir idzie na pustą ramę, przed włożeniem ekranu.
2. Zaszpachluj styk, rowek przy 03C i szczeliny wokół zaślepki. Zmatow całość papierem 120–180, na płaskim klocku.
3. **Pomaluj na czarno** skosy, narożniki, spód i wnętrze okien. Z płaskich pól, na które przyjdzie klej,
   zeszlifuj farbę.
4. Przyklej **boki**, potem **górę**. Dociśnij deską przez papier do pieczenia. Po związaniu odetnij zapas
   nożykiem i zeszlifuj równo z początkiem skosu, zawsze ruchem **od forniru w stronę plastiku**.
5. **Lico wytnij jako jeden kawałek** z szablonu, z zapasem 3 mm na zewnątrz i 1 mm w oknach.
   Wąskie paski wzmocnij od wierzchu taśmą malarską, żeby nie pękły przy przenoszeniu.
6. Przyklej je. Rama licem w dół na fornirze, na równym blacie, z obciążeniem na całym obwodzie.
   Klej tylko na plastiku, cienko.
7. Po związaniu zetnij zapas nożykiem po krawędzi plastiku. Kilka lekkich przejść zamiast jednego
   mocnego, potem szlif **od forniru w stronę plastiku**.
8. W górze wytnij 3 otwory Ø7 nad śrubami M3. Łeb ma opierać się o plastik, nie o fornir.
9. Szlif 180 → 240 wzdłuż słoja i 3–4 cienkie warstwy lakieru.
10. Sprawdź, czy panel przycisków i pokrętło wchodzą bez tarcia. Dopiero teraz wkładaj ekran.

Okleina 0,6 mm powiększa ramę o tyle samo z przodu, z góry i z boków. Sąsiednie części tego nie odczują,
a panel będzie cofnięty za lico o ok. 2,1 mm zamiast 1,5 mm.

---

Szablony i zaślepkę generuje `python fornir.py` z wymiarów w `params.py`.
