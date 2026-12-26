# Okleina z forniru: kawałki, szablony i zaślepka gniazda USB-C

**Potrzebujesz 5 kawałków:** lico, góra, dwa boki i mały kawałek na zaślepkę gniazda USB-C.
Wystarczy arkusz 30 × 35 cm albo dwa arkusze A4.

**Szablony 1:1 do wydruku:** [`SZABLONY_FORNIR_A4.pdf`](out/fornir/SZABLONY_FORNIR_A4.pdf).
Drukuj w skali **100 %** (bez „dopasuj do strony”) i sprawdź linijką, czy podziałka ma 100 mm.
Do lasera lub plotera są pliki DXF w [`out/fornir/`](out/fornir/).

> **Założenie: ładowanie panelu ma działać dalej.** Kątowy wtyk USB-C siedzi w panelu na stałe,
> a kabel idzie do tyłu. Zaślepka zasłania go tylko od przodu i da się ją wyjąć.

## Lista kawałków

| Nr | Gdzie | Szt. | Wymiar gotowy | Utnij z zapasem | Kierunek słoja |
|---|---|---|---|---|---|
| 1 | **Lico** ramy (03A + 03B) | 1 | 262,9 × 175,0 mm | 275 × 187 mm | poziomo |
| 2 | **Góra** ramy razem z listwą 03C, 3 otwory Ø7 | 1 | 257,9 × 41,0 mm | 270 × 50 mm | wzdłuż |
| 3 | **Bok lewy** | 1 | 170,0 × 31,0 mm | 180 × 40 mm | wzdłuż |
| 4 | **Bok prawy** | 1 | 170,0 × 31,0 mm | 180 × 40 mm | wzdłuż |
| 5 | **Zaślepka 08** | 1 | 26,2 × 8,2 mm | z odpadu po licu | poziomo |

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
| Gniazdo USB-C pod panelem, 28 × 8,5 mm | Sam fornir się tam nie utrzyma. **Zaślepka 08** + kawałek nr 5 |
| Styk połówek 03A/03B | Szpachlówka i fornir na wierzch, nie będzie widoczny |
| Rowek między ramą a listwą 03C | Wklej 03C na stałe, szpachlówka i fornir na wierzch |
| Mały otwór Ø2,5 na górze przy styku połówek | Szpachlówka i fornir na wierzch |
| 3 śruby M3 na górze | Zostaw dostępne, bo trzymają pokrywę. Czarne łby w otworach Ø7 |
| Szczelina wokół pokrętła | Zostaw: to miejsce na palce i luz pokrętła |

### Zaślepka gniazda USB-C (08)

![Zaślepka na lustrze](out/gcode_petg/08_zaslepka_usb.png)

- Plik: [`08_zaslepka_usb.gcode`](out/gcode_petg/08_zaslepka_usb.gcode), ok. 10 min i 1,5 g PETG. Tylko brim, bez podpór.
- Ma 6 mm głębokości. Wtyk zaczyna się według modelu 8 mm za licem, więc zostaje 2 mm luzu.
  Miejsca gniazda w głąb nie mierzyliśmy, dlatego **najpierw przymierz zaślepkę z wpiętym wtykiem**.
  Gdy opiera się o wtyk, spiłuj jej tył.
- Mocowanie: pasek taśmy dwustronnej piankowej 1 mm (ok. 4 × 22 mm) w cofnięciu pod spodem. Weź
  zwykłą taśmę, nie mocną VHB, bo zaślepkę trzeba czasem wyjąć.
- **Wyjmowanie:** podważ cienkim nożykiem od strony pokrętła. Zrób to zawsze **przed** wyjęciem panelu,
  bo wtyk wychodzi tą samą drogą.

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

1. Oczyść i **sklej ramę** 03A + 03B, wklej **03C** na stałe, wtop wtopki ([SKLADANIE.md](SKLADANIE.md)).
   Fornir idzie na pustą ramę, przed włożeniem ekranu.
2. Zaszpachluj styk i rowek przy 03C. Zmatow całość papierem 120–180, na płaskim klocku.
3. **Pomaluj na czarno** skosy, narożniki, spód i wnętrze okien. Z płaskich pól, na które przyjdzie klej,
   zeszlifuj farbę.
4. Przyklej **boki**, potem **górę**. Dociśnij deską przez papier do pieczenia. Po związaniu odetnij zapas
   nożykiem i zeszlifuj równo z początkiem skosu, zawsze ruchem **od forniru w stronę plastiku**.
5. Przyklej **lico jednym arkuszem, bez wycinania okien**. Rama licem w dół na fornirze, na równym blacie,
   z obciążeniem na całym obwodzie. Klej tylko na plastiku, cienko.
6. Po związaniu wytnij okna od tyłu, prowadząc nożyk po krawędzi plastiku. Kilka lekkich
   przejść zamiast jednego mocnego. Wąskie paski przy bokach tnij na końcu.
7. **Nie wyrzucaj odpadu z okna panelu.** Z miejsca nad gniazdem USB-C wytnij kawałek nr 5 i naklej na
   zaślepkę 08 osobno, na stole. Rysunek słoja będzie ciągły, a klej nie złapie zaślepki z ramą.
8. W górze wytnij 3 otwory Ø7 nad śrubami M3. Łeb ma opierać się o plastik, nie o fornir.
9. Szlif 180 → 240 wzdłuż słoja i 3–4 cienkie warstwy lakieru.
10. Sprawdź, czy panel przycisków i pokrętło wchodzą bez tarcia. Dopiero teraz wkładaj ekran.

Okleina 0,6 mm powiększa ramę o tyle samo z przodu, z góry i z boków. Sąsiednie części tego nie odczują,
a panel będzie cofnięty za lico o ok. 2,1 mm zamiast 1,5 mm.

---

Szablony i zaślepkę generuje `python fornir.py` z wymiarów w `params.py`.
