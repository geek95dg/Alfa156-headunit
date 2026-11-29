# PCB zasilania buforowanego — dwie płytki do samodzielnego wytrawienia

Zasilanie buforowane z [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md)
(dalej: ZB) przeniesione z „pająka" na dwie jednostronne płytki drukowane,
które trawisz w domu. Elementy dyskretne (przekaźnik ładowania, TVS,
kondensator, dzielnik pomiarowy, bezpieczniki odgałęzień) są wlutowane;
moduły kupne (2 × XY-SK120, 2 × XH-M603, XH-M609, przetwornica step-up 20 V,
bucki 5 V) podłączasz do zacisków śrubowych albo przewodami — więc budujesz
i wymieniasz je **etapami**, bez lutownicy przy każdej zmianie.

| Plik | Co zawiera |
|------|-----------|
| [`../schematics/pcb_power_schematic.svg`](../schematics/pcb_power_schematic.svg) | schemat ideowy obu płytek + otoczenie (dwie gałęzie ładowania; pod deską blok wejściowy pary 10 mm², LVD, gałąź F14 → KA → wzmacniacz), tabela zacisków |
| [`../schematics/pcb_power_layout.svg`](../schematics/pcb_power_layout.svg) | rozmieszczenie elementów 1:1, opisy zacisków, BOM, wiercenie |
| [`../schematics/pcb_power_etch.svg`](../schematics/pcb_power_etch.svg) | **mozaika miedzi 1:1 do wydruku** + widok kontrolny + proces trawienia |
| [`../schematics/png/pcb_power_etch_600dpi.png`](../schematics/png/pcb_power_etch_600dpi.png) | ta sama mozaika jako **PNG 600 dpi do druku 1:1** (A4, czarna miedź, rozdzielczość zapisana w pliku) — dla drukarek, którym SVG skaluje się „po swojemu” |
| [`../schematics/gen_pcb_power.py`](../schematics/gen_pcb_power.py) | generator trzech powyższych — po zmianie projektu popraw i wygeneruj ponownie |
| [`../schematics/png/pcb_power_schematic.png`](../schematics/png/pcb_power_schematic.png) | ten sam schemat ideowy w PNG — do podglądu na telefonie; render [`../schematics/render_png.py`](../schematics/render_png.py). |

Generator sam sprawdza spójność sieci i prześwity (uruchom
`python3 schematics/gen_pcb_power.py` — błędy projektu przerywają generację).

Rastrową kopię schematu ideowego i mozaikę do druku robi
`python3 schematics/render_png.py` (wynik w `schematics/png/`, szczegóły
w [`../schematics/README.md`](../schematics/README.md#eksport-do-png);
samą mozaikę: `--print`). Mozaikę drukujesz z `pcb_power_etch.svg` albo
z `pcb_power_etch_600dpi.png` — oba są 1:1; podglądów 192 dpi
(`render_png.py --all`) do trawienia nie używaj. Zawsze skala 100 %
i kontrola linijki 50 mm (§6).

---

## Spis treści

1. [Co jest na której płytce](#1-co-jest-na-której-płytce)
2. [Przetwornica step-up 20 V — poza płytkami](#2-przetwornica-step-up-20-v--poza-płytkami)
3. [Decyzje projektowe](#3-decyzje-projektowe)
4. [Co celowo pominięto (anty-overkill)](#4-co-celowo-pominięto-anty-overkill)
5. [Lista zakupowa płytek](#5-lista-zakupowa-płytek)
6. [Trawienie krok po kroku](#6-trawienie-krok-po-kroku)
7. [Montaż i budowa etapami](#7-montaż-i-budowa-etapami)
8. [Kontrola przed zabudową](#8-kontrola-przed-zabudową)

---

## 1. Co jest na której płytce

Płytki stoją w dwóch miejscach, zgodnie z podziałem z ZB §8a (w bagażniku
tylko bank i ładowanie, z przodu wszystko, co zasila odbiorniki, między nimi
jedna para 10 mm²):

| Płytka | Gdzie | Co obsługuje |
|--------|-------|--------------|
| **A** — ładowanie | **bagażnik**, przy koszach banku, obok ładowarek | strona pojazdu toru ładowania (TVS, C1, K1) |
| **B** — dystrybucja | **skrzynka pod deską** po stronie pasażera, obok M910q, **za LVD** | sześć odgałęzień szyny buforowanej (F8–F11, F13, F15) i dzielnik pomiaru banku |

Numery przewodów odpowiadają §2 [`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md)
(wersja docelowa). W wariancie testowym (§10 tamże) te same przewody płytki A
mają numery 3, 5 i 5a zamiast 3, 6 i 6a.

### Płytka A — tor ładowania, strona pojazdu (100 × 75 mm)

Realizuje przewody **3, 6 i 6a** (§2.1; w §10: 3, 5, 5a) jako ścieżki:

```
X1 (+AKU za F1 20 A) → D5 (TVS) + C1 → K1 (styk 30 → 87)
   → X2.1 → XY-SK120 #1 IN+
   → X2.2 → XY-SK120 #2 IN+
```

| Zacisk | Podłączenie | Przewód (§2.1) |
|--------|-------------|-----------------|
| X1.1 / X1.2 | „+" z F1 20 A (6 mm²) · masa (opcjonalna — główna masa idzie śrubą M4) | 2 |
| X2.1 / X2.2 | IN+ XY-SK120 #1 / IN+ XY-SK120 #2 (2,5 mm², ≤ 1 m każdy) | 6 / 6a |
| X6.1 / X6.2 | zapłon albo D+ przez FK 1 A (cewka K1; przewód 0,75 mm² wraca z przodu, FK przy wpięciu, np. ISO A7) · przelot sygnału dalej — **tylko gdy X6.1 = zapłon/ACC**; przy D+ X6.2 zostaje wolny, a PC817 bierze zapłon/ACC osobno z przodu (ISO A7) | 4 |
| GND M4 | oczko 6 mm² → punkt masy przy banku | — |

Na płytce **nie ma** ładowarek, XH-M603, wkładek FC1/FC2 ani F12. Przez
nie płyną prądy od strony banku — przy F12 do ok. 2,2 kA zwarciowo — których
ścieżka na laminacie nie ma prawa nieść. Stoją obok, na przewodach 2,5 mm²
i 6 mm² (za F12 = MIDI 30 A), dokładnie jak w §2.1 [`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md).
Masy obu XY-SK120 (wejście = wyjście, brak izolacji) i obu XH-M603 idą
**prosto do punktu masy przy banku**, nie przez płytkę (ZB §5.6).

K1 to **przekaźnik PCB T90 (SLA-12VDC-SL-A, 30 A)** wlutowany w płytkę —
zastępuje przekaźnik z podstawką. Datasheet Songle podaje **okrągłe**
otwory (styki Φ2,0, cewka Φ1,0) — bez slotów, zwykłe wiertła. Pady COM-A
i NC są wiercone, ale zostają wolne, więc pasują warianty 4-, 5- i 6-pinowe.
Przez styk płynie do **13 A** (dwie ładowarki przy kluczyku na ON, ZB §5.4)
— 43 % nominału styków.

Cewkę K1 lepiej zasilać z D+ (ZB §5.4) — ładowanie rusza dopiero przy
pracującym silniku. Wtedy **nie** używaj przelotu X6.2: D+ na wejściu
PC817 dałoby Arduino „zapłon wyłączony" przy kluczyku na ON aż do
uruchomienia silnika (M910q zostaje w S3), a transoptor dociążyłby obwód
lampki ładowania.

**D5 = SMCJ20CA** w obudowie SMC (DO-214AB) — SMD, lutowana **od strony
miedzi** na dwóch padach bez otworów. Dawna osiowa 1.5KE33CA ogranicza
dopiero przy ok. 45 V, a XY-SK120 przyjmuje najwyżej 36 V (ZB §5.8). Pady
3,4 × 2,6 mm w rozstawie 7,0 mm to przyjęcie z typowych land patternów SMC —
**porównaj z kartą kupionej diody przed trawieniem**.

### Płytka B — dystrybucja pod deską, za LVD (100 × 60 mm)

Stoi w **skrzynce pod deską** (ZB §8a), za XH-M609. Rozdziela szynę za
LVD na sześć odgałęzień i zastępuje osobną listwę bezpiecznikową. Zasilanie
przychodzi jedną parą 10 mm² z bagażnika: blok L+ banku → **F7 MIDI 40 A** →
10 mm² czerwony → blok wejściowy w skrzynce → XH-M609 → X8.1.

```
blok wejściowy (10 mm² z F7 40 A) ─┬─ XH-M609 VIN+ … VOUT+ → X8.1 → SZYNA
                                   │      → F8 X9 · F9 X10 · F10 X11 · F11 X12 · F13 X13 · F15 X14
                                   └─ F14 ATO 20 A → KA → wzmacniacz   (poza płytką, PRZED LVD)
przewód 18 z bloku L+ (1 A przy banku) → J1.1 → R5/R6 → J1.2 → ADC sensor-huba
```

| Zacisk | Gałąź | Bezpiecznik | Przewód (§2.3–§2.4) |
|--------|-------|-------------|---------------------|
| X8.1 / X8.2 | wejście z XH-M609 VOUT+ · masa → gwiazda przodu | — (F7 MIDI 40 A przy bloku L+ banku, przed parą 10 mm²) | 21 / 22 |
| X9 | przetwornica step-up 20 V IN+ | **F8**: 10 A | 23 |
| X10 | LM2596 IN+ (podświetlenie panelu) | **F9**: 2 A | 27 |
| X11 | MP1584 IN+ (logika, Arduino Nano) | **F10**: 3 A | 28 |
| X12 | AUX 12 V (moduł przekaźników, hub USB) | **F11**: 5 A | 29 |
| X13 | wstrzykiwacz 5 V telefonu (opcja, ZB §14.6) | **F13**: 2 A | 30 |
| X14 | cewka KA — przez styk NO modułu przekaźnika 5 V zasilanego z portu USB M910q | **F15**: 1 A | 30a |
| J1.1 | **wejście pomiaru**: osobny przewód 0,5 mm² z bloku L+ banku (1 A przy banku) | — | 18 |
| J1.2 / J1.3 | V_BANK → ADC sensor-huba (Nano #2) · GND sygnałowa | — | — |

**F13 i F15 są teraz na płytce** (wcześniej F13 była oprawką inline obok
płytki, a F15 osobną wkładką): obie gałęzie są krótkie i małoprądowe,
a płytka i tak stoi tuż przy odbiornikach.

**J1 bierze pomiar z osobnego przewodu, nie z szyny.** LVD i szyna za nim
widzą napięcie banku minus spadek na parze 10 mm² (pętla ≈ 15,5 mΩ: ok.
0,31 V przy 20 A, 0,1 V przy samym komputerze, 5 mV w S3 — ZB §8a.1).
Przewód 18 nie przewodzi prądu, więc dzielnik R5/R6 dostaje napięcie banku
**bez spadku na czerwonym 10 mm²**. Masą odniesienia jest gwiazda przodu
(X8.2 / J1.3), więc spadek na czarnym powrocie zostaje: ~0,05 V przy samym
PC, ~0,16 V przy 20 A, praktycznie zero w S3 (ZB §8a.2).

**Gałąź wzmacniacza nie wchodzi na płytkę.** F14 (ATO 20 A w hermetycznej
oprawce inline na 4–6 mm²) siedzi na bloku wejściowym **przed** LVD, za nią
przekaźnik KA (Bosch 0 332 209 150, 30 A) i +12 V wzmacniacza — prąd
szczytowy ~8–10 A, którego ścieżka płytki B nie musi nieść (ZB §8.1). ATO
wystarcza, bo na końcu pary 10 mm² prąd zwarciowy to szacunkowo 500–600 A
(12,8 V / ok. 20 mΩ pętli, banku i styków) — poniżej ok. 1 kA zdolności
wyłączania ATO. Cewkę KA zasila X14 (F15, **za** LVD) przez moduł 5 V z USB
M910q: wzmacniacz gra tylko, gdy BCM pracuje i bank jest powyżej progu LVD.

Wyłącznik główny **S1** to rozłącznik masy banku (ZB §8.4) — siedzi
w bagażniku, w przewodzie P− → punkt masy, nie w torze „+”, więc płytka B
go nie widzi.

Bezpieczniki to zwykłe **wkładki nożowe ATO** w pionowych oprawkach PCB
(otwory Φ2,0 w rozstawie 9,2 mm — standard potwierdzony w bibliotece KiCad;
czop centrujący Φ2,4), sześć w rzędzie co 12 mm. Dzielnik **R5/R6 =
100 kΩ/27 kΩ 1 % + C7 100 nF** realizuje pomiar napięcia banku z ZB §13.4
(15 V → 3,2 V na ADC).

**Minusy modułów** idą prosto do swojej gwiazdy, nie przez płytki — przez
płytki nie płynie żaden prąd powrotny odbiorników: w bagażniku XY-SK120
i XH-M603 do punktu masy przy banku, pod deską XH-M609, step-up, bucki,
Arduino, moduły przekaźników i wzmacniacz do **gwiazdy przodu**, która
wraca do banku wyłącznie czarnym 10 mm² i **nie** jest połączona
z karoserią (ZB §8.3).

---

## 2. Przetwornica step-up 20 V — poza płytkami

Komputer zasila **przetwornica step-up 1200 W / 20 A (8–60 V → 12–80 V) ustawiona na 20,0 V** (ZB §3)
— otwarta płytka z dwoma radiatorami i potencjometrami. Stoi w skrzynce pod
deską, **tuż przy M910q** i płytce B, więc odcinek 20 V ma tylko ok.
0,5–1 m (4 mm² z zapasem). Na płytce B ma zacisk X9 za wkładką **F8 10 A**
(65 W przy 11,0 V to ok. 6,6 A wejścia). Powtórzone tu najważniejsze:

- nastawy: **wyjście 20,0 V**, próg wejścia (UVLO) **10,5 V**, potencjometry
  po nastawieniu zabezpieczone lakierem (ZB §3),
- moduł **nie ma ochrony przed odwrotną polaryzacją ani zwarciem wyjścia** —
  F8 na wejściu i **5 A** przy wyjściu są obowiązkowe,
- sprawdzasz każdą sztukę: bez obciążenia **19,9–20,5 V**, przy ~60 W
  ≥ 19,8 V na wyjściu i ≥ 19,5 V na wtyku, powtórka przy wejściu 11,0 V,
  temperatura < 60 °C po 30 min, prąd jałowy zapisany (ZB §3.4),
- limit RAPL **nie jest potrzebny** (ZB §3.5a zostaje jako opcja),
- kondensatory 470 µF low-ESR na wyjściu (ZB §3, §3.2b; bez NTC, bo M910q
  wraca z S3 przy zimnym termistorze) — w linii, poza płytką,
- skrzynka wentylowana — moduł oddaje 3–7 W radiatorami (ZB §3.5).

Wcześniejsze wydania tego dokumentu stawiały przetwornicę w bagażniku
(ok. 4 m przewodu 20 V do przodu) i opisywały zalewany moduł 200 W bez
regulacji; obowiązuje moduł z ZB §3, pod deską.

---

## 3. Decyzje projektowe

### Dwie XY-SK120, każda z własnym XH-M603 w torze

XH-M603 ma przekaźnik **wewnątrz**, w torze DC-IN+ → OUT+ (bez wolnego styku
COM/NO), i mierzy napięcie **po stronie OUT** — tam, gdzie wisi bank. Gdyby
OUT sterował cewką osobnego przekaźnika mocy, po zadziałaniu napięcie na OUT
spadłoby do zera przez cewkę → moduł widzi „pusty akumulator" → zwiera
z powrotem → **oscylacja kilka razy na sekundę, styki umierają**. W torze
ładowania (do czego moduł zaprojektowano) wszystko się zgadza.

Płytka modułu wytrzymuje realnie ok. **8 A** (oszacowanie z oględzin, nie
karta). Dwie ładowarki dają razem 10 A, więc **jeden XH-M603 na każdą
XY-SK120** — każdy niesie 5 A, 62 % granicy (ZB §6.3). Przy przebiciu jednej
ładowarki oba XH-M603 widzą to samo napięcie banku i przy 15,30 V rozwierają
oba. Progi: rozwarcie 15,30 V, powrót 14,00 V.

> **Zmierz temperaturę zacisków XH-M603 przy 5 A przez 30 min** przed
> zabudową (ZB §11 Etap 1). Obciążalność ~8 A jest oszacowaniem.

### Bez diody blokującej i bez przekaźnika K2

XY-SK120 to **buck-boost**: z 12,5–14,7 V z instalacji robi 14,40 V w obie
strony, więc nie potrzebuje wejścia wyższego od CV, a dawna dioda MBR2545CT
z radiatorem odpada (ZB §5.1). Przepływ wsteczny na postoju zatrzymuje
rozwarty K1; czy XH-M603 bez zasilania ma rozwarty przekaźnik i nie bierze
prądu z banku — to **przyjęcie**, które potwierdza test ZB §6.4 pkt 6.

### Pozostałe

| Decyzja | Powód |
|---------|-------|
| F1 = 20 A | ładowarki biorą z instalacji 11,9–13,0 A; 15 A pracowałoby na 80–87 % (ZB §8.1) |
| K1 = przekaźnik PCB T90 zamiast przekaźnika z podstawką | wlutowany, tańszy (3–6 zł), styki 30 A; podstawka i fastony odpadają |
| D5 = SMCJ20CA (SMD) | Vc poniżej 36 V wejścia XY-SK120 (ZB §5.8) |
| F8 = 10 A | M910q do 65 W bez limitu RAPL: 6,6 A przy 11 V |
| Płytka B pod deską, za LVD | z bagażnika idzie jedna para 10 mm² (ZB §8a); wkładki odgałęzień stoją przy odbiornikach, na początku krótkich odcinków |
| Odgałęzienia F8–F11, F13, F15 na płytce B | zastępują listwę bezpiecznikową (40–70 zł) dla tych obwodów; F1, F7, F12, FC1/FC2, FK, **FB1…FB7** i 1 A przewodu pomiarowego zostają inline przy źródłach, F14 inline przy bloku wejściowym |
| J1 z osobnego przewodu pomiarowego | szyna za LVD jest pod deską, za parą 10 mm² — jej napięcie zawiera spadek do ~0,3 V; J1 usuwa część na „+” (na czarnym powrocie do ~0,16 V zostaje) |
| Ścieżki AKU / CHGIN wzmocnione drutem 2,5 mm² | do 13 A przez płytkę A |

---

## 4. Co celowo pominięto (anty-overkill)

| Element | Dlaczego go nie ma |
|---------|--------------------|
| **Dioda blokująca + radiator** | XY-SK120 to buck-boost (§3) |
| **K2 + dioda gasząca + zworka** | XH-M603 pracuje w torze, nie jako pilot (§3) |
| **XH-M603, FC1/FC2, F12 na płytce** | prądy od strony banku — oprawki inline przy banku (§1) |
| **Drugi TVS** | jeden na wejściu wystarcza; za bankiem szyna jest buforowana samym bankiem |
| **Kondensator na szynie za LVD** | bank 35,7 Ah o rezystancji ok. 5,75 mΩ (ZB §4.4) to kondensator, jakiego nie kupisz |
| **470 µF na wyjściu step-upu (bez NTC)** | tylko przy „czkawce” (ZB §3.2b) — wtedy w linii, poza płytką |
| **Kompensacja temperaturowa ładowania** | XY-SK120 nie ma wejścia NTC (w dostępnych materiałach) — CV przestawiasz sezonowo (ZB §5.5) |
| **F14 i przekaźnik KA na płytce** | gałąź F14 ATO 20 A → KA → wzmacniacz idzie z bloku wejściowego pod deską, **przed** LVD, inline (~10 A szczytowo); na płytce jest tylko zasilanie cewki KA — X14 za F15 1 A, kluczowane modułem 5 V z USB M910q (ZB §8.1, SCHEMATY §2.6); płytka wzmacniacza nie ma REM |
| **Woltomierz z bocznikiem 50 A** | dzielnik R5/R6 + ADC sensor-huba pokazuje napięcie banku w BCM (z przewodu pomiarowego, bez spadku na czerwonym 10 mm²) |
| **Metalizacja otworów, druga warstwa, soldermaska** | jednostronna, THT (poza D5), ścieżki mocy 4–8 mm, sygnałowe ≥ 1,5 mm, prześwity ≥ 0,65 mm (pilnuje ich generator) — projekt od początku pod trawienie w domu |

---

## 5. Lista zakupowa płytek

Elementy **wlutowywane** (moduły kupujesz wg
[`LISTA_ZAKUPOWA.md`](LISTA_ZAKUPOWA.md)):

| # | Element | Ilość | Cena (PLN) |
|---|---------|-------|-----------|
| 1 | Laminat FR4 jednostronny 100 × 160 mm (starczy na obie płytki: 75 + 60 mm) albo 2 × 100 × 75 | 1–2 | 8–16 |
| 2 | Przekaźnik **SLA-12VDC-SL-A** (T90, 30 A, PCB) | 1 | 3–6 |
| 3 | **SMCJ20CA** (TVS dwukierunkowy, SMC) | 1 | 2–5 |
| 4 | **1N4007** | 1 | 0,5 |
| 5 | **470 µF / 35 V low-ESR 105 °C** (Φ10, raster 5) | 1 | 3–6 |
| 6 | Rezystory 1 %: **100 kΩ, 27 kΩ** | 2 | 1–2 |
| 7 | Kondensator **100 nF** | 1 | 0,5 |
| 8 | Złączki **KF7.62-2P** (X1, X2, X8, X9) | 4 | 6–12 |
| 9 | Złączki **KF301-2P** (X6, X10–X14) | 6 | 6–12 |
| 10 | Złączka **KF301-3P** (J1: pomiar, V_BANK, GND) | 1 | 1–3 |
| 11 | Oprawki bezpiecznika **ATO PCB pionowe 2-pin** (albo pary klipsów) | 6 | 12–24 |
| 12 | Wkładki ATO: 10 A, 5 A, 3 A, 2 A × 2, 1 A + zapas | kpl. | 8–12 |
| 13 | Śruba M4 + nakrętka + oczko 6 mm² (masa płytki A) | 1 | 2–4 |
| 14 | Słupki/tulejki nylonowe M3 | 8 | 6–12 |
| 15 | Drut miedziany 2,5 mm² do wzmocnienia ścieżek | ~0,5 m | 2–4 |
| 16 | Środek do trawienia (B327 / FeCl₃), papier kredowy, aceton | kpl. | 15–30 |
| | **Razem płytki** | | **~74–147** |

Przy budowie na płytkach **wykreśl** z [`LISTA_ZAKUPOWA.md`](LISTA_ZAKUPOWA.md)
przekaźnik K1 z podstawką (poz. 4) i listwę bezpiecznikową (poz. 5).
Wszystko inne — ładowarki, XH-M603, XH-M609, step-up, para 10 mm² z F7
MIDI 40 A, blok wejściowy i skrzynka pod deską, F1, F12, FC1/FC2, FK,
FB1…FB7, 1 A przewodu pomiarowego, F14 ATO 20 A z oprawką i przekaźnik KA —
kupujesz według tamtej listy.

---

## 6. Trawienie krok po kroku

Cały proces jest nadrukowany na
[`pcb_power_etch.svg`](../schematics/pcb_power_etch.svg). Najważniejsze:

1. **Drukuj 1:1** z `pcb_power_etch.svg` albo
   `png/pcb_power_etch_600dpi.png` (600 dpi, czarna miedź) — drukarka
   laserowa, skala **100 % / „rzeczywisty rozmiar”**, **bez „dopasuj do
   strony”**, i **zmierz linijkę kontrolną** — 50 mm ± 0,5. Bez tego
   rozstawy 7,62/9,2 mm nie trafią.
2. Orientacja jest już właściwa dla termotransferu (widok od strony
   elementów, toner do miedzi): na papierze „BCM-A"/„BCM-B" są
   **lustrzane** i tak ma być — **niczego nie odbijaj** ani w programie,
   ani w sterowniku drukarki. Kontrola po wytrawieniu: napis czyta się
   poprawnie, patrząc na miedź.
3. Wiercenie wg tabeli na arkuszu (1,0 / 1,2 / 1,3 / 1,5 / 2,0 / 2,4 /
   3,2 / 4,5 mm). Zaczynaj 1,0 i rozwiercaj — pady bez metalizacji lubią
   uciekać spod większych wierteł. Pady D5 (SMD) **nie** są wiercone.
4. **Ścieżki mocy pocynuj grubo i przylutuj wzdłuż nich drut 2,5 mm²**
   (AKU i CHGIN na płytce A — do 13 A, ZB §5.4: 11,9–13,0 A; BUS
   i gałąź F8 na płytce B). Miedź liczona z zapasem dla 13,6 A
   (2 × 72 W / 0,88 / 12,0 V — przypadek ostrzejszy niż w ZB §6.3):
   sama miedź 35 µm na 6 mm ścieżki grzałaby się wtedy o ok. 27 °C
   (IPC-2221), w ciepłym bagażniku to
   za dużo; z drutem 2,5 mm² tor jest zimny. BUS (8 mm, szczytowo ok.
   10,5 A — wzmacniacz idzie obok płytki, przed LVD) i F8 (6 mm, 6,6 A)
   wystarczają same — drut to zapas.
5. Po wytrawieniu: omomierz między sąsiednimi sieciami (zwarcia po
   transferze) i ciągłość każdej ścieżki.

Otwory montażowe są **odizolowane od miedzi** — montuj na słupkach
nylonowych, żeby nie zrobić drugiej drogi masy przez karoserię (masa
wyłącznie: płytka A śrubą M4 do punktu masy przy banku, płytka B przez
X8.2 do gwiazdy przodu).

---

## 7. Montaż i budowa etapami

Kolejność pod budowę „sukcesywnie", każdy etap kończy się działającym
układem:

| Etap | Co robisz | Co działa po etapie |
|------|-----------|---------------------|
| **1** | Trawisz i uzbrajasz **płytkę B**. W skrzynce pod deską: blok wejściowy na czerwonym 10 mm² (F7 MIDI 40 A stoi jako pierwsza na bloku L+ banku (ZB §8a.3); wkładkę wkładasz na końcu (ZB §11 Etap 4)), XH-M609 VOUT+ → X8.1, X8.2 i czarny 10 mm² do gwiazdy przodu, step-up → X9, LM2596 → X10, MP1584 → X11, AUX → X12 | cała dystrybucja pod deską |
| **2** | Przewód pomiarowy 18 (0,5 mm², 1 A przy bloku L+) → J1.1, J1.2/J1.3 → ADC sensor-huba (ZB §13.4: `BATT:` w sketchu, progi w `battery.py`) | BCM widzi napięcie banku bez spadku na „+” (dokładnie w S3) |
| **2a** | Opcje: wstrzykiwacz telefonu → X13 (F13), moduł 5 V na USB M910q + cewka KA → X14 (F15), gałąź F14 → KA → wzmacniacz z bloku wejściowego (ZB §8.1) | audio i telefon |
| **3** | Trawisz i uzbrajasz **płytkę A** (bagażnik). Na stole ustawiasz i sprawdzasz **obie** XY-SK120 i **oba** XH-M603 (ZB §11 Etap 1, z testem §6.4 pkt 6). Podłączasz K1 pod zapłon / D+ (przez FK 1 A z przodu), ładowarki pod X2.1 / X2.2, gałęzie z FC1/FC2, przewód przez F12 do bloku L+ | ładowanie z warstwą nadnapięciową |

> ⚠ **Ładowarek nie podłączaj do banku w aucie bez XH-M603.** To jedyna
> warstwa, która łapie przebitą ładowarkę (ZB §6.1) — zworka „na chwilę”
> zostaje zwykle na lata. Jeśli XH-M603 jeszcze nie ma, pomiń etap 3:
> płytka B i bank pracują bez ładowania z alternatora, a bank doładowujesz
> ładowarką sieciową AGM.

Etapy 1–2a nie dotykają toru ładowania, etap 3 nie dotyka dystrybucji —
w każdej chwili masz jeżdżące auto.

---

## 8. Kontrola przed zabudową

```
Płytka A (zasilacz laboratoryjny, bez banku i bez auta)
[ ] zwarcia: omomierz między AKU / CHGIN / ACC / GND
[ ] 12 V na X6.1 → K1 klika, napięcie z X1.1 pojawia się na X2.1 i X2.2
[ ] spadek X1.1 → X2.1 przy 6 A: dziesiątki mV, styk i ścieżka nie grzeją się
[ ] TVS: OL w obu kierunkach w trybie testu diody (dwukierunkowa — ZB §5.8)
[ ] pady D5 przylutowane od strony miedzi, bez mostka cyny do sąsiednich sieci

Moduły obok płytki A
[ ] XY-SK120 × 2: CV 14,40 V (±0,02 V), CC 5,0 A, OVP 15,0 V, wyjście ON
[ ] XH-M603 × 2: na zasilaczu 15,30 V rozwiera, 14,00 V zwiera (3 próby,
    ±0,05 V); 12,6 V tylko na OUT → ciemny, rozwarty, < 1 mA (ZB §6.4)

Płytka B
[ ] zwarcia między BUS / F8O–F15O / SENSE / SIG / GND
[ ] V_BANK: przy 12,60 V na J1.1 (SENSE) → 2,68 V na J1.2 (dzielnik 27/127)
[ ] SENSE i BUS to osobne sieci: omomierz J1.1 ↔ X8.1 = przerwa
[ ] każda z sześciu gałęzi (X9–X14): napięcie dopiero po włożeniu wkładki
[ ] X14 → moduł 5 V → cewka KA: KA klika tylko przy działającym M910q

W aucie, po montażu pary 10 mm²
[ ] przy ~20 A różnica J1.1 − X8.1 ≈ 0,15–0,25 V (czerwony 10 mm² + F7 + styk LVD), w S3 ≈ 0 (ZB §8a.1)
[ ] gwiazda przodu ↔ karoseria: przerwa (przy odpiętym czarnym 10 mm²)

Przetwornica step-up 20 V — pełny test ZB §3.4
[ ] bez obciążenia 19,9–20,5 V
[ ] 30 min ~60 W przy wejściu 12,6 V ORAZ 11,0 V: wyjście ≥ 19,8 V,
    na wtyku M910q ≥ 19,5 V, obudowa < 60 °C
```

Dalej obowiązuje procedura pierwszego uruchomienia ZB §11 (etapy 2–7).

---

## Powiązane dokumenty

| Dokument | Zakres |
|----------|--------|
| [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) | architektura, nastawy, budżet energetyczny |
| [`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) | numery przewodów §10 — zaciski płytek odwołują się do nich |
| [`WDROZENIE_TESTOWE.md`](WDROZENIE_TESTOWE.md) | wariant testowy, który te płytki porządkują |
| [`LISTA_ZAKUPOWA.md`](LISTA_ZAKUPOWA.md) | pozycje wspólne (moduły, przewody, bezpieczniki inline) |
