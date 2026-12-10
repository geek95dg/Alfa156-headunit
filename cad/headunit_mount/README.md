# Obudowa 3D: ekran 10.1" + panel przycisków w kieszeni 1DIN (Alfa 156)

Parametryczny model (Python + build123d) uchwytu ekranu **MPI1010 10.1" 1540×720**
i **panelu 6 przycisków z pokrętłem Ø40**, wsuwanego w pustą kieszeń radia 1DIN.
Wszystkie wymiary są w jednym pliku: [`params.py`](params.py). Po zmianie wystarczy
`python build.py` i masz nowe STL/STEP/podglądy.

![przód](out/preview/02_przod_z_ekranem.png)

## Z czego się składa

| Plik (`out/`) | Część | Szt. | Co to jest |
|---|---|---|---|
| `czesc1_wkladka_din` | **Część 1** | 1 | Tuleja w kieszeni DIN (żeberka zgniatane, 2 kliny rozporowe, otwory na wkręty w bokach) + czoło wystające przed ramkę dekoracyjną z **gniazdami szyn T** (otwarte od góry) i **przelotem kabli** |
| `czesc1a_klin_prawy` / `_lewy` | Część 1a | 1+1 | Kliny rozporowe — wjeżdżają po rampie w oknie ściany bocznej, ściągane śrubą M4 od czoła wkładki |
| `czesc2_rama` | **Część 2** | 1 | Rama: rant nad czarną ramką szyby, kieszeń szyby, pasek z otworem na panel, wycięcie Ø42 na pokrętło, półka pod panelem z otworem na wtyk USB-C |
| `czesc2b_pokrywa` | Część 2b | 1 | Tył ramy (wkładany w ramę): **szyny T**, fasolki M2.5 na słupki ekranu, nakrętki uchwytu panelu, otwór kablowy, okna na wtyki kątowe, żebra, tuleje odbojników |
| `czesc2c_tulejka` | Część 2c | 4 | Tulejka dystansowa M2.5 (słupek ekranu ↔ pokrywa), dł. `spacer_len` = **6.85 mm** |
| `opcja_rama_dzielona/` | (opcja) | 1+1 | Rama w dwóch połówkach (jaskółczy ogon), gdy pełna rama nie zmieści się z brimem |
| `zlozenie.step` | — | — | Wszystko w pozycji złożenia + makiety ekranu i panelu (do sprawdzania w Fusion) |

**Dlaczego pokrywa jest osobno?** Szybę trzeba włożyć od tyłu, a szyny muszą być
na tyle ramy. Rama to „wanienka” otwarta od tyłu; pokrywa zamyka ją, nosi szyny i
trzyma ekran za jego 4 słupki. Pokrywę górną krawędzią wsuwa się w rowek w górnej
ściance ramy, a dół przykręca 2 wkrętami M3 do półki pod panelem.

Główne wymiary (domyślne parametry):

- rama **265.94 × 172.03 mm**, głębokość 28.5 mm; front ramy 50 mm przed licem kieszeni,
- dół całego zestawu = dno kieszeni (z = 0), ekran idzie w górę i zasłania 3 zegary,
- widoczna ramka wokół okna 5.4 mm (ścianka 2.5 + luz 0.4 + rant 2.5), pochylenie 0°,
- wnęka za szybą 21.2 mm (od lica szyby do pokrywy; płytka z HDMI ma 16.61–16.93),
- tuleja 181 × 52 mm, 100 mm w głąb kieszeni; czoło wkładki wystaje 21 mm przed lico.

### Układ współrzędnych (STEP-y i parametry)
Patrząc z fotela kierowcy: **X** w prawo (0 = środek kieszeni), **Y** w głąb deski
(0 = lico kieszeni DIN, rama jest na ujemnym Y), **Z** w górę (0 = dno kieszeni).
Uwaga: rysunek ekranu producenta jest **widokiem z tyłu** — lewa strona na rysunku
to prawa strona patrząc z przodu. `params.py` przelicza to sam (`standoffs()`).

## Instalacja (Windows)

1. Zainstaluj **Python 3.12** z python.org (zaznacz „Add python.exe to PATH”).
2. W PowerShell, w katalogu repozytorium:
   ```powershell
   cd cad\headunit_mount
   py -3.12 -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
   (Jeśli PowerShell blokuje skrypt: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.)
3. Opcjonalnie **VS Code** + rozszerzenie **OCP CAD Viewer** (podgląd 3D na żywo:
   `pip install ocp_vscode`, potem w skrypcie `from ocp_vscode import show; show(...)`).

## Generowanie plików

```powershell
python build.py                        # STL + STEP + podglądy do out\ i out\preview\
python build.py --no-preview           # szybciej, bez PNG
python build.py --split                # rama od razu w dwóch połówkach
python build.py --set decor_offset=5 --set usb_c_x=-40   # nadpisanie parametru bez edycji pliku
```

- `out\*.stl` są **już ustawione do druku** (płaską stroną na stole) — prosto do Cury.
- `out\*.step` są w **pozycji złożenia** — części pasują do siebie po otwarciu razem.
- Testy geometrii (kolizje, luzy, mieszczenie na stole): `pip install pytest pytest-timeout`
  i z katalogu repozytorium `python -m pytest tests/test_cad_headunit_mount.py`.

## Poprawki w Fusion 360

Otwieraj **STEP, nie STL** (STL to siatka trójkątów — w Fusion nie da się jej sensownie
edytować). `Plik → Otwórz → z mojego komputera → *.step`, albo `Wstaw → Wstaw do bieżącego
projektu` dla kilku części naraz (`zlozenie.step` ma wszystko z makietami). Drobne zmiany
(fazka, otwór) rób w Fusion; zmiany wymiarów (kieszeń, odstęp od ramki, położenie USB-C)
lepiej w `params.py` + `python build.py`, bo wtedy wszystkie części zmieniają się razem.

## Lista pomiarów (`# ZMIERZ` w params.py)

| Parametr | Domyślnie | Jak zmierzyć |
|---|---|---|
| `din_w` | 182.0 | Szerokość otworu kieszeni (po wyjęciu radia), suwmiarka szczękami wewnętrznymi, w 3 miejscach na głębokości ~2, 50, 100 mm — wpisz **najmniejszą** |
| `din_h` | 53.0 | Wysokość otworu, jak wyżej (najmniejsza) |
| `din_depth` | 160.0 | Głębokość do pierwszej przeszkody (wiązka, blacha) — miarką/głębokościomierzem. Tuleja ma 100 mm, więc ważne tylko gdy < 105 |
| `decor_offset` | 7.0 | O ile ramka dekoracyjna wokół kieszeni **wystaje przed lico kieszeni**: przyłóż linijkę płasko do ramki, głębokościomierzem suwmiarki zmierz do krawędzi kieszeni. Dodaj ~1 mm zapasu. Wpływa na to, jak daleko rama stoi od deski |
| `standoff_tip` | 14.35 | Od lica szyby do końca słupków M2.5 z tyłu ekranu (ekran szybą na stole, głębokościomierz) |
| `standoff_up_x`, `standoff_up_y` | 22.07, 34.5 | Górne słupki: od **lewej krawędzi szyby patrząc od tyłu** do osi słupka i od górnej krawędzi szyby do osi. Rozstaw górnej pary powinien wyjść ~216 |
| `standoff_lo_x`, `standoff_lo_y` | 32.07, 91.4 | Dolne słupki jak wyżej (rozstaw ~196). Fasolki w pokrywie mają ±1 mm w pionie i 3.6 mm szerokości, więc ±0.5 mm błędu nie szkodzi |
| `bar_d` | 20.0 | Głębokość korpusu panelu (front–tył, bez klawiszy i bez uchwytu) |
| `button_protrusion` | 16.0 | Ile klawisze wystają przed front panelu (tylko do makiety) |
| `knob_protrusion` | 16.0 | Ile pokrętło wystaje przed front panelu (tylko do makiety) |
| `bracket_t` | 3.0 | Grubość uchwytu 175 × 16 (razem z taśmą/klejem, jeśli jest). Zmienia głębokość ramy |
| `usb_c_x` | 0.0 | Położenie gniazda USB-C w spodzie panelu: od **środka panelu** (środek pokrętła) do osi gniazda; **+ w prawo** patrząc na front panelu. Otwór i tak ma ±15 mm |
| `usb_c_y` | 10.0 | Od frontu panelu do osi gniazda USB-C (w głąb) |

Wartości z rysunku producenta (szyba 260.14 × 130.13, obszar aktywny 232.848 × 108.864,
płytka 160 × 72) nie wymagają mierzenia, ale warto potwierdzić szybę suwmiarką.
Uchwyt panelu: rozstaw otworów 80.0 i Ø5.0 — zmierzone.

## Najważniejsze decyzje konstrukcyjne

- **Wsuwanie z góry na szyny T.** Szyny są na pokrywie, gniazda w czole wkładki. Czoło
  wkładki wystaje `nose_len` = 14 mm **przed ramkę dekoracyjną**, bo szyny schodzą z góry
  i nie mogą przejść przez listwę. Gniazda mają fazy 45° (drukują się bez podpór).
  Szyny opierają się na dnie gniazd → dół ramy ląduje dokładnie na z = 0.
- **Blokada:** 2× śruba M4×16 od **dołu** wkładki (łeb schowany w pogłębieniu) wkręcana
  we wtopkę M4 w dolnym końcu szyny. Rama nie podskoczy na dziurach.
- **Mocowanie w kieszeni bez wiercenia:** żeberka zgniatane na górze (wcisk ~0.3 mm) i
  bokach + 2 **kliny**: śruba M4×70 od czoła wkładki ciągnie klin do przodu po rampie
  1:3,3 → klin wychodzi z okna ściany bocznej do 3 mm i rozpiera się o ścianki kieszeni.
  Śruby klinów dostępne od przodu, **zanim** założysz Część 2. Do tego gotowe otwory
  Ø4.5 w bokach tulei, gdybyś kiedyś chciał wkręcić wkręty w blachę kieszeni.
- **Wspornik w górze:** rama wystaje ~120 mm nad kieszeń. Na pokrywie są 2 tuleje z
  wtopkami M4 na **regulowane gumowe nóżki**, które opierają się o osłonę zegarów, i
  kratownica żeber (tylko nad kieszenią — niżej jest wkładka).
- **Ekran:** szyba wpada od tyłu do kieszeni (luz 0.4 mm na stronę), od przodu trzyma ją
  rant 2.5 mm na czarnej ramce (do obszaru aktywnego zostaje 11 mm z boku, 8 mm u dołu)
  przez piankę 1 mm. Od tyłu ekran jest przykręcony 4 śrubami M2.5 przez fasolki w
  pokrywie i tulejki 6.85 mm do swoich słupków — to dociska szybę do pianki.
- **Pokrętło Ø40** jest większe niż pasek 24 mm: wycięcie Ø42 + stożkowe podcięcie na
  palce. Pokrętło wystaje 16 mm przed ramę, więc jest za co chwycić.
- **Kable — dwie drogi**, obie prowadzą do przelotu w wkładce i dalej w deskę:
  1. *Wewnątrz:* wtyki kątowe 90° **w płaszczyźnie ekranu** (HDMI „w dół/w górę”, USB-C
     kątowe) albo **zestaw HDMI na taśmie FPC** — kabel idzie we wnęce w dół do otworu
     kablowego w środku pokrywy, który leży naprzeciw przelotu wkładki.
  2. *Do tyłu:* wtyki kątowe 90° **skierowane do tyłu** wychodzą przez okna w pokrywie
     (prawa strona patrząc z przodu, przy złączach płytki), kabel biegnie za pokrywą nad
     żebrami w dół i wchodzi do przelotu **od góry** (czoło wkładki ma tam wycięcie).
  Proste wtyki się **nie zmieszczą**: od krawędzi płytki do krawędzi szyby jest 34.7 mm.
- **USB-C ładowania panelu:** pod panelem w półce jest gniazdo na kątowy wtyk
  (12 × 7 mm, korpus 15 mm do tyłu), wydłużone ±15 mm, bo nie znamy dokładnego
  położenia gniazda; kanał prowadzi do wycięcia w dole pokrywy i dalej do przelotu.

### Zasilanie panelu po USB-C

Panel ma akumulator Li-ion. Zasilaj go z **5 V przełączanego zapłonem** (np. przetwornica
12→5 V za stykiem ACC albo port USB, który gaśnie po wyjęciu kluczyka), **nie** ze stałego
plusa — inaczej akumulator będzie stale doładowywany na postoju w nagrzanym aucie
(70–90 °C pod szybą), co szybko go niszczy. Użyj kabla **USB-C kątowego 90°**, wtyk
skierowany do tyłu.

## Druk — Anycubic 4Max Pro, Cura, ASA (lub ABS)

Wspólne: dysza 0.4, warstwa 0.2 mm, **6 obrysów (2.4 mm)**, 5 warstw góra/dół, wypełnienie
30% gyroid, dysza 245–255 °C, stół 100–110 °C, **obudowa zamknięta**, wentylator 0–15%,
klej/taśma na stół wg Twojej praktyki. Podpory: **wyłączone** dla wszystkich części
(nawisy ≤ 45° albo mostki).

| Część | Ułożenie (STL już tak ustawiony) | Brim | Uwagi |
|---|---|---|---|
| Rama | licem w dół (gładki front od szyby/PEI) | skirt; brim max ~2 mm — rama ma 265.94 mm na 270 mm stołu | Jeśli ASA się odkleja w rogach: dodaj „mouse ears” albo drukuj `opcja_rama_dzielona` z brimem 5–8 mm |
| Pokrywa | stroną wewnętrzną w dół (szyny i żebra do góry) | 3 mm | szyny mają fazy 45° — bez podpór |
| Wkładka DIN | czołem w dół (tuleja pionowo, 121 mm) | 5 mm | okna klinów to mostki 28 mm — OK |
| Kliny ×2 | profilem w dół | 3 mm | gniazdo nakrętki to mostek 3.6 mm |
| Tulejki ×4 | pionowo | — | albo kupne dystanse nylonowe 7 mm |

**Rama dzielona** (`--split` albo gotowe pliki w `out/opcja_rama_dzielona/`): cięcie przy
x = +60 mm (z dala od pokrętła i USB-C). Połówki łączą się **jaskółczym ogonem wsuwanym
pionowo** w półce dolnej i w górnej ściance; połącz je klejem do ASA/ABS (ASA rozpuszczony
w acetonie albo cyjanoakryl) i wkręć 2 wkręty 3×10 w otwory Ø2.5 na styku (od dołu i od
góry). Pokrywa jest w jednym kawałku i dodatkowo usztywnia złącze.

**Wtopki (heat-set inserts)** — lutownicą ~230 °C, wciskać prosto:

| Gdzie | Wtopka | Otwór w modelu |
|---|---|---|
| Szyny (dół), 2 szt. | M4 × 8.1, Ø zewn. ~5.6–6.0 | Ø5.6 × 8 |
| Tuleje odbojników, 2 szt. | M4 × 8.1 | Ø5.6 × 9 |
| Półka ramy (tył), 2 szt. | M3 × 5.7, Ø zewn. ~4.5 | Ø4.0 × 6.7 |

Jeśli masz inne wtopki — zmień `lock_insert_d`, `insert_m3_d` w `params.py`.

## Montaż w aucie

1. Wtopki: 2× M4 w dole szyn i 2× M4 w tulejach odbojników (pokrywa), 2× M3 w półce ramy.
2. Kliny: nakrętka M4 w gniazdo klina (od zewnętrznej strony), klin w okno, śruba M4×70
   od czoła wkładki przez rampę w nakrętkę — 2–3 obroty, klin ma być cofnięty.
3. Wsuń wkładkę w kieszeń aż czoło będzie ~21 mm przed licem (tuleja 100 mm w głąb, dół na
   dnie kieszeni). Przeciągnij kable (HDMI, USB dotyk, zasilanie ekranu, USB-C panelu) przez
   wkładkę. Dokręcaj śruby klinów na zmianę, aż wkładka siedzi sztywno — nie przesadzaj
   (ASA pęknie szybciej niż blacha).
4. Ekran: pianka 1 mm (pasek ~3 mm) na wewnętrzny rant ramy, szyba od tyłu do kieszeni.
5. Panel: uchwyt 175 przykręć do pokrywy 2× M4×12 z nakrętkami w gniazdach od tyłu,
   zatrzaśnij panel na uchwycie, wtyk USB-C kątowy do gniazda w spodzie panelu.
6. Pokrywa: wpuść górną krawędź w rowek ramy, dół do środka (panel wchodzi w swój otwór,
   wtyk USB-C w kanał w półce), przykręć 2× M3×10 od tyłu.
7. Ekran do pokrywy: 4× M2.5 przez fasolki i tulejki w słupki (sprawdź głębokość gwintu
   słupka — zwykle M2.5×16 jest OK). Podłącz kable (wtyki kątowe!).
8. Część 2 na szyny od góry, zjedź do oporu, od dołu 2× M4×16 (blokada).
9. Wykręć gumowe nóżki tak, żeby oparły się o osłonę zegarów bez naprężania ramy.

## Lista zakupów (śruby i drobnica)

| Co | Ilość | Do czego |
|---|---|---|
| Śruba M4×70 imbus (DIN 912) + nakrętka M4 | 2 + 2 | kliny |
| Śruba M4×16 imbus | 2 | blokada szyn (od dołu) |
| Śruba M4×12 + nakrętka M4 + podkładka | 2 + 2 | uchwyt panelu 175 mm |
| Śruba M3×10 (łeb cylindryczny/grzybkowy) | 2 | pokrywa → rama |
| Śruba M2.5×16 | 4 | ekran → pokrywa |
| Wtopki M4 × 8.1 | 4 | szyny, odbojniki |
| Wtopki M3 × 5.7 | 2 | półka ramy |
| Tulejka dystansowa M2.5, 6.85 mm (druk) lub nylon 7 mm | 4 | słupki ekranu |
| Nóżki gumowe regulowane z gwintem M4 (albo śruba M4×30 + kapturek gumowy) | 2 | podparcie o zegary |
| Taśma piankowa 1 mm × 3–5 mm (EPDM/PE, jednostronna) | ~0.8 m | szyba ↔ rant |
| Adapter HDMI kątowy 90° (w dół/w górę albo do tyłu) lub zestaw HDMI FPC | 1 | ekran |
| Kable USB-C kątowe 90° | 2–3 | dotyk/zasilanie ekranu, ładowanie panelu |
| Wkręty do blachy 4.2×13 (opcja, po nawierceniu kieszeni) | 4 | boki tulei |
| Wkręty 3×10 (tylko rama dzielona) + klej do ASA | 2 | złącze połówek |

## Pliki

- `params.py` — wszystkie wymiary (komentarze PL, `# ZMIERZ` = do sprawdzenia),
- `parts.py` — funkcje budujące części (`build_insert`, `build_wedge`, `build_frame`,
  `build_cover`, `build_spacer`, `build_all`, `print_pose`),
- `build.py` — eksport STL/STEP + złożenie, `preview.py` — podglądy PNG,
- `out/` — gotowe pliki, `out/preview/` — podglądy (przód, przekroje, tył, izometrie,
  złożenie w kieszeni, kliny).

Pochylenie (`tilt_deg`) jest przygotowane jako parametr, ale na razie musi być 0 —
inna wartość zatrzyma generator z komunikatem (szyny wymagałyby przeliczenia).
