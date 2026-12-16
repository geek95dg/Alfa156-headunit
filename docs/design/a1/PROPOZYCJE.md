# A1: propozycje nowego ekranu głównego (wersja 2)

**Stan (2026-12-16):** wdrożone zadanie wstępne (zmienny Public Sans) i
koncepcja 1 „Cannocchiale” (`screens/main.js`, `components/media-player.js`,
`themes.css`). Pasek widma został w karcie muzyki jako cienki pas.
Karta kontekstu z koncepcji 4 czeka.

Cztery koncepcje ekranu A1 dla BCM (Alfa Romeo 156 1.9 JTD). Każda jest
narysowana jako makieta HTML w kolorach motywów z `themes.css`, w foncie
aplikacji (Public Sans + Material Symbols) i z jej regułą skali, a potem
wyrenderowana w 1024×600 (obecny ekran 7") i 1540×720 (przyszły 10,1").
Kod aplikacji nie został zmieniony.

Podgląd wszystkiego naraz: `overview.png` (wszystkie koncepcje w motywie
heritage, żeby porównywać to samo z tym samym).

**Co się zmieniło od wersji 1** (po przeglądzie):
- Koncepcja 1: tarcze i karta zajmują całą wysokość (nie ma już pustego pasa
  nad i pod wskaźnikami), szerokość tarcz jest ograniczona do 29 % ekranu,
  więc skala interfejsu 115 % i angielskie napisy niczego nie ucinają.
- Cyfry na tarczach nie nachodzą na kreski ani wskazówkę, a napis w okienku
  „dziś 47 km” mieści się w okienku. Sprawdza to teraz automatycznie
  `tools/render.js`.
- Każda koncepcja działa we wszystkich trzech motywach (heritage, modern,
  autodelta).
- Każdy element ma opisane źródło danych. Elementy, których backend dziś nie
  ma, zostały usunięte albo są wyraźnie oznaczone.
- Dodane są stany „szacunkowo”, „nie wiadomo” i „brak danych”.
- Liczby są spójne ze wzorem z backendu.
- Napisy pomocnicze mają co najmniej 14 px i kontrast ≥ 4,5:1.
- Prompty do Stitch są kompletne dla każdego motywu.

## Pliki

| Plik | Co to jest |
|---|---|
| `overview.png` | arkusz zbiorczy: obecne A1 + wszystkie koncepcje (heritage, 1024×600) + stany danych |
| `current/current_<motyw>_<WxH>.png` | obecne A1 (do porównania) |
| `concept<N>.html` | makieta; parametry: `?theme=heritage\|modern\|autodelta`, `?state=estimate\|stale\|nodata` (koncepcje 1 i 4), `?state=alert` (koncepcja 4), `?lang=en`, `?k=1.15` (skala interfejsu 115 %) |
| `concept<N>_<motyw>_<WxH>.png` | rendery: 4 koncepcje × 3 motywy × 2 rozmiary |
| `concept4_<motyw>-alert_<WxH>.png` | koncepcja 4, ostrzeżenie o rezerwie, we wszystkich motywach |
| `concept{1,4}_heritage-{estimate,stale,nodata}_<WxH>.png` | stany danych: szacunek, „nie wiadomo”, brak danych |
| `concept{1,4}_heritage-{k115,langen,langenk115}_1024x600.png` | próba obciążeniowa na 7": skala 115 %, napisy EN, oba naraz |
| (fonty) | pliki HTML ładują fonty aplikacji z `src/dashboard/web/assets/fonts/` |

Makiety HTML są samodzielne (CSS i JS w środku); fonty biorą z
`src/dashboard/web/assets/fonts/`. W repozytorium są tylko najważniejsze
rendery (heritage 1024×600 + koncepcja 1 w pozostałych motywach); resztę
wariantów generuje `render.js` z narzędzi makiet. Źródła i narzędzia są w `tools/`: `src/`, `parts/`,
`build.py`, `render.js`, `overview.js` i `prompts.py`, który składa ten
dokument z `PROPOZYCJE.src.md`. Dane w makietach są fikcyjne: utwór „Nocna
Autostrada”, wykonawca „Zespół Testowy”, a okładka to gradient.

**Kontrola makiet:** `node tools/render.js <katalog>` renderuje wszystkie
49 wariantów i każdy sprawdza. Kończy się błędem, jeśli:
- coś wychodzi poza ekran;
- tekst wychodzi poza swoją kartę, żeton albo okienko, albo jest ucięty;
- tekst na tarczy nachodzi na inny tekst, na kreskę skali albo na
  wskazówkę;
- tekst ma mniej niż 13 px albo kontrast poniżej 4,5:1;
- cel dotykowy jest mniejszy niż 48×48 px.

Wersja 1 przechodziła starą kontrolę, która patrzyła tylko na krawędzie
ekranu. Nowa kontrola wyłapuje w niej usterki z przeglądu: cyfry na
kreskach i pod wskazówką, napis poza okienkiem, za mały tekst i za słaby
kontrast.
Obecny wynik: 49 renderów, 0 błędów.

## Co jest nie tak z obecnym A1

Na podstawie renderów `current/`:

- **Wskaźniki są za małe.** Kolumna wskaźnika ma szerokość
  `min(132px·k, 14vw)`, czyli na 7" tarcza ma ok. 130 px. Opisy mają
  10 px. Z odległości ręki to się nie czyta.
- **Wyglądają jak dodatek.** Duża karta multimediów jest w środku, a
  wskaźniki stoją przy krawędziach ekranu, z pustą przestrzenią nad i pod
  sobą (ok. 140 px na 7").
- **Pasek korektora dubluje ekran Audio** i zajmuje ok. 100 px wysokości, a
  za jazdy nic nie mówi.
- **A1 nie pokazuje danych, które backend już ma.** To są prawdziwe pola,
  nie stare wartości zastępcze:
  - napięcie akumulatora: `data.live.battery_v`;
  - średnie spalanie: `fuel_log.avg_l100_effective`;
  - zasięg do rezerwy: `fuel_log.range_to_reserve_km`, `fuel_log.in_reserve`;
  - temperatura zewnętrzna i ostrzeżenie o gołoledzi: `ext_temp`,
    `weather_alerts`;
  - prognoza: `weather_forecast`;
  - utrudnienia: `traffic_alerts`;
  - telefon: `phone_status.battery_pct` i `signal_pct`.

  Uwaga: pola `battery_voltage` (domyślnie 12,6) i `service_km` (domyślnie
  4500) na górnym poziomie payloadu to **stare wartości zastępcze**, nie
  dane, i nie wolno ich używać.

## Zadanie wstępne (przed każdą koncepcją): font

`assets/fonts/public-sans-latin*.ttf` to statyczny Public Sans **Regular**
(fc-query: weight 80, variable False), ale `local-fonts.css` deklaruje go
jako `font-weight: 300 900`. Chromium uznaje wtedy, że krój ma wszystkie
grubości, i nie dorabia pogrubienia, więc każde `font-bold` w aplikacji
rysuje się jako Regular. Widać to na `current/*.png`.

- **Poprawka zalecana:** dołączyć zmienny Public Sans (licencja OFL, oś
  100–900). Prawdziwe 700 wygląda lepiej niż pogrubienie dorabiane przez
  przeglądarkę. W makietach jest właśnie takie dorabiane pogrubienie
  (deklaracja `font-weight: 400`), więc na PNG pogrubienia są trochę
  grubsze i mniej równe niż po poprawce.
- **Pracochłonność: S.** Plik fontu, dwie deklaracje `@font-face`,
  sprawdzenie renderów. To zadanie trzeba zrobić **przed** budową
  któregokolwiek nowego A1, bo bez niego hierarchia (duży, pogrubiony
  zasięg) się nie pojawi.

## Zasady wspólne dla wszystkich koncepcji

- **Pasek górny bez zmian**, taki jak w aplikacji (`components/appbar.js`):
  - z lewej godzina, data i grupa telefonu (sygnał, bateria %);
  - w środku logo (w makietach zastępczy okrąg „LOGO”);
  - z prawej ikona ostrzeżenia pogodowego, temperatura zewnętrzna, BT,
    korektor, ustawienia i restart.

  Uwaga poza zakresem tych makiet: szara data (#52525b) i temperatura w
  heritage (#71717a) mają w samej aplikacji kontrast poniżej 4,5:1. To
  osobna drobna poprawka paska.
- **Najważniejsza liczba to zasięg w km**, nie procent paliwa. Wzór jest
  taki jak w backendzie (`a1_fuel_range`): zasięg **do pustego baku** =
  litry / spalanie × 100, zaokrąglony do 10 km. Liczby w makietach
  (bak 63 l, rezerwa 8 l, 6,2 l/100):
  - 62 % = 39 l → **630 km** (do rezerwy: 31 l → 500 km);
  - 11 % = 7 l → **110 km**, poniżej rezerwy, czyli
    `fuel_log.in_reserve`.
- **Stany danych** są zawsze widoczne. Kody są te same co w
  `data.a1_gauges`, a słowa te same co w i18n:

  | Stan | Paliwo | Płyn chłodzący |
  |---|---|---|
  | `sensor`/`demo` | „630 km”, „62 % · 39 l” | „88 °C”, „w normie” |
  | `estimate` / `range_approx` | „~630 km”, „62 % · szac.” (`a1_estimate`) | — |
  | `gauge` + `approx` | — | „~88 °C”, „przybl.” (`a1_approx`) |
  | `stale` | „?”, „wpisz licznik” (`a1_fuel_stale`), wskazówka zaparkowana | — |
  | `none` | „—”, „brak danych” (`a1_no_data`), wskazówka zaparkowana i wyszarzona, strefy przygaszone | to samo |

- **Kolory stref** są takie jak teraz (`--gauge-*`, przepisane wprost z
  `themes.css`). W jasnym motywie ciemniejsze są tylko kolory **tekstu**
  (`--gauge-*-text`), a nieaktywne strefy mają krycie 0,5 zamiast 0,3, żeby
  nie wyglądały na wyłączone. Stan krytyczny ma zawsze dopisane słowo, nie
  tylko kolor.
- **Czytelność na 7" w czasie jazdy:**
  - napisy pomocnicze mają co najmniej 14 px, a żaden tekst nie ma mniej
    niż 13 px;
  - kontrast ≥ 4,5:1 (3:1 tylko dla tekstu ≥ 24 px);
  - `--dim` (#71717a) służy tylko do ozdób i ikon; dla tekstu jest `--mid`
    (#a1a1aa, a w modern #475569);
  - cele dotykowe mają co najmniej 48 px.
- **Elementy prowadzą do swoich ekranów:** paliwo → A3 (tankowanie),
  silnik → A5, pogoda → A4, korektor i głośność → Audio. Suwak głośności
  (`.bcm-vol`) zostaje na A1 w koncepcjach 1 i 4.
- **Skala jak w aplikacji:** `k = min(W/1024, H/600)` × skala interfejsu,
  czyli 7" to k = 1, a 1540×720 to k = 1,2. Na szerokim ekranie (≥ 2:1)
  układy dostają dodatkowe miejsce w poziomie, a nie powiększenie
  wszystkiego.

### Nowe teksty (klucze i18n, PL / EN)

Istniejące klucze, których używają makiety: `a1_fuel` Paliwo / Fuel,
`a1_coolant` Silnik / Engine (makiety używają „Silnik” wszędzie, tak jak
aplikacja), `a1_no_data`, `a1_estimate`, `a1_approx`, `a1_fuel_stale`,
`a1_range`.

| Klucz | PL | EN |
|---|---|---|
| `a1_coolant_ok` | w normie | normal |
| `a1_in_tank` | w baku | in tank |
| `a1_avg_l100` | średnio | average |
| `a1_battery` | akumulator | battery |
| `a1_today` | dziś | today |
| `a1_range_km` | km zasięgu | km range |
| `a1_icing` | możliwa gołoledź | possible ice |
| `a1_music_phone` | Muzyka z telefonu | Music from phone |
| `a1_reserve_title` | Rezerwa paliwa | Fuel reserve |
| `a1_reserve_line` | Rezerwa — zatankuj wkrótce | Reserve — refuel soon |
| `a1_hide` | Ukryj | Hide |
| `a1_refuel` | Tankowanie | Refuel |

---

## Koncepcja 1: „Cannocchiale”

Pliki: `concept1_<motyw>_<WxH>.png` (heritage, modern, autodelta) i stany
`concept1_heritage-{estimate,stale,nodata}_*.png`.

**Idea.** W 156 zegary siedzą w głębokich tubach („cannocchiale”) pod
daszkiem, z chromowanymi pierścieniami. A1 robi to samo: dwie duże tarcze
(paliwo z lewej, silnik z prawej) obejmują środkową kartę multimediów tak,
jak tuby obejmują środek zestawu wskaźników. Wskaźniki przestają być
dodatkiem i stają się ramą ekranu.

**Elementy.**
- Kolumna lewa, na całą wysokość:
  - tarcza paliwa ok. 300 px, skala 0 · ½ · 1, pasek stref na obwodzie;
  - w okienku na dole **„630 km”** i „62 % · 39 l”;
  - pod tarczą podpis „PALIWO” i żeton „6,2 l/100 średnio”.
- Kolumna prawa:
  - tarcza silnika 50 … 130 (bez cyfry „90”, bo wskazówka stoi tam przez
    całą jazdę i zasłaniałaby ją; zostaje kreska), w okienku **„88 °C”** i
    „w normie”;
  - podpis „SILNIK” i żeton „14,1 V akumulator”.
- Środek: karta multimediów na całą wysokość. Ma źródło, okładkę 112 px,
  tytuł do dwóch linii (bez wielokropka), wykonawcę, postęp, poprzedni /
  pauzę 80 px / następny i suwak głośności.
- Materiał tarcz zależy od motywu:
  - heritage: chrom, czarna tarcza i pomarańczowa wskazówka;
  - modern: satynowe aluminium, jasna tarcza i czerwona wskazówka;
  - autodelta: grafit, włókno węglowe, pomarańczowe cyfry i biała
    wskazówka.

**Źródło danych.**

| Element | Pole |
|---|---|
| zasięg, %, litry, stan | `a1_gauges.fuel.range_km`, `.pct`, `.litres`, `.source`, `.range_approx` |
| strefy paliwa | `a1_gauges.fuel.reserve_pct`, `.amber_pct` |
| temperatura, stan, strefy | `a1_gauges.coolant.c`, `.source`, `.approx`, `.zones` |
| „6,2 l/100 średnio” | `fuel_log.avg_l100_effective` (albo `a1_gauges.fuel.range_l100`) |
| „14,1 V akumulator” | `live.battery_v` (`null` → „brak danych”) |
| karta muzyki, głośność | to samo co dziś (`media-player.js`, `.bcm-vol`) |

Koncepcja 1 korzysta wyłącznie z pól, które backend już wysyła.
„Km do serwisu” zostało usunięte, bo nikt nie publikuje
`service.km_remaining`. „Dziś 47 km” też zostało usunięte, bo dzienny
przebieg będzie dopiero w widoku dnia na A3 (osobne zadanie,
`trip_history`). Gdy będzie gotowy, może zastąpić jeden z żetonów.

**Plusy na 7" w czasie jazdy.**
- Tarcze mają ok. 300 px zamiast 130 px; zasięg i temperatura czytelne
  jednym spojrzeniem.
- Ekran jest wypełniony od góry do dołu, bez pustych pasów.
- Najbardziej „alfowy” wygląd; działa we wszystkich motywach tym samym
  kodem.
- Nie wymaga nowych danych.

**Minusy.**
- Karta multimediów ma na 7" ok. 380 px szerokości: długi tytuł zajmie dwie
  linie, a okładka jest średnia.
- Pasek korektora znika z A1 (zostaje na ekranie Audio).
- Wskazówka paliwa jest „na oko”, dlatego liczba km w okienku jest
  konieczna.

**Pracochłonność: M**, plus zadanie wstępne z fontem (S). Składa się na nią:
- nowy renderer SVG „tuba” w `main.js` (model `view()` / `model()`
  zostaje);
- układ trzech kolumn na całą wysokość;
- dwa żetony z istniejących pól;
- 12 kluczy i18n;
- aktualizacja `a1_gauges_browser_smoke.js`, z przypadkami dla stanów
  danych, skali 115 % i EN.

**Prompty do Google Stitch** (każdy kompletny, do wklejenia). Jako
referencję układu warto dołączyć PNG w tym samym motywie.

Heritage:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, for a
classic Alfa Romeo 156 sports saloon: concept "Cannocchiale".
Theme "heritage" (dark): background #000000; cards a vertical gradient #18181b to #0e0e10 with a 1px border #27272a; small chips #0d0d0f; primary text #f4f4f5; secondary text #a1a1aa (use it for every label the driver reads); grey #71717a only for icons and decoration, never for text; amber #f59e0b for progress bars and accents; play/pause button filled red #dc2626 with a white icon; volume thumb #ef4444; needles and pointers orange-red #ec5b13.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Below the bar three full-height columns, 14px outer padding, 12px gaps:
- LEFT column (300px wide): a large round FUEL gauge styled as a deep hooded tube
  ("cannocchiale") like the Alfa 156 instrument cluster: polished chrome bezel, black deep face, white numerals and ticks, a soft shadow from a
  visor at the top, a 240-degree scale with numerals 0, 1/2, 1, a thin zone band on the
  rim (red reserve, amber, green), a slim tapered needle with a chrome hub. In the free
  bottom sector of the dial a readout window: "630 km" big and bold, "62 % · 39 l" small
  in the zone colour. Under the dial the label "PALIWO" in secondary text, then a 56px
  chip: fuel-pump icon, "6,2 l/100" bold, "średnio".
- RIGHT column: the matching COOLANT gauge, scale 50 to 130 with ONLY the end numerals
  "50" and "130" plus a major tick at 90 (the needle rests near 90, so no numeral
  there), blue, cyan, green, amber, red zones; readout "88°C" and "w normie" in green.
  Label "SILNIK", then a chip: battery icon, "14,1 V" bold, "akumulator".
- CENTRE: one now-playing card filling the full height: source line "Muzyka z
  telefonu" with a Bluetooth icon; a 112px square album-art placeholder (abstract warm
  gradient, no real artwork) next to the title "Nocna Autostrada" (24px bold, may wrap
  to two lines, never an ellipsis) and the artist "Zespół Testowy"; a progress bar with
  "1:24" and "3:42"; previous / 80px round pause / next buttons; a volume slider with a
  30px thumb and the value "62".
Zone colours (all themes): red #ef4444, amber #f59e0b, green #22c55e, cyan #22d3ee, blue #3b82f6; the active zone is fully lit, the others at about 30 % opacity (about 50 % on the light theme). On the light theme coloured TEXT uses the darker #991b1b / #92400e / #166534 / #155e75 / #1d4ed8 instead.
Also provide the 1540x720 variant: the same three columns, the dials grow to about 440px,
the card gets a 150px cover and a 30px title; nothing else is added.
Also provide three data states of the 1024x600 screen (same layout):
(a) estimated fuel: "~630 km" and "62 % · szac."; coolant from the analogue gauge tap:
    "~88°C" and "przybl.";
(b) no fuel data: readout "—" and "brak danych", the needle parked below 0 and greyed out,
    all zones dimmed; coolant "—" and "brak danych" the same way;
(c) unknown distance since refuel: fuel readout "?" with "wpisz licznik" in amber.
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

Modern:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, for a
classic Alfa Romeo 156 sports saloon: concept "Cannocchiale".
Theme "modern" (light, for daytime): background #dde3eb; cards a vertical gradient #f6f8fb to #eef2f7 with a 1px border #94a3b8 and a soft shadow; small chips #e7ecf2; primary text #0f172a; secondary text #475569; grey #64748b only for icons; primary blue #005596; progress bars #3b82f6; volume thumb #2563eb; play/pause button filled red #dc2626 with a white icon; needles and pointers red #dc2626. The status bar stays black #000000 with white time and temperature.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Below the bar three full-height columns, 14px outer padding, 12px gaps:
- LEFT column (300px wide): a large round FUEL gauge styled as a deep hooded tube
  ("cannocchiale") like the Alfa 156 instrument cluster: satin aluminium bezel, light face #f1f5f9 shading to #cbd5e1 at the rim, dark numerals #0f172a, a soft grey (not black) visor shadow, a soft shadow from a
  visor at the top, a 240-degree scale with numerals 0, 1/2, 1, a thin zone band on the
  rim (red reserve, amber, green), a slim tapered needle with a chrome hub. In the free
  bottom sector of the dial a readout window: "630 km" big and bold, "62 % · 39 l" small
  in the zone colour. Under the dial the label "PALIWO" in secondary text, then a 56px
  chip: fuel-pump icon, "6,2 l/100" bold, "średnio".
- RIGHT column: the matching COOLANT gauge, scale 50 to 130 with ONLY the end numerals
  "50" and "130" plus a major tick at 90 (the needle rests near 90, so no numeral
  there), blue, cyan, green, amber, red zones; readout "88°C" and "w normie" in green.
  Label "SILNIK", then a chip: battery icon, "14,1 V" bold, "akumulator".
- CENTRE: one now-playing card filling the full height: source line "Muzyka z
  telefonu" with a Bluetooth icon; a 112px square album-art placeholder (abstract warm
  gradient, no real artwork) next to the title "Nocna Autostrada" (24px bold, may wrap
  to two lines, never an ellipsis) and the artist "Zespół Testowy"; a progress bar with
  "1:24" and "3:42"; previous / 80px round pause / next buttons; a volume slider with a
  30px thumb and the value "62".
Zone colours (all themes): red #ef4444, amber #f59e0b, green #22c55e, cyan #22d3ee, blue #3b82f6; the active zone is fully lit, the others at about 30 % opacity (about 50 % on the light theme). On the light theme coloured TEXT uses the darker #991b1b / #92400e / #166534 / #155e75 / #1d4ed8 instead.
Also provide the 1540x720 variant: the same three columns, the dials grow to about 440px,
the card gets a 150px cover and a 30px title; nothing else is added.
Also provide three data states of the 1024x600 screen (same layout):
(a) estimated fuel: "~630 km" and "62 % · szac."; coolant from the analogue gauge tap:
    "~88°C" and "przybl.";
(b) no fuel data: readout "—" and "brak danych", the needle parked below 0 and greyed out,
    all zones dimmed; coolant "—" and "brak danych" the same way;
(c) unknown distance since refuel: fuel readout "?" with "wpisz licznik" in amber.
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

Autodelta:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, for a
classic Alfa Romeo 156 sports saloon: concept "Cannocchiale".
Theme "autodelta" (dark racing): background #000000; status bar #111111 with a bottom border #222222; cards a vertical gradient #111113 to #0a0a0a with a 1px border #27272a; small chips #0a0a0a; primary text #ffffff; secondary text #a1a1aa; grey #71717a only for icons; single accent orange #FF5F00 (progress bars, volume thumb, outside temperature in the status bar); play/pause button filled dark red #b91c1c with a white icon; needles and pointers white #ffffff.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Below the bar three full-height columns, 14px outer padding, 12px gaps:
- LEFT column (300px wide): a large round FUEL gauge styled as a deep hooded tube
  ("cannocchiale") like the Alfa 156 instrument cluster: dark gunmetal bezel, carbon-fibre face, orange #FF5F00 numerals and ticks, a soft shadow from a
  visor at the top, a 240-degree scale with numerals 0, 1/2, 1, a thin zone band on the
  rim (red reserve, amber, green), a slim tapered needle with a chrome hub. In the free
  bottom sector of the dial a readout window: "630 km" big and bold, "62 % · 39 l" small
  in the zone colour. Under the dial the label "PALIWO" in secondary text, then a 56px
  chip: fuel-pump icon, "6,2 l/100" bold, "średnio".
- RIGHT column: the matching COOLANT gauge, scale 50 to 130 with ONLY the end numerals
  "50" and "130" plus a major tick at 90 (the needle rests near 90, so no numeral
  there), blue, cyan, green, amber, red zones; readout "88°C" and "w normie" in green.
  Label "SILNIK", then a chip: battery icon, "14,1 V" bold, "akumulator".
- CENTRE: one now-playing card filling the full height: source line "Muzyka z
  telefonu" with a Bluetooth icon; a 112px square album-art placeholder (abstract warm
  gradient, no real artwork) next to the title "Nocna Autostrada" (24px bold, may wrap
  to two lines, never an ellipsis) and the artist "Zespół Testowy"; a progress bar with
  "1:24" and "3:42"; previous / 80px round pause / next buttons; a volume slider with a
  30px thumb and the value "62".
Zone colours (all themes): red #ef4444, amber #f59e0b, green #22c55e, cyan #22d3ee, blue #3b82f6; the active zone is fully lit, the others at about 30 % opacity (about 50 % on the light theme). On the light theme coloured TEXT uses the darker #991b1b / #92400e / #166534 / #155e75 / #1d4ed8 instead.
Also provide the 1540x720 variant: the same three columns, the dials grow to about 440px,
the card gets a 150px cover and a 30px title; nothing else is added.
Also provide three data states of the 1024x600 screen (same layout):
(a) estimated fuel: "~630 km" and "62 % · szac."; coolant from the analogue gauge tap:
    "~88°C" and "przybl.";
(b) no fuel data: readout "—" and "brak danych", the needle parked below 0 and greyed out,
    all zones dimmed; coolant "—" and "brak danych" the same way;
(c) unknown distance since refuel: fuel readout "?" with "wpisz licznik" in amber.
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

---

## Koncepcja 2: „Media na pierwszym planie”

Pliki: `concept2_<motyw>_<WxH>.png`.

**Idea.** Najczęściej na A1 się patrzy, żeby zmienić utwór, więc A1 jest
najpierw radiem, a dopiero potem samochodem. Duża okładka i duże przyciski
zajmują prawie cały ekran, a parametry auta są jednym cienkim paskiem na
dole, czytanym jak rząd kontrolek.

**Elementy.**
- Okładka **436 px** na 7" (523 px na 10,1"), czyli cała wysokość nad
  paskiem, ze znaczkiem źródła „Telefon”.
- Tytuł 34 px, wykonawca 20 px w kolorze akcentu, album.
- Wizualizacja widma (to, co dziś jest w pasku „Equalizer”); dotknięcie
  otwiera Audio.
- Pasek postępu, przyciski poprzedni / pauza 92 px / następny, skróty
  głośności i korektora.
- Dolny pasek 78 px z pięcioma polami:
  - paliwo „630 km 62 %” z paskiem;
  - „88 °C Silnik”;
  - „2 °C możliwa gołoledź”;
  - „14,1 V ładowanie”;
  - „47 km dziś”.

**Źródło danych.**

| Element | Pole |
|---|---|
| paliwo | `a1_gauges.fuel` |
| silnik | `a1_gauges.coolant` |
| „2 °C” i gołoledź | `ext_temp`, `weather_alerts` (rodzaj `icing`) |
| widmo | to, co dziś rysuje pasek korektora |
| „14,1 V” | `live.battery_v` |
| „47 km dziś” | **jeszcze nie istnieje**: potrzebny dzienny przebieg z widoku dnia na A3 (`trip_history`, osobne zadanie). Do tego czasu w tym polu może być „6,2 l/100 średnio” (`fuel_log.avg_l100_effective`) |
| okładka | **nie istnieje**: AVRCP daje tytuł, wykonawcę i album, bez obrazka |

**Plusy na 7".**
- Największe cele dotykowe ze wszystkich koncepcji; obsługa „na ślepo”.
- Okładka i tytuł czytelne z fotela pasażera.
- Pasek na dole ma stałe miejsca, więc wzrok szybko uczy się, gdzie jest
  zasięg.

**Minusy.**
- Paliwo i temperatura są małe (22 px liczba, bez tarczy). Dla kogoś, kto
  chce „zegary”, to krok wstecz.
- Bez okładki z telefonu duży kwadrat jest tylko gradientem. Gradient można
  generować z hasha tytułu (tanio); prawdziwa okładka przez BlueZ AVRCP
  Cover Art to osobne, większe zadanie.
- Brak suwaka głośności na A1 (jest tylko skrót).
- Mniej charakteru Alfy; wygląda jak każdy nowoczesny odtwarzacz.

**Pracochłonność: M** (z gradientem zamiast okładki); **L** z prawdziwą
okładką. Pole „dziś” czeka na widok dnia na A3.

**Prompty do Google Stitch.**

Heritage:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, media
first, for an Alfa Romeo 156: concept "Media na pierwszym planie".
Theme "heritage" (dark): background #000000; cards a vertical gradient #18181b to #0e0e10 with a 1px border #27272a; small chips #0d0d0f; primary text #f4f4f5; secondary text #a1a1aa (use it for every label the driver reads); grey #71717a only for icons and decoration, never for text; amber #f59e0b for progress bars and accents; play/pause button filled red #dc2626 with a white icon; volume thumb #ef4444; needles and pointers orange-red #ec5b13.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Main area, 16px padding: on the left a square album-art placeholder 436px (the full
height of the area above the bottom strip; abstract orange and violet gradient, no real
artwork, 16px radius) with a small "Telefon" source pill (white text on 72 % black) in
its top-left corner. On the right: title "Nocna Autostrada" 34px extra bold, artist
"Zespół Testowy" 20px in the accent colour (amber #fbbf24 on heritage), album "Lato w
mieście" 16px secondary; a row of about 36 spectrum bars in the theme accent; a progress
bar 1:24 / 3:42; controls: previous and next 64px outlined circles, a 92px filled pause
button in the primary colour, then 52px volume and equalizer buttons on the far right.
Bottom: a full-width 78px "vitals" strip in the chip colour, split into 5 cells by 1px
dividers: fuel "630 km 62 %" with a thin green bar; thermometer "88°C" "Silnik"; a cell
tinted icy blue with a snowflake "2°C" "możliwa gołoledź"; battery "14,1 V"
"ładowanie"; route "47 km" "dziś". Labels 14px secondary.
Subtle Alfa Romeo 156 cues (thin hairlines) are fine, keep it restrained.
Also provide the 1540x720 variant: the cover grows to 523px, the spectrum gets taller
(about 96px), the strip keeps 5 cells.
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

Modern:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, media
first, for an Alfa Romeo 156: concept "Media na pierwszym planie".
Theme "modern" (light, for daytime): background #dde3eb; cards a vertical gradient #f6f8fb to #eef2f7 with a 1px border #94a3b8 and a soft shadow; small chips #e7ecf2; primary text #0f172a; secondary text #475569; grey #64748b only for icons; primary blue #005596; progress bars #3b82f6; volume thumb #2563eb; play/pause button filled red #dc2626 with a white icon; needles and pointers red #dc2626. The status bar stays black #000000 with white time and temperature.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Main area, 16px padding: on the left a square album-art placeholder 436px (the full
height of the area above the bottom strip; abstract orange and violet gradient, no real
artwork, 16px radius) with a small "Telefon" source pill (white text on 72 % black) in
its top-left corner. On the right: title "Nocna Autostrada" 34px extra bold, artist
"Zespół Testowy" 20px in the accent colour (amber #fbbf24 on heritage), album "Lato w
mieście" 16px secondary; a row of about 36 spectrum bars in the theme accent; a progress
bar 1:24 / 3:42; controls: previous and next 64px outlined circles, a 92px filled pause
button in the primary colour, then 52px volume and equalizer buttons on the far right.
Bottom: a full-width 78px "vitals" strip in the chip colour, split into 5 cells by 1px
dividers: fuel "630 km 62 %" with a thin green bar; thermometer "88°C" "Silnik"; a cell
tinted icy blue with a snowflake "2°C" "możliwa gołoledź"; battery "14,1 V"
"ładowanie"; route "47 km" "dziś". Labels 14px secondary.
Subtle Alfa Romeo 156 cues (thin hairlines) are fine, keep it restrained.
Also provide the 1540x720 variant: the cover grows to 523px, the spectrum gets taller
(about 96px), the strip keeps 5 cells.
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

Autodelta:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, media
first, for an Alfa Romeo 156: concept "Media na pierwszym planie".
Theme "autodelta" (dark racing): background #000000; status bar #111111 with a bottom border #222222; cards a vertical gradient #111113 to #0a0a0a with a 1px border #27272a; small chips #0a0a0a; primary text #ffffff; secondary text #a1a1aa; grey #71717a only for icons; single accent orange #FF5F00 (progress bars, volume thumb, outside temperature in the status bar); play/pause button filled dark red #b91c1c with a white icon; needles and pointers white #ffffff.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Main area, 16px padding: on the left a square album-art placeholder 436px (the full
height of the area above the bottom strip; abstract orange and violet gradient, no real
artwork, 16px radius) with a small "Telefon" source pill (white text on 72 % black) in
its top-left corner. On the right: title "Nocna Autostrada" 34px extra bold, artist
"Zespół Testowy" 20px in the accent colour (amber #fbbf24 on heritage), album "Lato w
mieście" 16px secondary; a row of about 36 spectrum bars in the theme accent; a progress
bar 1:24 / 3:42; controls: previous and next 64px outlined circles, a 92px filled pause
button in the primary colour, then 52px volume and equalizer buttons on the far right.
Bottom: a full-width 78px "vitals" strip in the chip colour, split into 5 cells by 1px
dividers: fuel "630 km 62 %" with a thin green bar; thermometer "88°C" "Silnik"; a cell
tinted icy blue with a snowflake "2°C" "możliwa gołoledź"; battery "14,1 V"
"ładowanie"; route "47 km" "dziś". Labels 14px secondary.
Subtle Alfa Romeo 156 cues (thin hairlines) are fine, keep it restrained.
Also provide the 1540x720 variant: the cover grows to 523px, the spectrum gets taller
(about 96px), the strip keeps 5 cells.
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

---

## Koncepcja 3: „Plansza kafelków”

Pliki: `concept3_<motyw>_<WxH>.png`.

**Idea.** Stała siatka kafelków, jeden fakt na kafelek, każdy kafelek to
skrót do ekranu, który go obsługuje. Jedyny wypełniony kolorem kafelek to
zasięg, bo tej liczby szuka się najczęściej. Kafelek ma kolor główny
motywu: bursztynowy w heritage, niebieski w modern, pomarańczowy w
autodelta.

**Elementy (7": siatka 4×3).**
- Zasięg (2×2):
  - **„630 km”** 92 px;
  - „62 % · 39 l · do rezerwy 500 km”;
  - 10-segmentowy wskaźnik paliwa z zaznaczoną rezerwą;
  - przycisk „Tankowanie”, który otwiera formularz z A3.
- Muzyka (2×1): okładka, tytuł, wykonawca, postęp, pauza, następny.
- Silnik „88 °C” ze skalą stref.
- Na zewnątrz: „2 °C, możliwa gołoledź”. Kafelek podświetla się tylko
  przy ryzyku oblodzenia.
- Spalanie „6,2 l/100 z 12 tankowań”, Akumulator „14,1 V”, Dziś
  „47 km / 3 trasy, 58 min”, Pogoda „3 °C / deszcz ze śniegiem od
  23:00”.
- Na 10,1" (siatka 5×3) dochodzą kafelki Telefon „78 %, sygnał 4/4” i
  Utrudnienia „brak na trasie”.

**Źródło danych.**

| Element | Pole |
|---|---|
| zasięg | `a1_gauges.fuel.range_km` |
| „do rezerwy” | `fuel_log.range_to_reserve_km` |
| rezerwa | `fuel_log.reserve_l` |
| silnik | `a1_gauges.coolant` |
| na zewnątrz | `ext_temp`, `weather_alerts` |
| spalanie | `fuel_log.avg_l100_effective`, `fuel_log.count` |
| akumulator | `live.battery_v` |
| pogoda | `weather_forecast` |
| telefon | `phone_status.battery_pct`, `signal_pct` (liczba SMS-ów nie istnieje i została usunięta) |
| utrudnienia | `traffic_alerts` (`null`, gdy moduł wyłączony) |
| **Dziś** | **jeszcze nie istnieje**: widok dnia na A3 (`trip_history`). `trip_distance` w payloadzie to bieżąca trasa, zerowana po każdym postoju, więc nie dzienny przebieg |
| serwis | kafelek usunięty: nikt nie publikuje `service.km_remaining` |

**Plusy na 7".**
- Najwięcej informacji, każda w stałym miejscu.
- Liczby 34–92 px, dobry kontrast w słońcu.
- Łatwo dodawać i usuwać kafelki (np. zależnie od włączonych modułów).

**Minusy.**
- Dużo do przeczytania; łatwo zrobić z tego „Excel” i rozpraszać w
  czasie jazdy.
- Najmniej klimatu Alfy.
- Muzyka jest mała: brak „poprzedni”, mała okładka, **brak suwaka
  głośności na A1**.
- Każdy kafelek potrzebuje stanu „brak danych” (wyłączony moduł).

**Pracochłonność: M–L.** Układ jest prosty, ale to osiem źródeł danych,
każde z własnym stanem pustym i testem. Kafelek „Dziś” czeka na widok dnia
na A3.

**Prompty do Google Stitch.**

Heritage:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, as a grid
of tiles: concept "Plansza kafelków".
Theme "heritage" (dark): background #000000; cards a vertical gradient #18181b to #0e0e10 with a 1px border #27272a; small chips #0d0d0f; primary text #f4f4f5; secondary text #a1a1aa (use it for every label the driver reads); grey #71717a only for icons and decoration, never for text; amber #f59e0b for progress bars and accents; play/pause button filled red #dc2626 with a white icon; volume thumb #ef4444; needles and pointers orange-red #ec5b13.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Grid 4 columns x 3 rows, 14px padding, 12px gaps, tiles with a 1.5px border and 16px
radius, every tile a shortcut:
- a 2x2 RANGE tile filled with the theme primary colour (amber #f59e0b with black text, secondary text #422006): label "Zasięg" with a
  fuel-pump icon, a huge "630 km" (92px), the line "62 % · 39 l · do rezerwy 500 km", a
  10-segment fuel bar with 6 segments lit and the first one marked red as the reserve,
  small text "rezerwa od 8 l", and a 48px pill button "+ Tankowanie";
- a 2x1 music tile: album-art placeholder gradient, "Nocna Autostrada", "Zespół
  Testowy", progress bar, a round red pause button, a next button;
- "Silnik 88°C" with a horizontal zone scale (blue, cyan, green lit, amber, red) and a
  marker;
- "Na zewnątrz 2°C Możliwa gołoledź", tinted icy blue with a #3b82f6 border;
- "Spalanie 6,2 l/100 z 12 tankowań", "Akumulator 14,1 V Ładowanie w normie",
  "Dziś 47 km 3 trasy, 58 min", "Pogoda 3°C Deszcz ze śniegiem od 23:00".
Tile labels 14px secondary, values 34px bold.
Also provide the 1540x720 variant: 5 columns x 3 rows; the music tile spans 3 columns and
two tiles are added in the bottom row: "Telefon 78 % bateria, sygnał 4/4" and
"Utrudnienia brak na trasie".
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

Modern:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, as a grid
of tiles: concept "Plansza kafelków".
Theme "modern" (light, for daytime): background #dde3eb; cards a vertical gradient #f6f8fb to #eef2f7 with a 1px border #94a3b8 and a soft shadow; small chips #e7ecf2; primary text #0f172a; secondary text #475569; grey #64748b only for icons; primary blue #005596; progress bars #3b82f6; volume thumb #2563eb; play/pause button filled red #dc2626 with a white icon; needles and pointers red #dc2626. The status bar stays black #000000 with white time and temperature.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Grid 4 columns x 3 rows, 14px padding, 12px gaps, tiles with a 1.5px border and 16px
radius, every tile a shortcut:
- a 2x2 RANGE tile filled with the theme primary colour (#005596 with off-white #f8fafc text, secondary text #dbe7f3): label "Zasięg" with a
  fuel-pump icon, a huge "630 km" (92px), the line "62 % · 39 l · do rezerwy 500 km", a
  10-segment fuel bar with 6 segments lit and the first one marked red as the reserve,
  small text "rezerwa od 8 l", and a 48px pill button "+ Tankowanie";
- a 2x1 music tile: album-art placeholder gradient, "Nocna Autostrada", "Zespół
  Testowy", progress bar, a round red pause button, a next button;
- "Silnik 88°C" with a horizontal zone scale (blue, cyan, green lit, amber, red) and a
  marker;
- "Na zewnątrz 2°C Możliwa gołoledź", tinted icy blue with a #3b82f6 border;
- "Spalanie 6,2 l/100 z 12 tankowań", "Akumulator 14,1 V Ładowanie w normie",
  "Dziś 47 km 3 trasy, 58 min", "Pogoda 3°C Deszcz ze śniegiem od 23:00".
Tile labels 14px secondary, values 34px bold.
Also provide the 1540x720 variant: 5 columns x 3 rows; the music tile spans 3 columns and
two tiles are added in the bottom row: "Telefon 78 % bateria, sygnał 4/4" and
"Utrudnienia brak na trasie".
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

Autodelta:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, as a grid
of tiles: concept "Plansza kafelków".
Theme "autodelta" (dark racing): background #000000; status bar #111111 with a bottom border #222222; cards a vertical gradient #111113 to #0a0a0a with a 1px border #27272a; small chips #0a0a0a; primary text #ffffff; secondary text #a1a1aa; grey #71717a only for icons; single accent orange #FF5F00 (progress bars, volume thumb, outside temperature in the status bar); play/pause button filled dark red #b91c1c with a white icon; needles and pointers white #ffffff.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Grid 4 columns x 3 rows, 14px padding, 12px gaps, tiles with a 1.5px border and 16px
radius, every tile a shortcut:
- a 2x2 RANGE tile filled with the theme primary colour (orange #FF5F00 with black text, secondary text #431407): label "Zasięg" with a
  fuel-pump icon, a huge "630 km" (92px), the line "62 % · 39 l · do rezerwy 500 km", a
  10-segment fuel bar with 6 segments lit and the first one marked red as the reserve,
  small text "rezerwa od 8 l", and a 48px pill button "+ Tankowanie";
- a 2x1 music tile: album-art placeholder gradient, "Nocna Autostrada", "Zespół
  Testowy", progress bar, a round red pause button, a next button;
- "Silnik 88°C" with a horizontal zone scale (blue, cyan, green lit, amber, red) and a
  marker;
- "Na zewnątrz 2°C Możliwa gołoledź", tinted icy blue with a #3b82f6 border;
- "Spalanie 6,2 l/100 z 12 tankowań", "Akumulator 14,1 V Ładowanie w normie",
  "Dziś 47 km 3 trasy, 58 min", "Pogoda 3°C Deszcz ze śniegiem od 23:00".
Tile labels 14px secondary, values 34px bold.
Also provide the 1540x720 variant: 5 columns x 3 rows; the music tile spans 3 columns and
two tiles are added in the bottom row: "Telefon 78 % bateria, sygnał 4/4" and
"Utrudnienia brak na trasie".
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

---

## Koncepcja 4: „Pilot”

Pliki: `concept4_<motyw>_<WxH>.png` (stan zwykły),
`concept4_<motyw>-alert_<WxH>.png` (rezerwa paliwa) i stany
`concept4_heritage-{estimate,stale,nodata}_*.png`.

**Idea.** Jedna duża tarcza zamiast dwóch małych i jedna karta „kontekstu”
obok, która pokazuje to, co jest ważne teraz. Kolejność ważności:
ostrzeżenie (rezerwa, przegrzanie, gołoledź, niskie napięcie), potem
połączenie telefoniczne, potem utrudnienie na trasie, a na końcu muzyka.
Gdy nic się nie dzieje, karta jest zwykłym odtwarzaczem. Gdy coś się
dzieje, karta zamienia się w krótki komunikat z akcją, a muzyka zwija się
do jednego paska.

**Elementy.**
- Podwójna tarcza na całą wysokość (ok. 520 px na 7"):
  - po lewej łuk paliwa (0 na dole, 1 u góry), po prawej łuk silnika
    (50 → 130, strefy);
  - znaczniki jadą po łukach, na zewnątrz cyfr, więc nigdy ich nie
    zasłaniają;
  - w środku **„630 km zasięgu”**, pod spodem „62 % | 88 °C”;
  - na dole okienko jak licznik kilometrów: „dziś 47 km”.
- Karta kontekstu, stan zwykły: „Muzyka z telefonu”, okładka, tytuł,
  wykonawca, postęp, poprzedni / pauza / następny / korektor oraz smukły
  suwak głośności.
- Pod nią dwa żetony (na 10,1" trzy): gołoledź, napięcie (i spalanie).
- Stan ostrzeżenia ma czerwoną ramkę, małe „Rezerwa paliwa”, wielkie
  **„110 km”** i jedną krótką linię „Rezerwa — zatankuj wkrótce”.
  Przyciski:
  - **„Ukryj”** jako główny (biały na #b91c1c, kontrast 6,5:1);
  - „Tankowanie” jako drugi. Otwiera formularz z wpisywaniem litrów,
    więc w aplikacji powinien być aktywny tylko na postoju (0 km/h).

  Liczba w środku tarczy robi się czerwona.

**Źródło danych.**

| Element | Pole |
|---|---|
| łuki, zasięg, stany | `a1_gauges.fuel`, `a1_gauges.coolant` (jak w koncepcji 1) |
| ostrzeżenie o rezerwie | `fuel_log.in_reserve`, `a1_gauges.fuel.range_km` |
| przegrzanie | poziom `bad` płynu |
| gołoledź | `weather_alerts` |
| niskie napięcie | `live.battery_v` |
| połączenie | stan połączenia z ekranu telefonu |
| utrudnienia | `traffic_alerts` |
| żetony | `ext_temp` / `weather_alerts`, `live.battery_v`, `fuel_log.avg_l100_effective` |
| okienko „dziś 47 km” | **jeszcze nie istnieje**: widok dnia na A3 (`trip_history`). Do tego czasu w okienku może być „do rez. 500 km” (`fuel_log.range_to_reserve_km`) |

**Plusy na 7".**
- Najmniej elementów i najbardziej czytelna hierarchia: jedna liczba w
  środku, jedna karta obok.
- Ostrzeżenia zajmują pół ekranu i mówią, co zrobić, zamiast być małym
  kolorowym napisem.
- Dobrze skaluje się na 10,1".

**Minusy.**
- Najwięcej logiki: priorytety, „Ukryj” (na jak długo?), powrót do
  muzyki, blokada „Tankowanie” w ruchu, testy wszystkich stanów.
- Dwa łuki na jednej tarczy wymagają chwili nauki (który jest który), stąd
  liczby pod zasięgiem.
- Karta muzyki jest węższa niż dziś.

**Pracochłonność: L.** Składa się na nią:
- nowy renderer tarczy (M);
- logika karty kontekstu z priorytetami, stanem „ukryte” i blokadą w ruchu
  (M);
- testy przeglądarkowe dla każdego stanu.

Okienko „dziś” czeka na widok dnia na A3.

**Prompty do Google Stitch.**

Heritage:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, "driver
focus" layout for an Alfa Romeo 156: concept "Pilot".
Theme "heritage" (dark): background #000000; cards a vertical gradient #18181b to #0e0e10 with a 1px border #27272a; small chips #0d0d0f; primary text #f4f4f5; secondary text #a1a1aa (use it for every label the driver reads); grey #71717a only for icons and decoration, never for text; amber #f59e0b for progress bars and accents; play/pause button filled red #dc2626 with a white icon; volume thumb #ef4444; needles and pointers orange-red #ec5b13.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Left: ONE large round twin gauge filling the full height (about 520px) styled like an
Alfa 156 cluster tube: polished chrome bezel, black deep face, white numerals and ticks, a visor shadow at the top. The LEFT arc is fuel (0 at the
bottom, 1/2, 1 at the top), lit green up to 62 %, a dim red reserve segment at the
bottom; the RIGHT arc is coolant (50 at the bottom, 90, 130 at the top) with blue, cyan,
green (lit), amber and red zones; small wedge pointers sit ON the arcs, outside the
numerals, so a pointer never covers a number. In the centre a big "630" with "km
zasięgu" below, then "62 %" in green, a thin divider and "88°C" in green, and at the
bottom a dark odometer-style window "dziś 47 km" in amber #fbbf24 (the text must fit
inside the window with padding).
Right: one context card: source "Muzyka z telefonu", an 88px album-art placeholder,
"Nocna Autostrada" (may wrap to two lines), "Zespół Testowy", progress bar, previous /
72px red pause / next / equalizer buttons, and a slim volume slider with the value "62".
Below the card two 60px chips: an icy-blue one with a snowflake "2°C" "możliwa
gołoledź", and battery "14,1 V" "akumulator".
Zone colours (all themes): red #ef4444, amber #f59e0b, green #22c55e, cyan #22d3ee, blue #3b82f6; the active zone is fully lit, the others at about 30 % opacity (about 50 % on the light theme). On the light theme coloured TEXT uses the darker #991b1b / #92400e / #166534 / #155e75 / #1d4ed8 instead.
Also provide the 1540x720 variant: the dial grows with the height, the card gets wider,
and a third chip "6,2 l/100 średnio" is added.
Also design the ALERT state of the same screen: fuel 11 %, the centre number "110" turns
red; the context card becomes a red-bordered warning: small "Rezerwa paliwa", a huge
"110 km", one short line "Rezerwa — zatankuj wkrótce", a wide filled button "Ukryj"
(white on #b91c1c) and an outlined "+ Tankowanie" button; the music collapses into a
64px mini bar under the card.
Also provide the no-data state: centre "—" with "brak danych", no pointers, the fuel arc
unlit; and the estimated state: "~630" with "km zasięgu · szac." and "~88°C".
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

Modern:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, "driver
focus" layout for an Alfa Romeo 156: concept "Pilot".
Theme "modern" (light, for daytime): background #dde3eb; cards a vertical gradient #f6f8fb to #eef2f7 with a 1px border #94a3b8 and a soft shadow; small chips #e7ecf2; primary text #0f172a; secondary text #475569; grey #64748b only for icons; primary blue #005596; progress bars #3b82f6; volume thumb #2563eb; play/pause button filled red #dc2626 with a white icon; needles and pointers red #dc2626. The status bar stays black #000000 with white time and temperature.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Left: ONE large round twin gauge filling the full height (about 520px) styled like an
Alfa 156 cluster tube: satin aluminium bezel, light face #f1f5f9 shading to #cbd5e1 at the rim, dark numerals #0f172a, a soft grey (not black) visor shadow, a visor shadow at the top. The LEFT arc is fuel (0 at the
bottom, 1/2, 1 at the top), lit green up to 62 %, a dim red reserve segment at the
bottom; the RIGHT arc is coolant (50 at the bottom, 90, 130 at the top) with blue, cyan,
green (lit), amber and red zones; small wedge pointers sit ON the arcs, outside the
numerals, so a pointer never covers a number. In the centre a big "630" with "km
zasięgu" below, then "62 %" in green, a thin divider and "88°C" in green, and at the
bottom a dark odometer-style window "dziś 47 km" in amber #fbbf24 (the text must fit
inside the window with padding).
Right: one context card: source "Muzyka z telefonu", an 88px album-art placeholder,
"Nocna Autostrada" (may wrap to two lines), "Zespół Testowy", progress bar, previous /
72px red pause / next / equalizer buttons, and a slim volume slider with the value "62".
Below the card two 60px chips: an icy-blue one with a snowflake "2°C" "możliwa
gołoledź", and battery "14,1 V" "akumulator".
Zone colours (all themes): red #ef4444, amber #f59e0b, green #22c55e, cyan #22d3ee, blue #3b82f6; the active zone is fully lit, the others at about 30 % opacity (about 50 % on the light theme). On the light theme coloured TEXT uses the darker #991b1b / #92400e / #166534 / #155e75 / #1d4ed8 instead.
Also provide the 1540x720 variant: the dial grows with the height, the card gets wider,
and a third chip "6,2 l/100 średnio" is added.
Also design the ALERT state of the same screen: fuel 11 %, the centre number "110" turns
red; the context card becomes a red-bordered warning: small "Rezerwa paliwa", a huge
"110 km", one short line "Rezerwa — zatankuj wkrótce", a wide filled button "Ukryj"
(white on #b91c1c) and an outlined "+ Tankowanie" button; the music collapses into a
64px mini bar under the card.
Also provide the no-data state: centre "—" with "brak danych", no pointers, the fuel arc
unlit; and the estimated state: "~630" with "km zasięgu · szac." and "~88°C".
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

Autodelta:

```
Design a landscape automotive head-unit home screen, exactly 1024x600 px, "driver
focus" layout for an Alfa Romeo 156: concept "Pilot".
Theme "autodelta" (dark racing): background #000000; status bar #111111 with a bottom border #222222; cards a vertical gradient #111113 to #0a0a0a with a 1px border #27272a; small chips #0a0a0a; primary text #ffffff; secondary text #a1a1aa; grey #71717a only for icons; single accent orange #FF5F00 (progress bars, volume thumb, outside temperature in the status bar); play/pause button filled dark red #b91c1c with a white icon; needles and pointers white #ffffff.
Top: a 56px status bar exactly like the existing app: left the time "21:49" in bold and the date "WT 15 GRU" in small bold grey capitals, then a grey #52525b phone signal icon, a battery icon and "78%"; centre a small neutral dashed circle placeholder "LOGO" (no brand marks); right a light-blue #38bdf8 snowflake (icing warning), the outside temperature "2°C" in bold, a green Bluetooth icon and three grey #52525b icons: equalizer bars, settings gear, restart arrow.
Left: ONE large round twin gauge filling the full height (about 520px) styled like an
Alfa 156 cluster tube: dark gunmetal bezel, carbon-fibre face, orange #FF5F00 numerals and ticks, a visor shadow at the top. The LEFT arc is fuel (0 at the
bottom, 1/2, 1 at the top), lit green up to 62 %, a dim red reserve segment at the
bottom; the RIGHT arc is coolant (50 at the bottom, 90, 130 at the top) with blue, cyan,
green (lit), amber and red zones; small wedge pointers sit ON the arcs, outside the
numerals, so a pointer never covers a number. In the centre a big "630" with "km
zasięgu" below, then "62 %" in green, a thin divider and "88°C" in green, and at the
bottom a dark odometer-style window "dziś 47 km" in amber #fbbf24 (the text must fit
inside the window with padding).
Right: one context card: source "Muzyka z telefonu", an 88px album-art placeholder,
"Nocna Autostrada" (may wrap to two lines), "Zespół Testowy", progress bar, previous /
72px red pause / next / equalizer buttons, and a slim volume slider with the value "62".
Below the card two 60px chips: an icy-blue one with a snowflake "2°C" "możliwa
gołoledź", and battery "14,1 V" "akumulator".
Zone colours (all themes): red #ef4444, amber #f59e0b, green #22c55e, cyan #22d3ee, blue #3b82f6; the active zone is fully lit, the others at about 30 % opacity (about 50 % on the light theme). On the light theme coloured TEXT uses the darker #991b1b / #92400e / #166534 / #155e75 / #1d4ed8 instead.
Also provide the 1540x720 variant: the dial grows with the height, the card gets wider,
and a third chip "6,2 l/100 średnio" is added.
Also design the ALERT state of the same screen: fuel 11 %, the centre number "110" turns
red; the context card becomes a red-bordered warning: small "Rezerwa paliwa", a huge
"110 km", one short line "Rezerwa — zatankuj wkrótce", a wide filled button "Ukryj"
(white on #b91c1c) and an outlined "+ Tankowanie" button; the music collapses into a
64px mini bar under the card.
Also provide the no-data state: centre "—" with "brak danych", no pointers, the fuel arc
unlit; and the estimated state: "~630" with "km zasięgu · szac." and "~88°C".
Legibility rules (hard requirements): minimum text size 14px for labels and no text smaller than 13px anywhere; text contrast at least 4.5:1 against its own background (3:1 only for text of 24px or more); never grey-on-black secondary text; every touch target at least 48x48px; high contrast for direct sunlight. Typeface Public Sans with a real bold 700 and tabular numerals; icons Material Symbols Outlined. Polish UI text exactly as given. No brand logos except the placeholder circle. Flat enough to build in HTML/SVG.
```

---

## Porównanie

Wszystkie koncepcje w motywie heritage, 1024×600 (`overview.png`).

| | 1. Cannocchiale | 2. Media | 3. Kafelki | 4. Pilot |
|---|---|---|---|---|
| Czytelność paliwa / temp. | bardzo dobra | słaba | dobra | bardzo dobra |
| Obsługa muzyki | dobra (z suwakiem) | bardzo dobra (bez suwaka) | średnia (bez suwaka) | dobra (z suwakiem) |
| Ilość informacji | średnia | mała | duża | mała (kontekstowa) |
| Charakter Alfy 156 | najmocniejszy | słaby | słaby | mocny |
| Ostrzeżenia | kolor + słowo w tarczy | kolor w pasku | kafelek | pół ekranu z akcją |
| Brakujące dane | brak | dziś, okładka | dziś | dziś |
| Pracochłonność (+ font S) | M | M (L z okładką) | M–L | L |

## Rekomendacja

**Kolejność: font → koncepcja 1 → karta kontekstu z koncepcji 4.**

1. **Font (S):** zmienny Public Sans. Bez tego żadne pogrubienie w aplikacji
   nie działa, a każda z koncepcji opiera się na pogrubionych liczbach.
2. **Koncepcja 1 „Cannocchiale” (M).** Rozwiązuje dokładnie to, co
   przeszkadza dziś:
   - wskaźniki są ponad dwa razy większe;
   - tworzą ramę ekranu na całą wysokość;
   - nie wymagają żadnych nowych danych;
   - działają we wszystkich trzech motywach, ze skalą 115 % i po
     angielsku.
3. **Karta kontekstu z koncepcji 4 (M).** Gdy jest rezerwa, przegrzanie
   albo gołoledź, środkowa karta muzyki ustępuje ostrzeżeniu z przyciskiem
   „Ukryj”. Tarcz to nie zmienia.
4. Gdy będzie gotowy widok dnia na A3, „dziś N km” może zastąpić jeden z
   żetonów.

Do Google Stitch najlepiej wkleić prompt koncepcji 1 w wybranym motywie, a
jako referencję układu dołączyć `concept1_<motyw>_1024x600.png`. Stitch zrobi
ładniejsze materiały (chrom, szkło, daszek), a geometria i rozmiary z makiety
pozostaną realne dla ekranu 1024×600.
