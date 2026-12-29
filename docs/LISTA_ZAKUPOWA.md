# Lista zakupowa — wszystko w jednym miejscu

Pełna lista do instalacji docelowej w Alfie 156 1.9 JTD:

- **A.** zasilanie buforowe (bank 7 × AGM i ładowanie z alternatora w bagażniku, **jedna para 10 mm²** do skrzynki pod deską z LVD, dystrybucją i przetwornicą do M910q);
- **B.** ekran 10,1" 1280 × 800 z dotykiem;
- **C.** dane auta po K-Line (temperatura płynu, obroty, prędkość) i poziom paliwa;
- **D.** przyciski: przełączanie ekranów przyciskiem w manetce, panel z pokrętłem (drabinka rezystorowa), **play/pause — długie naciśnięcie usypia BCM (S3)**; jasność ekranu przyciskami OSD (PC817), czujnik światła BH1750, podgląd wskaźników paliwa i temperatury (Pro Micro v8.7);
- **E.** audio: wzmacniacz DIY na TDA7850 **pod deską** i DAC USB, **zasilane z bufora i włączane razem z BCM** (także długie PLAY na panelu → S3 gasi oba), a nie stacyjką; głośniki przez **adapter ISO** do fabrycznej wiązki radia.

Uzasadnienia i nastawy toru zasilania: [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) (dalej **ZB**).

> **Linki.** „🔗 oferta” to konkretna oferta znaleziona w sieci (stan na
> 11.2026 — oferty na Allegro często się kończą, wtedy użyj wyszukiwania obok).
> „🔎” to gotowe wyszukiwanie z właściwą frazą. Ceny orientacyjne, rynek PL.

> **Moduły bezmarkowe** (przetwornica, XY-SK120X, XH-M603, XH-M609) nie mają
> kart katalogowych — parametry są z opisów sprzedawców. **Każdą sztukę
> sprawdzasz po zakupie** (ZB §3.4, §5.2, §6.4, §7.3, §11 Etap 1).

### Podsumowanie kosztów

| Sekcja | Cena (PLN) |
|--------|-----------|
| A. Zasilanie buforowe (bez stali na kosze i bez zapasowego zasilacza A1z; z parą 10 mm² i skrzynką pod deską) | ~1110–1970 |
| B. Ekran 10,1" | ~380–750 |
| C. K-Line, paliwo, temperatura | ~60–130 |
| D. Przyciski | ~100–130 |
| E. Audio: wzmacniacz TDA7850, DAC USB, adapter ISO, krótkie okablowanie, KA (bez subwoofera) | ~290–600 |
| **Razem** | **~1940–3580** |

---

## Masz już — nie kupuj

| Element | Rola | Uwaga |
|---------|------|-------|
| Lenovo ThinkCentre M910q Tiny + oryginalny zasilacz | komputer | z zasilacza bierzesz kabel z wtykiem i pinem ID (ZB §3.3) |
| **CSB HR1221W F2 × 7** (12 V / 5,1 Ah AGM) | bank buforowy 35,7 Ah | wszystkie 7 idą do banku — **nie ma sztuki zapasowej** (ZB §4.2) |
| **XH-M609** | LVD — ochrona banku 11,00 / 12,60 V | sprawdź na stole (ZB §7.3) |
| **XH-M604** × 1 | rozłącznik nadnapięciowy jednej gałęzi ładowania (A3) | drugi dokup — patrz A3 |
| **Arduino Pro Micro** (ATmega32U4) | SWC, panel przycisków, manetka, enkoder — USB HID | |
| **Arduino Nano** | Nano #2 (sensor hub): zapłon, przycisk zasilania M910q, budzenie, paliwo | zasilany z bufora przez MP1584 — działa także, gdy M910q śpi |
| **Redmi Note 8 Pro** | internet, GPS, czujniki, SMS | [`PRZYGOTOWANIE_TELEFONU.md`](PRZYGOTOWANIE_TELEFONU.md) |
| Ekran 7" 1024 × 600 | do czasu wymiany na 10,1" | potem zapas / ekran stołowy |
| Karta Wi-Fi MT7921, pody SWC + dekoder | Android Auto wireless, kierownica | |
| Przetwornica step-up (obecna) | **za słaba** — zostaje na półce | nie zasilaj nią M910q |
| XL6019 | **za słaba** (ok. 45 W) — zostaje na półce | ZB §3 |

> **Nano V3 z ATmega328PB** wymaga innej sygnatury przy wgrywaniu — rozwiązania
> w `arduino/sensor_hub/sketch.yaml`.

---

## A. Zasilanie buforowe

> **Budujesz na płytkach drukowanych?** [`PCB_ZASILANIE.md`](PCB_ZASILANIE.md)
> ma osobną listę elementów — wtedy wykreśl stąd A4 (przekaźnik z podstawką)
> i A5 (listwa).

**Rozmieszczenie (ZB §8a).** W bagażniku zostają **tylko** bank (7 pakietów,
FB1…FB7, bloki L+/L−/P+/P−), tor ładowania (F1 przy rozruchowym, K1,
2 × XY-SK120, 2 × XH-M603, FC1/FC2, F12, płytka A), rozłącznik masy S1
i bezpiecznik zasilania **F7 = MIDI 40 A** przy bloku L+. Do przodu idzie
**jedna para 10 mm² OFC** (czerwony z F7, czarny z punktu masy banku) do
**skrzynki pod deską** po stronie pasażera, obok M910q. W skrzynce:
blok wejściowy, **XH-M609**, za nim płytka B / listwa ATO (F8–F11, F13,
F15), **step-up 20,0 V** tuż przy M910q, gałąź wzmacniacza **przed LVD**
(F14 ATO 20 A → KA, sekcja E) i **jeden punkt gwiazdy masy** wszystkich
odbiorników z przodu — połączony z resztą świata **wyłącznie** czarnym
10 mm² do punktu masy banku (nie łącz go dodatkowo z karoserią — pętla masy
przez nadwozie). Oprócz pary 10 mm² do przodu biegną tylko cienkie sygnały:
cewka K1 (0,75 mm², FK 1 A z przodu) i pomiar napięcia banku (0,5 mm²,
1 A przy banku — LVD stoi teraz z przodu, a sensor hub dostaje z tego
przewodu prawdziwe napięcie banku).

### A.1 Moduły

| # | Element — konkretny model | Nastawa / po co | Szt. | Cena (PLN) | Gdzie |
|---|---------------------------|-----------------|------|-----------|-------|
| A1 | **Przetwornica step-up 1200 W / 20 A, wejście 8–60 V, wyjście 12–80 V** (płytka z dwoma radiatorami, potencjometrami napięcia, prądu i progu wejścia; np. Elektroweb 3-T-018) | **wyjście 20,0 V**, próg wejścia (UVLO) **10,5 V** — tuż pod LVD 11,0 V. Stoi **w skrzynce pod deską obok M910q** (przewód 20 V ma 0,5–1 m). Przy 65–95 W bierze z banku 6–10 A, czyli połowę dopuszczalnych 20 A — **bez wentylatora** (potrzebny dopiero powyżej 15 A). Po nastawieniu zabezpiecz potencjometry lakierem. **Nie ma ochrony przed odwrotną polaryzacją ani zwarciową** — stąd bezpieczniki F8 (wejście) i 5 A (wyjście). Test: ZB §3.4 | 1 | 45–60 | 🔗 [oferta](https://allegro.pl/oferta/przetwornica-ladowarka-20a-1200w-step-up-8-60v-12-80v-15504214222) · 🔗 [oferta 2](https://allegro.pl/oferta/przetwornica-1200w-dc-dc-step-up-8-60v-12-80v-11404888486) · 🔎 [AliExpress](https://www.aliexpress.com/w/wholesale-1200W-20A-DC-DC-boost-converter.html) |
| A1z | *(zapas, opcjonalnie)* **Lenovo ThinkPad 65W DC Travel Adapter (Slim Tip), P/N 0B47481** — oryginalna ładowarka samochodowa Lenovo z wtykiem slim tip **z pinem ID** | plan B, gdyby A1 sprawiała kłopoty; wejście 12 V (Lenovo nie podaje minimum — **sprawdź przy 11 V**), 65 W — starcza na M910q z procesorem 35 W | 0–1 | 80–200 | 🔎 [Allegro](https://allegro.pl/listing?string=lenovo%200B47481) |
| A2 | **XY-SK120X** (Sinilink, buck-boost CC-CV 6–36 V → 0–36 V, 6 A / 120 W) — wersja **X** (nowsza płytka, przyciski mechaniczne) | **CV 14,40 V, CC 5,0 A** każda; dwie równolegle ≈ 10 A (ZB §5.2–5.3). Po włączeniu zasilania wyjście startuje wyłączone, dopóki nie włączysz go w menu — ustaw włączanie przy starcie (ZB §5.2) | **2** | 120–200 | 🔎 [Allegro](https://allegro.pl/listing?string=XY-SK120X) · 🔎 [AliExpress](https://www.aliexpress.com/w/wholesale-XY-SK120X.html) |
| A3 | **XH-M604** (masz 1 szt.) **+ 1 × XH-M604** — albo 2 × XH-M603; moduł sterowania ładowaniem z przekaźnikiem, po jednym na ładowarkę | blokada przeładowania **15,30 / 14,00 V** (ZB §6.2–6.3). M604 = ta sama funkcja co M603, szerszy zakres (6–60 V). Weź drugi **taki sam** jak posiadany, żeby obie gałęzie działały identycznie. Przed montażem zmierz pobór płytki z akumulatora przy wyłączonej ładowarce (ZB §6.4) — jeśli M604 zasila się z zacisków BAT, bierze kilka–kilkanaście mA na postoju | **1** | 20–50 | 🔎 [XH-M604](https://allegro.pl/listing?string=xh-m604) · 🔗 [XH-M603](https://allegro.pl/oferta/modul-sterowania-ladowania-akumulatora-xh-m603-9791660871) |
| A4 | **Przekaźnik Bosch 0 332 209 150** (12 V / 30 A, 5 pinów, przełączny) **+ podstawka 5-pin** | K1 — odcina tor ładowania przy zgaszonym silniku. Sprawdź liczbę pinów w ofercie (bywa mylony z 4-pinowym 0 332 019 150) | 1 | 25–45 | 🔎 [przekaźnik](https://allegro.pl/listing?string=przeka%C5%BAnik%20bosch%200%20332%20209%20150) · 🔎 [podstawka](https://allegro.pl/listing?string=podstawka%20przeka%C5%BAnika%20samochodowego%205%20pin) |
| A5 | **Listwa bezpiecznikowa ATO 6–8 obwodów z pokrywą** (albo płytka B z [`PCB_ZASILANIE.md`](PCB_ZASILANIE.md)) | dystrybucja za LVD, **pod deską**: F8–F11, F13, F15 | 1 | 40–70 | 🔎 [Allegro](https://allegro.pl/listing?string=skrzynka%20bezpiecznik%C3%B3w%20ATO%206%20obwod%C3%B3w%20pokrywa) |
| A6 | **Moduł przekaźnika 1-kanałowy 5 V z optoizolacją** (SRD-05VDC + EL817) | styki równolegle do przycisku zasilania M910q (Nano #2, A0) | 1 | 7–15 | 🔗 [oferta](https://allegro.pl/produkt/modul-przekaznika-1-kanal-z-optoizolacja-5v-10a-l-h-arduino-62c7336e-a9cb-46a4-9344-af5671d55ff7) |
| A7 | **MP1584** (buck 12 → 5 V, 3 A) | zasilanie Nano #2 niezależne od USB | 1–2 | 5–10 | 🔎 [Allegro](https://allegro.pl/listing?string=MP1584%20przetwornica) |
| A8 | **LM2596** (buck 12 → 5 V, 3 A, z woltomierzem albo bez) | 5 V dla ekranu 10,1", gdy port USB M910q nie wystarczy (sekcja B) | 1 | 8–15 | 🔎 [Allegro](https://allegro.pl/listing?string=LM2596%20przetwornica%20step%20down) |

> **Dlaczego nie „zalewana 12 → 20 V”.** Zalewane moduły 20 V w sklepach to
> w praktyce bezmarkowe „12 V → 19 V 10 A” (wejście zwykle 11–16 V — na granicy
> LVD) i rzadko spotykane 20 V bez danych; Twoja obecna jest właśnie taka
> i nie daje rady. Moduł A1 ma regulowane wyjście (ustawiasz dokładnie 20,0 V),
> regulowany próg wejścia i ok. dwukrotny zapas prądu. Jest otwarty — zamknij go
> w wentylowanej obudowie (np. perforowana puszka aluminiowa) albo
> w wentylowanej skrzynce pod deską, obok M910q (ZB §3.5, §8a).

### A.2 Bezpieczniki

> **Prawdziwe przykręcane MIDI (Littelfuse 498, MTA MIDIVAL) zaczynają się od
> 30 A** — 15 i 20 A w tej klasie nie istnieją, a na Allegro „bezpiecznik MIDI
> 20 A” to zwykle zwykła wkładka nożowa ATO. Dlatego F1 i F12 to **MIDI 30 A**,
> a **F7 — MIDI 40 A** (chroni parę 10 mm² do przodu); zdolność wyłączania
> 2 kA przy 32 V wg karty Littelfuse/MTA — dlaczego to przyjęte i alternatywa
> ANL: ZB §7.4. 30 A nadal chroni przewód 6 mm² — to wariant przewidziany
> w ZB §8.1. Przewód przy F12 zrób wtedy też z **6 mm²** (to tylko krótki
> odcinek w bagażniku). **F14 (wzmacniacz) to teraz ATO 20 A pod deską**
> (E4): na końcu pary 10 mm² prąd zwarciowy to szacunkowo ok. 500–600 A,
> poniżej ~1 kA zdolności wyłączania ATO.

| # | Element | Specyfikacja | Szt. | Cena (PLN) | Gdzie |
|---|---------|--------------|------|-----------|-------|
| A9 | **MTA MIDIVAL 30 A** (albo Littelfuse MIDI 498 30 A) | F1 (≤ 30 cm od klemy „+” rozruchowego), F12 (przewód ładowania → L+) | 2 (+1 zapas) | 10–20 | 🔗 [oferta](https://allegro.pl/oferta/bezpiecznik-midival-midi-val-mta-30a-7066883537) |
| A9a | **MTA MIDIVAL 40 A** (albo Littelfuse MIDI 498 40 A; 2 kA @ 32 V) | **F7** — przy bloku L+ banku, przed wszystkim innym; za nim czerwony 10 mm² do skrzynki pod deską | 1 (+1 zapas) | 10–20 | 🔎 [Allegro](https://allegro.pl/listing?string=bezpiecznik%20midival%2040A) |
| A10 | **Oprawka MIDI/MIDIVAL** (przykręcana M5, rozstaw 30 mm, z pokrywą) | do A9 i A9a (F1, F7, F12) | 3 | 45–90 | 🔗 [oferta](https://allegro.pl/gniazdo-obudowa-oprawa-bezpiecznika-midival-midi-i5997422487.html) · 🔗 [oferta 2](https://allegro.pl/oferta/gniazdo-oprawa-bezpiecznika-samochodowego-do-auta-obudowa-midi-17322407031) |
| A11 | **Oprawki inline ATO hermetyczne** | FB1…FB7 i FC1, FC2 na 2,5 mm² (bagażnik); FK na 0,75 mm² (z przodu, przy zapłonie / D+); jedna na **4 mm²** (5 A, wyjście przetwornicy, pod deską); jedna na 0,5 mm² (1 A, przewód pomiaru banku, przy banku). F13 i F15 siedzą na płytce B / listwie A5, F14 ma własną oprawkę (E4) | 12 | 45–80 | 🔎 [Allegro](https://allegro.pl/listing?string=oprawka%20bezpiecznika%20ATO%20hermetyczna) |
| A12 | **Wkładki ATO** (Littelfuse/MTA, nie no-name) | FB 10 A × 7, FC 7,5 A × 2, FK 1 A; F8 10 A, F9 2 A, F10 3 A, F11 5 A, F13 2 A, F15 1 A, wyjście przetwornicy 5 A, pomiar 1 A + zapas po 1 szt. (F14 20 A — E4) | kpl. | 15–25 | 🔎 [Allegro](https://allegro.pl/listing?string=bezpieczniki%20ATO%20littelfuse%20zestaw) |

### A.3 Elementy dyskretne (TME)

| # | Element | Specyfikacja | Szt. | Cena (PLN) | Gdzie |
|---|---------|--------------|------|-----------|-------|
| A13 | **SMCJ20CA** (TVS 1,5 kW, dwukierunkowa — „CA”) | wejście toru ładowania (ZB §5.8) | 2 | 3–6 | 🔗 [TME](https://www.tme.eu/pl/details/smcj20ca-lf/diody-transil-dwukierunkowe-smd/littelfuse/smcj20ca/) |
| A14 | **Panasonic EEUFR1V471** (470 µF / 35 V, low-ESR, 105 °C) | wejście toru ładowania + **2 szt. na wyjście przetwornicy A1** (filtr tętnień, rozruch M910q) | 4 | 8–14 | 🔗 [TME](https://www.tme.eu/pl/details/eeufr1v471/kondensatory-elektrolityczne-tht/panasonic/) |
| A15 | 1N4007 | gaszenie cewki K1, ochrona VS w module K-Line (C) | 5 | 2–5 | 🔎 [TME](https://www.tme.eu/pl/katalog/?search=1N4007) |
| A16 | **PC817** (Sharp PC817XJ0000F, DIP-4) | wejście zapłonu (z **ISO A7**, E.1) + odczyt diody zasilania M910q (Nano #2); *(opcja)* trzeci na sygnał świateł z ISO A6 | 2 (+1) | 2–4 | 🔗 [TME](https://www.tme.eu/pl/details/pc817x/transoptory-z-wyjsciem-analogowym/sharp/pc817xj0000f/) |
| A17 | Rezystory 1/4 W | 2,2 kΩ × 2, 10 kΩ × 2, 1 kΩ × 2; dzielnik pomiaru banku 100 kΩ + 27 kΩ | kpl. | 5–10 | 🔎 [TME](https://www.tme.eu/pl/katalog/rezystory-tht_112304/) |
| A18 | Kondensator ceramiczny 100 nF | filtry wejść (zapłon, dioda, pomiar banku) | 5 | 2–4 | 🔎 [TME](https://www.tme.eu/pl/katalog/?search=100nF%2050V%20THT) |

### A.4 Przewody i złącza

Wszystkie przewody z **czystej miedzi** (FLRY / FLRY-B wg ISO 6722 albo
car-audio OFC), **nie CCA** — w ofercie szukaj „miedź / Cu” (ZB §8.2).

| # | Element | Specyfikacja | Ilość | Cena (PLN) | Gdzie |
|---|---------|--------------|-------|-----------|-------|
| A19a | **Przewód 10 mm² OFC** (car-audio OFC 10 mm² / 8 AWG albo FLRY-B 10 mm², czysta miedź) | **jedyna para mocy do przodu**: czerwony ~5 m (blok L+ → F7 40 A → blok wejściowy pod deską, trasa ~4,5–5 m + krótki mostek L+ → F7) + czarny ~5 m (gwiazda masy pod deską → blok masy banku za S1 — nie na P−). Pętla 2 × 4,5 m ≈ 15,5 mΩ: przy 20 A ≈ 0,31 V, przy samym PC ≈ 0,1 V (ZB §8a) | ~10 m | 100–180 | 🔎 [Allegro](https://allegro.pl/listing?string=przew%C3%B3d%2010mm2%20OFC%20miedziany) |
| A19 | **Przewód 6 mm²** | czerwony ~8 m + czarny ~3 m — w bagażniku: F1 → bagażnik (~5 m), łącznik L ↔ P, F12 → L+, S1; pod deską krótko: blok wejściowy → XH-M609 → płytka B (X8) i masa do gwiazdy (przed nimi jest tylko F7 40 A) | 11 m | 120–170 | 🔎 [FLRY-B 6 mm²](https://allegro.pl/listing?string=przew%C3%B3d%20FLRY-B%206mm2) |
| A20 | **Przewód 4 mm²** | czerwony ~3 m + czarny ~3 m, wszystko pod deską: F8 → wejście przetwornicy, 20 V do M910q 2 × 0,5–1 m, masy modułów do gwiazdy. **Długi przewód 20 V z bagażnika odpada** | ~6 m | 30–55 | 🔎 [FLRY-B 4 mm²](https://allegro.pl/listing?string=przew%C3%B3d%20FLRY-B%204mm2) |
| A21 | **Przewód 2,5 mm²** FLRY-B | 14 odcinków pakiet → blok (~0,25 m, **równe ±30 mm**), gałęzie ładowarek | ~12 m | 50–80 | 🔎 [FLRY-B 2,5 mm²](https://allegro.pl/listing?string=przew%C3%B3d%20FLRY-B%202.5mm2) |
| A22 | Przewody 1,5 / 0,75 / 0,5 mm² FLRY | 5 V do ekranu i AUX pod deską (1,5), cewka K1 (0,75 — ~5 m do bagażnika), pomiar banku (0,5 — ~5 m do bagażnika), sygnały: zapłon (ISO A7), przekaźnik, dioda, paliwo, przyciski (0,5 — kilka kolorów). Osobne przewody F9/F10/F11/F13 z bagażnika **odpadają** — bezpieczniki są pod deską | ~25 m | 50–80 | 🔎 [Allegro](https://allegro.pl/kategoria/elektryka-i-akcesoria-kable-i-przewody-15962?string=flry&rodzaj-kabla=samochodowy) |
| A23 | **Bloki zbiorcze 4 × M6 z pokrywą** (L+, L−, P+, P−) | gwiazda w każdym koszu (ZB §4.3) | 4 | 80–140 | 🔎 [Allegro](https://allegro.pl/listing?string=blok%20rozdzielczy%20M6%204%20%C5%9Bruby%20pokrywa) |
| A23a | **Bloki rozdzielcze pod deską** — „blok rozdzielczy 4 × M6” z pokrywą albo blok 2 wejścia / 4 wyjścia | „+” wejście z 10 mm² (odejścia: XH-M609, F14 wzmacniacza) i **gwiazda masy** (M910q przez „−” step-upu, DAC, wzmacniacz, LM2596/MP1584, Arduino, moduły przekaźników) | 2 | 40–70 | 🔎 [Allegro](https://allegro.pl/listing?string=blok%20rozdzielczy%20M6%204%20%C5%9Bruby%20pokrywa) |
| A23b | **Skrzynka pod deską** (ABS albo aluminium, z otworami wentylacyjnymi, ok. 250 × 150 × 80 mm) | XH-M609, płytka B / listwa A5, step-up A1, bloki A23a, KA. Przykręcona do metalu, przewiewna, z dala od poduszki pasażera i pedałów | 1 | 30–80 | 🔎 [Allegro](https://allegro.pl/listing?string=obudowa%20aluminiowa%20wentylowana%20elektronika) |
| A24 | **Oczka zaciskane M6** izolowane | na 2,5 mm² (16+), na 6 mm² (12+) | ~30 | 45–75 | 🔎 [Allegro](https://allegro.pl/listing?string=ko%C5%84c%C3%B3wki%20oczkowe%20M6%20izolowane%206mm2) |
| A24a | **Oczka zaciskane na 10 mm²** (miedziane cynowane) + koszulki termokurczliwe z klejem | M6 × 6 (bloki, punkt masy), M5 × 2 (oprawka MIDI F7), M8 × 2 (punkt masy, jeśli śruba M8 — i zapas) | ~10 | 25–45 | 🔎 [Allegro](https://allegro.pl/listing?string=ko%C5%84c%C3%B3wki%20oczkowe%2010mm2%20miedziane) |
| A25 | **Nasuwki żeńskie 6,3 × 0,8 mm w pełni izolowane** + koszulki termokurczliwe z klejem | zaciski F2 pakietów (14 + zapas) | kpl. | 30–50 | 🔎 [Allegro](https://allegro.pl/listing?string=konektor%20%C5%BCe%C5%84ski%206.3%20w%20pe%C5%82ni%20izolowany) |
| A26 | Peszel + przelotki gumowe | bagażnik → deska (~6 m; para 10 mm² + dwa cienkie sygnały — średnica ≥ AD 21), osłona łącznika między koszami | kpl. | 25–40 | 🔎 [Allegro](https://allegro.pl/listing?string=peszel%20samochodowy%20karbowany) |
| A27 | **Rozłącznik masy 100 A** (S1), kluczykowy albo pokrętło | serwis, długi postój — rozłączaj bez obciążenia (ZB §8.4) | 1 | 40–70 | 🔎 [Allegro](https://allegro.pl/listing?string=od%C5%82%C4%85cznik%20masy%20100A) |
| A28 | **Kabel zasilacza Lenovo slim tip z pinem ID** (wtyk 11,0 × 4,5 mm) | tylko jeśli **nie chcesz** ciąć oryginalnego zasilacza — sprawdź omomierzem, czy środkowy pin jest wyprowadzony (tanie kable bywają dwużyłowe) | 0–1 | 10–30 | 🔗 [oferta](https://allegro.pl/oferta/kabel-zasilacza-ladowarki-do-laptopa-lenovo-wtyk-prosty-slim-tip-11-0-x-4-5-12387780523) |
| A29 | Kabel USB z przeciętą żyłą VBUS | Nano #2 ma własne 5 V z MP1584 | 1 | 0–15 | — |

### A.5 Kosze na bank

Dwa kosze stalowe wg [`mechanika/kosze_HR1221W_4+3.pdf`](mechanika/kosze_HR1221W_4+3.pdf)
(kosz L 4 szt., kosz P 3 szt.; ≈ 16,8 kg z pakietami — ZB §4.7). Materiał
(do wyceny w hurtowni stali / ślusarza):

| Poz. PDF | Materiał | Ilość |
|----------|----------|-------|
| 1 | kątownik 25 × 25 × 3 mm S235JR | 3 × 1,0 m |
| 2 | płaskownik 20 × 3 mm S235JR | 3 × 1,0 m |
| 3 | płaskownik 30 × 4 mm S235JR | 1 × 1,0 m (+1 m, jeśli grodź się ugina) |
| 4 | nakrętki do spawania M8 (DIN 934, czarne) | 4 |
| 5 | śruby M8 × 30 kl. 8.8 + podkładki sprężyste i zwykłe | 4 kpl. |
| 6 | śruby M8 × 25 kl. 8.8 + nakrętki DIN 985 | 8 kpl. |
| 7 | podkładki poszerzane M8 DIN 9021 | 16 |
| 8 | guma EPDM 400 × 500 × 3 mm | 1 |
| 9 | kapturki na zaciski + podkład epoksydowy i lakier | 14 + 2 spraye |

> **Podłogi bagażnika nie wierć** (zbiornik paliwa) — 8 otworów Ø 8,5 mm tylko
> poziomo przez grodź. Przed spawaniem przymiarka wg ramki w ZB §4.7.

---

## B. Ekran 10,1" 1280 × 800

> **Stan w aucie:** dziś 7" 1024 × 600, docelowo panel 10,1" IPS
> **1540 × 720** z dotykiem po USB (płytka „10.1" LCD Display-G”). BCM sam
> rozpoznaje ekran (WDROZENIE_M910Q.md §6.3 „Dwa ekrany”). Poniższe
> monitory 1280 × 800 to alternatywa.

| # | Element — konkretny model | Dlaczego | Szt. | Cena (PLN) | Gdzie |
|---|---------------------------|----------|------|-----------|-------|
| B1 | **Waveshare 10.1HP-CAPLCD Monitor** (1280 × 800 IPS, 350 cd/m², szkło hartowane klejone optycznie, dotyk pojemnościowy 10 pkt po USB, HDMI / USB-C, zasilanie 5 V USB-C, obudowa aluminiowa **VESA 75**) | gotowy monitor w obudowie; **jasność przez DDC/CI potwierdzona** — działa „Ściemnianie: Sprzętowe (DDC/CI)” w Ustawieniach; dotyk działa w Linuksie bez sterowników | 1 | 650–750 | 🔗 [Kamami](https://kamami.pl/en/tftips-displays/1185263-10-1inch-capacitive-touch-display-wide-color-gamut-1280-800-optical-bonding-toughened-glass-panel-5906623427604.html) · [strona producenta](https://www.waveshare.com/10.1hp-caplcd-monitor.htm) |
| B1z | *(tańsza alternatywa)* **Waveshare 10.1DP-CAPLCD** (SKU 23739) — ten sam rozmiar i rozdzielczość, 350 cd/m², szkło klejone optycznie, **bez obudowy**, 4 W | jeśli robisz własną ramkę w desce; DDC/CI prawdopodobne, ale niepotwierdzone (zostaje programowe ściemnianie) | 0–1 | 330–400 | 🔗 [Botland](https://botland.store/ips-displays/28607-101dp-caplcd-101-inch-capacitive-ips-lcd-touchscreen-1280x800px-hdmi-usb-waveshare-23739-5906623427208.html) |
| B2 | Kabel **DisplayPort → HDMI** (pasywny, 1–2 m) albo HDMI, jeśli Twój M910q ma port HDMI | obraz | 1 | 20–40 | 🔎 [Allegro](https://allegro.pl/listing?string=kabel%20displayport%20hdmi%201.8m) |
| B3 | Kabel **USB-A → USB-C** 1–2 m (z transmisją danych) | dotyk + zasilanie ekranu | 1 | 15–30 | 🔎 [Allegro](https://allegro.pl/listing?string=kabel%20usb%20a%20usb%20c%20dane%202m) |
| B4 | Uchwyt **VESA 75** / płytka adaptera do deski | montaż | 1 | 20–60 | 🔎 [Allegro](https://allegro.pl/listing?string=uchwyt%20vesa%2075%20p%C5%82ytka) |

> **Zasilanie ekranu.** Najpierw z portu USB M910q. Jeśli obraz miga przy pełnej
> jasności (port daje ~0,9 A, ekran ~1,2 A), zasil wejście 5 V z LM2596 (A8,
> bezpiecznik F9 2 A) — wtedy zmierz pobór ekranu w czuwaniu, bo wlicza się do
> budżetu postoju (ZB §9.1). Rozdzielczość 1280 × 800 BCM wykryje sam
> (profil `custom`, `WDROZENIE_M910Q.md` §6.3).
>
> **Jasność 350 cd/m²** to typowa wartość dla 10,1" w tej cenie. Panele
> „sunlight readable” (1000 cd/m²) kosztują kilka razy więcej i są trudno
> dostępne w PL — przy słońcu pomaga daszek i matowa folia.

---

## C. K-Line: temperatura płynu, obroty, prędkość + poziom paliwa

**Co skąd w 156 1.9 JTD (EDC15C7, przed liftingiem):**

- **Temperatura płynu chłodzącego, obroty, prędkość** — ze sterownika silnika
  po K-Line (gniazdo OBD **pin 7**, KWP2000). Wystarczy **jeden kanał**.
  Kody (local ID) trzeba jeszcze potwierdzić podsłuchem MES —
  [`KLINE_SNIFFING.md`](KLINE_SNIFFING.md).
- **Poziom paliwa — nie z diagnostyki.** Zegary 156 sprzed liftingu czytają
  czujnik w baku analogowo i nie wystawiają poziomu na K-Line (MES też go nie
  pokazuje). Odczyt idzie z **przewodu czujnika** (pływak ok. 10–20 Ω pełny …
  ok. 300–340 Ω pusty — zmierz swój) do **Nano #2, wejście A7**:
  - **docelowo — wskaźniki paliwa i temperatury na konsoli wylatują,
    w ich miejscu ekran BCM** (główne zegary zostają): czujnik zasila Nano
    przez **330 Ω z D13, tylko na czas pomiaru** (`FEATURE_FUEL_DRIVE`),
    odczyt przez 1 kΩ + 100 nF; temperatura płynu z ECU po K-Line;
  - **przejściowo — wskaźnik paliwa jeszcze jest:** tylko podgląd napięcia
    przez dzielnik 100k/47k; **nie** podawaj zasilania z Arduino, bo
    wskazówka zaczęłaby kłamać.

  Schematy obu wariantów: `SCHEMATY_POLACZEN.md` §4.4.3 (PR z firmware).

| # | Element | Specyfikacja / po co | Szt. | Cena (PLN) | Gdzie |
|---|---------|----------------------|------|-----------|-------|
| C1 | **L9637D** (ST, SO-8) | transceiver K-Line | 1–2 | 5–15 | 🔎 [TME](https://www.tme.eu/pl/katalog/?search=L9637D) |
| C2 | **Płytka-przejściówka SO-8 → DIP-8** | do przylutowania L9637D | 2 | 3–8 | 🔎 [Allegro](https://allegro.pl/listing?string=adapter%20SO8%20DIP8%20p%C5%82ytka) |
| C3 | **Moduł USB-UART FT232RL** (oryginalny FTDI, przełącznik 3,3/5 V) — **nie CP2102**: w Linuksie nie ma prędkości 10400 | port `/dev/ttyUSB*` dla BCM; FTDI ma najpewniejsze taktowanie inicjalizacji 5 bodów | 1 | 15–30 | 🔎 [Allegro](https://allegro.pl/listing?string=ft232rl%20modu%C5%82%20usb%20uart) |
| C4 | Rezystor **510 Ω 0,5 W**, 100 nF, 1N4007 (A15), płytka uniwersalna, mała obudowa | pull-up linii K do +12 V, odsprzęganie, ochrona VS | kpl. | 10–20 | 🔎 [TME](https://www.tme.eu/pl/katalog/?search=510R%200.5W) |
| C5 | **Wtyk OBD-II męski z przewodem** (pigtail 16-pin) albo przewody wpięte za gniazdem | podłączenie pin 4/5 (masa), 7 (K), 16 (+12 V) | 1 | 15–30 | 🔎 [Allegro](https://allegro.pl/listing?string=wtyk%20OBD2%20m%C4%99ski%20z%20przewodem) |
| C6 | *(jeśli nie masz kabla KKL)* **Kabel KKL 409.1 z FTDI FT232RL** — do podsłuchu MES | sniffing kodów; potem zostaje do diagnostyki | 0–1 | 40–90 | 🔎 [Allegro](https://allegro.pl/listing?string=kabel%20kkl%20409.1%20ftdi%20ft232rl) |
| C7 | **Odczyt paliwa:** rezystory **330 Ω 0,5 W** + 1 kΩ + kondensator 100 nF (wariant bez zegarów); dla wariantu z zegarami dodatkowo 100 kΩ + 47 kΩ i dioda Zenera 5,1 V (BZX55C5V1); przewód 0,5 mm² do bagażnika (~4 m) | zasilanie impulsowe pływaka z D13 Nano #2 / podgląd bez obciążania zegarów; ochrona wejścia A7 | kpl. | 3–8 | 🔎 [TME](https://www.tme.eu/pl/katalog/?search=330R%200.5W%20THT) |

> **Rozkład pinów L9637D** (karta ST): 1 RX, 2 LO, 3 VCC, 4 TX, 5 GND, 6 K,
> 7 VS, 8 LI — bez wejścia EN. Starsze wydania `SCHEMATY_POLACZEN.md` §3.5
> i `x86-production/05-kline-obd.html` miały to pomieszane; są poprawione.

---

## D. Przyciski: manetka, panel z pokrętłem; jasność, czujnik światła, wskaźniki

| Funkcja | Jak | Co kupić |
|---------|-----|----------|
| **Przełączanie ekranów** przyciskiem w manetce | styk manetki (12 V) → transoptor PC817 → Pro Micro **A2** → krótko widok ekraniku w zegarach, przytrzymanie główny ekran | D1 |
| **Panel z pokrętłem** (głośność, dalej, wstecz, mikrofon, wyciszenie, odbierz, odrzuć, play/pause) | kostka odbiornika to drabinka rezystorowa: biały **KEY1 → Pro Micro A6** z **pull-upem 1 kΩ do 5 V**, czerwony → +12 V z bufora przez 1 A, czarny → masa wspólna z Arduino | D2, D3 |
| **Play/pause: krótko = odtwarzaj/pauza, trzymane 2 s = uśpienie BCM (S3)** | w firmware Pro Micro (v8.6) — nic więcej do kupienia | — |
| **Jasność ekranu** przyciskami OSD płytki (Left/Up, Right/Down) | Pro Micro **D14 / D15** → 1 kΩ → dioda PC817; tranzystor PC817 równolegle do switcha (§4.4.4) | D1 (2 kanały) |
| **Czujnik światła** zamiast telefonu | BH1750 (GY-302) na I2C: **D2 SDA / D3 SCL**, 5 V, skrętka ≤ 1 m (§4.4.5) | D4 |
| **Podgląd wskaźników** paliwa / temperatury / zasilania (zegary zostają) | dzielnik 100 kΩ / 33 kΩ + Zener 5V1 + 100 nF × 3 → **A3 / A10 / A9** (§4.4.6) | D5 |

Schemat, wzór ADC, kalibracja (`CAL2`) i sprawdzenie (`ADC2`):
`SCHEMATY_POLACZEN.md` §4.4 (PR z firmware). Piny Pro Micro: §4.2,
wgranie z Arduino IDE na Windows: `ARDUINO_SETUP_GUIDE.md` §5A.

> **Zapłon i światła z ISO.** Sygnał zapłonu dla Nano #2 bierzesz z **ISO A7**
> (+12 V ACC) przez adapter ISO z E12 i istniejący PC817 (A16) — bez
> wpinania się w zapłon gdzie indziej. **ISO A6** (podświetlenie = światła
> włączone) można później podać na wolny kanał PC817 (D1) jako sygnał trybu
> nocnego — opcja na przyszłość. Szczegóły pinów: E.1.

| # | Element | Specyfikacja / po co | Szt. | Cena (PLN) | Gdzie |
|---|---------|----------------------|------|-----------|-------|
| D1 | **Transoptory PC817 — osobno, nie jedna płytka 4-kanałowa:** (a) **gołe kostki PC817 DIP-4 × 3** (+ zapas, paczka 10) + **1 kΩ × 2** — po jednej na przycisk OSD Left/Up i Right/Down, kolektor/emiter wprost na switch; (b) manetka: **osobny 1-kanałowy moduł PC817 „12 V”** albo goła kostka + **2,2 kΩ 0,25 W** | OSD jasności (D14/D15, 5 V) i manetka (12 V → A2). Gotowe płytki „PC817 4 channel” mają jednakowe rezystory wejściowe (12 V i 5 V się nie mieszają), często wspólny emiter wyjść (koniec izolacji switchy) i wejście aktywne LOW (przycisk OSD wciśnięty na stałe) — tylko po sprawdzeniu wg `SCHEMATY_POLACZEN.md` §4.4.4 | kpl. | 5–20 | 🔎 [TME](https://www.tme.eu/pl/katalog/?search=PC817%20DIP4) · 🔎 [Allegro](https://allegro.pl/listing?string=PC817%201%20kana%C5%82%20optoizolator%2012V) |
| D2 | **Panel z pokrętłem** — [Twój link z AliExpress](https://pl.aliexpress.com/item/1005009589029595.html) | kostka KEY1 / +12 V / GND, panel z akumulatorem ładowanym przez USB-C (na stałe: 5 V z hubu albo LM2596) | 1 | ~80 | AliExpress |
| D3 | **Rezystor 1 kΩ 1 % 1/4 W** × 4 (pull-up A0 i A6 + diody PC817 OSD), **2,2 kΩ 1/4 W** × 1 (dioda PC817 manetki przy 12 V), kondensator 100 nF, bezpiecznik inline 1 A + oprawka, przewód 0,5 mm², złącza | pull-up dla drabinek, zasilanie kostki z bufora | kpl. | 10–25 | 🔎 [TME](https://www.tme.eu/pl/katalog/?search=1k%201%25%200.25W%20THT) |
| D4 | **BH1750 — moduł GY-302** (I2C, zasilanie 5 V, stabilizator i pull-upy na module) + 1 zapas; *(alternatywa: VEML7700 — firmware wykrywa oba)*; *(opcja)* **konwerter poziomów I2C 2-kanałowy (BSS138)** — gdy pomiar SDA/SCL z §4.4.5 da ~3,3 V albo pełne 5 V | czujnik światła zamiast telefonu, adres 0x23; + skrętka 4-żyłowa ~1 m | 2 | 10–20 | 🔎 [Allegro](https://allegro.pl/listing?string=BH1750%20GY-302) · 🔎 [AliExpress](https://www.aliexpress.com/w/wholesale-GY-302-BH1750.html) |
| D5 | **Podgląd wskaźników (×3):** dioda Zenera **5V1** (BZX55C5V1 / 1N4733A) × 3 (+ paczka 10), kondensator **100 nF** ceramiczny × 3–5, rezystory **100 kΩ × 3** i **33 kΩ × 3** (nie 47 kΩ — przy 14,4 V kanał zasilania stałby przy 5 V, §4.4.6), płytka uniwersalna, złączki do przewodów (bez przecinania) | ochrona wejść A3 / A10 / A9 i dzielnik 20 V → 5 V | kpl. | 5–15 | 🔎 [TME](https://www.tme.eu/pl/katalog/?search=BZX55C5V1) |

## E. Audio: wzmacniacz DIY (TDA7850), DAC USB, zasilanie z bufora

### E.1 Założenie i włączanie razem z BCM

| Element | Rozwiązanie |
|---------|-------------|
| Głośniki (są w drzwiach, 4 szt.) | **Kenwood KFC-S1756** — 16,5/17 cm, dwudrożne koaksjalne, 30 W RMS / 250 W szczyt, 4 Ω, 89 dB/W/m, 35–18 000 Hz, głębokość montażu ok. 44 mm |
| Wzmacniacz | **płytka 4-kanałowa na TDA7850** (ST, wyjście MOSFET; zapas: TDA7388). Przy 13,8–14,4 V daje ok. 20–26 W czysto na kanał — dobrze pasuje do 30 W RMS: czysta moc nie przekracza 30 W RMS głośników (nie graj na przesterowanym wzmacniaczu — clipping szkodzi wysokotonowym). Prąd spoczynkowy ok. 190 mA. Montaż **pod deską / w nogach pasażera**, obok M910q i skrzynki pod deską (radiator ok. 1 °C/W, przewiew, nie na wykładzinie, z dala od poduszki powietrznej i pedałów) |
| DAC | **USB DAC ES9038Q2M z wyjściem RCA** (USB Audio Class 2, bez sterowników) zamiast mini-jacka Realteka. Konfiguracja już jest: `audio.dac: ES9038Q2M`, `audio.sink: alsa_output.usb-` — bez zmian w kodzie |
| Sygnał | DAC (stereo RCA) → **krótki** kabel 2 × RCA 0,5–1 m → rozgałęźniki Y → 4 wejścia wzmacniacza (przód i tył dostają to samo stereo; balans L/P w programie, bez fadera). Długi kabel RCA do bagażnika **odpada** |
| Głośniki | wyjścia wzmacniacza → krótkie 1,5 mm² → **adapter ISO** → fabryczne złącze **ISO B** radia → przewody fabryczne do drzwi. Bez nowych przewodów przez przepusty drzwi |
| Zasilanie | **z banku przez parę 10 mm²**: blok wejściowy pod deską (**przed LVD**) → **F14 ATO 20 A** (hermetyczna oprawka inline na 4–6 mm²) → przekaźnik **KA** (Bosch 30 A) → +12 V wzmacniacza, 4–6 mm² krótko; masa tak samo krótko do **gwiazdy masy pod deską** (ta jest połączona tylko czarnym 10 mm² z punktem masy banku) |
| Włączanie | cewka KA z dystrybucji **za LVD** przez **F15 1 A** (płytka B / listwa A5), kluczowana modułem przekaźnika 5 V **zasilanym z portu USB M910q** |

**Złącze ISO radia (ISO 10487) — co z czego.** Układ typowy; kolory
i biegunowość **sprawdź** baterią 1,5 V (krótki „klik” membrany do przodu
= „+” po stronie „+” baterii).

| Pin | Sygnał | Użycie |
|-----|--------|--------|
| B1 / B2 | tylny prawy + / − | wyjście wzmacniacza |
| B3 / B4 | przedni prawy + / − | wyjście wzmacniacza |
| B5 / B6 | przedni lewy + / − | wyjście wzmacniacza |
| B7 / B8 | tylny lewy + / − | wyjście wzmacniacza |
| A4 | +12 V stałe (bezpiecznik radia, zwykle 7,5–15 A — sprawdź w skrzynce 156) | **nie używaj** — ani dla wzmacniacza, ani dla reszty bufora (wszystko buforowane idzie z banku) |
| A5 | wyjście sterowania anteny / wzmacniacza z radia | nieużywane |
| A6 | podświetlenie (światła włączone) | *(opcja, na później)* sygnał „światła” do wolnego kanału PC817 — np. tryb nocny |
| A7 | +12 V ACC / zapłon | **wejście zapłonu Nano #2** przez istniejący PC817 (zamiast wpinania się w zapłon gdzie indziej) |
| A8 | masa | tylko odniesienie strony auta wejść PC817 (i tak izolowanych) |

**Jak to się włącza i wyłącza.** Płytki TDA nie mają wejścia REM — ST-BY
i MUTE są zwykle podpięte do VCC przez RC, więc płytka gra, gdy tylko ma
zasilanie. Dlatego KA przełącza **zasilanie** wzmacniacza (zero poboru
w czuwaniu). Port USB M910q ma 5 V tylko wtedy, gdy M910q działa:

| Stan | USB M910q | KA | Wzmacniacz | DAC |
|------|-----------|----|-----------|-----|
| BCM pracuje, bank > 11,0 V | 5 V | zwarty | gra | działa |
| uśpienie S3 (zgaszony zapłon, **długie PLAY na panelu**, bezczynność) | 0 V | rozwarty | bez zasilania | bez zasilania |
| M910q wyłączony | 0 V | rozwarty | bez zasilania | bez zasilania |
| LVD odcina przy 11,0 V | 0 V (M910q gaśnie), cewka KA też bez zasilania | rozwarty | bez zasilania | bez zasilania |

Czyli wzmacniacz gra **dokładnie wtedy, gdy działa BCM i bank jest powyżej
progu LVD**. Gałąź wzmacniacza celowo omija styk LVD — odchodzi z bloku
wejściowego pod deską **przed** XH-M609 (przekaźnik XH-M609 ma 20 A,
a wzmacniacz w szczycie bierze 8–10 A ponad ok. 6,6 A M910q przy 11 V —
ZB §7.4), ale logicznie LVD nadal ją wyłącza, bo cewka KA jest zasilana zza
LVD. DAC jest zasilany z USB M910q, więc włącza się i gaśnie razem z BCM.

**Stuki.** Układy TDA mają łagodne włączanie (soft-mute). Przy usypianiu
`bcm-power-toggle.sh` najpierw zatrzymuje `bcm-headunit` (dźwięk cichnie),
dopiero potem znika 5 V na USB. Jeśli mimo to słychać stuk — opcjonalnie
sterowanie MUTE (pin 22) przez RC.

**Energia** (szczegóły: ZB §9). Muzyka przy umiarkowanej głośności to średnio
ok. 2–4 A z banku, szczyty 8–10 A. W czasie jazdy dwie XY-SK120 dają ok. 10 A
brutto, odbiorniki biorą PC 4–6 A + wzmacniacz 2–4 A → na ładowanie zostaje
ok. 0–4 A; **głośna muzyka w czasie jazdy może bank powoli rozładowywać**.
Na postoju z muzyką wzmacniacz rozładowuje bank do LVD 11,0 V — wtedy gaśnie
M910q, a z nim wzmacniacz (docelowo BCM usypia M910q wcześniej, przy
`CRITICAL_V` 11,20 V, zalecane 11,40 V, i wyłącza wzmacniacz przy `LOW_V`;
przy muzyce LVD może jednak zadziałać pierwsze — ZB §7.2, §9.1, §13.4). W S3 i po wyłączeniu gałąź wzmacniacza bierze 0
(KA rozwarty); cewka KA (ok. 150 mA) pobiera prąd tylko, gdy BCM pracuje.

### E.2 Lista

| # | Element | Specyfikacja / po co | Szt. | Cena (PLN) | Gdzie |
|---|---------|----------------------|------|-----------|-------|
| E1 | **Płytka wzmacniacza 4-kanałowego TDA7850** („4 × 50 W”; najlepiej z wejściowym stopniem BA3121 tłumiącym zakłócenia z masy) | karta ST: 4 × 30 W / 4 Ω przy 14,4 V i 10 % THD (≈ 4 × 50 W „max”), obsługuje 2 Ω; wyjście MOSFET | 1 | 40–80 | 🔎 [Allegro](https://allegro.pl/listing?string=TDA7850%20wzmacniacz%204x50W) · 🔎 [AliExpress](https://www.aliexpress.com/w/wholesale-TDA7850-4x50W-amplifier-board.html) |
| E1z | *(zapas)* **Płytka TDA7388** („4 × 41 W” to moc maksymalna) | karta ST: 26 W typ. przy 10 % THD, 14,4 V, 4 Ω — też wystarcza na KFC-S1756 | 0–1 | 15–40 | 🔎 [Allegro](https://allegro.pl/listing?string=TDA7388%20wzmacniacz) · 🔎 [AliExpress](https://www.aliexpress.com/w/wholesale-TDA7388-amplifier-board.html) |
| E2 | **Radiator** ok. 1 °C/W lub lepszy (płyta / obudowa aluminiowa) + pasta termoprzewodząca; *(opcjonalnie)* mały wentylator 12 V z linii za KA **przez własną wkładkę 1 A ATO w oprawce inline przy odczepie** (cienkich przewodów F14 20 A nie chroni) | pod deską / w nogach pasażera, z przewiewem, nie na wykładzinie, z dala od modułu poduszki i pedałów | 1 kpl. | 20–50 | 🔎 [Allegro](https://allegro.pl/listing?string=radiator%20aluminiowy%20wzmacniacz) |
| E3 | **Przekaźnik Bosch 0 332 209 150** (12 V / 30 A, 5 pinów) **+ podstawka 5-pin** (jak A4) | **KA** — F14 → COM → NO → +12 V wzmacniacza; pod deską, obok bloku wejściowego. 30 A z zapasem na przyszły subwoofer (E.3) | 1 | 25–45 | 🔎 [przekaźnik](https://allegro.pl/listing?string=przeka%C5%BAnik%20bosch%200%20332%20209%20150) · 🔎 [podstawka](https://allegro.pl/listing?string=podstawka%20przeka%C5%BAnika%20samochodowego%205%20pin) |
| E4 | **Wkładka ATO 20 A** (Littelfuse/MTA, + 1 zapas) **+ hermetyczna oprawka inline ATO na 4–6 mm²** | **F14** — pod deską, tuż za blokiem wejściowym, przed KA. ATO wystarcza, bo stoi na końcu pary 10 mm²: prąd zwarciowy ≈ 12,8 V / (≈ 15 mΩ pętli + ≈ 5 mΩ banku + styki) ≈ **500–600 A** (szacunek) < ~1 kA zdolności wyłączania ATO. Dawny F14 MIDI 30 A przy banku **odpada** | 1 kpl. | 10–20 | 🔎 [Allegro](https://allegro.pl/listing?string=oprawka%20bezpiecznika%20ATO%20hermetyczna%206mm2) |
| E5 | **Wkładka ATO 1 A** (Littelfuse/MTA) | **F15** — zasilanie cewki KA z dystrybucji za LVD; siedzi na płytce B (X14) / listwie A5, osobna oprawka niepotrzebna | 1 | 1–3 | 🔎 [Allegro](https://allegro.pl/listing?string=bezpieczniki%20ATO%20littelfuse%20zestaw) |
| E6 | **1N4007** | równolegle do cewki KA (katoda do +) | 1–2 | 1–2 | 🔎 [TME](https://www.tme.eu/pl/katalog/?search=1N4007) |
| E7 | **Moduł przekaźnika 1-kanałowy 5 V z optoizolacją** (SRD-05VDC, jak A6) + kabel USB-A do przecięcia + przewód 0,75 mm² | zasilany **bezpośrednio z portu USB M910q** (nie z hubu); styk NO szeregowo w zasilaniu cewki KA | 1 kpl. | 10–25 | 🔗 [przekaźnik](https://allegro.pl/produkt/013-1-kanalowy-modul-przekaznika-5v-10a-1ch-avr-arduino-optoizolacja-4cf1d074-85ae-4309-9620-b445c09777d9?offerId=9431454240) |
| E8 | **Przewód 4–6 mm²** (FLRY-B albo OFC, nie CCA; najprościej 6 mm² z tego samego zwoju co A19) czerwony ~1 m + czarny ~1 m + oczka M6 / pod zacisk płytki | krótkie odcinki pod deską: blok wejściowy → F14 → KA → wzmacniacz, masa wzmacniacza do gwiazdy. Odcinki 6 mm² w bagażniku **odpadają** | kpl. | 20–40 | 🔎 [FLRY-B 6 mm²](https://allegro.pl/listing?string=przew%C3%B3d%20FLRY-B%206mm2) |
| E9 | **USB DAC ES9038Q2M z wyjściem RCA** (USB Audio Class 2, bez sterowników w Linuksie) | wpięty **bezpośrednio w port M910q** (nie w hub); zasilany z USB — włącza się razem z BCM | 1 | 120–200 | 🔎 [AliExpress](https://www.aliexpress.com/w/wholesale-ES9038Q2M-USB-DAC-RCA.html) · 🔎 [Allegro](https://allegro.pl/listing?string=DAC%20ES9038Q2M%20USB%20RCA) |
| E9z | *(tańszy zapas)* **Behringer UCA202** (16 bit / 48 kHz, RCA, UAC1 full-speed, bez sterowników) | recenzenci zgłaszają słabszą odporność na brum | 0–1 | 75–115 | 🔗 [Thomann](https://www.thomann.pl/behringer_ucontrol_uca_202.htm) |
| E10 | **Kabel RCA 2 × RCA, 0,5–1 m, ekranowany** + **2 rozgałęźniki Y RCA** (1 gniazdo → 2 wtyki) | DAC przy M910q → wzmacniacz obok; z dala od przewodów zasilających. Y dzielą stereo na 4 wejścia wzmacniacza | 1 kpl. | 20–40 | 🔎 [Allegro](https://allegro.pl/listing?string=kabel%20RCA%201m%20ekranowany) · 🔎 [rozgałęźnik](https://allegro.pl/listing?string=rozga%C5%82%C4%99%C5%BAnik%20RCA%20Y) |
| E11 | *(w razie buczenia)* **Pasywny izolator masy RCA 1:1** (transformatorowy) | przed wejściem wzmacniacza; pomaga też płytka TDA7850 z BA3121 | 0–1 | 20–40 | 🔎 [Allegro](https://allegro.pl/listing?string=izolator%20masy%20RCA%20separator) |
| E12 | **Adapter ISO do radia** — wtyk męski ISO A + B z przewodami albo przejściówka męska–żeńska | wyjścia wzmacniacza → fabryczne złącze ISO B → 4 × KFC-S1756 w drzwiach; z tej samej przejściówki ISO A7 (zapłon) i opcjonalnie A6 (światła) do PC817 | 1 | 15–30 | 🔎 [Allegro](https://allegro.pl/listing?string=przej%C5%9Bci%C3%B3wka%20ISO%20radio%20m%C4%99ska) |
| E12a | **Przewód głośnikowy 2 × 1,5 mm²** (miedź) — **krótko**, ~4 × 0,5–1 m | wzmacniacz → adapter ISO. Długie odcinki do drzwi przez przepusty **odpadają** | ~4 m | 10–20 | 🔎 [Allegro](https://allegro.pl/listing?string=przew%C3%B3d%20g%C5%82o%C5%9Bnikowy%202x1.5%20OFC) |

> **Zasada masy.** Wzmacniacz ma masę w tym samym punkcie co reszta systemu
> buforowego z przodu — **gwiazda masy pod deską**, połączona tylko czarnym
> 10 mm² z punktem masy banku. Jeden punkt to najmniejsza pętla masy
> z komputerem i DAC-iem. **Nie łącz** gwiazdy pod deską z karoserią i nie
> bierz masy wzmacniacza z ISO A8 — to dałoby pętlę masy przez nadwozie
> (system buforowy jest odniesiony do karoserii raz, przy banku). Osobna
> masa „lokalna” do karoserii dotyczyła dawnego wariantu z zasilaniem
> z akumulatora rozruchowego i już nie obowiązuje.

### E.3 Subwoofer — na później (osobny obwód)

| # | Element | Specyfikacja / po co | Szt. | Cena (PLN) | Gdzie |
|---|---------|----------------------|------|-----------|-------|
| E13 | **Płytka TPA3116D2 mono z filtrem dolnoprzepustowym NE5532** | zasilanie z tej samej linii za KA przez **własny bezpiecznik ATO 15 A** w miejscu rozgałęzienia (za parą 10 mm², F14 i KA prąd zwarciowy ok. 0,5–0,6 kA, najgorzej ~0,8 kA — w granicach ATO; oprawka hermetyczna na 4–6 mm²); sygnał z tego samego DAC przez Y | 0–1 | 30–60 | 🔎 [Allegro](https://allegro.pl/listing?string=TPA3116%20subwoofer%20NE5532) |

> **Uczciwie o mocy.** Przy 14 V TPA3116D2 daje ok. 25 W na 4 Ω (PBTL) albo
> ok. 45 W na 2 Ω. Reklamowane „100 W” wymaga ok. 24 V (przetwornica
> 12 → 24 V ≥ 150 W) — do decyzji później. Przy wzmacniaczu + subwooferze
> 14 V (bez step-upu) F14 20 A jest na granicy w szczytach — wtedy podnieś F14
> do ATO 25–30 A przy 6 mm² (para 10 mm² za F7 40 A to udźwignie, KA ma 30 A);
> wariant 24 V / ≥ 150 W wymaga ponownego przeliczenia (F14, KA, przekrój,
> bezpiecznik suba — ZB §8.1, §13.5).

### E.4 Sprawdzenia przed pierwszą jazdą

| Co | Jak |
|----|-----|
| USB w uśpieniu | w BIOS M910q wyłącz ładowanie USB w S3/S5 |
| Wybrany port w S3 | multimetr: **0 V** na porcie z modułem E7 w S3 (i po wyłączeniu) |
| Brak 0 V w S3 | jeśli żaden port M910q nie ma 0 V w S3 — nie montuj; zasil moduł E7 z innego sygnału „BCM pracuje” (np. Nano #2 / S0 z płyty) albo zgłoś blokadę (inaczej ~8 Ah na dobę z banku w S3) |
| KA | klika przy starcie BCM, puszcza przy S3 (także po długim PLAY na panelu) i przy wyłączeniu |
| DAC | `aplay -l` widzi kartę USB; `cat /proc/asound/cardX/stream0` pokazuje tryb pracy (X = numer karty) |
| Wzmocnienie | pierwsze uruchomienie z gainem płytki i głośnością w BCM **nisko**, podnoś stopniowo |
| Biegunowość ISO B | przed podłączeniem wzmacniacza: bateria 1,5 V na każdą parę B1/B2 … B7/B8 — membrana ma iść do przodu przy „+” baterii na „+” pinu; kolory przejściówek bywają różne |
| ISO A7 | multimetr: +12 V tylko przy kluczyku ACC/ON, 0 V po wyjęciu — dopiero wtedy wpinaj PC817 zapłonu |
| Brum | jeśli jest — najpierw trasa RCA z dala od zasilania, potem izolator E11 |

---

## Narzędzia i pomiary

| Element | Po co | Cena (PLN) |
|---------|-------|-----------|
| **Multimetr z pomiarem prądu DC 10 A** | odbiór instalacji, pobór w S3, prąd ładowania — **bez niego nie uruchomisz bufora** | 80–200 |
| **Zaciskarka zapadkowa** (nasuwki, oczka do 6 mm²) | zaciski kombinerkami to najczęstsza usterka | 60–150 |
| **Zaciskarka do oczek 10 mm²** — młotkowa (tańsza) albo hydrauliczna | para 10 mm² bagażnik → deska (A19a, A24a); zapadkowa do 6 mm² tego nie zaciśnie | 30–60 (młotkowa) / 120–250 (hydrauliczna) |
| Lutownica + topnik (SO-8 dla L9637D) | moduł K-Line | — |
| Woltomierz/amperomierz panelowy z bocznikiem 50 A | podgląd banku | 40–70 |
| Ładowarka sieciowa AGM | doładowanie w garażu | 150–300 |

---

## Czego **nie** kupować

| Element | Dlaczego |
|---------|----------|
| Kolejna „zalewana 12 → 19/20 V 10 A” | taka już jest za słaba; w ofertach to zwykle 19 V z wejściem od 11 V (granica LVD) |
| Przetwornica „600 W / 10 A” | 10 A wejścia przy 11 V to ok. 100 W wyjścia — za blisko granicy |
| Przetwornica z wyjściem **19 V** | po przewodzie i wtyku zejdzie poniżej 19 V — bez zapasu (ZB §3.1) |
| „Bezpiecznik MIDI 15 / 20 A” z Allegro | prawdziwe MIDI zaczynają się od 30 A — to wkładki ATO o niskiej zdolności wyłączania (F14 20 A kupujesz świadomie jako zwykłą ATO — E4) |
| Moduł buck (XL4016 itp.) jako ładowarka | nie da 14,40 V z instalacji (ZB §5.1) |
| Jeden XH-M603 na obie ładowarki | 10 A ponad realne ~8 A płytki (ZB §6.3) |
| Przewód CCA | ok. 1,6 × większa rezystancja (ZB §8.2) |
| Waveshare 10.1" HDMI LCD (E) / (H) | to 1024 × 600, nie 1280 × 800 |
| Kable „USB-C PD trigger 12 V” do sterowania wzmacniaczem | z portu komputera dają tylko 5 V |
| Wzmacniacz zasilany z akumulatora rozruchowego, włączany REM ze stacyjki | stary wariant — wzmacniacz grałby niezależnie od BCM; teraz zasilanie z banku parą 10 mm² przez F14 ATO 20 A + KA pod deską (E.1) |
| Zasilanie wzmacniacza (albo czegokolwiek z bufora) z **ISO A4** | bezpiecznik radia (7,5–15 A) przepali się w szczytach muzyki, a bufor ma brać wszystko z banku (E.1) |
| Długi kabel RCA 5 m i przewody głośnikowe do drzwi | wzmacniacz stoi przy DAC-u pod deską (RCA 0,5–1 m), a głośniki idą przez adapter ISO i fabryczną wiązkę (E10, E12) |
| Osobne przewody F9/F10/F11/F13 i długi 4 mm² 20 V z bagażnika | stary układ — dystrybucja i step-up stoją teraz pod deską, do przodu idzie tylko para 10 mm² (A.4) |
| MIDI 30 A na F14 przy banku | stary układ — F14 to teraz ATO 20 A pod deską, za parą 10 mm² (E4) |
| Izolator USB ADuM3160 z DAC-iem ES9038Q2M | ADuM3160 obsługuje tylko full-speed, a DAC to urządzenie high-speed UAC2 — nie zadziała |
| Karta USB 7.1 na CM6206 | przeciętna jakość, gniazda 3,5 mm — tylko gdyby kiedyś był potrzebny prawdziwy fader przód/tył |
| Płytki „4 × 100 W” na 12 V | marketing — przy 14,4 V układy TDA dają realnie ok. 20–30 W na kanał (E.1) |
| Interfejs ELM327 do K-Line | BCM mówi po K-Line bezpośrednio (port szeregowy, inicjalizacja 5 bodów, KWP2000); ELM327 to inny interfejs (komendy AT) i z kodem BCM nie współpracuje |
| Drugi kanał K-Line | temperatura, obroty i prędkość są w ECU silnika (pin 7); paliwo idzie z ADC |
| Ładowarka/BMS do LiFePO₄ lub Li-ion, preset GEL | inne napięcia — zniszczy bank AGM |
| Akumulatory rozruchowe zamiast HR1221W | nie znoszą pracy cyklicznej |

---

## Powiązane dokumenty

| Dokument | Zakres |
|----------|--------|
| [`ZASILANIE_BUFOROWANE.md`](ZASILANIE_BUFOROWANE.md) | nastawy, uzasadnienia, procedura uruchomienia (§11) |
| [`SCHEMATY_POLACZEN.md`](SCHEMATY_POLACZEN.md) | tabele „skąd → dokąd”, K-Line §3.5, wzmacniacz §2.6 |
| [`KLINE_SNIFFING.md`](KLINE_SNIFFING.md) | jak znaleźć kody EDC15C7 (temperatura, obroty) |
| [`WDROZENIE_M910Q.md`](WDROZENIE_M910Q.md) | wdrożenie całości, rozdzielczość ekranu 10,1" (§6.3) |
| [`ARDUINO_OD_ZERA.md`](ARDUINO_OD_ZERA.md) | wgranie firmware na Nano i Pro Micro |
| [`PCB_ZASILANIE.md`](PCB_ZASILANIE.md) | wariant na płytkach drukowanych |
| [`mechanika/kosze_HR1221W_4+3.pdf`](mechanika/kosze_HR1221W_4+3.pdf) | projekt koszy na bank |
