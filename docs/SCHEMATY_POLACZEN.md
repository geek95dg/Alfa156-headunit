# Schematy połączeniowe — jak to pospiąć w całość

Praktyczny przewodnik montażowy: co z czym połączyć, jakim przewodem, przez
jaki bezpiecznik i w jakiej kolejności. Uzupełnia schematy blokowe
(architektura) o poziom **zacisk po zacisku**.

| Rysunek | Co pokazuje |
|---------|-------------|
| [`wiring_power_modules.svg`](../schematics/wiring_power_modules.svg) | Moduły zasilania — każdy zacisk podpisany, przekroje, bezpieczniki, masy; numery przewodów jak w tabelach §2 (przy rozbieżności obowiązują tabele) |
| [`wiring_vehicle_arduino.svg`](../schematics/wiring_vehicle_arduino.svg) | Sygnały pojazdu → układy dopasowujące (PC817, dzielniki) → Arduino |
| [`wiring_usb_av.svg`](../schematics/wiring_usb_av.svg) | USB, wyświetlacze, audio, kamery |
| [`vehicle_layout_m910q.svg`](../schematics/vehicle_layout_m910q.svg) | Rozmieszczenie w aucie — strefy montażu, trasy kablowe, bilans masy |
| [`esp32_display_wiring.svg`](../schematics/esp32_display_wiring.svg) | Wyświetlacz pomocniczy 1,8" — dziesięć wejść przez PC817, panel ST7735 po SPI, zasilanie z +15 |

Schematy blokowe (co i dlaczego): [`../schematics/README.md`](../schematics/README.md).
Dobór podzespołów i nastawy: [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md).

---

## Spis treści

1. [Konwencje](#1-konwencje)
2. [Tabela połączeń — zasilanie](#2-tabela-połączeń--zasilanie)
3. [Tabela połączeń — sygnały pojazdu](#3-tabela-połączeń--sygnały-pojazdu)
4. [Tabela połączeń — Arduino](#4-tabela-połączeń--arduino)
5. [Tabela połączeń — USB, obraz, audio](#5-tabela-połączeń--usb-obraz-audio)
6. [Bezpieczniki — zestawienie](#6-bezpieczniki--zestawienie)
7. [Masy](#7-masy)
8. [Kolejność montażu](#8-kolejność-montażu)
9. [Lista kontrolna przed pierwszym załączeniem](#9-lista-kontrolna-przed-pierwszym-załączeniem)
10. [Tabela połączeń — wariant testowo-rozwojowy](#10-tabela-połączeń--wariant-testowo-rozwojowy)
11. [Wyświetlacz pomocniczy 1,8" na ESP32](#11-wyświetlacz-pomocniczy-18-na-esp32)

---

## 1. Konwencje

### Kolory na schematach

| Kolor | Znaczenie |
|-------|-----------|
| Czerwony gruby | zasilanie 12 V (moc) |
| Pomarańczowy | zasilanie 5 V |
| Czarny | masa |
| Niebieski | sygnał logiczny |
| Niebieski przerywany | sygnał sterujący (ACC, NTC, cewka KA) |
| Zielony | USB |
| Fioletowy | obraz (DisplayPort / HDMI / AHD) |
| Bordowy | audio analogowe |

### Kolory przewodów w aucie — propozycja

Repozytorium nie narzuca kolorystyki, ale warto się jednej trzymać — przy
diagnostyce po roku od montażu to oszczędza godziny:

| Obwód | Kolor |
|-------|-------|
| +12 V stałe (przed LVD: ładowanie, bank, para 10 mm² do przodu) | czerwony |
| +12 V buforowane (za LVD, płytka B) | czerwono-biały |
| +12 V odgałęzień w skrzynce pod deską (za F8–F15) | pomarańczowy |
| +5 V | żółty |
| +20 V do M910q | brązowy |
| Masa (w tym powrót 10 mm² do banku) | czarny |
| Sygnały do Arduino | szary / niebieski |
| Zapłon / D+ (sterowanie K1, sygnał) | zielony |

### Zaciski na rysunkach

Zaciski są narysowane **na krawędziach obudów** i ponumerowane.
**Obowiązuje numeracja z tabel poniżej** (6/6a, 7/7a, bloki L+/L−/P+/P−,
FC1/FC2, F12). [`wiring_power_modules.svg`](../schematics/wiring_power_modules.svg)
używa tej samej numeracji i ma na dole tabelę zgodności z numeracją
wariantu testowego §10.

---

## 2. Tabela połączeń — zasilanie

Wartości wkładek, przekroje i nastawy pochodzą z
[`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) (dalej: ZB) — przy
rozbieżności obowiązuje tamten dokument.

**Podział:** w **bagażniku, przy koszach** stoją tylko bank (FB1…FB7, bloki
L+/L−/P+/P−), tor ładowania (F1 przy rozruchowym, K1, 2 × XY-SK120,
2 × XH-M603, FC1/FC2, F12, płytka A), rozłącznik masy S1 i bezpiecznik
główny **F7 MIDI 40 A**. Do przodu idzie **jedna para 10 mm²** (czerwony
z F7, czarny powrót do punktu masy przy banku) plus cienkie przewody
sygnałowe: cewka K1 i pomiar napięcia banku (ZB §8a.2). **Pod deską**,
w skrzynce po stronie pasażera obok M910q: LVD XH-M609, płytka B
z wkładkami F8–F11, F13, F15, przetwornica step-up 20 V, gałąź
wzmacniacza (F14, KA) i punkt gwiazdy mas przodu.

| Strefa | Co tam stoi | §  |
|--------|-------------|----|
| Bagażnik | bank, tor ładowania, S1, punkt masy przy banku, F7 40 A | §2.1, §2.2, §2.3 |
| Trasa | 10 mm² czerwony + 10 mm² czarny, 0,75 mm² cewka K1, 0,5 mm² pomiar banku | §2.3 |
| Skrzynka pod deską | blok wejściowy, XH-M609, płytka B, step-up, F14 + KA, punkt gwiazdy | §2.3–§2.6 |
| Przy M910q | DAC USB, wzmacniacz, buki, Arduino, hub | §2.5, §2.6, §5 |

### 2.1 Tor ładowania (od akumulatora rozruchowego do banku)

Dwie ładowarki **XY-SK120** (buck-boost CC-CV) pracują równolegle, każda
z własnym rozłącznikiem nadnapięciowym **XH-M603** — ZB §5.2–§5.4, §6.3.

| # | Skąd | Dokąd | Przewód | Zabezpieczenie |
|---|------|-------|---------|----------------|
| 1 | Akumulator rozruchowy „+” | **F1** (wejście) | 6 mm² | — |
| 2 | **F1** (wyjście) | TVS + C1, biegun „+” (w bagażniku, przed K1) | 6 mm², ~5 m — zmierz | **F1 20 A**, MIDI/AMI lub ANL, ≤ 30 cm od klemy |
| 3 | TVS + C1 „+” | **K1** zacisk **30** | 6 mm² | — |
| 4 | zapłon albo **D+** alternatora | **K1** zacisk **86** (cewka) | 0,75 mm², ~4–5 m | **FK 1 A** z przodu, w miejscu wpięcia |
| 5 | **K1** zacisk **85** | punkt masy przy banku | 0,75 mm² | — |
| 6 | **K1** zacisk **87** | XY-SK120 #1 **IN+** | 2,5 mm², ≤ 1 m | — |
| 6a | **K1** zacisk **87** | XY-SK120 #2 **IN+** | 2,5 mm², ≤ 1 m | — |
| 7 / 7a | XY-SK120 #1 / #2 **OUT+** | XH-M603 #1 / #2 **DC-IN+** | 2,5 mm², ≤ 0,5 m | — |
| 8 / 8a | XH-M603 #1 / #2 **OUT+** | złączenie gałęzi | 2,5 mm², obie gałęzie tej samej długości | **FC1 / FC2 7,5 A** ATO, tuż przy OUT+ |
| 9 | złączenie gałęzi | **blok L+** banku | **6 mm²**, ≤ 1 m (przy MIDI 30 A — ZB §8.1 Stan rynku) | **F12**: MIDI 30 A (nominalnie 15 A), przy bloku L+ |
| 10 | IN− / OUT− obu XY-SK120, DC-IN− obu XH-M603, „−” TVS i C1 | punkt masy przy banku | 2,5 mm² | — |

> **Bez diody blokującej i bez izolacji.** XY-SK120 robi 14,40 V z dowolnego
> napięcia 12,5–14,7 V z instalacji (ZB §5.1), więc dawna dioda MBR2545CT
> nie jest potrzebna. Bank od instalacji auta na postoju odcina rozwarty
> K1. Masa wejścia i wyjścia XY-SK120 to ten sam zacisk: **żadnego
> osobnego przewodu masy do klemy „−” rozruchowego** — prąd wejściowy wraca
> przez punkt masy przy banku i nadwozie (ZB §5.6).

> **Ochrona wejścia** — przed K1, na jednym zacisku: dioda TVS **SMCJ20CA**
> (dwukierunkowa; Vc ok. 32 V wg typowych kart, poniżej 36 V wejścia
> XY-SK120 — potwierdź w karcie kupionej diody) i kondensator
> **470 µF / 35 V** low-ESR, 105 °C, oba równolegle. Nietłumionego load
> dumpu ta dioda nie przeżyje — ZB §5.8.

> **Dioda gaszeniowa 1N4007** równolegle do cewki K1: **katoda do zacisku
> 86**, anoda do 85.

> **XH-M603 zasilany z wyjścia swojej ładowarki** (DC-IN), mierzy po stronie
> OUT (bank). Przyjęcie, że bez zasilania ma rozwarty przekaźnik i nie bierze
> prądu z banku, sprawdza test ZB §6.4 pkt 6 — **przed** montażem.
> Nastawy: rozwarcie 15,30 V, powrót 14,00 V. Ładowarki: CV 14,40 V (lato
> 13,95 V), CC 5,0 A każda, OVP 15,0 V, wyjście po włączeniu zasilania ON —
> ZB §5.2, §5.5, §11 Etap 1.

> **Wariant PCB.** TVS, C1, K1 z diodą D6 i rozgałęzienie na przewody 6/6a
> mogą siedzieć na płytce A —
> [`PCB_ZASILANIE.md`](PCB_ZASILANIE.md) §1. Ładowarki, XH-M603, FC1/FC2
> i F12 zostają przy banku, na przewodach.

### 2.2 Bank akumulatorów — dwa kosze, linka i bloki zbiorcze

Bank ma **siedem pakietów** łączonych **równolegle** (12 V / 35,7 Ah) w dwóch
koszach przy grodzi za tylną kanapą: **kosz L — #1…#4, kosz P — #5…#7**
(numeracja od zewnętrznego końca kosza L). W każdym koszu po jednym
**bloku zbiorczym na biegun** — L+, L−, P+, P−: izolowana podstawa
z szynką, **4 kołki M6 i pokrywa** (ZB §4.3).

| # | Skąd | Dokąd | Przewód | Zabezpieczenie |
|---|------|-------|---------|----------------|
| 11 | HR1221W #1…#4 **„+” F2** | blok **L+** | FLRY-B 2,5 mm², 0,25 m ±30 mm | **FB1…FB4** 10 A inline, 5–10 cm od zacisku |
| 12 | HR1221W #5…#7 **„+” F2** | blok **P+** | FLRY-B 2,5 mm², 0,25 m ±30 mm | **FB5…FB7** 10 A inline, 5–10 cm od zacisku |
| 13 | HR1221W #1…#4 **„−” F2** | blok **L−** | FLRY-B 2,5 mm², ta sama długość | — |
| 14 | HR1221W #5…#7 **„−” F2** | blok **P−** | FLRY-B 2,5 mm², ta sama długość | — |
| 15 | blok **L+** | blok **P+** — łącznik „+” | **6 mm² OFC**, 0,4–0,6 m | chroniony wkładkami FB pakietów |
| 16 | blok **L−** | blok **P−** — łącznik „−” | **6 mm² OFC**, ta sama długość co 15 | — |
| 17 | blok **P−** | **S1** rozłącznik masy 100 A → punkt masy | 6 mm², ≤ 0,5 m | — |
| 18 | blok **L+** | pomiar napięcia banku → pod deskę: płytka B **J1** / Nano #2 (`FEATURE_BATT_ADC`, ZB §13.4) | 0,5 mm², ~4,5–5 m, razem z parą 10 mm² | 1 A przy banku |

> **Odbiór po przekątnej.** „+” bierzesz z bloku **L+** (przewody 9 i 19),
> „−” z bloku **P−** (przewód 17, przez S1 do punktu masy, do którego wraca
> też czarny 10 mm² — przewód 19a). **Nigdy oba bieguny z tego samego
> kosza** — rozrzut prądów skacze wtedy z ok. 4 % do ok. 24 % (ZB §4.3).

> **Przewód 18 jest teraz ważniejszy.** LVD stoi pod deską i mierzy
> napięcie po parze 10 mm² (spadek do ~0,3 V przy 20 A, §2.3). Przewód
> pomiarowy nie przewodzi prądu, więc sensor hub dostaje nim napięcie banku
> **bez spadku na czerwonym 10 mm²**. Odniesieniem jest gwiazda przodu,
> więc spadek na czarnym powrocie zostaje (~0,05 V przy samym PC, do
> ~0,16 V w szczytach; w S3 praktycznie zero). Bierz go wprost z bloku L+,
> wkładka 1 A przy bloku.

> **Linka zamiast listwy — warunki.** Łącznik i odbiory 6 mm² z czystej
> miedzi (**nie CCA**), linka drobnodrutowa klasy 5/6, izolacja 105 °C,
> np. FLRY-B 6 mm² albo przewód car-audio OFC 6 mm². Odcinki pakiet → blok
> **równej długości (±30 mm)** — nadmiar zwiń w pętlę, nie skracaj. Na blok
> oczka M6, najwyżej dwa na kołek, grubsze na spód, nakrętka z podkładką
> sprężystą. Rachunek: ZB §4.3.

> **Zaciski F2 i belka dociskowa.** Nasuwki żeńskie 6,3 × 0,8 mm **w pełni
> izolowane** (na 1,5–2,5 mm²), zaciskane zaciskarką zapadkową, kapturki na
> wszystkich 14 biegunach. Uziemiona belka dociskowa kosza leży 25–29 mm nad
> zaciskami — przewody prowadź **od belki w stronę bagażnika**, nigdy pod
> nią. Bloki na płytce izolacyjnej ≥ 3 mm od strony bagażnika, **nie** na
> grodzi nad koszem (ZB §4.3, §4.7). Prąd zwarciowy banku to ok. 2,2 kA —
> pokrywy bloków są obowiązkowe.

### 2.3 Przewód główny do przodu i skrzynka pod deską

Do przodu idzie **jedna para 10 mm²** — jedyne przewody mocy między
bagażnikiem a deską (ZB §8a.2). W bagażniku zostają tylko bank, tor
ładowania, rozłącznik S1 i **F7**; LVD, dystrybucja (płytka B), step-up
i gałąź wzmacniacza siedzą w **skrzynce pod deską** po stronie pasażera,
obok M910q: wentylowana obudowa (ABS albo aluminium) przykręcona do metalu
przez podkładki izolacyjne, z dala od modułu poduszki i od pedałów.

| # | Skąd | Dokąd | Przewód | Zabezpieczenie |
|---|------|-------|---------|----------------|
| 19 | blok **L+** banku | skrzynka pod deską — **blok wejściowy** (kołek / blok rozdzielczy M6) | **10 mm² OFC czerwony**, ~4,5–5 m (FLRY-B 10 mm² albo car-audio OFC 10 mm² / 8 AWG) | **F7 MIDI 40 A** (MTA MIDIVAL / Littelfuse MIDI 498, przykręcany, 2 kA @ 32 V), przy bloku L+, przed czymkolwiek innym |
| 19a | **punkt gwiazdy** w skrzynce pod deską | **punkt masy przy banku** (za S1) | **10 mm² OFC czarny**, ta sama trasa co 19 | — |
| 20 | blok wejściowy | XH-M609 **VIN+** | 6 mm², ≤ 0,3 m | chroniony F7 |
| 20a | XH-M609 **VIN−** | punkt gwiazdy | 0,75 mm² | — |
| 21 | XH-M609 **VOUT+** | płytka B **X8.1** (albo listwa ATO z pokrywą) | **6 mm²**, ≤ 0,5 m | chroniony F7 |
| 22 | płytka B, masa **X8.2** | punkt gwiazdy | 2,5 mm² | — |
| 44 | blok wejściowy (**przed** LVD) | gałąź wzmacniacza — §2.6 | odcinek blok → oprawka F14: **6 mm²**, ≤ 0,3 m; za F14 4–6 mm² | **F14 ATO 20 A** |

> **F7 40 A.** Przez parę 10 mm² płynie wszystko naraz: M910q (~6,6 A przy
> 11 V), reszta odbiorników za LVD i szczyty wzmacniacza (~8–10 A) — razem
> do ok. 20 A. Wkładka 40 A ma dwukrotny zapas na szczyty, a chroni
> przewód 10 mm² z dużym marginesem. Klasa MIDI, bo przy bloku L+ prąd
> zwarciowy banku to ok. 2,2 kA — ATO ma zdolność wyłączania ok. 1 kA
> (ZB §7.4, §8.1). Oczka M8/M6 na 10 mm² zaciskane zaciskarką młotkową albo
> hydrauliczną, nie kombinerkami.

> **Spadek na parze i pomiar LVD.** Pętla 2 × 4,5 m × 0,0172 Ω·mm²/m /
> 10 mm² ≈ **15,5 mΩ**: przy 20 A (PC + szczyty wzmacniacza) ≈ **0,31 V**,
> przy samym PC (~6–7 A przy 11 V) ≈ **0,1 V**, w S3 (~0,3 A) ≈ **5 mV**.
> XH-M609 z przodu widzi napięcie banku minus ten spadek, więc pod
> obciążeniem odcina **odrobinę wcześniej** — błąd jest po bezpiecznej
> stronie; powrót (12,60 V) mierzy praktycznie dokładnie, bo w S3 spadku
> prawie nie ma. Nastawy zostają **11,00 / 12,60 V**, bez korekty
> (ZB §8a.1). Napięcie banku bez spadku na „+” daje sensor hubowi osobny
> przewód pomiarowy 0,5 mm² (przewód 18, bez prądu); spadek na czarnym
> powrocie (do ~0,16 V w szczytach) zostaje.

> **XH-M609 — sprawdź przed montażem.** Przekaźnik ma przerywać **plus**.
> Omomierz między VIN− a VOUT− musi pokazywać zwarcie niezależnie od stanu
> przekaźnika; jeżeli pokazuje przerwę, moduł przełącza masę i rozspójnia
> topologię jednego punktu masy. VOUT− zostaw niepodłączony — powroty
> odbiorników idą wprost do punktu gwiazdy. Pozostałe sprawdzenia: ZB §7.3.
>
> Przed VIN+ nie ma osobnej wkładki: przewody 20 i 21 oraz odcinek blok →
> oprawka F14 to **6 mm², każdy ≤ 0,3–0,5 m, wewnątrz skrzynki** — taki
> krótki odcinek ≥ 6 mm² chroni F7 40 A (wyjątek od reguły „za F7 bez
> cieńszego przewodu”, ZB §8.1). Nic cieńszego niż 6 mm² bez własnej
> wkładki. Kto chce trzymać się reguły producenta modułu (1,5 × prąd
> szczytowy), może wstawić w przewód 20 inline **ATO 20 A** — z przodu prąd
> zwarciowy to szacunkowo 500–600 A (§2.6), więc ATO wystarcza.

### 2.4 Odgałęzienia za LVD — wkładki na płytce B pod deską

Bezpiecznik stoi **przy źródle**: trasę bagażnik → deska chroni F7 przy
banku, a każdy odbiornik ma własną wkładkę na płytce B, na początku swojego
krótkiego odcinka (ZB §8.1). Długich przewodów 20 V i osobnych linii F9–F13
przez całe auto już nie ma.

| # | Skąd | Dokąd | Przewód | Zabezpieczenie |
|---|------|-------|---------|----------------|
| 23 | płytka B **X9** | przetwornica step-up **IN+** | 4 mm², ≤ 0,5 m | **F8 10 A** |
| 24 | step-up **IN−** | punkt gwiazdy | 4 mm² | — |
| 25 | step-up **OUT+** | wtyk M910q, **środek** | 4 mm², ~0,5–1 m + odcinek oryginalnego kabla | **5 A** przy wyjściu przetwornicy |
| 26 | step-up **OUT−** | wtyk M910q, **ekran** | 4 mm², ~0,5–1 m | — |
| 27 | płytka B **X10** | LM2596 **IN+** (wyświetlacze) | 1,0 mm² | **F9 2 A** |
| 28 | płytka B **X11** | MP1584 **IN+** (logika, Arduino) | 0,75 mm² | **F10 3 A** |
| 29 | płytka B **X12** | AUX 12 V: moduł 9 przekaźników **VCC**, hub USB | 1,5 mm² | **F11 5 A** |
| 30 | płytka B **X13** | wstrzykiwacz 5 V telefonu (opcja, ZB §14.6) | 0,75 mm² | **F13 2 A** |
| 30a | płytka B **X14** | moduł przekaźnika 5 V cewki KA **COM** (= przewód 46a, §2.6) | 0,75 mm² | **F15 1 A** |
| 31 | IN− LM2596 i MP1584, GND modułów przekaźników, wstrzykiwacza, Arduino | punkt gwiazdy | 0,75–1,5 mm², krótko | — |

> **Przetwornica step-up 12 → 20 V: moduł 1200 W / 20 A (8–60 V → 12–80 V) ustawiony na 20,0 V** (wcześniej: zalewana 200 W — za słaba). Moduł
> bezmarkowy z potencjometrami — nastaw 20,0 V i próg wejścia 10,5 V,
> zabezpiecz lakierem i sprawdź na biurku przed zabudową: bez obciążenia **19,9–20,5 V**, przy ~60 W na wyjściu
> modułu ≥ 19,8 V, na wtyku ≥ 19,5 V, także przy wejściu 11,0 V (ZB §3.4).
> Stoi w skrzynce pod deską, tuż przy M910q — odcinek 20 V ma ok. 0,5–1 m.
> M910q jest zasilany **stale** — wyjścia przetwornicy nie używa się jako
> wyłącznika; usypia go impuls z Arduino na przycisk zasilania (§10.5).
> Wtyk: z uciętego oryginalnego kabla, środek = „+”, ekran = masa; uwaga
> o pinie identyfikacyjnym — ZB §3.3.

> **Hub USB.** ZB nie przypisuje mu osobnej wkładki. Hub z wejściem 12 V
> zasil z gałęzi **F11** (moduł przekaźników ~10 mA w spoczynku + hub do
> ~1 A mieści się w 5 A); hub 5 V — przez własny buck z tej samej gałęzi.
> Osiem urządzeń nie wyrobi się na prądzie z portu M910q (§5.3).

> **Wariant PCB.** Płytka B z wkładkami F8–F11, F13, F15 i wyjściami
> X9–X14 — [`PCB_ZASILANIE.md`](PCB_ZASILANIE.md). Jej wejście J1 (pomiar
> napięcia banku) bierze przewód 18 z banku, nie lokalną szynę.

### 2.5 Odbiorniki 5 V z przodu — logika i wyświetlacze

| # | Skąd | Dokąd | Przewód | Zabezpieczenie |
|---|------|-------|---------|----------------|
| 32 | MP1584 **OUT+** (5,0 V) | Nano #1 pin **5V**, Nano #2 pin **5V** | 0,75 mm² | — |
| 33 | MP1584 **OUT+** (5,0 V) | HM-10 **VCC**, RXB6 **VCC** | 0,5 mm² | — |
| 34 | MP1584 **OUT−** | Nano #1/#2 **GND**, HM-10, RXB6 | 0,75 mm² | — |
| 35 | LM2596 **OUT+** (wg panelu) | panel główny 10,1" — zasilanie podświetlenia przez stopień MOSFET (PWM z Nano #1) | 1,0 mm² | — |
| 36 | LM2596 **OUT+** | panel drugi 6,86" *(opcjonalny)* | 1,0 mm² | — |
| 37 | LM2596 **OUT−** | masa paneli (wspólna z Nano #1) | 1,0 mm² | — |

> **Role bucków.** **MP1584** zasila logikę i Arduino — Nano #2 musi żyć,
> gdy M910q śpi, bo w S3 porty USB są martwe (ZB §2.1). **LM2596** zasila
> wyświetlacze — osobno, bo podświetlenie jest sterowane PWM-em z Nano #1,
> czego nie da się zrobić na zasilaniu z USB (ZB §2.2).

> **Nie podawaj napięcia na pin Vin Nano.** Buck jest ustawiony na 5,0 V
> i idzie wprost na pin **5V**, z pominięciem wewnętrznego stabilizatora.

### 2.6 Gałąź wzmacniacza (przed LVD, pod deską)

Wzmacniacz to **płytka DIY na samochodowym układzie ST**: podstawowo
4-kanałowa **TDA7850** (wyjście MOSFET, często ze stopniem wejściowym BA3121
izolującym szum masy), zapasowo **TDA7388**. Obie dają ok. 20–26 W czystej
mocy na kanał przy 13,8–14,4 V — w sam raz na głośniki Kenwood KFC-S1756
(30 W RMS, 4 Ω): czysta moc nie przekracza 30 W RMS głośników; nie graj
na przesterowanym wzmacniaczu (clipping szkodzi wysokotonowym). Zasilanie idzie
**z banku buforowego** przez parę 10 mm², a wzmacniacz włącza się
i wyłącza **razem z BCM** (także w S3 po długim PLAY na panelu). Gałąź
odchodzi z bloku wejściowego **przed** LVD — omija przekaźnik XH-M609,
ale logicznie dalej jest przez niego chroniona. Wzmacniacz stoi **z przodu**,
pod deską / przy nogach pasażera, obok M910q i skrzynki; głośniki dostają
sygnał przez fabryczną wiązkę radia (złącze **ISO B**).

| # | Skąd | Dokąd | Przewód | Zabezpieczenie |
|---|------|-------|---------|----------------|
| 44 | blok wejściowy pod deską (przed LVD) | **KA** (przekaźnik wzmacniacza) **COM** / 30 | 4–6 mm², krótko (~0,3–0,5 m) | **F14 ATO 20 A** w hermetycznej oprawce inline na 4–6 mm², przy bloku wejściowym |
| 45 | **KA NO** / 87 | wzmacniacz **+12V** | 4–6 mm², krótko | — |
| 46 | wzmacniacz **GND** | punkt gwiazdy pod deską | 4–6 mm², krótko | — |
| 46a | płytka B **X14** (za LVD) | moduł przekaźnika 5 V **COM** | 0,75 mm² | **F15 1 A** |
| 46b | moduł przekaźnika 5 V **NO** | **KA** cewka **86** | 0,75 mm² | — |
| 46c | **KA** cewka **85** | punkt gwiazdy | 0,75 mm² | — |
| 46d | port USB **M910q** (bezpośrednio, nie hub) | moduł przekaźnika 5 V: **VCC, IN, GND** | kabel USB | — |
| 47 | DAC USB (ES9038Q2M) | port USB **M910q** (bezpośrednio, nie hub) | kabel USB | — |
| 48 | DAC **RCA L/R** | rozgałęźniki Y → wzmacniacz, 4 wejścia (przód i tył) | 2 × RCA ekranowany, **0,5–1 m** | — |
| 49 | wzmacniacz **CH1…CH4** | przejściówka ISO → fabryczne **ISO B** → 4 głośniki w drzwiach | 1,5 mm², krótko (do przejściówki) | — |

KA: **Bosch 0 332 209 150** (12 V / 30 A, 5-pin) w podstawce 5-pin; dioda
**1N4007** równolegle do cewki — **katoda do 86**, anoda do 85. Moduł
przekaźnika 5 V: 1-kanałowy **SRD-05VDC z transoptorem**, ten sam typ co
moduł przycisku zasilania M910q.

**Wyjścia wzmacniacza → ISO B** (ISO 10487, złącze głośnikowe radia od
strony auta). Kupujesz przejściówkę ISO męsko-żeńską albo męski wtyk ISO
z przewodami i wpinasz go w fabryczne złącze B — **bez nowych przewodów
przez przepusty drzwiowe**:

| ISO B | Głośnik | Wyjście wzmacniacza |
|-------|---------|---------------------|
| B1 / B2 | tył prawy „+” / „−” | CH4 |
| B3 / B4 | przód prawy „+” / „−” | CH2 |
| B5 / B6 | przód lewy „+” / „−” | CH1 |
| B7 / B8 | tył lewy „+” / „−” | CH3 |

> **Sprawdź pary i polaryzację baterią 1,5 V** — to standardowy rozkład
> ISO 10487, ale kolory i obsadzenie w konkretnej 156 bywają różne.
> Przy odłączonym złączu (zapłon wyłączony, wzmacniacz niepodłączony)
> dotknij baterią AA pary przewodów: słychać klik i membrana idzie
> **do przodu**, gdy „+” baterii jest na „+” głośnika. Tak ustalisz, który
> głośnik jest na której parze i gdzie jest plus. Każdy z czterech kanałów
> zapisz na wtyku przejściówki.

> **Wyjścia mostkowe — żadnego „−” do masy.** TDA7850 i TDA7388 mają
> wyjścia BTL: oba przewody głośnika są „gorące”. Nie łącz „−” głośnika
> z masą ani między kanałami; sprawdź omomierzem, że żaden pin B1–B8 nie ma
> połączenia z karoserią (zabezpieczenie zwarciowe układu wyciszyłoby kanał).

> **Dlaczego ATO 20 A wystarcza.** F14 stoi na końcu pary 10 mm², a nie przy
> banku. Prąd zwarciowy prospektywny w tym miejscu to szacunkowo
> 12,8 V / (≈ 15 mΩ pętli + ≈ 5 mΩ banku + styki) ≈ **500–600 A**,
> najgorzej (krótsza para, bank 14,4 V przy ładowaniu) ok. 800 A — poniżej
> ok. 1 kA zdolności wyłączania ATO (ZB §8.1). 20 A pokrywa szczyty
> wzmacniacza (~8–10 A) z zapasem; przewód 4–6 mm² na krótkim odcinku jest
> nią chroniony z naddatkiem.

> **Dlaczego KA omija LVD.** Przekaźnik XH-M609 ma 20 A, a szczyty
> wzmacniacza (~8–10 A) dodałyby się do ~6,6 A M910q przy 11 V (razem
> ~15–17 A, a z resztą odbiorników ~18,5–20,5 A — ZB §7.4). Dlatego gałąź
> odchodzi z bloku wejściowego **przed** XH-M609.

> **Przekaźnik na zasilaniu, nie REM.** Płytki TDA7850/TDA7388 nie mają
> wejścia REM — ST-BY i MUTE są zwykle podciągnięte do VCC przez RC na
> płytce, więc płytka gra, gdy tylko ma zasilanie. Dlatego włącznikiem jest
> KA na „+” zasilania: rozwarty KA to zerowy pobór w czuwaniu (spoczynkowy
> prąd układu ok. 190 mA typowo nie płynie z banku w S3).

> **Ochrona LVD logicznie.** Cewka KA jest zasilana **z płytki B za LVD**
> (X14, F15) i kluczowana stykiem NO modułu 5 V zasilanego z portu USB
> M910q. 5 V na USB jest tylko, gdy M910q pracuje: w S3 (zapłon wyłączony,
> długi PLAY na panelu, bezczynność), po wyłączeniu i po odcięciu przez LVD
> (11,0 V — gasną naraz M910q i zasilanie cewki) KA puszcza i wzmacniacz
> traci zasilanie. Wzmacniacz gra więc **dokładnie wtedy, gdy działa BCM
> i bank jest powyżej progu LVD**. Cewka KA (~150 mA) bierze prąd tylko
> przy działającym BCM.

> **USB bezpośrednio w M910q i BIOS.** Hub jest zasilany z bufora
> i trzymałby 5 V w S3 — moduł musi siedzieć w porcie M910q. Wyłącz w BIOS
> ładowanie USB w S3/S5 i **sprawdź multimetrem, że wybrany port ma 0 V
> w S3**. Jeśli żaden port nie ma 0 V w S3 — nie montuj; zasil moduł z innego
> sygnału „BCM pracuje” (np. wyjście Nano #2 albo sygnał S0 z płyty) albo zgłoś
> blokadę — inaczej wzmacniacz w S3 drenuje bank (~0,35 A, ok. 8 Ah na dobę).
> Wejście IN modułu: w wersji „aktywne H” połącz z VCC, w wersji
> „aktywne L” z GND.

> **Wspólny punkt gwiazdy.** Masa wzmacniacza idzie do **tego samego punktu
> gwiazdy pod deską** co M910q (przez „−” step-upu), DAC, buki i Arduino
> (§7). Jeden punkt to najmniejsza pętla masy z komputerem i DAC-iem.
> Dawna reguła „masa wzmacniacza osobno” dotyczyła zasilania z akumulatora
> rozruchowego i już nie obowiązuje.

> **Montaż.** Płytka na radiatorze ok. 1 °C/W lub lepszym (płyta albo
> obudowa aluminiowa), opcjonalnie mały wentylator 12 V (z linii za KA przez
> własną wkładkę 1 A ATO przy odczepie, §6); pod deską albo przy nogach
> pasażera, obok M910q i skrzynki, z przepływem powietrza — **nie na
> wykładzinie**, z dala od modułu poduszki i od pedałów. Radiator nie może
> dotykać karoserii (druga droga masy, §7).

> **Trzaski.** Układy TDA mają miękkie wyciszenie przy włączeniu. Przy
> usypianiu `bcm-power-toggle.sh` najpierw zatrzymuje `bcm-headunit`
> (dźwięk milknie), dopiero potem znika 5 V z USB. Jeżeli trzask mimo to
> zostaje — opcjonalnie sterowanie MUTE (pin 22) przez RC.

> **Subwoofer w przyszłości (osobny obwód).** Płytka mono **TPA3116D2**
> z filtrem dolnoprzepustowym NE5532, zasilana z tej samej linii za KA przez
> własny bezpiecznik **15 A ATO** w miejscu rozgałęzienia, sygnał z tego
> samego DAC-a przez rozgałęźnik Y. Przy 14 V daje ok. 25 W na 4 Ω (PBTL)
> albo ok. 45 W na 2 Ω; reklamowane „100 W” wymaga ok. 24 V (step-up
> 12 → 24 V ≥ 150 W) — decyzja później. ATO wystarcza, bo z przodu prąd
> zwarciowy to szacunkowo 500–600 A; oprawka hermetyczna na przewód
> 4–6 mm². **F14 20 A nie wystarcza na wzmacniacz + subwoofer** (szczyty
> gałęzi ~12–17 A, ZB §13.5): przy subwooferze podnieś F14 do **ATO 25–30 A**
> na przewodzie **6 mm²** i sprawdź KA (30 A) oraz F7 40 A — w szczytach PC
> + wzmacniacz + subwoofer zbliżają się do 40 A. Wariant 24 V / ≥ 150 W
> wymaga ponownego przeliczenia (F14, KA, F7 i spadku na parze 10 mm²).

Bilans energii (muzyka ~2–4 A średnio z banku, szczyty ~8–10 A; w jeździe
ładowanie netto ~0–4 A, przy głośnej muzyce bank może się powoli
rozładowywać) — ZB §9.

---

## 3. Tabela połączeń — sygnały pojazdu

Wszystkie sygnały 12 V idą przez **PC817**. Stan aktywny to **LOW**.

### 3.1 Stopień PC817 (powtarzany dla każdego sygnału 12 V)

| Element | Połączenie |
|---------|------------|
| Sygnał 12 V z auta | → rezystor 4,7 kΩ → PC817 **pin 1** (anoda) |
| PC817 **pin 2** (katoda) | → masa pojazdu (z przodu: **ISO A8**) |
| PC817 **pin 4** (kolektor) | → pin Arduino (tryb `INPUT_PULLUP`) |
| PC817 **pin 3** (emiter) | → masa Arduino |

Rezystor podciągający jest wewnątrz mikrokontrolera — zewnętrznego 10 kΩ
nie trzeba. **Masa pojazdu i masa Arduino są tu rozdzielone** — na tym
polega izolacja.

### 3.2 Sygnały 12 V

| Sygnał | Skąd w aucie | Przez | Dokąd |
|--------|--------------|-------|-------|
| Zapłon / ACC | złącze radia **ISO A7** (+12 V po zapłonie) | PC817 | Nano #2 **D9** |
| Kierunkowskaz lewy | wiązka tylnej lampy | PC817 | Nano #2 (wolny pin) |
| Kierunkowskaz prawy | wiązka tylnej lampy | PC817 | Nano #2 (wolny pin) |
| Bieg wsteczny | wyłącznik na skrzyni | PC817 | Nano #2 (wolny pin) |
| Podświetlenie / światła *(opcja, przyszłość)* | złącze radia **ISO A6** | PC817 (wolny kanał) | Nano #2 (wolny pin) — np. tryb nocny |

**Złącze ISO A radia (ISO 10487)** — fabryczna kostka zasilania radia leży
tuż obok M910q, więc sygnały zapłonu i świateł bierze się stąd, zamiast
szukać ich w wiązce kolumny. Wpinasz się tą samą przejściówką ISO co
głośniki (§2.6):

| ISO A | Funkcja w aucie | Użycie w BCM |
|-------|-----------------|--------------|
| A4 | +12 V stałe (bezpiecznik radia, zwykle 7,5–15 A — sprawdź wartość w skrzynce bezpieczników 156) | **nieużywane** — nic z systemu buforowanego; w żadnym wypadku nie zasilaj stąd wzmacniacza (szczyty przepalą bezpiecznik radia) |
| A5 | wyjście antena / REM z radia | nieużywane (radia nie ma) |
| A6 | podświetlenie (światła włączone) | *opcja, przyszłość:* sygnał „światła” przez wolny kanał PC817 |
| A7 | +12 V ACC / zapłon | **sygnał zapłonu** przez PC817 → Nano #2 D9 |
| A8 | masa | tylko odniesienie strony auta PC817 (pin 2) — **nie** masa systemu buforowanego |

> **Sprawdź miernikiem na kostce** przed wpięciem: A7 ma 12 V tylko przy
> kluczyku w poz. I/II, A4 stale, A6 przy włączonych światłach. Opisy
> i obsadzenie bywają różne między rocznikami.

> **A8 nie łącz z punktem gwiazdy.** Masa systemu buforowanego ma jedno
> połączenie z karoserią — w punkcie masy przy banku (§7). A8 obsługuje
> wyłącznie izolowaną stronę PC817.

### 3.3 Styki zwierane do masy (bez PC817)

| Sygnał | Skąd | Dokąd |
|--------|------|-------|
| Drzwi przód lewe | wyłącznik oświetlenia wnętrza | Nano #2 **D2** |
| Drzwi przód prawe | j.w. | Nano #2 **D3** |
| Drzwi tył lewe | j.w. | Nano #2 **D4** |
| Drzwi tył prawe | j.w. | Nano #2 **D5** |
| Maska | wyłącznik maski | Nano #2 **D6** |
| Klapa bagażnika | wyłącznik klapy | Nano #2 **D7** |
| Hamulec ręczny | wyłącznik dźwigni | Nano #2 **D8** |

Wyłączniki OEM zwierają do masy — wpinaj je **wprost na pin**, bez
optoizolatora. Tryb `INPUT_PULLUP`, stan aktywny LOW.

### 3.4 Czujniki

| Czujnik | Dopasowanie | Dokąd |
|---------|-------------|-------|
| DS18B20 (temperatura na zewnątrz) | 4,7 kΩ z DATA do 5 V; krok po kroku: `URUCHAMIANIE_MODULOW_2026-12-27.md` §9A | Nano #2 **D11** |
| Czujnik deszczu | wyjście cyfrowe DO modułu | Nano #2 **D10** |
| HC-SR04 TRIG (wspólny ×4) | wprost | Nano #2 **D12** |
| HC-SR04 ECHO ×4 | dzielnik 1 kΩ / 2 kΩ | Nano #2 **A0–A3** |
| LDR (jasność) | 5 V → LDR → węzeł → A1; węzeł → 10 kΩ → masa | Pro Micro **A1** |
| SWC Pod 1 | biały przewód dekodera | Pro Micro **A0** |
| Panel z pokrętłem (KEY1) | biały przewód kostki odbiornika + **1 kΩ do 5 V** | Pro Micro **A6** = pad opisany **`4`** (§4.4) |

Dekoder SWC: **czerwony → ACC**, **czarny → masa**, **biały → wejście
analogowe**.

> **Na Pro Micro nie ma pola opisanego „A6" — szukasz pada `4`.** Na
> ATmega32U4 kanały ADC **A6–A11 są zmultipleksowane z pinami cyfrowymi**
> i na płytce drukowane są tylko numery cyfrowe. Opisane analogowo są
> wyłącznie A0–A3.
>
> | W kodzie | Pad na płytce | Port AVR |
> |----------|---------------|----------|
> | **A6** | **`4`** | PD4 / ADC8 |
> | A7 | `6` | PD7 / ADC10 |
> | A8 | `8` | PB4 / ADC11 |
> | A9 | `9` | PB5 / ADC12 |
> | A10 | `10` | PB6 / ADC13 |
>
> W sketchu zostaje `#define SWC_PIN2 A6` — nazwa `A6` służy tylko temu,
> żeby `analogRead()` wybrał właściwy kanał ADC. **A4 i A5 nie są
> wyprowadzone** na klasycznym Pro Micro.

### 3.5 K-Line (osobny tor, bez Arduino)

| Skąd | Dokąd | Uwagi |
|------|-------|-------|
| M910q, port USB | FT232RL | reguła `config/udev/99-bcm-kline.rules` → `/dev/ttyUSB_kline`. Zwykły CP2102 odpada: nie ma prędkości 10400 ([`KLINE_SNIFFING.md`](KLINE_SNIFFING.md) §0) |
| FT232RL **TXD** | L9637D **pin 4** (TX — wejście nadajnika) | |
| FT232RL **RXD** | L9637D **pin 1** (RX — wyjście odbiornika) | |
| L9637D **pin 3** (VCC) | +5 V | kondensator 100 nF do masy, przy kostce |
| L9637D **pin 5** (GND) | masa | wspólna z FT232RL i OBD-II pin 4/5 |
| L9637D **pin 6** (K) | OBD-II **pin 7** | rezystor 510 Ω z linii K do +12 V (OBD pin 16) |
| L9637D **pin 7** (VS) | +12 V z OBD-II **pin 16** | przez diodę 1N4007 (ochrona przed odwrotną polaryzacją) |
| L9637D **pin 2** (LO), **pin 8** (LI) | — | linia L nieużywana (EDC15C7 rozmawia tylko po K) — podłącz wg karty ST |
| OBD-II **pin 4/5** | masa | |

> **Rozkład pinów wg karty katalogowej ST (L9637):** 1 RX, 2 LO, 3 VCC, 4 TX,
> 5 GND, 6 K, 7 VS, 8 LI. Układ **nie ma wejścia EN**. L9637**D** to obudowa
> **SO-8** (nie DIP) — lutuj na płytkę-przejściówkę SO-8 → DIP albo kup gotowy
> moduł. Wcześniejsze wydania tej tabeli miały piny pomieszane — sprawdź
> przed lutowaniem z kartą kupionego układu.

---

## 4. Tabela połączeń — Arduino

Pełne tabele pinów: [`ARDUINO_SETUP_GUIDE.md`](ARDUINO_SETUP_GUIDE.md) § 7
i § 7b. Poniżej to, co dotyczy okablowania międzymodułowego.

### 4.1 Nano #1 (wyjścia — przekaźniki, PWM)

| Pin | Dokąd |
|-----|-------|
| D2 | RXB6 433 MHz **DATA** |
| D3 | HM-10 **RXD** |
| D4 | HM-10 **TXD** |
| D5 | Moduł przekaźników **IN1** (bagażnik) |
| D6 | przycisk bagażnika → masa |
| D7, D8 | **IN2, IN3** — szyba przód lewa góra/dół |
| D9 | panel główny 10,1" — **M_PWM** |
| D10 | panel drugi 6,86" — **M_PWM** |
| D11, D12 | **IN4, IN5** — szyba przód prawa |
| A0, A1 | **IN6, IN7** — szyba tył lewa |
| A2, A3 | **IN8, IN9** — szyba tył prawa |
| 5V, GND | buck LM2596 **OUT+/OUT−** |

> **HM-10 wygląda na odwrotnie opisany, ale jest poprawnie:** Nano **D3**
> idzie do HM-10 **RXD**, a HM-10 **TXD** wraca do Nano **D4**.

> **Wspólna masa z panelami wyświetlaczy jest obowiązkowa** — bez niej
> bramka MOSFET-a na `M_PWM` nie ma odniesienia i podświetlenie nie
> reaguje.

### 4.2 Pro Micro (drabinki guzików, manetka, jasność OSD, czujnik światła, wskaźniki)

Firmware v8.7 (`arduino/rotary_encoder/rotary_encoder.ino`), konfiguracja
**tego auta** — przełączniki `FEATURE_*` na górze sketcha:

| Pin Pro Micro | Pad na płytce | Dokąd | Elementy | `FEATURE_*` |
|-----|-----|-------|----------|-------------|
| A0 | `A0` | drabinka nr 1 — adapter SWC kierownicy (biały KEY) | 1 kΩ do 5 V | `SWC` |
| A6 | **`4`** | drabinka nr 2 — panel z pokrętłem (biały KEY1), §4.4.1, §4.4.7 | 1 kΩ do 5 V | `PANEL` |
| A2 | `A2` | przycisk manetki — wyjście PC817 (kolektor), §4.4.2 | PC817 osobny (strona auta 12 V: 2,2 kΩ + bezp. 1 A) | `STALK` |
| D5 | `5` | bieg wsteczny — wyjście PC817 (kolektor), §10.4 | PC817 osobny (strona auta 12 V: 2,2 kΩ + bezp. 1 A) | `REVERSE` |
| D14 | `14` | PC817 równolegle do switcha OSD **Left/Up** (domyślnie „ciemniej”), §4.4.4 | goła kostka PC817 DIP-4 + 1 kΩ w szereg z diodą | `OSD` |
| D15 | `15` | PC817 równolegle do switcha OSD **Right/Down** (domyślnie „jaśniej”), §4.4.4 | goła kostka PC817 DIP-4 + 1 kΩ w szereg z diodą | `OSD` |
| D16 | `16` | *(opcja)* PC817 na switchu **Power** płytki ekranu | 1 kΩ | `OSD_POWER` (wył.) |
| D2 / D3 | `2` / `3` | czujnik światła BH1750 (GY-302) **SDA / SCL**, §4.4.5 | VCC 5 V, GND; skrętka ≤ 1 m | `LUX` |
| A3 | `A3` | podgląd: przewód **paliwa** za wskaźnikami, §4.4.6 | 100 kΩ / **33 kΩ** + Zener 5V1 + 100 nF | `GAUGES` |
| A10 | **`10`** | podgląd: przewód **temperatury płynu** | jw. | `GAUGES` |
| A9 | **`9`** | podgląd: **zasilanie wskaźników** (odniesienie do stosunków) | jw. | `GAUGES` |
| A1 | `A1` | *(opcja)* LDR — zapas, gdy nie ma BH1750 | LDR + 10 kΩ do GND | `LIGHT` (wył.) |
| VCC / GND | `VCC` / `GND` | pull-upy drabinek, BH1750, emitery PC817, masy dzielników | — | — |

- **Jeden pin, dwie nazwy:** na Pro Micro A6 = D4, A7 = D6, A8 = D8,
  A9 = D9, A10 = D10 (to ten sam fizyczny pad). **A4 i A5 nie są
  wyprowadzone** na klasycznym Pro Micro — dlatego paliwo jest na A3,
  a temperatura i zasilanie na padach `10` i `9`.
- **D2/D3 to sprzętowe I2C** (SDA/SCL) — czujnik światła i enkoder
  (`FEATURE_ENCODER`, D2/D3) wykluczają się; firmware odmówi kompilacji.
  Stare grupy przycisków (`FEATURE_BUTTONS` D5–D9, `FEATURE_MUSIC` D10/D14/
  D15/D16/A3) kolidują z wyjściami OSD i wskaźnikami — też `#error`.
- **D14/D15/D16** to piny ICSP/SPI (MISO/SCK/MOSI); SPI nie jest używane.
  Po resecie i przy wgrywaniu są wejściami (Hi-Z), firmware ustawia je na
  LOW jako pierwszą rzecz po starcie — dioda PC817 zgaszona, przycisk OSD
  „puszczony”. Bez USB (komputer wyłączony) Pro Micro nie ma zasilania —
  też zgaszona.
- Wejścia wskaźników mają tylko dzielnik — **bez** pull-upu (firmware ustawia
  `INPUT`).

> **v8.5.2:** przycisk enkodera przeniesiony z **D4 na D1** — na Pro Micro
> D4 i A6 to ten sam fizyczny pin (PD4 / ADC8) i kolidowało z SWC Pod 2.
> Przy starszym okablowaniu przepnij jeden przewód.

### 4.3 Nano #2 (sensor hub)

Patrz §3.3 i §3.4. Funkcje włącza się `#define FEATURE_*` na górze
`sensor_hub.ino` albo flagą `SENSOR_HUB_FEATURES` — wyłączony `FEATURE`
zwalnia pin. **A7** — poziom paliwa (`FEATURE_FUEL_ADC`), **D13** — zasilanie
czujnika paliwa bez zegarów (`FEATURE_FUEL_DRIVE`), §4.4.

### 4.4 Panel z pokrętłem, manetka, paliwo, jasność OSD, czujnik światła, wskaźniki — podłączenie

Kilka rzeczy, kilka sposobów (§4.4.1–§4.4.3 wcześniej, §4.4.4–§4.4.7
z firmware v8.7). Wszystkie kończą się na Arduino, którego
**masa jest wspólna z masą auta** (Arduino zasilane z USB M910q / MP1584,
a te z bufora, którego minus idzie do punktu masy — §2).

#### 4.4.1 Panel z pokrętłem (drabinka rezystorowa) → Pro Micro A6

Panel (bezprzewodowy pasek z pokrętłem: VOL+/VOL−, PLAY, NEXT, PREV, HOME,
odbierz, odrzuć, mikrofon) ma odbiornik w czarnej kostce z trzema
przewodami. Kostka działa jak klasyczny adapter kierownicy do radia: przy
każdym przycisku **zwiera przewód KEY1 do masy przez inną rezystancję**.
Arduino mierzy napięcie na KEY1 — i to napięcie musi z czegoś powstać:
potrzebny jest **rezystor podciągający (pull-up) 1 kΩ z A6 do 5 V**.
Razem z rezystancją przycisku tworzy dzielnik napięcia:

```
             +5 V (pin VCC Pro Micro)
               │
              ┌┴┐
              │ │ 1 kΩ  ← pull-up (1/4 W, 1 %)
              └┬┘
               │
  Pro Micro A6 ●─────────────── biały (KEY1) ─┐
  (pad „4”)    │                              │ kostka odbiornika:
               ┴ 100 nF (opcja, przy pinie)   │ przycisk N = rezystor R_N
               │                              │ zwierany do masy
  Pro Micro GND●─────────────── czarny (GND) ─┤
               │                              │
  masa auta ───┘           +12 V ── czerwony ─┘ (bezpiecznik 1 A)

  U(A6) = 5 V · R_N / (R_N + 1 kΩ)        spoczynek (nic nie wciśnięte): ≈ 5 V
  ADC   = 1023 · R_N / (R_N + 1000)       np. R_N = 470 Ω → ADC ≈ 327
```

- **Pull-up przylutuj przy Arduino** (między padem `4` a `VCC`), nie przy
  kostce — wtedy przewód do kostki niesie tylko sygnał.
- **Dlaczego 1 kΩ, a nie 10 kΩ:** kostki tego typu mają rezystancje
  przycisków od ~0 Ω do kilkunastu kΩ. Przy 10 kΩ niskie rezystancje ściskają
  się w kilka wartości ADC obok siebie i przyciski się mylą; przy 1 kΩ
  rozkładają się na cały zakres 0–1023 (tak samo jak adapter na A0).
- **Czerwony (+12 V):** kostka potrzebuje zasilania. Podłącz go do **szyny
  buforowej przez bezpiecznik 1 A** (dystrybucja za LVD, np. AUX F11) —
  wtedy panel działa też przy zgaszonym silniku, kiedy BCM gra. Kostka
  bierze kilka mA; zmierz to w czuwaniu (budżet postoju — ZB §9.1).
- **Czarny (GND):** do masy **wspólnej z Arduino** — najlepiej tym samym
  przewodem, którym idzie GND Pro Micro. Bez wspólnej masy odczyty pływają.
- **Sam panel** ma akumulator ładowany po USB-C; jeśli chcesz go mieć
  na stałe podłączonego, daj mu stałe 5 V z hubu USB albo z LM2596.
- **Wartości przycisków — pomiar na stole (zalecane):** zasil kostkę
  12 V, multimetrem na zakresie Ω zmierz rezystancję między **białym
  (KEY1) a czarnym (GND)** przy trzymanym każdym przycisku (pokrętło w prawo
  i w lewo to VOL+ i VOL−) i wpisz liczby w tabelę `PANEL_R_OHM` w
  `arduino/rotary_encoder/rotary_encoder.ino` — w tej kolejności:
  VOL+, VOL−, PLAY, NEXT, PREV, HOME, PICKUP, HANGUP, VOICE. **Zrobione
  29.12.2026**, tabela jest wypełniona. `0` = nie
  zmierzono (przycisk ignorowany); przycisk zwierający całkiem do masy
  wpisz jako `1`. Firmware przelicza je sam: ADC = 1023 · R / (R + 1 kΩ).
  Wgraj (`make -C arduino rotary_encoder-upload PORT=/dev/ttyACM0`) i na
  porcie szeregowym (115200) wpisz **`VAL2`** — pokaże progi; ostrzeżenie
  „za blisko” = dwa przyciski by się myliły (zmień `PANEL_PULLUP_OHM`
  i rezystor, np. na 2,2 kΩ).
  - Gdy omomierz na zasilonej kostce pokazuje bzdury (to układ aktywny),
    zmierz zamiast tego napięcie na A6 z wlutowanym pull-upem albo wpisz
    **`ADC2`** i odczytaj liczbę przy trzymanym przycisku; rezystancja do
    tabeli to R = 1000 · ADC / (1023 − ADC) (z napięcia: ADC = U / 5 V · 1023).
  - Zapasowo jest kalibracja automatyczna **`CAL2`** (naciskasz przyciski
    po kolei, zapis w EEPROM); ma pierwszeństwo przed tabelą — **`RESET2`**
    kasuje ją i wraca do `PANEL_R_OHM`.
- **Długie PLAY = uśpienie BCM (S3):** trzymaj wciśnięte pokrętło
  **2 s**. Krótko = odtwarzaj/pauza. Działa tylko, jeśli kostka trzyma
  stan na KEY1 przez cały czas trzymania przycisku — sprawdzisz to `ADC2`
  (odczyt przy trzymanym PLAY nie może wracać do > 1000). BCM ignoruje
  długie PLAY w trakcie rozmowy i w oknie po wykryciu stłuczki.

#### 4.4.2 Przycisk na manetce → transoptor → Pro Micro A2

Przycisk w manetce to styk w instalacji 12 V auta — **nie wolno** podać
12 V wprost na pin Arduino. Pośrednik: **osobny** transoptor PC817 —
1-kanałowy moduł „12 V” albo goła kostka PC817 z rezystorem **2,2 kΩ** —
który oddziela instalację auta od Arduino. **Nie** ten sam moduł
wielokanałowy co przyciski OSD (§4.4.4: jedna płytka ma jednakowe
rezystory wejściowe i wspólną masę wyjść — 12 V i 5 V na niej nie
mieszaj):

```
  STRONA AUTA (12 V)                    STRONA ARDUINO (5 V)
                                          
  +12 V ── bezp. 1 A ──┐                  Pro Micro A2 ●──────┐
                       │                  (INPUT_PULLUP —     │
                 [przycisk manetki]        wewnętrzny pull-up)│ kolektor
                       │                                      │
               IN+ ●───┘   ┌──────────┐              OUT ●────┘
                           │  PC817   │
               IN− ●───┐   │ (+ rezyst.│   GND ●──── Pro Micro GND
                       │   │  na płytce)│
  masa auta ───────────┘   └──────────┘

  przycisk wciśnięty → dioda PC817 świeci → tranzystor zwiera A2 do GND → LOW
```

- Jeśli przycisk w manetce **zwiera do masy** (a nie podaje +12 V): IN+ na
  +12 V przez bezpiecznik 1 A, IN− na przewód przycisku.
- Na module „12 V” rezystor przed diodą jest już dobrany (2–3 kΩ); goła
  kostka PC817 wymaga rezystora **2,2 kΩ** (min. 0,25 W) w szereg z diodą:
  przy 14,4 V to ~6 mA i ~0,08 W. **Nigdy** dioda PC817 wprost na 12 V ani
  moduł „5 V” (1 kΩ — ~13 mA i ~0,18 W w rezystorze SMD 0805, ponad jego
  moc). Zawsze bezpiecznik **1 A** przy odczepie +12 V.
- Pull-up po stronie Arduino daje `INPUT_PULLUP` w firmware — zewnętrzny
  nie jest potrzebny (wyjście PC817 to tylko „zwieracz do masy”).
- Firmware: `FEATURE_STALK`, dwa działania:
  - **krótko** → klawisz F15 → następny widok ekraniku ESP32 w zegarach.
    Gdy ekranik nie jest podłączony, BCM zmienia zamiast tego główny ekran;
  - **przytrzymanie 0,7 s** (`STALK_LONG_MS`) → klawisz F14 → **następny
    główny ekran** (A1 → A2 → A3 → A4 → A1, jak gest z górnej krawędzi),
    jeszcze w trakcie trzymania.

  Stare zachowanie (cykl jasności, F9): odkomentuj `STALK_F9`.
- `FEATURE_STALK` jest **włączone domyślnie** (v8.7). Stan na A2 musi trwać
  40 ms, a kolejne przełączenie wymaga puszczenia przycisku — impuls
  zakłóceń z instalacji 12 V nie zmieni ekranu. Sprawdzenie: Serial Monitor
  pokazuje `STALK: Next view` albo `STALK: Next screen`.
- Przycisk idzie **tylko** do Pro Micro, nie równolegle do ESP32: `INPUT_PULLUP`
  na A2 ciągnie do 5 V, a piny ESP32 wytrzymują 3,3 V.

#### 4.4.3 Czujnik paliwa → Nano #2 A7

Czujnik w baku 156 to pływak z rezystorem (ok. 10–20 Ω przy pełnym baku,
ok. 300–340 Ω przy pustym — **zmierz swój** między przewodem sygnałowym
a masą czujnika, kostka pod tylną kanapą). Są dwa warianty — zależnie od
tego, czy w aucie są jeszcze fabryczne zegary.

**Wariant docelowy — wskaźnika paliwa nie ma, w jego miejscu ekran BCM
(`FEATURE_FUEL_ADC` + `FEATURE_FUEL_DRIVE`).** Czujnika nikt już nie
zasila, więc robi to Nano: przez rezystor 330 Ω z pinu D13, ale **tylko na
czas pomiaru** (20 ms co 2 s). Stały prąd ~15 mA brałby z banku 0,36 Ah na
dobę postoju; impulsowo średnio ~0,2 mA.

```
  Nano #2 D13 ── 330 Ω ──┬── przewód sygnałowy czujnika (pływak w baku)
                         │
                         └── 1 kΩ ──┬──● Nano #2 A7
                                    │
                                   ═╪═ 100 nF
                                    │
  masa czujnika (kostka w baku) ────┴──● Nano #2 GND   (masa wspólna z autem)

  U(A7) = 5 V · R_pływaka / (R_pływaka + 330 Ω)
  pełny (≈ 15 Ω) → ADC ≈ 44      pusty (≈ 320 Ω) → ADC ≈ 503
```

- 1 kΩ w szereg z A7 chroni wejście przed zakłóceniami z długiego przewodu
  do bagażnika (~4 m); prąd wejścia ADC jest pomijalny, więc nie fałszuje
  pomiaru. Przewód 0,5 mm², z dala od zasilania wzmacniacza.
- D13 ma na płytce Nano diodę LED — mrugnie przy każdym pomiarze, to normalne.
  D13 nie może być jednocześnie wejściem airbag (`FEATURE_AIRBAG`) —
  firmware odmówi kompilacji.
- Lampka rezerwy, którą dawały zegary, jest teraz w BCM: rezerwa od 8 l
  (`fuel_sender.reserve_litres`), komunikat głosowy i pasek na A1.
- **Co znika, a co zostaje:** wylatują tylko dwa wskaźniki na konsoli
  środkowej — poziom paliwa i temperatura płynu; w ich miejscu jest ekran
  BCM. Temperatura płynu przychodzi z ECU silnika po K-Line (pin 7), paliwo
  z tego wejścia. Główne zegary (prędkościomierz, obrotomierz, kontrolki)
  zostają bez zmian. Po wyjęciu wskaźników sprawdź, czy lampka rezerwy
  w głównych zegarach dalej działa — jeśli brała sygnał ze wskaźnika
  paliwa, rezerwę i tak pokazuje i ogłasza BCM. Czujnik temperatury
  wskaźnika (osobny, przy termostacie) zostaje nieużywany — nie odłączaj
  czujnika ECU.

**Wariant przejściowy — wskaźnik paliwa jeszcze jest (`FEATURE_FUEL_ADC` bez
`FUEL_DRIVE`).** Czujnik zasila wskaźnik, Arduino tylko podgląda napięcie
na jego przewodzie przez dzielnik o dużej rezystancji:

```
  przewód sygnałowy czujnika ──┬── 100 kΩ ──┬──●  Nano #2 A7
  (kostka zegarów albo pompy)  │            │
                               │           ┌┴┐ 47 kΩ      Zener 5V1   100 nF
                               │           └┬┘            (katoda      │
                               │            │              do A7)      │
  masa czujnika / auta ────────┴────────────┴───────●─────────┴────────┘
                                                     Nano #2 GND
```

- W tym wariancie **nie** podłączaj D13 ani żadnego zasilania z Arduino —
  dołożyłbyś drugie źródło do obwodu zegarów i wskazówka zaczęłaby kłamać.

**Oba warianty:** firmware
`make -C arduino sensor_hub-upload PORT=… SENSOR_HUB_FEATURES="FUEL_ADC FUEL_DRIVE …"`
(bez `FUEL_DRIVE` w wariancie z zegarami) → linia `FUEL:<0-1023>` co 2 s →
moduł `fuel_sender` w BCM (`modules.fuel_sender: true`). Tabelę ADC → %
(`fuel_sender.calibration` w `config/local.yaml`) wypełnij przy
tankowaniach: odczyt przy prawie pustym baku, przy połowie i do pełna
(numer ADC widać w logu BCM i na porcie Nano).

#### 4.4.4 Jasność ekranu: PC817 na przyciskach OSD płytki → Pro Micro D14 / D15

Płytka głównego ekranu („10.1" LCD Display-G”, 1540×720) ma przyciski OSD:
Menu, Left/Up, Right/Down, Return, Power. **Left/Up i Right/Down zmieniają
jasność od razu, bez wchodzenia w menu, i naprawdę ściemniają podświetlenie
LED** (sprawdzone). Pro Micro „naciska” je transoptorami PC817: tranzystor
PC817 leży **równolegle do styków switcha**, a jego diodą steruje pin Arduino
przez 1 kΩ. Płytka i Arduino nie mają wspólnego prądu — tylko światło
w transoptorze, więc napięcie na switchu nie musi być znane z góry.

```
  STRONA ARDUINO (5 V)                     STRONA PŁYTKI EKRANU
                                          (switch OSD, np. Left/Up)
  Pro Micro D14 ── 1 kΩ ──┐               ┌──────────────┬──── nóżka „gorąca”
                          │ 1  ┌──────┐ 4 │              │     (np. 3,3 V przez
                          └────┤▶ PC817├──┘ kolektor   [switch]  pull-up płytki)
                               │  ⇉   │                  │
  Pro Micro GND ───────────────┤      ├──┐ emiter        │
                             2 └──────┘ 3│               │
                                         └───────────────┴──── nóżka „masa” (0 V)

  D14 = HIGH → dioda świeci → tranzystor zwiera switch = przycisk „wciśnięty”
  D14 = LOW / Hi-Z (reset, wgrywanie, brak USB) → przycisk „puszczony”
```

Tak samo **D15 → Right/Down**. Opcjonalnie trzeci kanał **D16 → Power**
(`FEATURE_OSD_POWER`, domyślnie wyłączone — jedno naciśnięcie wyłącza ekran,
więc tylko na wyraźne polecenie `OSD PWR`).

**Polaryzacja — najpierw zmierz, potem lutuj** (ekran włączony, multimetr na
V DC, czarna sonda na masie płytki — GND przy gnieździe zasilania):

1. Dotknij czerwoną sondą jednej nóżki switcha, potem drugiej (switch
   4-nóżkowy: dwie pary zwartych nóżek — mierz po jednej z każdej pary).
2. Nóżka z **0 V** to „masa” → do niej **emiter** PC817 (pin 3).
3. Nóżka z napięciem (zwykle **3,3 V**, czasem 5 V) to „gorąca” → do niej
   **kolektor** PC817 (pin 4).
4. Wciśnij switch palcem — napięcie na „gorącej” powinno spaść do ~0 V.
   Jeśli tak: to typowy przycisk do masy z pull-upem, PC817 zadziała.
5. **Obie nóżki mają napięcie** (żadna nie jest masą, np. matryca
   przycisków skanowana przez procesor płytki): kolektor na nóżkę
   o **wyższym** napięciu, emiter na **niższą**. Gdy po wciśnięciu `OSD TEST`
   nic się nie dzieje — zamień kolektor z emiterem (PC817 przewodzi tylko
   w jedną stronę) i wpisz wynik w `docs/TODO_2026-12-09.md` §2.
6. Napięcie na switchu > 30 V albo ujemne — nie podłączaj, opisz mi pomiar.

- **Zalecane: gołe kostki PC817 DIP-4, jedna na przycisk** (Left/Up,
  Right/Down; trzecia na Power, jeśli kiedyś). Dioda: anoda (pin 1) przez
  **1 kΩ** do D14/D15, katoda (pin 2) do GND Pro Micro → ~3,8 mA, PC817
  (CTR ≥ 50 %) zwiera kilka mA — wielokrotnie więcej, niż daje pull-up
  przycisku. Tranzystor: kolektor (pin 4) i emiter (pin 3) **wprost na
  nóżki switcha** — każda kostka osobno, więc dwa switche nie mają nic
  wspólnego ze sobą ani z GND Arduino. **Nie łącz** GND Arduino z masą
  płytki ekranu — izolacja jest celem.

> **⚠ Gotowa płytka „PC817 4 channel” — tylko po sprawdzeniu.** Typowe
> moduły tego rodzaju nie pasują do tego układu bez przeróbek:
>
> 1. **Wejście aktywne LOW** (częste): anoda diody idzie przez rezystor do
>    V1+, a pin IN to **katoda**. Wtedy stan „puszczony” firmware (pin LOW)
>    **zapala** diodę — przycisk OSD jest wciśnięty na stałe, zabezpieczenie
>    „po resecie wszystko puszczone” działa odwrotnie, a auto-repeat płytki
>    ekranu przewinie jasność do końca albo otworzy menu. Sprawdź
>    multimetrem (dioda / ciągłość): IN musi iść przez rezystor do **anody**
>    (pin 1 kostki), a wspólny „G/GND” wejścia do **katod** (pin 2) —
>    wejście aktywne HIGH. Inaczej modułu nie używaj.
> 2. **Wspólny emiter / G2 i pull-upy do V2 po stronie wyjścia:** łączą
>    oba switche ze sobą (i z GND Pro Micro, jeśli tam podłączysz G2) —
>    koniec izolacji, a przy przyciskach w matrycy (krok 5 wyżej) nie
>    zadziała wcale. Sprawdź, że emitery kanałów są osobno; pull-upy i diody
>    LED na wyjściu wylutuj.
> 3. **Wszystkie rezystory wejściowe jednakowe:** jeden kanał nie może mieć
>    2,2 kΩ na 12 V (manetka), a inne ~1 kΩ na 5 V. **Nie mieszaj** 12 V
>    i 5 V na jednej płytce — manetka ma osobny transoptor (§4.4.2).
- **Która strona rozjaśnia:** firmware zakłada **Right/Down = jaśniej**
  (D15). Jeśli `OSD UP 1` ściemnia, odkomentuj `#define OSD_SWAP_KEYS`
  w sketchu i wgraj ponownie (przewodów nie ruszasz).
- **Czasy:** naciśnięcie 80 ms, przerwa 120 ms. Gdy płytka gubi kroki,
  wydłuż na próbę `OSD T 150 200` (do resetu Pro Micro); dobre wartości
  wpisz w `OSD_PRESS_MS_DEFAULT` / `OSD_GAP_MS_DEFAULT` (osd_logic.h).
- **Okienko jasności:** pierwsze naciśnięcie Right/Down tylko je otwiera
  (jasność bez zmian), a po ok. 10 s bez naciskania samo znika. BCM otwiera je
  sam (`osd_menu_s`), `OSD TEST` też; przy ręcznych `OSD UP/DN` zacznij od
  `OSD UP 1`. Zmierzone 29.12.2026: 100 kroków, przytrzymanie od końca do końca 10,07 s.
- **Przytrzymanie:** `OSD HOLD UP|DN <500..20000 ms>` trzyma przycisk, płytka
  sama powtarza kroki. Tylko do dojazdu do końca zakresu.
- **Bezpieczeństwo:** kolejka przyjmuje najwyżej 64 kroki na polecenie, odrzuca nowe
  polecenie w trakcie (`OSD:BUSY`), `OSD STOP` puszcza przycisk od razu,
  kalibracja CAL/CAL2 i utrata USB zatrzymują kolejkę. Backend „osd” po
  stronie BCM (następny etap) nie zejdzie poniżej podłogi jasności
  (`min_pct`) i nigdy nie wyśle Power; minimum płytki to przyciemnione,
  nie wyłączone podświetlenie (sprawdź to raz: `OSD UP 1`, `OSD DN 64`, `OSD DN 40`).

#### 4.4.5 Czujnik światła BH1750 (GY-302) → Pro Micro D2 / D3 (I2C)

Zamiast telefonu (bateria w mrozie) — moduł **GY-302 z BH1750**, I2C.
Firmware sam wykrywa BH1750 pod **0x23** (ADDR do masy / wiszące — tak jest
na GY-302) albo **0x5C** (ADDR do VCC), a jako alternatywę **VEML7700**
(0x10). Bez bibliotek, odczyt co 0,5 s, linia `LUX:<lx>` co 2 s i przy dużej
zmianie.

```
  Pro Micro                 skrętka 4-żyłowa ≤ 1 m              GY-302 (BH1750)
  VCC (5 V) ●──────────────────────────────────────────────────● VCC
  GND       ●──────────────────────────────────────────────────● GND
  D2  (SDA) ●─────────────── para skręcona z GND ──────────────● SDA
  D3  (SCL) ●─────────────── para skręcona z VCC ──────────────● SCL
                                                                ● ADDR — nie
                                                                  podłączaj (0x23)
```

- **Na Nano #2 zamiast Pro Micro** (`FEATURE_LUX` albo `FEATURE_ONLY_SENSORS`
  w `sensor_hub`): SDA → `A4`, SCL → `A5`, VCC → `5V`, GND → `GND`. Reszta uwag
  niżej, także pomiar poziomów, jest taka sama.
- **Zasilanie 5 V z pinu VCC Pro Micro** — GY-302 ma własny stabilizator
  3,3 V i rezystory podciągające SDA/SCL na module. Nie dokładaj własnych
  pull-upów; firmware włącza też słabe wewnętrzne (Wire), magistrala chodzi
  wolno (50 kHz) z limitem czasu 25 ms — zawieszony czujnik nie zatrzyma
  przycisków.
- **Poziomy I2C — jeden pomiar przed montażem.** ATmega32U4 przy 5 V
  uznaje „1” od **3,5 V** (0,7·VCC), a moduły GY-302 bywają różne: jedne
  podciągają SDA/SCL do swoich 3,3 V, inne do 5 V z VIN. Podłącz moduł,
  wgraj firmware, odczekaj (magistrala w spoczynku) i zmierz V DC
  SDA→GND i SCL→GND:
  - **~3,6–4,2 V** — dobrze (pull-up modułu 3,3 V + wewnętrzny 5 V),
    zostaw jak jest;
  - **~3,3 V lub mniej** — za mało dla 32U4 (błędy, `LUXSENS:NONE`);
  - **pełne ~5 V** — moduł podciąga do 5 V, a BH1750 dostaje na piny więcej
    niż dopuszcza jego karta.
  W dwóch ostatnich przypadkach daj **2-kanałowy konwerter poziomów I2C
  (BSS138)** między Pro Micro (strona HV = 5 V) a czujnikiem (strona LV =
  3,3 V z modułu) albo moduł, który go ma (`LISTA_ZAKUPOWA.md` D4).
- **Przewód ≤ 1 m, skrętka** (SDA skręcony z GND, SCL z VCC — np. dwie pary
  ze skrętki sieciowej), z dala od przewodów wzmacniacza i przetwornic.
  Dłuższy przewód = błędy I2C (widać w `LUX?` i jako `LUXSENS:NONE`).
- **Montaż:** okienkiem czujnika **do góry**, pod przednią szybą na desce
  (np. przy kratce nawiewu przy szybie, środek deski), tak żeby widział
  niebo, a nie: ekran, cień słupka, odblask chromu. Nie za przyciemnianym
  pasem szyby. Moduł w małej obudowie z otworem / przezroczystym okienkiem,
  przyklejony taśmą 3M; płytka nie może dotykać metalu.
- **Sprawdzenie:** Serial Monitor → `LUX?` (typ, adres, zakres, lx); zasłoń
  czujnik dłonią — lx spada do kilku, latarka — rośnie. Bez czujnika
  `LUXSENS:NONE` (raz, przy zmianie); wykrywanie ponawia sam co 10 s, nic
  nie trzeba resetować.
- **VEML7700** (np. moduł Adafruit) podłącza się tak samo (VIN 5 V, GND, SDA,
  SCL); firmware rozpozna go po rejestrze ID i sam dobierze wzmocnienie
  i czas integracji.
- LDR na A1 (`FEATURE_LIGHT`, linia `LIGHT:`) zostaje jako zapas.
  Kolejność źródeł w BCM (następny etap): lux z Arduino > telefon > LDR.

#### 4.4.6 Podgląd wskaźników paliwa i temperatury (zegary zostają) → A3 / A10 / A9

Wskaźniki paliwa i temperatury płynu na konsoli środkowej **zostają**
(OBD jeszcze nie ma). Arduino tylko **podgląda napięcie** na trzech
przewodach w kostce za wskaźnikami — przez dzielnik o dużej rezystancji,
który nie obciąża zegarów. Trzy identyczne obwody, **100 kΩ / 33 kΩ**:

```
  przewód w kostce wskaźników         przy Pro Micro (krótko, na płytce)
  ───────────────────────────
  paliwo  (sygnał czujnika) ──── 100 kΩ ──┬──────────┬──────────┬──● A3
                                          │          │          │
                                        ┌┴┐ 33 kΩ   ─┴─ Zener  ═╪═ 100 nF
                                        └┬┘          ▲  5V1     │
                                          │          │ (katoda  │
  masa Pro Micro / auta ──────────────────┴──────────┴──do pinu)┴──● GND

  temperatura (sygnał czujnika) ─ 100 kΩ ─ … ten sam układ … ─────● A10 (pad „10”)
  zasilanie wskaźników (+12/14 V) ─ 100 kΩ ─ … ten sam układ … ───● A9  (pad „9”)

  U(pin) = U(przewód) · 33 / 133  →  20,2 V na przewodzie = 5 V na pinie
  Zener 5V1 obcina skoki (rozruch, zrzut obciążenia), 100 kΩ ogranicza prąd
  do ~0,1 mA, 100 nF tłumi zakłócenia i daje ADC niską impedancję.
```

- **Który przewód:** pomiary z `docs/TODO_2026-12-09.md` §3 (zasilanie
  ~12/14 V, masa 0 V, paliwo i temperatura — napięcie zależne od stanu).
  **Nie przecinaj** — podłącz się złączką / lutem z boku izolacji.
  **Nie** podłączaj się pod czujnik temperatury ECU przy silniku.
- **Zasilanie wskaźników (A9)** to odniesienie: wskazania paliwa
  i temperatury zależą od napięcia instalacji (12,0 V na postoju, 14,4 V na
  chodzie). BCM (następny etap) liczy **stosunek** F/V i T/V — niezależny od napięcia
  instalacji i od 5 V z USB, które jest odniesieniem ADC.
- Elementy (×3): 100 kΩ, **33 kΩ**, Zener 5V1 (BZX55C5V1 / 1N4733A),
  100 nF — przylutuj **przy Pro Micro** (płytka uniwersalna), do kostki
  idzie jeden przewód sygnałowy na kanał + wspólna masa.
- **Dlaczego 33 kΩ, a nie 47 kΩ:** z 47 kΩ kanał zasilania (A9) przy
  ładowaniu 14,4–14,8 V stałby na 4,6–4,7 V — tuż przy napięciu odniesienia
  ADC (5 V z USB, w praktyce 4,75–5,25 V) i w miękkim kolanie Zenera 5V1.
  ADC nasycałby się na 1023, a prąd upływu Zenera (nieliniowy, zależny od
  temperatury, inny na każdym kanale) psułby stosunek F/V i T/V akurat na
  pracującym silniku — kalibracja tego nie naprawi. Z 33 kΩ wszystkie trzy
  kanały mają ten sam zapas, a Zener przy ≤ 3,7 V nie przewodzi wcale.
  Oczekiwane odczyty (USB 5,00 V):

  | Napięcie na przewodzie | Na pinie | ADC (`GAUGE?`) |
  |---|---|---|
  | 12,0 V (postój) | 2,98 V | ~609 |
  | 14,4 V (ładowanie) | 3,57 V | ~731 |
  | 14,8 V | 3,67 V | ~751 |
  | 20 V (usterka regulatora) | 4,96 V | ~1015 |

  `GAUGE?` dopisuje **NASYCONY** przy ADC ≥ 1020 — wtedy coś jest nie tak
  (zły rezystor, USB mocno poniżej 5 V).
- **Bez USB (komputer wyłączony, zapłon włączony):** przez 100 kΩ płynie
  ~0,12 mA na kanał — bezpiecznie dla pinu, **ale** prąd idzie przez diodę
  ochronną pinu na szynę VCC Pro Micro (razem ~0,35 mA) i dalej do BH1750
  i sieci 5 V USB komputera. Może to „podzasilić” ATmegę do stanu
  nieokreślonego (brownout) i przy następnym starcie wyjścia OSD przez
  chwilę też. **Sprawdź raz:** USB odpięte, zapłon włączony, V DC między
  VCC a GND Pro Micro — ma być **poniżej ~1 V**. Jeśli więcej: rezystor
  **100 kΩ–1 MΩ** VCC→GND na płytce Pro Micro (upust), albo zasilaj
  dzielniki z punktu włączanego razem z komputerem.
- **Firmware:** `FEATURE_GAUGES` → co 2 s
  `GAUGE:F=<adc>,T=<adc>,V=<adc>` (mediana próbek, surowe ADC). Linii
  `FUEL:` Pro Micro **nie** wysyła — ta należy do Nano #2 (czujnik w baku
  zasilany wprost, inna skala, §4.4.3). Diagnostyka: `GAUGE?` pokazuje ADC
  i przybliżone napięcie na przewodzie (przelicza przez 133/33).
- **Później (po wyjęciu wskaźników):** czujniki trzeba będzie zasilać
  z Arduino (jak `FEATURE_FUEL_DRIVE` w §4.4.3) — to osobny wariant
  firmware, jeszcze nie zrobiony; do tego czasu wskaźniki muszą być w aucie.

#### 4.4.7 Dwie drabinki naraz: A0 (adapter SWC) + A6 (panel z pokrętłem)

Obie drabinki działają **jednocześnie i niezależnie**: każda ma własny
pull-up 1 kΩ do 5 V (przy Pro Micro), własną tabelę zmierzonych
rezystancji (`SWC_R_OHM` dla A0 — już wypełniona, `PANEL_R_OHM` dla A6 —
też wypełniona), własną kalibrację w EEPROM (`CAL` / `CAL2`, kasowanie `RESET`
/ `RESET2`) i własny stan wciśnięć — przytrzymany przycisk na kierownicy
nie blokuje pokrętła i odwrotnie. Przesłuch multipleksera ADC między A0 i A6
usuwa firmware (dwie konwersje „na rozruch” i mediana z pięciu).

```
          +5 V (VCC Pro Micro)
            │            │
           ┌┴┐ 1 kΩ     ┌┴┐ 1 kΩ
           └┬┘          └┬┘
  A0 ●──────┴── KEY      │            adapter SWC kierownicy (§4.2)
  A6 ●───────────────────┴── KEY1     kostka panelu z pokrętłem (§4.4.1)
  GND ●─────── masa obu kostek (wspólna z Arduino)
```

**Kolejność dla panelu (A6):**
1. Wgraj firmware. Panel działa od razu z tabeli `PANEL_R_OHM`.
2. Któryś przycisk się myli? Wpisz `CAL2` i naciskaj po kolei przyciski,
   o które pyta (30 s na krok; bez reakcji = przerwane bez zmian). Progi
   z EEPROM mają wtedy pierwszeństwo, `RESET2` wraca do tabeli.
3. `VAL2` pokazuje aktualne progi, `ADC2` — 5 s surowego odczytu.

---

## 5. Tabela połączeń — USB, obraz, audio

### 5.1 Obraz

| Skąd | Dokąd | Uwagi |
|------|-------|-------|
| M910q, wyjście główne | wyświetlacz **10,1" IPS 1540×720** + dotyk USB (alternatywnie 10,1" 1280×800) | dashboard, port 5002 |
| M910q, wyjście drugie | wyświetlacz **6,86" 1280×480** *(opcjonalny)* | statystyki, port 5003 |

> **Nazwy złączy sprawdź na swojej maszynie**, nie zakładaj z góry. Na
> referencyjnym M910q złącza enumerują się jako `HDMI-A-1` / `HDMI-A-2`
> (xrandr: `HDMI-1` / `HDMI-2`), a **główny panel wyszedł na złączu 2** —
> patrz komentarz w `config/scripts/bcm-splash-play.sh`. Jeżeli Twoja sztuka
> ma wyjścia DisplayPort, potrzebne będą pasywne przejściówki DP → HDMI.

Nazwy złączy sprawdź: `for f in /sys/class/drm/card*-*/status; do echo "$f: $(cat $f)"; done`

**Aktywne przejściówki nie są potrzebne** i bywają źródłem problemów
z wykryciem ekranu.

### 5.2 USB — bezpośrednio w port M910q

| Urządzenie | Dlaczego bezpośrednio |
|------------|----------------------|
| DAC ES9038Q2M | USB Audio Class 2 — hub dokłada opóźnienie i rywalizację o pasmo; zasilany z USB M910q, więc gaśnie razem z BCM |
| Moduł przekaźnika 5 V (cewka KA wzmacniacza) | musi mieć 0 V w S3 — hub jest zasilany z bufora i trzymałby wzmacniacz włączony (§2.6) |
| Graber AHD 4-kanałowy | cztery strumienie 720p naraz potrzebują stałego pasma |

### 5.3 USB — przez hub (zasilany, 7 portów)

| Urządzenie | Port |
|------------|------|
| Arduino Pro Micro | `/dev/ttyACM0` |
| Arduino Nano #1 | `/dev/ttyBCM_NANO` (reguła udev, `ARDUINO_SETUP_GUIDE.md` § 6.9) |
| Arduino Nano #2 | `/dev/ttyBCM_SENSOR` (jak wyżej) |
| FT232RL albo kabel KKL (K-Line) | `/dev/ttyUSB_kline` |
| ESP32-S3 (wyświetlacz 1,8", § 11) | `/dev/ttyACM_display` |
| GPS na przejściówce USB-UART 3,3 V ([`GPS_MODUL.md`](GPS_MODUL.md)) | `/dev/serial/by-path/…` |
| Sterownik foteli, osobne Nano ([`FOTELE.md`](FOTELE.md)) | `/dev/ttyBCM_SEATS` |
| Modem LTE Huawei E3372 | — |
| Mikrofon USB | — |
| Dotyk wyświetlacza głównego | — |

> **Hub musi mieć własne zasilanie** (z szyny buforowanej). Osiem urządzeń nie
> wyrobi się na prądzie z portu M910q.

> **Reguły udev są konieczne.** Bez nich numeracja `/dev/ttyUSBn` zmienia
> się między restartami i K-Line trafia na port Arduino.

### 5.4 Audio

| Skąd | Dokąd | Kabel |
|------|-------|-------|
| DAC **RCA L/R** (przy M910q) | rozgałęźniki Y przy wzmacniaczu | 2 × RCA ekranowany, 0,5–1 m |
| rozgałęźnik Y | wzmacniacz TDA7850, wejścia przód L/R | RCA |
| rozgałęźnik Y | wzmacniacz TDA7850, wejścia tył L/R | RCA |
| Wzmacniacz **CH1** | ISO **B5/B6** — głośnik przód lewy (Kenwood KFC-S1756, 4 Ω) | 1,5 mm² do przejściówki ISO |
| Wzmacniacz **CH2** | ISO **B3/B4** — głośnik przód prawy | 1,5 mm² do przejściówki ISO |
| Wzmacniacz **CH3** | ISO **B7/B8** — głośnik tył lewy | 1,5 mm² do przejściówki ISO |
| Wzmacniacz **CH4** | ISO **B1/B2** — głośnik tył prawy | 1,5 mm² do przejściówki ISO |

Zasilanie i włączanie (F14, KA, F15, moduł 5 V na USB M910q), tabela ISO B
i test baterią 1,5 V — §2.6. Cały tor audio jest **z przodu**: DAC przy
M910q, wzmacniacz obok, do drzwi idzie fabryczna wiązka głośnikowa.

> **DAC.** Podstawowo pudełko USB z **ES9038Q2M** i wyjściem RCA (USB Audio
> Class 2, bez sterowników w Linuksie); w `config` jest już
> `audio.dac: ES9038Q2M` i `audio.sink: alsa_output.usb-` — kod bez zmian.
> Wpięty **bezpośrednio w port M910q**, zasilany z USB, więc włącza się
> i gaśnie razem z BCM. Sprawdzenie: `aplay -l` i
> `cat /proc/asound/cardX/stream0`. Zapas budżetowy: **Behringer UCA202**
> (16 bit / 48 kHz, UAC1) — recenzenci zgłaszają słabszą odporność na
> przydźwięk. **Nie wstawiaj izolatora USB ADuM3160** przed ES9038Q2M —
> izolator jest tylko full-speed, a DAC to urządzenie high-speed UAC2.

> **Przód i tył dostają ten sam sygnał stereo.** Balans L/P w software, bez
> fadera przód/tył. Karta USB 7.1 (CM6206) ma sens tylko wtedy, gdy kiedyś
> naprawdę będzie potrzebny fader.

> **Krótki RCA, z dala od mocy.** Kabel ma 0,5–1 m — nie prowadź go wzdłuż
> pary 10 mm², przewodów step-upu ani wyjść wzmacniacza. Równoległy
> przebieg to najprostszy sposób na przydźwięk.

> **Pętla masy.** DAC ma masę przez USB i M910q (a M910q przez „−” step-upu
> w punkcie gwiazdy pod deską), wzmacniacz ma masę w **tym samym punkcie** —
> pętla przez ekran RCA jest więc mała. Jeżeli mimo to słychać buczenie zmieniające się
> z obrotami silnika: najpierw sprawdź połączenie masy wzmacniacza z punktem
> masy, potem przetrasuj RCA, a na końcu wstaw przed wzmacniaczem pasywny
> izolator masy RCA 1:1 (transformatorowy). Płytka TDA7850 ze stopniem
> BA3121 też pomaga.

> **Głośniki.** Przez przejściówkę ISO do fabrycznego złącza **ISO B** —
> bez nowych przewodów przez gumowe przepusty drzwiowe. Pary i polaryzację
> ustal baterią 1,5 V (§2.6); wyjścia są mostkowe, żaden „−” nie idzie do
> masy.

**Ustawienie wzmocnienia:** głośność systemu ~75 %, EQ płasko, gain
wzmacniacza (jeśli płytka go ma) na minimum; podnoś do pierwszych
zniekształceń i cofnij o krok. Bez subwoofera włącz filtr górnoprzepustowy
ok. 80 Hz na wszystkich kanałach.

### 5.5 Kamery

| Kanał | Miejsce | Wyzwalanie |
|-------|---------|-----------|
| CH0 | przód, za lusterkiem wstecznym | ręcznie / DVR |
| CH1 | tył, ramka tablicy rejestracyjnej | bieg wsteczny |
| CH2 | lewe lusterko / błotnik | lewy kierunkowskaz |
| CH3 | prawe lusterko / błotnik | prawy kierunkowskaz |

Priorytet: **bieg wsteczny > lewy kierunkowskaz > prawy kierunkowskaz >
brak**. Bieg wsteczny wchodzi przez PC817 na Pro Micro D5; kierunkowskazów
BCM jeszcze nie czyta.

---

## 6. Bezpieczniki — zestawienie

Pełna tabela z uzasadnieniem: ZB §8.1. Skrót:

| Oznaczenie | Wartość | Gdzie | Chroni |
|------------|---------|-------|--------|
| **F1** | 20 A, MIDI/AMI lub ANL | przy klemie „+”, ≤ 30 cm | ~5 m przewodu 6 mm² do ładowarek (biorą 11,9–13,0 A) |
| **FK** | 1 A ATO | z przodu, w miejscu wpięcia w zapłon / D+ | przewód 0,75 mm² do cewki K1 |
| **FC1, FC2** | 7,5 A ATO | przy OUT+ każdego XH-M603, przed złączeniem | płytki XH-M603 (≤ 8 A) od strony banku |
| **F12** | MIDI 30 A (nominalnie 15 A — ZB §8.1 Stan rynku), MIDI/AMI lub ANL | przy bloku L+ | przewód ładowania 6 mm² od strony banku |
| **FB1…FB7** | 10 A ATO / mini | na „+” każdego pakietu, 5–10 cm od zacisku | zwarcie pojedynczego pakietu |
| **F7** | **MIDI 40 A** (MTA MIDIVAL / Littelfuse MIDI 498, przykręcany, 2 kA @ 32 V) | przy bloku L+, przed czymkolwiek innym | para 10 mm² do skrzynki pod deską i wszystko za nią (~2,2 kA zwarciowo przy bloku) |
| **F8** | 10 A ATO | płytka B pod deską, X9 | wejście step-upu (do 6,6 A przy 11 V) |
| — | 5 A | wyjście step-upu, pod deską | przewód 20 V do M910q (~0,5–1 m) |
| **F9** | 2 A ATO | płytka B, X10 | LM2596 — wyświetlacze |
| **F10** | 3 A ATO | płytka B, X11 | MP1584 — logika, Arduino |
| **F11** | 5 A ATO | płytka B, X12 | AUX 12 V: moduł przekaźników, hub USB |
| **F13** | 2 A ATO (opcja) | płytka B, X13 | wstrzykiwacz 5 V telefonu |
| — | 1 A | przy banku (blok L+) | przewód 18 — pomiar napięcia banku do przodu |
| — | 2 A | odgałęzienie +15 → buck 5 V wyświetlacza ESP32 | moduł wyświetlacza 1,8" (§ 11.3) |
| **F14** | **ATO 20 A**, hermetyczna oprawka inline na 4–6 mm² | blok wejściowy pod deską, przed LVD i KA | gałąź wzmacniacza 4–6 mm² (omija LVD, §2.6); zwarciowo szac. 500–600 A |
| **F15** | 1 A ATO | płytka B, X14 (za LVD) | cewka KA przez moduł przekaźnika 5 V na USB M910q |
| — | 15 A ATO (przyszłość) | rozgałęzienie za KA | subwoofer TPA3116D2 |
| — | 1 A ATO (opcja) | odczep z linii za KA, oprawka inline | wentylator wzmacniacza (cienkich przewodów F14 nie chroni) |

Wkładki pod deską (F8–F11, F13, F14, F15) mogą być zwykłymi ATO — prąd
zwarciowy na końcu pary 10 mm² ogranicza jej pętla (≈ 15 mΩ) z rezystancją
banku i styków do szacunkowo **500–600 A** (najgorzej ok. 800 A), poniżej
ok. 1 kA zdolności wyłączania ATO (ZB §8.1). FC1/FC2 w bagażniku też są
ATO, ale z innego powodu: ich gałąź ogranicza rezystancja ładowarek
i przewodu ładowania — ok. 510–640 A (ZB §5.4). **F7 i F12 widzą pełne ~2,2 kA banku**
— klasa MIDI/AMI (2 kA @ 32 V wg kart; przy ≤ 14,4 V i z rezystancją
oprawek przyjęte świadomie, ZB §7.4) albo, z większym zapasem, ANL
(≥ 2,7 kA). **F1** przy klemie rozruchowego widzi szacunkowo 1,2–2,5 kA —
ta sama klasa (ZB §8.1). Przy banku z obwodów odbiorników stoi tylko F7
(i 1 A przewodu pomiarowego); każdy odbiornik ma wkładkę na początku swojego
krótkiego odcinka w skrzynce pod deską. Wyjątek to FK — jego przewód
biegnie w drugą stronę, do cewki K1 w bagażniku.

---

## 7. Masy

**Jedno połączenie z karoserią** dla całego head unitu — **w bagażniku, przy
banku** (ZB §8.3) — i **jeden punkt gwiazdy z przodu**, połączony z nim
wyłącznie czarnym 10 mm².

**Punkt masy przy banku (bagażnik):**

- **osobny blok masowy** tuż obok banku, a z niego **jeden** przewód 6 mm²
  do karoserii; śruba do gołego metalu, oczyszczonego ze szpachli
  i lakieru, zabezpieczona wazeliną techniczną — **nie** w podłodze nad
  zbiornikiem paliwa (ZB §4.7),
- blok P− banku dochodzi do niego **wyłącznie przez rozłącznik S1 100 A**
  (przewód 17). Z S1 w torze **nie używaj P− jako punktu masy** i nie
  dawaj żadnego bezpośredniego mostka P− → blok masowy: każda masa
  wylądowana na P− albo taki mostek omija S1 i po jego otwarciu wszystkie
  odbiorniki dalej wiszą na banku — S1 nic by nie odcinał (tak samo
  ZB §8.3),
- schodzą się w nim: masa banku (z P− przez S1), masy obu XY-SK120
  (wejście i wyjście to jeden zacisk) i obu XH-M603, „−” TVS/C1, zacisk 85
  K1 i **czarny 10 mm² z przodu** (przewód 19a).

**Punkt gwiazdy pod deską (skrzynka obok M910q):**

- kołek albo blok masowy w skrzynce, izolowany od jej obudowy i od
  karoserii,
- lądują na nim: XH-M609 VIN−, masa płytki B (X8.2), „−” step-upu (czyli
  powrót M910q), LM2596 i MP1584, Arduino, moduły przekaźników, cewka KA
  (85), wstrzykiwacz telefonu i **masa wzmacniacza** (4–6 mm²). DAC ma masę
  przez USB i M910q,
- jedyne połączenie dalej to **czarny 10 mm² do punktu masy przy banku**.
  **Nie łącz** punktu gwiazdy z karoserią z przodu — powstałaby pętla
  masy przez nadwozie (prąd odbiorników płynąłby częściowo blachą, a różnica
  potencjałów między przodem a tyłem wchodziłaby w audio),
- M910q, wzmacniacz (radiator!), panele i moduły **nie dostają własnej masy
  do karoserii**; mocuj je na podkładkach izolacyjnych. Jeżeli obudowa
  M910q albo radiator dotyka metalu, to druga droga masy — przy przydźwięku
  sprawdź to pierwsze.

**Sprawdzenie:** przy odpiętym czarnym 10 mm² (jeden koniec) i odłączonym
CP2102 omomierz między punktem gwiazdy a karoserią ma pokazać **przerwę**.
Po podpięciu: < 0,5 Ω między punktem gwiazdy a klemą „−” akumulatora.

Wyjątki, które z natury dotykają masy auta:

- **masa pojazdu po stronie PC817** (ISO A8, wyłączniki) — celowo
  odizolowana od masy Arduino. To sens optoizolacji (§3.1),
- **K-Line** — L9637D potrzebuje wspólnej masy z OBD-II pin 4/5 (§3.5), więc
  przez CP2102 i USB łączy gwiazdę z karoserią cienkim, sygnałowym
  połączeniem. Prąd tamtędy praktycznie nie płynie; jeżeli mimo to
  przydźwięk zależy od podpięcia CP2102, wstaw między M910q a CP2102
  izolator USB ADuM3160 (CP2102 jest full-speed, więc izolator mu nie
  przeszkadza — w odróżnieniu od DAC-a, §5.4).

---

## 8. Kolejność montażu

```
0. Rozplanuj strefy montażu wg vehicle_layout_m910q.svg — zanim cokolwiek wywiercisz
1. Kosze przykręcone do grodzi (8 × M8, ZB §4.7) — PODŁOGI NIE WIERCISZ
2. Punkt masy przy banku — przygotuj i sprawdź omomierzem (< 0,5 Ω do klemy „−”)
3. Trasy przewodów — para 10 mm² (czerwony + czarny), cewka K1 i pomiar
   banku w peszlu, przelotki gumowe w każdej blasze, łącznik między koszami
   pod osłoną; oczka 10 mm² zaciśnięte zaciskarką do 10 mm²
4. Skrzynka pod deską — blok wejściowy, XH-M609, płytka B, step-up,
   F14 + KA, punkt gwiazdy (NIE do karoserii): zamontowana, BEZ wkładek
5. Moduły zasilania — wszystkie zaciski dokręcone, BEZ zasilania
6. Bank — siedem pakietów zmierzonych osobno i wyrównanych, bloki L+/L−/P+/P−
   z pokrywami, odcinki równej długości, FB1…FB7 10 A założone
7. Rozłącznik masy banku S1 w pozycji ROZWARTY
8. Nastawy modułów na stole (ZB § 11 etap 1)
9. Bezpiecznik F7 40 A (para do przodu), potem F1 20 A — wkładany JAKO OSTATNI
```

**Zasada:** każdy etap kończy się pomiarem. Podłączenie wszystkiego naraz
i szukanie potem, co nie działa, kosztuje wielokrotnie więcej czasu niż
sprawdzanie po jednym obwodzie.

To samo dotyczy Arduino: wgraj firmware i sprawdź każdą płytkę przez
`picocom` **na stole**, zanim podłączysz cokolwiek z auta.

---

## 9. Lista kontrolna przed pierwszym załączeniem

```
[ ] Bezpiecznik F1 20 A WYJĘTY
[ ] Rozłącznik masy banku S1 ROZWARTY
[ ] Polaryzacja na wtyku M910q sprawdzona multimetrem (środek „+”)
[ ] Step-up: bez obciążenia 19,9–20,5 V; test ~60 W i przy 11,0 V wejścia
    zaliczony; prąd jałowy zapisany (ZB §3.4)
[ ] XY-SK120 × 2: CV 14,40 V (±0,02 V między modułami), CC 5,0 A
    sprawdzone amperomierzem, OVP 15,0 V, wyjście po włączeniu: ON
[ ] XH-M603 × 2: 15,30 V / 14,00 V, sprawdzone zasilaczem lab.; test
    „12,6 V tylko na OUT” zaliczony (ZB §6.4 pkt 6)
[ ] XH-M609: 11,00 V / 12,60 V, sprawdzony zasilaczem laboratoryjnym
[ ] XH-M609: potwierdzone, że przełącza plus, i zmierzony pobór własny
[ ] Buck logiki MP1584: 5,0 V na wyjściu (zmierzone, nie „powinno być”)
[ ] Buck wyświetlaczy LM2596: napięcie wg panelu
[ ] Dioda 1N4007 na cewce K1 — katoda do 86
[ ] Para 10 mm²: F7 MIDI 40 A przy L+, oczka zaciśnięte i dokręcone,
    przepusty w blachach; czarny 10 mm² w punkcie masy przy banku (za S1)
[ ] Punkt gwiazdy pod deską bez połączenia z karoserią (przerwa przy
    odpiętym 10 mm² i odłączonym CP2102 — §7); M910q i radiator
    wzmacniacza nie dotykają metalu
[ ] Przewód 18 (pomiar banku, 1 A przy L+) dochodzi do J1 / Nano #2
[ ] Gałąź wzmacniacza: F14 ATO 20 A w hermetycznej oprawce przy bloku
    wejściowym pod deską, F15 1 A na płytce B (X14), 1N4007 na cewce KA —
    katoda do 86, masa wzmacniacza w punkcie gwiazdy
[ ] ISO B: pary i polaryzacja sprawdzone baterią 1,5 V, żaden pin B1–B8
    nie ma połączenia z masą; wzmacniacz NIE jest zasilany z ISO A4
[ ] ISO A7 daje 12 V tylko przy zapłonie (sprawdzone miernikiem)
[ ] Moduł 5 V cewki KA i DAC w portach M910q (nie w hubie); wybrany port
    ma 0 V w S3 (ładowanie USB w S3/S5 wyłączone w BIOS); bez 0 V w S3
    nie montuj — wzmacniacz drenowałby bank na postoju (§2.6)
[ ] TVS SMCJ20CA i kondensator 470 µF przed K1 zamontowane
[ ] FC1/FC2 7,5 A przy OUT+ XH-M603; F12: MIDI 30 A
    (nominalnie 15 A — ZB §8.1 Stan rynku) przy L+
[ ] Wszystkie siedem pakietów zmierzone osobno, rozrzut < 0,2 V
[ ] Bezpieczniki FB1…FB7 10 A na każdym pakiecie, 5–10 cm od zacisku
[ ] Odbiór po przekątnej: „+” z bloku L+, „−” z bloku P−
[ ] Odcinki pakietów równej długości (±30 mm), bloki pod pokrywami
[ ] Wszystkie zaciski dokręcone i pociągnięte ręką
[ ] Masa: < 0,5 Ω między punktem masy przy banku a klemą „−” akumulatora
    i między punktem gwiazdy pod deską a klemą „−”
[ ] Żaden przewód nie ociera o krawędź blachy ani o belkę dociskową kosza
[ ] Nic z instalacji 12 V nie idzie bezpośrednio na pin Arduino
```

Po odhaczeniu całości przejdź do procedury pomiarowej:
ZB § 11, etap 4.

---

## 10. Tabela połączeń — wariant testowo-rozwojowy

Ten rozdział dotyczy **wyłącznie** wariantu z
[`WDROZENIE_TESTOWE.md`](WDROZENIE_TESTOWE.md): mniej modułów, mniej okablowania,
M910q zasilany stale. Tabele §2–§5 opisują wersję docelową i tutaj **nie
obowiązują**.

> **Auto testowe dziś jeździ bez bufora** — M910q i telefon tracą zasilanie
> przy każdym zgaszeniu silnika ([`WDROZENIE_TESTOWE.md`](WDROZENIE_TESTOWE.md)
> §3). Poniższe tabele opisują tor buforowany, który ma to zmienić: ten sam
> co w ZB (step-up 20 V, 2 × XY-SK120, 2 × XH-M603, bank 7 × HR1221W
> w koszach 4 + 3) i w tym samym **rozmieszczeniu**: w bagażniku bank,
> ładowanie, S1 i F7 MIDI 40 A, do przodu jedna para 10 mm², a LVD,
> wkładki F8–F10 i step-up w skrzynce pod deską (ZB §8a). Brakuje tylko
> logiki domeny stałej, F11/F13/F15, wzmacniacza i drugiego ekranu.

**Rysunki — zacznij od tych dwóch.** Każdy element jest na nich narysowany
osobno: TVS i C1 to nie jeden bloczek, tylko dwa symbole z własnymi
połączeniami; cewka i styk K1 są rozdzielone (to jeden przekaźnik,
narysowany w dwóch miejscach).

| Arkusz | Zakres |
|--------|--------|
| [`../schematics/schematic_test_power.svg`](../schematics/schematic_test_power.svg) | **1/2 — zasilanie.** Tor ładowania z dwiema XY-SK120, bank w dwóch koszach z bezpiecznikami pakietów, LVD, rozłącznik masy, trzy przetwornice. Numery przewodów jak w tabelach niżej. |
| [`../schematics/schematic_test_signals.svg`](../schematics/schematic_test_signals.svg) | **2/2 — sygnały.** Oba transoptory, Arduino Nano, moduł przekaźnika, przycisk M910q, rozdział mas. |

Generator obu: [`../schematics/gen_test_schematics.py`](../schematics/gen_test_schematics.py)
— po zmianie tabel popraw generator i wygeneruj SVG ponownie, nie edytuj ich ręcznie.

Uzupełniająco: [`ignition_sense.svg`](../schematics/ignition_sense.svg)
(przebiegi czasowe uśpienia i wybudzania). Rysunki
[`schematic_test_build.svg`](../schematics/schematic_test_build.svg)
(skrócony schemat ideowy) i
[`wiring_test_build.svg`](../schematics/wiring_test_build.svg) (zacisk po
zacisku) pokazują ten sam tor z numeracją przewodów z tabel niżej — przy
rozbieżności obowiązują tabele
([`../schematics/README.md`](../schematics/README.md)).

### 10.1 Tor ładowania

> **Wariant PCB.** Przewody 3, 5 i 5a oraz TVS, C1, K1 i D6 mogą siedzieć na
> trawionej płytce A — wtedy łączysz zaciski X1, X2 i X6 wg
> [`PCB_ZASILANIE.md`](PCB_ZASILANIE.md) §1.

| # | Skąd | Dokąd | Przewód | Zabezpieczenie |
|---|------|-------|---------|----------------|
| 1 | Akumulator rozruchowy **„+”** | Bezpiecznik **F1** (wejście) | 6 mm² | — |
| 2 | **F1** (wyjście) | **TVS + C1**, biegun „+” | 6 mm², ~5 m | **20 A** (MIDI/ANL), ≤ 30 cm od klemy |
| 3 | **TVS + C1** „+” | Przekaźnik **K1**, zacisk **30** | 6 mm² | — |
| 4 | Zapłon albo **D+** alternatora | **K1** zacisk **86** | 0,75 mm² | **FK 1 A** przy wpięciu |
| 5 | **K1** zacisk **87** | **XY-SK120 #1** (M1a) **IN+** | 2,5 mm² | — |
| 5a | **K1** zacisk **87** | **XY-SK120 #2** (M1b) **IN+** | 2,5 mm² | — |
| 6 / 6a | M1a / M1b **OUT+** | **XH-M603 #1 / #2** (M2a / M2b) **DC-IN+** | 2,5 mm² | — |
| 7 / 7a | M2a / M2b **OUT+** | złączenie gałęzi | 2,5 mm², obie równe | **FC1 / FC2 7,5 A** przy OUT+ |
| **B** | złączenie | **blok L+** banku | **6 mm²** | **F12** MIDI 30 A (nominalnie 15 A) przy bloku |

Nastawy i powody: §2.1 wyżej i ZB §5. Masy tego toru (K1 zacisk 85, „−”
TVS/C1, IN−/OUT− obu XY-SK120, DC-IN− obu XH-M603) idą do punktu masy przy
banku — §10.6.

> **Dioda 1N4007** równolegle do cewki K1 (zaciski 85–86), katodą do „+”.
> Bez niej impuls samoindukcji cewki wraca w instalację przy każdym
> zgaszeniu silnika.

#### Kierunki diod — sprawdź przed lutowaniem

| Element | Kierunek |
|---------|----------|
| **D5** — TVS SMCJ20**CA** | **bez znaczenia.** Sufiks „CA" = dwukierunkowa: nie ma anody ani katody, pasek na obudowie (jeśli w ogóle jest) nic nie znaczy |
| **D6** — 1N4007 | **pasek = katoda** → na zacisk **86** cewki, czyli po stronie plusa |

> **Pułapka przy zakupie TVS.** **SMCJ20A** (bez „C") to inna dioda —
> jednokierunkowa — i tam pasek musi iść na plus. Odwrotnie wlutowana jest
> zwarciem ~1 V na zasilaniu i **F1 idzie natychmiast**. Rozpoznasz miernikiem
> w trybie testu diody: **dwukierunkowa daje OL w obie strony**,
> jednokierunkowa ~0,7 V w jedną. Uzasadnienie: ZB §5.8.

### 10.2 Bank, para 10 mm², LVD, rozłącznik masy

| # | Skąd | Dokąd | Przewód | Zabezpieczenie |
|---|------|-------|---------|----------------|
| — | „+” pakietów #1…#4 / #5…#7 | bloki **L+** / **P+** | FLRY-B 2,5 mm², 0,25 m ±30 mm | **FB1…FB7** 10 A, osobno na pakiet |
| — | „−” pakietów #1…#4 / #5…#7 | bloki **L−** / **P−** | FLRY-B 2,5 mm², ta sama długość | — |
| — | L+ ↔ P+, L− ↔ P− | łączniki między koszami | 6 mm² OFC, 0,4–0,6 m, obie żyły równe | — |
| 8 | blok **L+** | skrzynka pod deską: blok wejściowy → **XH-M609 VIN+** | **10 mm² OFC czerwony**, ~4,5–5 m; w skrzynce blok → VIN+ 6 mm², ≤ 0,3 m | **F7 MIDI 40 A** przy bloku L+ (≤ 30 cm, pierwsza rzecz na bloku) |
| 9 | blok **P−** | **S1** rozłącznik masy 100 A → punkt masy przy banku | 6 mm² | — |
| 9a | **gwiazda masy przodu** (skrzynka pod deską) | **punkt masy przy banku** (za S1, nie na P−) | **10 mm² OFC czarny**, ta sama trasa co 8 | — |
| 10 | **XH-M609 VOUT+** | szyna odbiorników (listwa ATO / płytka B pod deską) | 6 mm², ≤ 0,5 m | chroniony F7 |

To ten sam układ co w wersji docelowej (§2.3, ZB §8a): para 8 + 9a to
jedyne przewody mocy między bagażnikiem a deską. LVD z przodu widzi napięcie
banku minus spadek na parze (≈ 0,1 V przy samym PC) — błąd po bezpiecznej
stronie, nastawy 11,00 / 12,60 V bez zmian (ZB §7.2, §8a.1). F7 przykręcasz
jako pierwszą rzecz na bloku L+; wkładkę wkładasz na końcu (ZB §11 Etap 4).

Nasuwki **F2 6,35 mm** w pełni izolowane, zaciskane zaciskarką zapadkową,
kapturki na biegunach. Odbiór po przekątnej: „+” z L+, „−” z P− — §2.2
i ZB §4.3.

### 10.3 Odbiorniki pod deską — zasilane stale

| # | Skąd | Dokąd | Przewód | Zabezpieczenie |
|---|------|-------|---------|----------------|
| 11 | szyna odbiorników | **step-up 20 V IN+** (M4) | 4 mm², ≤ 0,5 m | **F8** 10 A |
| 12 | **step-up OUT+** / **OUT−** | Wtyk M910q: środek „+”, ekran „−” | 4 mm², ~0,5–1 m | 5 A przy wyjściu przetwornicy |
| 13 | szyna odbiorników | **LM2596 IN+** | 1,5 mm² | **F9** 2 A |
| 14 | **LM2596 OUT+** / **OUT−** | Panel 7", złącze **PWM+** / **GND** | 1,5 mm² | — |
| 13a | szyna odbiorników | **MP1584 IN+** (M6 — logika, Nano; wyjście = przewód 25, §10.5) | 0,75 mm² | **F10** 3 A |

Wszystkie odbiorniki z tej tabeli stoją w skrzynce pod deską albo obok
niej, przy M910q — długich przewodów 20 V ani osobnych żył F9/F10 przez
auto nie ma; ich masy idą do gwiazdy przodu (§10.6).

> **F8 to 10 A.** Pełne 65 W na wtyku M910q przy wejściu 11,0 V to
> ok. 6,6 A z szyny (ZB §3.2) — 66 % wkładki. Z tą przetwornicą limit
> poboru CPU (RAPL) nie jest potrzebny.

**Logika panelu i dotyk zostają na USB M910q** — osobno idzie wyłącznie
podświetlenie. Panel ma jeden kabel USB do komputera i jedno złącze
zasilania podświetlenia.

> **Przewody 13 i 14 — 1,5 mm² celowo.** ZB §8.2 / §8a.2 podaje dla
> gałęzi F9 → LM2596 1,0 mm² (wersja docelowa, panel 10,1"). W wariancie
> testowym zostaje 1,5 mm² — grubszy przewód na bezpieczniku 2 A to
> tylko zapas, nie błąd. Panel 7" jest konfiguracją tymczasową
> (WDROZENIE_TESTOWE).

### 10.4 Wejścia optoizolowane — zapłon i bieg wsteczny

Rysunek: [`../schematics/schematic_test_signals.svg`](../schematics/schematic_test_signals.svg).
Przebiegi czasowe: [`../schematics/ignition_sense.svg`](../schematics/ignition_sense.svg).

**Płytką jest Arduino Nano** z `arduino/sensor_hub/sensor_hub.ino` — nie Pro
Micro. Pro Micro obsługuje SWC, enkoder i przyciski i do tej części nie jest
potrzebne. Piny poniżej odpowiadają `PIN_IGN 9` i `PIN_PWR_RELAY A0`
z firmware'u.

| # | Skąd | Dokąd | Przewód |
|---|------|-------|---------|
| 15 | Zapłon / ACC **12 V** | **R1** 2,2 kΩ / 0,25 W → **U1 (PC817)** pin **1** | 0,5 mm² |
| 16 | **U1** pin **2** | **Masa instalacji auta** — NIE punkt masy przy banku | 0,5 mm² |
| 17 | **U1** pin **4** | Nano **D9** | 0,5 mm² |
| 18 | **U1** pin **3** | Nano **GND** | 0,5 mm² |
| 20 | Nano **D9** | **C3** 100 nF → Nano **GND** | 0,5 mm² |
| 15a | Światło cofania **12 V** | **R3** 2,2 kΩ / 0,25 W → **U2 (PC817)** pin **1** | 0,5 mm² |
| 16a | **U2** pin **2** | **Masa instalacji auta** — wspólnie z przewodem 16 | 0,5 mm² |
| 17a | **U2** pin **4** | Pro Micro **D5** (pad `5`) | 0,5 mm² |
| 18a | **U2** pin **3** | Pro Micro **GND** | 0,5 mm² |
| 20a | Pro Micro **D5** | **C4** 100 nF → Pro Micro **GND** | 0,5 mm² |

Rezystory podciągające są zbędne — oba wejścia pracują jako `INPUT_PULLUP`.

> **Bieg wsteczny czyta Pro Micro (`FEATURE_REVERSE`), nie Nano.** Na Nano
> D10 to czujnik deszczu, a `sensor_hub` nie ma obsługi wstecznego. Krok po
> kroku: `URUCHAMIANIE_MODULOW_2026-12-27.md` §10A. Sygnał bierz z obwodu świateł cofania — czujnik na skrzyni podaje 12 V,
> a lampa jest w tej samej kloszy, obok której i tak biegnie kabel kamery.

> **Przewody 16/16a i 18/18a celowo idą do różnych mas.** Na tym polega
> optoizolacja: po jednej stronie PC817 jest masa auta, po drugiej masa
> Arduino. Zwarcie ich niweczy cały sens układu i wpuszcza do komputera
> wszystko, co jeździ po linii ACC.

### 10.5 Sterowanie przyciskiem zasilania M910q

Arduino nie wysyła żadnego protokołu — po prostu **zwiera przycisk
zasilania**, a resztę robi acpid, który jest już skonfigurowany
(§7.3 [`WDROZENIE_M910Q.md`](WDROZENIE_M910Q.md)).

| # | Skąd | Dokąd | Przewód |
|---|------|-------|---------|
| 21 | Nano **A0** | Moduł przekaźnika **IN** | 0,5 mm² |
| 22 | Nano **5 V** / **GND** | Moduł przekaźnika **VCC** / **GND** | 0,5 mm² |
| 23 | Przekaźnik **COM** | Przycisk zasilania M910q, zacisk 1 | 0,5 mm² |
| 24 | Przekaźnik **NO** | Przycisk zasilania M910q, zacisk 2 | 0,5 mm² |
| 25 | **MP1584 OUT+** / **OUT−** | Nano **5 V** / **GND** | 0,75 mm² |

Styki przekaźnika idą **równolegle** do przycisku — przycisk dalej działa
normalnie i zostaje ratunkiem awaryjnym.

| Impuls na A0 | Efekt |
|--------------|-------|
| **250 ms** przy pracy | uśpienie do S3 |
| **250 ms** w S3 | wybudzenie w ~3 s |
| **250 ms** po wyłączeniu | start (zimny, ~40 s) |
| **5 s** | twarde wyłączenie — pobór spada do 50–150 mA + prąd jałowy step-upu (ZB §2.1) |

> **Przetnij żyłę VBUS (czerwoną) w kablu USB do Nano.** Płytka jest
> zasilana z MP1584 (przewód 25) i musi żyć, gdy M910q śpi — a wtedy port USB
> jest martwy. Dwa źródła 5 V zwarte razem to niepotrzebne ryzyko; dane po USB
> działają bez VBUS.

> **Zaciski przycisku znajdź miernikiem** w trybie ciągłości, przy maszynie
> odłączonej od zasilania: rozwarte, zwarte przy wciśnięciu.

### 10.6 Punkt masy przy banku i gwiazda przodu

Punkt masy to **osobny blok masowy**, nie blok P− — P− łączy się z nim
tylko przez S1 (§7). Lądują na nim: „−” TVS/C1, zacisk **85** K1, **IN−/OUT−** obu XY-SK120
(jeden zacisk — brak izolacji), **DC-IN−** obu XH-M603, blok **P−** banku
przez **S1** i **czarny 10 mm² z gwiazdy przodu** (przewód 9a). Z punktu
jeden przewód 6 mm² do karoserii. „−” akumulatora rozruchowego łączy się
z nim przez nadwozie — osobnego przewodu masy z ładowarek do klemy „−”
**nie ma** (ZB §5.6).

**Gwiazda masy przodu** — blok masowy na izolowanej podstawie w skrzynce pod
deską: **VIN−** XH-M609, **IN−** przetwornic step-up, LM2596 i MP1584
(a przez „−” step-upu M910q), GND Nano i modułu przekaźnika. Z bankiem łączy
ją **wyłącznie** przewód 9a; z karoserią **nie** (ZB §8.3).

**Jedyny wyjątek:** masa wejść optoizolowanych (**U1 pin 2** i **U2 pin 2**,
przewody 16 i 16a) idzie do masy instalacji auta.

### 10.7 Kolejność podłączania

```
1. S1 rozwarty, bank odłączony, F1 wyjęty z oprawki.
2. Nastawy i testy na stole (ZB §11 Etap 1):
   step-up 19,9–20,5 V bez obciążenia, test ~60 W i przy 11,0 V ·
   LM2596 wg panelu · 2 × XY-SK120 CV 14,40 V / CC 5,0 A ·
   2 × XH-M603 15,30 / 14,00 V (i test „12,6 V tylko na OUT”) ·
   XH-M609 11,00 / 12,60 V
3. Punkt masy przy banku — komplet z §10.6.
4. Bank (7 pakietów) w koszach, bloki L+/L−/P+/P−, FB1…FB7, łączniki,
   pomiar napięcia na L+/P−. Odbiór po przekątnej — ZB §4.3.
5. Przewody 8, 9a, 9, 10 — para 10 mm² (F7 przykręcona przy L+, wkładka
   jeszcze wyjęta), LVD pod deską, P− przez S1 do masy. Wkładkę F7 włóż
   na końcu tego kroku (ZB §11 Etap 4).
6. Przewody 11 i 12 — step-up. POMIAR 19,9–20,5 V BEZ podłączonego M910q.
7. Dopiero teraz M910q, potem 13–14 (podświetlenie) oraz 13a i 25
   (MP1584 → Nano; POMIAR 5,0 V na wyjściu przed podłączeniem Nano).
8. Na końcu przewody 1–7a i B — tor ładowania, przy zgaszonym silniku.
9. Rozruch silnika, pomiar prądu ładowania cęgami lub bocznikiem
   (ok. 10 A przy F12, ok. 5–7 A netto do banku w wariancie testowym —
   WDROZENIE_TESTOWE §3.3; ZB §11 Etap 5).
```

Punkt 6 pomijany „bo przecież sprawdzałem na biurku" to najczęstszy sposób
na zabicie płyty głównej. Punkt 8 pomijany — na zabicie banku.

---

## 11. Wyświetlacz pomocniczy 1,8" na ESP32

Rysunek: [`esp32_display_wiring.svg`](../schematics/esp32_display_wiring.svg)
(generator `schematics/gen_esp32_display.py` — po zmianie tabel poniżej popraw
generator i wygeneruj SVG ponownie, nie edytuj SVG ręcznie). Projekt ekranów,
protokół i budżet poboru: [`WYSWIETLACZ_ESP32_1V8.md`](WYSWIETLACZ_ESP32_1V8.md).

> **Oznaczenia elementów (U1–U10, D1, F12, M8, A5, DS3) należą do tego
> podukładu.** Arkusze wariantu testowego (§ 10) mają własną numerację —
> tamtejsze `U1`/`U2` to transoptory zapłonu i biegu wstecznego. **F12**
> w [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §8.1 to inny
> element: bezpiecznik przewodu ładowania przy bloku L+ banku.

Panel **ST7735 128 × 160 px zamontowany pionowo**, sterowany z **ESP32-S3**.
Dwa niezależne źródła danych: dziesięć sygnałów 12 V wprost z auta (przez
PC817) oraz metadane muzyki i tempomatu z M910q po USB. Dzięki temu ekran
otwartego nadwozia działa także wtedy, gdy komputer jeszcze wstaje albo już śpi.

### 11.1 Dziesięć wejść 12 V przez PC817

Stopień wejściowy jest **identyczny dla wszystkich dziesięciu sygnałów** i jest
już opisany w § 3.1 (sygnał → 4,7 kΩ → PC817 pin 1, pin 2 → masa pojazdu,
pin 4 → GPIO w `INPUT_PULLUP`, pin 3 → masa ESP32). Zmienia się wyłącznie pin
docelowy:

| Oznaczenie | Sygnał | Skąd w aucie | Pin ESP32-S3 | Ekran |
|------------|--------|--------------|--------------|-------|
| U1 | ABS | złącze fabrycznego wyświetlacza | **GPIO4** | 1 |
| U2 | Hamulec ręczny | wyłącznik dźwigni | **GPIO5** | 1 |
| U3 | Poduszka (SRS) | złącze fabrycznego wyświetlacza | **GPIO6** | 1 |
| U4 | Immobilizer | złącze fabrycznego wyświetlacza | **GPIO7** | 1 |
| U5 | Maska | wyłącznik maski | **GPIO1** | 2 |
| U6 | Drzwi przód lewe | krańcówka oświetlenia wnętrza | **GPIO15** | 2 |
| U7 | Drzwi przód prawe | j.w. | **GPIO16** | 2 |
| U8 | Drzwi tył lewe | j.w. | **GPIO17** | 2 |
| U9 | Drzwi tył prawe | j.w. | **GPIO18** | 2 |
| U10 | Klapa bagażnika | wyłącznik klapy | **GPIO2** | 2 |

Kolejność U1–U10 jest **kontraktem firmware'u** — odpowiada wyliczeniu
`InputId` w `arduino/esp32_display/state.h` oraz tablicom `TELLTALES[]`
i `PANELS[]` w `arduino/esp32_display/assets.h`. Stan aktywny to **LOW**,
debounce **30 ms**.

> **GPIO ESP32-S3 są 3,3 V i nie tolerują nawet 5 V**, o 12 V nie wspominając,
> a instalacja samochodowa potrafi wypuścić impulsy grubo powyżej 40 V.
> Optoizolacja z § 3.1 jest obowiązkowa, a każde wejście zasługuje dodatkowo
> na **TVS (SMBJ24A) po stronie pojazdu**, przed rezystorem 4,7 kΩ.

> **Polaryzacji nie zakładaj — zmierz.** Krańcówki drzwi w autach tej epoki
> zwykle **zwierają do masy** (12 V przy zamkniętych, 0 V przy otwartych),
> czyli działają odwrotnie niż sterowana plusem lampka. Linia zwierana do masy
> nie potrzebuje PC817 — wchodzi wprost na pin, tak jak w § 3.3. Dla każdego
> z dziesięciu sygnałów sprawdź miernikiem: napięcie w spoczynku, w stanie
> aktywnym i czy linia źródłuje prąd, czy go zwiera.

> **ABS i poduszka to dwie najmniej pewne pozycje** — w wielu wersjach rysują
> je zegary z własnej magistrali i nie podają dalej na złącze. Jeśli ich tam
> nie ma, zostaje wzięcie ich z BCM albo rezygnacja z tych dwóch lampek.

### 11.2 Panel ST7735 po SPI

| ESP32-S3 | Panel ST7735 | Uwagi |
|----------|--------------|-------|
| **GPIO12** | SCL / SCK | zegar SPI |
| **GPIO11** | SDA / MOSI | dane |
| **GPIO10** | CS | wybór układu |
| **GPIO13** | DC / A0 | dane ↔ komenda |
| **GPIO14** | RST / RES | reset panelu |
| **GPIO21** | BLK / LED | podświetlenie, PWM przez LEDC |
| **3V3** | VCC | moduł ze stabilizatorem AMS1117 zasilaj 5 V |
| **GND** | GND | masa ESP32 — nie masa pojazdu |

Kolejność pinów **na module bywa różna** (najczęściej LED, SCK, SDA, A0, RESET,
CS, GND, VCC) — czytaj opisy na płytce, nie kolejność z tabeli. Część modułów
ma BLK zwarty do VCC; wtedy ściemnianie wymaga przecięcia ścieżki albo małego
tranzystora. Sygnały sterujące zawsze 3,3 V, także na module 5-woltowym.

W `TFT_eSPI` panel opisuje `User_Setup` z `ST7735_DRIVER`, `TFT_WIDTH 128`,
`TFT_HEIGHT 160` i powyższymi pinami; obrót do pionu robi firmware.

### 11.3 Zasilanie i USB

| Skąd | Dokąd | Uwagi |
|------|-------|-------|
| **+15** (po zapłonie), listwa ATO — *albo* szyna buforowana za LVD | bezpiecznik **2 A** | § 6; wybór źródła jest otwarty — patrz ramka niżej |
| bezpiecznik 2 A | buck 12 V → 5 V, **IN+** | MP1584, jak M6 w § 10 |
| buck **IN−** | punkt masy | § 7 |
| buck **OUT+** | ESP32-S3 **5V** | ~60 mA z 12 V przy pracy |
| buck **OUT−** | ESP32-S3 **GND** + punkt masy | |
| ESP32-S3, **natywne** gniazdo USB-C | port USB M910q (przez hub, § 5.3) | `/dev/ttyACM_display` |

> **Żyła VBUS w kablu USB musi być przecięta**, jeśli moduł ma własne
> zasilanie. Dwa źródła 5 V — buck i port M910q — nie mogą pracować na jedną
> szynę. Masa (GND) w kablu **zostaje połączona**: bez wspólnego punktu
> odniesienia transmisja nie ma sensu.

> **Skąd wziąć te 12 V — decyzja otwarta.** W wariancie testowym **+15**
> zeruje pobór na postoju i tak jest tu narysowane. W wersji **docelowej**
> zapłon nie jest już źródłem zasilania, tylko sygnałem
> ([`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) §2), więc panel
> powinien wisieć na **szynie buforowanej za LVD** (S1 odcina masę banku). Przy banku siedmiu
> pakietów (35,7 Ah) kosztuje to 24–43 % czasu postoju: 5,3–3,0 dnia zamiast
> 9,3–4,0. Rachunek i warunki:
> [`WYSWIETLACZ_ESP32_1V8.md`](WYSWIETLACZ_ESP32_1V8.md), sekcja „Czy można
> wpiąć na stałe do akumulatora", wariant 4. Elektrycznie zmienia się tylko
> to, do którego zacisku podpinasz wejście bucka.

> **Na płytkach z dwoma gniazdami USB-C** jedno idzie do natywnego USB
> ESP32-S3, a drugie do mostka UART (CH343/CP2102). Protokół chodzi po
> **natywnym** — to ono zgłasza się jako `303a:1001` i to jego łapie reguła
> udev `config/udev/99-bcm-esp32-display.rules`.

Wariant alternatywny — zasilanie **wprost z USB**, bez bucka i bezpiecznika:
jeden kabel, zero poboru na postoju, ale ekran wstaje dopiero razem z M910q,
więc kontrolki bezpieczeństwa pojawiają się z opóźnieniem całego bootu.
Porównanie obu: [`WYSWIETLACZ_ESP32_1V8.md`](WYSWIETLACZ_ESP32_1V8.md)
§ Zasilanie i pobór.

### 11.4 Piny, których nie wolno użyć

| Piny | Dlaczego |
|------|----------|
| 0, 3, 45, 46 | strapping — stan przy resecie decyduje o trybie startu |
| 19, 20 | natywne USB (D−/D+), czyli cały protokół z BCM |
| 26–37 | flash i PSRAM modułu (N16R8) |

Pozostałe wolne piny są do dyspozycji, ale zestaw z § 11.1 i § 11.2 jest
kontraktem — te same numery siedzą w firmwarze i w generatorze schematu.

---

## Powiązane dokumenty

| Dokument | Zakres |
|----------|--------|
| [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) | dobór podzespołów, nastawy, lista zakupowa, procedura rozruchu |
| [`WDROZENIE_M910Q.md`](WDROZENIE_M910Q.md) | pełne wdrożenie: sprzęt, BIOS, OS, usługi, odbiór |
| [`ARDUINO_SETUP_GUIDE.md`](ARDUINO_SETUP_GUIDE.md) | wgrywanie firmware, kalibracja SWC, pełne tabele pinów |
| [`KLINE_SNIFFING.md`](KLINE_SNIFFING.md) | podsłuch K-Line, poznawanie PID-ów ECU |
| [`WYSWIETLACZ_ESP32_1V8.md`](WYSWIETLACZ_ESP32_1V8.md) | wyświetlacz pomocniczy 1,8": ekrany, protokół, firmware, pobór |
| [`../schematics/README.md`](../schematics/README.md) | indeks wszystkich schematów |
