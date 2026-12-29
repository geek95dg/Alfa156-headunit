# Obudowa 3D: ekran 10.1" + panel przycisków w kieszeni 1DIN (Alfa 156)

Parametryczny model (Python + build123d) uchwytu ekranu **MPI1010 10.1" 1540×720**
i **panelu 6 przycisków z pokrętłem Ø40**, wsuwanego w pustą kieszeń radia 1DIN.
Wszystkie wymiary są w jednym pliku: [`params.py`](params.py). Po zmianie wystarczy
`python build.py` i masz nowe STL/STEP/podglądy (pliki ponumerowane 01–06, patrz niżej).

> **Chcesz drukować? Zacznij tu (po kolei):**
> 1. [`PRZYGOTOWANIE_UZYWANEGO_ENDER3.md`](PRZYGOTOWANIE_UZYWANEGO_ENDER3.md) — używana drukarka:
>    przegląd, nowa dysza, **reset do ustawień fabrycznych**, kalibracja podajnika,
> 2. [`DRUK_PLA_PRZYMIARKA.md`](DRUK_PLA_PRZYMIARKA.md) — **próbny komplet z PLA** od zera
>    (Cura, profil PLA, kolejność z czasami, sklejanie, przymiarka w aucie, poprawki),
> 3. [`DRUK_KROK_PO_KROKU.md`](DRUK_KROK_PO_KROKU.md) — komplet docelowy z PETG (po przymiarce).
>
> **Masz już wydruki?** [`SKLADANIE.md`](SKLADANIE.md) — co odciąć, czego nie usuwać i jak skleić
> części w całość. [`FORNIR.md`](FORNIR.md) — okleina z forniru: szablony 1:1 i zaślepka gniazda USB-C.

![przód](out/preview/02_przod_z_ekranem.png)

## Z czego się składa

Części są **ponumerowane w kolejności montażu** — numer stoi na początku nazwy pliku,
na podglądach (żółte etykiety) i w [`out/LISTA_CZESCI.txt`](out/LISTA_CZESCI.txt)
(nr, ilość, plik, ułożenie i obrys na stole).

| Nr | Część | Plik (`out/`) | Szt. | Co to jest |
|---|---|---|---|---|
| **01** | Wkładka DIN | `01_wkladka_din` | 1 | Tuleja 181 × 54 × 78 mm w kieszeni (żeberka zgniatane), z przodu **kołnierz z 4 uszami** na istniejące wkręty ramki (2 w górnych narożnikach — czoło poszerzone tam o 5 mm poza otwór, 2 pod otworem — otwory pilotowe Ø2.5 **do rozwiercenia na miejscu**), kanały w górnych narożnikach na języczki ramki, czoło wystające **przed daszek** z **gniazdami szyn T** (otwarte od góry) i **przelotem kabli**, 2 obudowy łapaczy 02, z tyłu na dnie **tuleja rozpórki** (wtopka M4) |
| 01A–01E | Wkładka dzielona (**Ender-3**, krótkie wydruki) | `druk_ender3/01A_wkladka_czolo` … `01E_wkladka_tyl` | 1 × 5 | Wkładka 01 pocięta w poprzek tulei (y = −17, 0, 28, 56) na 5 niskich „plastrów” (21–32 mm wysokości na stole): **01A** czoło z gniazdami szyn, **01B** kołnierz z uszami, **01C** przód tulei, **01D** obudowy łapaczy, **01E** tył z tuleją rozpórki. Na styku pióro (wewnętrzna połowa ścianki, 4 mm) wchodzi we wpust następnej części, sklejane. Każda ~3¼–5⅓ h w PLA zamiast ~19 h (PETG: ~29 h) w całości |
| **02** | Łapacz (L + P) | `02L_lapacz_lewy`, `02P_lapacz_prawy` | 1 + 1 | Łapacze typu „dog-ear”: ramię z piastą (nakrętka samokontrująca DIN 985 — jej opór obraca ramię) na śrubie M4×65 od czoła 01. Śruba w prawo → ramię obraca się z tulei **na zewnątrz** za krawędź ścianki kieszeni (35 mm w głąb), potem dociąga kołnierz 01 do ramki. L/P = strona patrząc z przodu (to ta sama bryła, lewy obrócony o 180°) |
| **03** | Rama | `03_rama` | 1 | Rama: rant nad czarną ramką szyby, kieszeń szyby, pasek z otworem na panel, wycięcie Ø42 na pokrętło, półka pod panelem z kanałem na wtyk USB-C (otwartym do przodu), górna ścianka wysunięta do tyłu nad pokrywę 05 (3 wkręty M3) |
| 03A + 03B | Rama dzielona (**Ender-3**) | `druk_ender3/03A_rama_lewa`, `03B_rama_prawa` | 1 + 1 | Rama 03 w dwóch połówkach, cięcie x = −36, na lewo od gniazda na wybrzuszenie panelu (jaskółcze ogony u dołu i u góry): **03A = lewa** (103 mm), **03B = prawa** (169 mm) patrząc z przodu — na stół 220 × 220, drukowane **tyłem w dół, licem do góry** (z podporami wewnątrz), każda ~4–6 h w PLA |
| 03C | Listwa górna (**Ender-3**) | `druk_ender3/03C_listwa_gorna` | 1 | Górna półka ramy dzielonej (nad pasem pokrywy, otwory na 3 wkręty M3 z góry) jako osobny płaski wydruk: 4 jaskółcze ogony wsuwane z góry w gniazda obu połówek |
| **04** | Tulejka dystansowa ekranu | `04_tulejka` | **4** | Tulejka M2.5 (słupek ekranu ↔ pokrywa 05), dł. `spacer_len` = **11.85 mm** |
| **05** | Pokrywa tylna z szynami | `05_pokrywa` | 1 | Tył ramy (wkładany w ramę 03): **szyny T**, fasolki M2.5 na słupki ekranu, 2 okna na tuleje nośnika 06, otwór kablowy, okna na kable USB-C, żebra, tuleje odbojników (gumowe nóżki na czoło daszka), pogrubiony górny pas z 3 wtopkami M3 |
| **06** | Nośnik paska | `06_nosnik_paska` | 1 | **Nośnik paska (panelu przycisków)**: płyta 251 × 24 × 5 mm za uchwytem 175, 2 tuleje Ø13 z gniazdami nakrętek M4 (rozstaw 80), stopki z 2 otworami Ø2.5 pod wkręty 3.0×16 do tworzyw od spodu (bez wtopek), wycięcie na kabel odbiornika. Uchwyt przykręcasz do 06 **poza ramą**, panel nasuwasz **z góry**, całość wsuwasz w ramę 03 **od przodu** i przykręcasz **od spodu** |
| 05A + 05B + 05C | Pokrywa dzielona (**Ender-3**) | `druk_ender3/05A_pokrywa_lewa`, `05B_pokrywa_srodek`, `05C_pokrywa_prawa` | 1 + 1 + 1 | Pokrywa 05 w trzech częściach (wpusty w płycie, sklejane): **05A = lewa** (85 mm), **05B = środek** (109 mm), **05C = prawa** (79 mm) patrząc z przodu; każda ma własny wkręt do ramy |
| 00 | Złożenie | `00_zlozenie.step` | — | Wszystko w pozycji złożenia + makiety ekranu, panelu i uchwytu 175 (do sprawdzania w Fusion, nie drukować) |

**Dlaczego pokrywa 05 jest osobno?** Szybę trzeba włożyć od tyłu, a szyny muszą być
na tyle ramy. Rama to „wanienka” otwarta od tyłu; pokrywa zamyka ją, nosi szyny i
trzyma ekran za jego 4 słupki. Pokrywę wsuwa się od tyłu: górna krawędź wchodzi w rowek
w górnej ściance ramy, a pogrubiony górny pas pokrywy pod **półkę wysuniętą do tyłu** z
górnej ścianki ramy. Pokrywa jest przykręcona **z obu stron**: na dole 2× M3 od tyłu w
półkę pod panelem, na górze 3× M3 **pionowo z góry** przez półkę ramy we wtopki w pasie
pokrywy. Rowek sam w sobie trzyma tylko w jedną stronę — to wkręty górne nie pozwalają
ramie odchylić się od pokrywy (środek ciężkości ramy jest przed pokrywą).

Główne wymiary (domyślne parametry):

- rama **265.94 × 178.03 mm** (na wymiar; opcjonalny zapas na szlif: `--set sand_allow=0.4`),
  głębokość 33.5 mm (+9 mm półki górnej do tyłu; w ramie dzielonej to osobna listwa 03C);
  front ramy
  **68 mm przed licem otworu** (o 13 mm dalej niż wcześniej: cała Część 2 musi zjechać po
  szynach z góry **przed daszkiem** ramki, który wystaje 20 mm przed lico),
- dół ramy i tulei = dno kieszeni (z = 0), ekran idzie w górę i zasłania 3 zegary; pod
  z = 0 są tylko 2 uszy kołnierza (do z = −12, za dołem ramy — widać je tylko z dołu),
- widoczna ramka wokół okna 5.4 mm (ścianka 2.5 + luz 0.4 + rant 2.5), pochylenie 0°,
- wnęka za szybą 26.2 mm (od lica szyby do pokrywy; płytka z HDMI ma 16.61–16.93),
- tuleja **181.0 × 54.0 mm** (+ żeberka 55.2 / 182.0), **78 mm** w głąb (czoło przed licem z uszami w
  górnych narożnikach: 191.5 mm szerokości); czoło wkładki
  wystaje **34 mm** przed lico (gniazda szyn przed daszkiem, y ≤ −22).

### Pomiary kieszeni w aucie (właściciel, zdjęcia)

| Co | Wartość | Parametr |
|---|---|---|
| Otwór kieszeni | **181.5 × 55 mm** (nie ISO 182 × 53) | `din_w`, `din_h` |
| Górny daszek ramki nad otworem | wystaje **20 mm** przed lico otworu; Część 2 trzyma się 2 mm przed nim (y ≤ −22). Pierścienie zegarów są wgłębione — pomijamy | `brow_protrusion`, `brow_clr` |
| Ścianki boczne kieszeni | tylko na pierwszych **35 mm** głębokości, dalej krawędź i coraz więcej miejsca na boki (za tę krawędź łapią łapacze 02) | `side_edge_y` (ZMIERZ), `side_edge_t` |
| Góra kieszeni | zamknięta (zabudowana) — kable tylko tyłem/dołem tulei | — |
| Dół kieszeni | panel na głębokości **80–85 mm** — opiera się o niego rozpórka tylna | `panel_y` (ZMIERZ) |
| Wkręty w górnych narożnikach | na języczkach ramki, ~1.5–2 mm od krawędzi bocznej, 6.5–7 mm pod górną krawędzią → szacunek x = ±89.0, z = 48.25. Obok otworu (na boki) ramka ma płaską powierzchnię ~10 mm — tam wchodzi poszerzenie czoła 01 (5 mm) | `ear_top_dx`, `ear_top_dz`, `ear_top_lug` (ZMIERZ) |
| Pod otworem (półka ramki) | wkręt Torx w x = −44.0 (46.7 mm od lewej krawędzi otworu) i pusty otwór w x = +45.5 (45.3 mm od prawej), ~5 mm pod dolną krawędzią | `ear_low_xs` (zmierzone 2026-12-20), `ear_low_dz` (ZMIERZ) |

![złożenie w kieszeni](out/preview/09_zlozenie_w_kieszeni.png)

### Układ współrzędnych (STEP-y i parametry)
Patrząc z fotela kierowcy: **X** w prawo (0 = środek kieszeni), **Y** w głąb deski
(0 = lico kieszeni DIN, rama jest na ujemnym Y), **Z** w górę (0 = dno kieszeni).
Uwaga: rysunek ekranu producenta jest **widokiem z tyłu** — lewa strona na rysunku
to prawa strona patrząc z przodu. `params.py` przelicza to sam (`standoffs()`).

## Wariant bez kieszeni 1DIN: dekor górny 07 (`dekor.py`)

Zamiast wsuwać wkładkę 01 w kieszeń, **odcinasz górę oryginalnego dekoru** (3 zegary + ramka
1DIN) tuż pod kieszenią, nad pokrętłami nawiewu, i w to miejsce wkręcasz nową część **07**.
Obudowa ekranu (03, 04, 05, 06) zostaje bez zmian i zjeżdża z góry szynami „T” w gniazda na
licu 07 (jak wcześniej w czoło wkładki). **Wkładki 01 i łapaczy 02 w tym wariancie nie drukujesz.**

![wizualizacja](out/dekor/preview/wizualizacja_bok_drewno.png)

| Nr | Część | Plik (`out/dekor/`) | Co to jest |
|---|---|---|---|
| 07 | Dekor górny | `07_dekor_gorny` (+ `07A_dekor_lewy`, `07B_dekor_prawy` na Ender-3) | Skorupa o obrysie góry oryginału; lico w płaszczyźnie dawnego daszka zegarów (20 mm przed licem DIN), pod obudową ekranu skos do dolnej części oryginału na linii cięcia. 2 gniazda szyn T z blokadą M4 od dołu, okno kablowe (schowane za ekranem), 4 tuleje na **oryginalne wkręty** dekoru (te same punkty co uszy wkładki 01), 2 języczki po bokach do wklejenia za oryginał. Połówki 07A/07B skleja się na x = 0 (nakładki od tyłu) |

- Generowanie: `python dekor_build.py` → `out/dekor/` (STL ułożone do druku tyłem w dół, STEP-y,
  `00_zlozenie_dekor.step`, podglądy w `out/dekor/preview/`). G-code PETG: `out/gcode_petg_dekor/`.
- Filament: 07A + 07B ≈ **180 g PETG, ~13 h**; z obudową ekranu (03A–03C, 04, 05A–05C, 06) razem
  ≈ **630 g, ~48 h**, najdłuższy wydruk ~7 h.
- Montaż: 07 na 4 oryginalne wkręty (od przodu, łby w pogłębieniach), języczki wklej za dolną
  część oryginału, potem obudowa ekranu z góry na szyny i 2× M4 od dołu w gniazdach.
- **Obrys jest oszacowany ze zdjęć** (skala z otworu DIN). Przed drukiem PETG zmierz w aucie
  pola `dek_*` z `# ZMIERZ` w `params.py` (szerokość u góry i na linii cięcia, wysokość górnej
  krawędzi, promień narożników, głębokość boków) i przegeneruj z `--set`.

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
python build.py                        # STL + STEP + LISTA_CZESCI.txt + podglądy do out\ i out\preview\
python build.py --no-preview           # szybciej, bez PNG
python build.py --split                # wkładka, rama i pokrywa od razu w częściach
python build.py --set side_edge_y=33 --set usb_c_x=-40   # nadpisanie parametru bez edycji pliku
```

- `out\*.stl` są **już ustawione do druku** (płaską stroną na stole) — prosto do Cury.
- `out\*.step` są w **pozycji złożenia** — części pasują do siebie po otwarciu razem.
- Testy geometrii (kolizje, luzy, mieszczenie na stole): `pip install pytest pytest-timeout`
  i z katalogu repozytorium `python -m pytest tests/test_cad_headunit_mount.py`.

### Rysunki z wymiarami

Wszystkie liczby na rysunkach są liczone z `params.py` i z brył (nic nie jest wpisane ręcznie),
więc po zmianie parametru i `python build.py` wymiary same się aktualizują. Wymiary w mm.

`out\preview\wymiary\` — jeden arkusz na część (rzuty prostokątne w jednej skali, tabliczka:
numer, nazwa, ilość, materiał PETG, ułożenie do druku):

| Plik | Co jest zwymiarowane |
|---|---|
| `01_wkladka_din.png` | obrys W×H×D, tuleja 181.0×54.0 i 78 od lica, czoło 34 przed licem, uszy (x od osi, z), osie łapaczy (rozstaw, z), przelot kabli, gniazda szyn ±65, oś rozpórki (z = 8, wtopka 73 od lica) — przekrój A–A |
| `02_lapacz.png` | ramię 17 od osi, piasta Ø12.6 × 14, otwór Ø4.5, grubość ramienia 8, gniazdo nakrętki SW 7.3 × 5.4 |
| `03_rama.png` | obrys 265.94×178.03×42.5, okno ekranu, otwór panelu, wycięcie pokrętła Ø42, gniazda USB-C ±27.5 (szer. 28), wkręty M3 z góry (rozstaw 80, Ø3.4) |
| `04_tulejka.png` | Ø6 / Ø2.9, długość |
| `05_pokrywa.png` | szyny ±65 (rozstaw 130, długość 36), fasolki słupków ekranu (rozstaw 216 / 196, wysokość od dołu), otwór kablowy 64×18, wycięcia USB-C, odbojniki |
| `06_nosnik_paska.png` | długość 251, tuleje M4 ±40 (Ø13, SW 7.3), wkręty 3.0×16 od spodu ±112, wycięcie na kabel |

Wymiary są też na podglądach złożenia: `01_przod` / `02_przod_z_ekranem` (rama, okno /
obszar aktywny ekranu, panel przycisków, wkładka), `03_przekroj_1` (kieszeń 55, daszek 20 + zapas 2,
lico ramy 68 przed licem kieszeni, tuleja 78, głębokość całkowita) i `09_zlozenie_w_kieszeni`
(otwór kieszeni, wysokość 55, dół ramy na dnie kieszeni).

## Poprawki w Fusion 360

Otwieraj **STEP, nie STL** (STL to siatka trójkątów — w Fusion nie da się jej sensownie
edytować). `Plik → Otwórz → z mojego komputera → *.step`, albo `Wstaw → Wstaw do bieżącego
projektu` dla kilku części naraz (`00_zlozenie.step` ma wszystko z makietami). Drobne zmiany
(fazka, otwór) rób w Fusion; zmiany wymiarów (kieszeń, odstęp od ramki, położenie USB-C)
lepiej w `params.py` + `python build.py`, bo wtedy wszystkie części zmieniają się razem.

## Lista pomiarów (`# ZMIERZ` w params.py)

| Parametr | Domyślnie | Jak zmierzyć |
|---|---|---|
| `din_w`, `din_h` | 181.5, 55.0 | **Zmierzone.** Tuleja = otwór − luz: 181.0 × 54.0 (+ żeberka zgniatane 1.2 u góry, 0.5 z boków) |
| `side_edge_y` | 35.0 | Głębokość, na której kończą się ścianki boczne kieszeni (krawędź), od lica otworu. Łapacze 02 łapią za tę krawędź w zakresie ±3 mm (`claw_clamp_tol`), więc 32–38 mm działa bez zmian |
| `side_edge_t` | 3.0 | Grubość ścianki bocznej przy krawędzi (w bok). Ramię łapacza zachodzi 4.25 mm za tył ścianki (koniec ramienia x = ±98). Do ~6 mm działa bez zmian; więcej → generator każe wydłużyć `claw_arm_l` |
| `panel_y`, `din_depth` | 82.0, 80.0 | Głębokość panelu na dole kieszeni (80–85). Rozpórka sięga od 77 do 90 mm, tuleja ma 78 mm; poza tym zakresem generator się zatrzyma |
| `ear_top_dx`, `ear_top_dz` | 1.75, 6.75 | Wkręty w górnych narożnikach: od krawędzi bocznej otworu do osi wkrętu i od górnej krawędzi w dół. Szacunek — otwór Ø2.5 w uchu i tak rozwiercasz na miejscu |
| `ear_low_xs`, `ear_low_dz` | (−44.0, 45.5), 5.0 | Wkręt Torx i pusty otwór pod otworem: x od środka otworu (− = lewo patrząc z przodu) i ile pod dolną krawędzią |
| `corner_tab_w`, `corner_tab_h` | 8, 12 | Języczki ramki w górnych narożnikach (z wkrętem): szerokość od krawędzi bocznej i wysokość od górnej krawędzi. Tuleja ma w narożnikach kanały o 1 mm większe na całej długości. Przy `corner_tab_h` > 12 kanał zbliża się do kanałów łapaczy — generator zatrzyma się z komunikatem (wtedy zmień `claw_z`) |
| `ear_top_lug` | 5.0 | Czy obok otworu w górnych narożnikach (na boki, przed licem, do ~14 mm pod górną krawędzią) ramka jest płaska na ≥ 5 mm. Tam leży poszerzenie czoła 01 z uchem; jeśli coś przeszkadza — zeszlifuj poszerzenie |
| `bumper_z` | 65.0 | Wysokość środka czoła daszka nad dnem kieszeni (zdjęcie: pas ~58–72). Tam opierają się gumowe nóżki odbojników 05 |
| `standoff_tip` | 14.35 | Od lica szyby do końca słupków M2.5 z tyłu ekranu (ekran szybą na stole, głębokościomierz) |
| `standoff_up_x`, `standoff_up_y` | 22.07, 34.5 | Górne słupki: od **lewej krawędzi szyby patrząc od tyłu** do osi słupka i od górnej krawędzi szyby do osi. Rozstaw górnej pary powinien wyjść ~216 |
| `standoff_lo_x`, `standoff_lo_y` | 32.07, 91.4 | Dolne słupki jak wyżej (rozstaw ~196). Fasolki w pokrywie mają ±1 mm w pionie i 3.6 mm szerokości, więc ±0.5 mm błędu nie szkodzi |
| `bar_d` | 20.0 | Głębokość korpusu panelu (front–tył, bez klawiszy i bez uchwytu) |
| `bulge_drop` | 11.5 | O ile **wybrzuszenie** korpusu wokół pokrętła wystaje pod dolną krawędź panelu. Teraz oszacowane ze zdjęć (±1.5 mm). Suwmiarka: wysokość panelu przy pokrętle (razem z wybrzuszeniem) minus wysokość obok (24) |
| `bulge_r` | 21.5 | Promień wybrzuszenia patrząc z przodu (oszacowany ze zdjęć). Gniazdo w półce ma jeszcze luz `bulge_clr` 1.5 mm, pod nim zostają 3 mm półki; gdy za mało, generator się zatrzyma (zwiększ `bar_z0`) |
| `button_protrusion` | 16.0 | Ile klawisze wystają przed front panelu (tylko do makiety) |
| `knob_protrusion` | 16.0 | Ile pokrętło wystaje przed front panelu (tylko do makiety) |
| `bracket_t` | 3.0 | Grubość uchwytu 175 × 16 (razem z taśmą/klejem, jeśli jest). Zmienia głębokość ramy |
| `bracket_dz` | 0.0 | Gdzie są otwory uchwytu w pionie, gdy panel jest nasunięty na uchwyt **do oporu**: od środka wysokości panelu (24 mm) do osi otworów, + w górę. Złóż panel z uchwytem na stole i zmierz od spodu panelu do osi otworów, odejmij 12. Od tego zależy, czy spód panelu wypadnie równo ze spodem nośnika (na półce ramy) |
| `bracket_engage` | 18.0 | O ile trzeba podnieść panel, żeby zszedł z uchwytu (długość gniazd T). Tylko do podglądu/testu — nad nośnikiem poza ramą miejsce jest nieograniczone |
| `bracket_screw_head_h` | 2.2 | Wysokość łba śruby M4 uchwytu ponad przodem uchwytu (ISO 7380 M4 = 2.2; łeb stożkowy w fazowanym otworze = 0) |
| `bar_head_room` | 2.5 | Głębokość kanału gniazda T w tylnej ściance panelu, w którym chowają się łby śrub uchwytu. Zmierz suwmiarką (głębokościomierzem) przy otworze; musi być ≥ `bracket_screw_head_h`, inaczej generator się zatrzyma |
| `usb_c_x` | 27.5 | Położenie gniazda USB-C w spodzie panelu: od **środka panelu** (środek pokrętła) do osi gniazda; **+ w prawo** patrząc na front panelu. **Zmierzone: 27,5 mm, po prawej stronie pokrętła** (patrząc z przodu), więc `usb_c_x = +27.5`. Gdy gniazdo jest daleko od środka, generator sam dodaje kanał boczny do przelotu i w razie potrzeby przesuwa wkręty M3 pokrywy (albo zatrzyma się z komunikatem) |
| `usb_c_mirror` | False | Strona ustalona (po prawej pokrętła), więc jedno gniazdo. `True` = dwa lustrzane gniazda (x = ±27,5), gdy strona nie jest znana |
| `bar_corner_r` | 3.0 | Zaokrąglenie narożników panelu patrząc z przodu (zmierzone ~3 mm). Otwór w rancie ramy ma narożniki R = `bar_corner_r` + luz, nośnik 06 też ma zaokrąglone rogi, żeby przeszedł przez otwór. Próbka: `T5_rama_otwor_panelu_lewy` (~20 min) |
| `usb_c_tol` | 8.0 | Luz wycięcia na boki **±8 mm** (wycięcie 12 + 2×8 = 28 mm). Po ustaleniu strony i sprawdzeniu położenia zmniejsz do **~2** (wycięcie 16 mm) |
| `usb_c_y` | 10.0 | Od frontu panelu do osi gniazda USB-C (w głąb) |
| `usb_plug_h` | 8.0 | Wysokość korpusu Twojego kątowego wtyku USB-C pod spodem panelu (od spodu panelu do najniższego punktu wtyku) |
| `claw_clamp_tol` | 3.0 | Niepewność położenia krawędzi ścianki (± mm). Większa wartość = dłuższy skok łapacza (cofnięte ramię stoi dalej w głębi) |

Wartości z rysunku producenta (szyba 260.14 × 130.13, obszar aktywny 232.848 × 108.864,
płytka 160 × 72) nie wymagają mierzenia, ale warto potwierdzić szybę suwmiarką.
Uchwyt panelu: rozstaw otworów 80.0 i Ø5.0 — zmierzone.

## Najważniejsze decyzje konstrukcyjne

- **Wsuwanie z góry na szyny T, przed daszkiem.** Szyny są na pokrywie 05, gniazda w czole
  wkładki 01. Daszek ramki nad kieszenią wystaje 20 mm przed lico otworu, a Część 2
  (03 + 05 + 06 z ekranem) zjeżdża po szynach **z góry** — dlatego wszystko, co jest za
  frontem ramy powyżej z = 55 (pokrywa, szyny, żebra, tuleje odbojników, półka ramy), stoi
  w y ≤ −22 (2 mm przed daszkiem), a czoło wkładki z gniazdami wystaje **34 mm** przed lico
  (pod daszkiem, wys. 54 < 55). Gniazda mają fazy 45° (druk bez podpór). Szyny opierają się
  na dnie gniazd → dół ramy ląduje dokładnie na z = 0 (podgląd `19_wsuwanie_przed_daszkiem.png`).
- **Blokada:** 2× śruba M4×16 od **dołu** wkładki (łeb schowany w pogłębieniu) wkręcana
  we wtopkę M4 w dolnym końcu szyny (otwór 10 mm głęboki na wtopkę 8.1 mm — śruba nie
  dobija do dna). Rama nie podskoczy na dziurach.
- **Kołnierz z uszami (oparcie i wkręty ramki).** Głębokość wkładki wyznacza kołnierz: tył
  czoła (y = 0) opiera się w górnych narożnikach o **języczki ramki** (tuleja ma tam kanały
  na całej długości, więc języczki przejeżdżają przy wsuwaniu), a pod otworem dwoma **uszami**
  o półkę ramki. W każdym uchu jest pełny materiał (kołnierz 5 mm) z **otworem pilotowym
  Ø2.5** w szacowanym miejscu istniejącego wkrętu i kanałem od czoła na łeb i wkrętak
  (Ø11 w narożnikach, Ø12 pod otworem — łeb można przesunąć). Położenie wkrętów jest
  szacunkowe: **przyłóż wkładkę, zaznacz przez otwory ramki i rozwierć na miejscu** (patrz
  „Montaż”). Uszy dolne sięgają do z = −12, za dołem ramy (y −17…0) — z przodu ich nie widać,
  tylko z dołu. W górnych narożnikach wkręt jest tylko 1.75 mm od krawędzi otworu, więc czoło
  01 jest tam **poszerzone o 5 mm na boki** (x do ±95.75, z 38–54, tylko przed licem i pod
  daszkiem): otwór rozwiercony do Ø4.5 ma ≥ 2 mm ścianki dookoła, a łeb Ø8 opiera się pełnym
  pierścieniem. Kanał na łeb jest tam Ø11 i otwarty do góry (bez cienkiego stropu).
- **Łapacze 02 (typ „dog-ear”).** Ścianki boczne kieszeni są tylko na pierwszych 35 mm, dalej
  jest krawędź i wolne miejsce — nie ma o co rozpierać. Dlatego zamiast rozpierania wkładka
  jest **ściskana**: kołnierz z przodu ramki, łapacze za krawędzią ścianki. Łapacz to ramię
  (17 × 10 × 8 mm) z piastą Ø12.6 i **nakrętką samokontrującą M4 (DIN 985)** w gnieździe od tyłu
  — jej pierścień nylonowy daje opór, który obraca ramię razem ze śrubą (zwykła nakrętka
  kręciłaby się prawie bez oporu i ramię by się nie obróciło). Śruba M4×65 wkręcana
  **od czoła 01** (łeb w kanale Ø8 na wys. lica otworu, dostęp długim imbusem 3 mm,
  **zanim** założysz Część 2). Kręcisz w prawo → tarcie gwintu obraca ramię zgodnie z ruchem
  wskazówek zegara (patrząc od czoła) z kanału w tulei **na zewnątrz** do ogranicznika
  (poziomo, 7.5 mm poza tuleję) → dalej śruba ciągnie ramię do przodu, aż dociśnie krawędź
  ścianki (skok 32–39 mm, krawędź 35 ± 3). Do przodu prowadzi **tylko szczelina pozioma**
  (ramię obrócone do oporu): ramię, które się nie obróciło, staje od razu po ~0.5 mm i nie
  „udaje” docisku — dlatego przy montażu sprawdzasz przez okno w boku tulei, że ramię wyszło.
  Prawe ramię jest schowane do góry (10° w stronę środka, leży na ograniczniku), lewe wisi
  w dół (grawitacja trzyma je pionowo, ~10° od ogranicznika — może się trochę kiwać, przy
  wsuwaniu to nie przeszkadza, zostaje w tulei); obraca się 100°. Kręcisz w lewo
  → ramię wraca do kanału i cofa się. **Nie wypadnie w deskę:** piasta siedzi w otworze
  obudowy (na boki nie ucieknie), z przodu blokuje ją ścianka obudowy, z tyłu **nakrętka
  samokontrująca M4 na końcu śruby**; śruby nie da się wykręcić z łapaczem. Przekroje:
  `11_lapacze_przekroj.png`, `18_przekroj_lapacz_z_gory.png`, `05_przekroj_3.png`.
- **Rozpórka tylna.** Z tyłu dna tulei (x = 0, z = 8) jest tuleja z wtopką M4: śruba **M4×50
  imbus (DIN 912) łbem do przodu**, z gumową nakładką 4 mm na końcu gwintu, wykręcana **do tyłu**,
  aż nakładka oprze się o panel na dole kieszeni (80–85 mm). Zakres końca nakładki: **77–90 mm**
  od lica. Łeb stoi wtedy 58–63 mm za czołem 01 (przy panelu 80–85), więc kręcisz
  **wkrętakiem imbusowym 3 mm z trzonkiem ≥ 80 mm** (albo bitem z przedłużką) **od czoła przez
  przelot kabli** po osi przy dnie — **zanim przeciągniesz kable** (albo odsuń wiązkę na bok).
  Rozpórka podpiera tył wkładki (rama z ekranem jest dźwignią).
- **Żeberka zgniatane** na górze (3 szt., wcisk ~0.2 mm przy 55.0) i na bokach (tylko na
  długości ścianek, wcisk ~0.25) kasują luz. Gdy wkładka wchodzi za ciasno — zeszlifuj żeberka
  albo zmniejsz `crush_rib_h` / `side_rib_h`.
- **Wspornik w górze:** rama wystaje ~120 mm nad kieszeń. Na pokrywie są 2 tuleje z
  wtopkami M4 (x = ±75, z = 65) na **gumowe nóżki M4**, które opierają się o **czoło daszka**
  nad otworem (jedyna zmierzona powierzchnia w y = −20; pierścienie zegarów są wgłębione, a
  ramka nad nimi niezmierzona). Po założeniu Części 2 do nóżek nie ma dostępu (od góry jest
  tylko szczelina 5.5 mm), dlatego **ustawiasz je na stole przed wsunięciem**: czoło gumy
  **15.0 mm za tylną powierzchnią pokrywy 05** (głębokościomierz suwmiarki) = 0.5 mm wcisku w
  daszek. Przy zjeździe guma tylko ociera o daszek; sztywne części zostają 2 mm przed nim.
  Kabel HDMI z okna złączy prowadź w bok **nad** tulejami odbojników (z > 72).
  Do tego kratownica żeber (tylko nad kieszenią).
- **Ekran:** szyba wpada od tyłu do kieszeni (luz 0.4 mm na stronę), od przodu trzyma ją
  rant 2.5 mm na czarnej ramce (do obszaru aktywnego zostaje 11 mm z boku, 8 mm u dołu)
  przez piankę 1 mm. Od tyłu ekran jest przykręcony 4 śrubami M2.5 przez fasolki w
  pokrywie i tulejki 11.85 mm do swoich słupków — to dociska szybę do pianki.
- **Panel przycisków na nośniku paska (06).** Panel nasuwa się na przykręcony uchwyt 175
  **z góry** (gniazda T w tylnej ściance otwarte od dołu). W ramie nad panelem nie ma na to
  miejsca (zaraz nad nim jest półka szyby), a od tyłu panel z pokrętłem Ø40 nie przejdzie —
  dlatego uchwyt nie jest już przykręcany do pokrywy, tylko do osobnego **nośnika**:
  przykręcasz uchwyt do nośnika na stole (2× M4×12 od przodu uchwytu, nakrętki w tulejach od
  tyłu nośnika — **łeb niski**, patrz niżej),
  nasuwasz panel z góry, wpinasz USB-C i wsuwasz całość **od przodu** przez otwór panelu.
  Nośnik 06 leży na półce ramy 03 (z = 12, tak jak panel), tyłem opiera się o pokrywę 05 (to jest
  stop w głąb), a jego tuleje M4 wchodzą w 2 okna Ø13.8 w pokrywie. Mocują go 2× wkręt do tworzyw
  3.0×16 (PT/Delta, łeb walcowy/soczewkowy Ø ≤ 6) **od spodu ramy** (łby schowane w
  pogłębieniach Ø6.5 × 4) w otwory Ø2.5 w stopkach nośnika
  przy x = ±112 (poza końcami uchwytu, z dala od kanałów USB-C — przy innym `usb_c_x`
  generator sam przesuwa te wkręty). Z przodu nic nie widać. Nośnik mieści się cały w
  obrysie panelu, więc przechodzi przez otwór w ramie. Panel stoi względem ramy tak samo jak
  wcześniej (front cofnięty 1.5 mm, spód na półce); rama jest za to o grubość nośnika
  (`carrier_t` = 5 mm) głębsza. Kabel odbiornika panelu: nad uchwytem, przez wycięcie
  20 × 6 mm w górnej krawędzi nośnika, prosto w otwór kablowy pokrywy i przelot wkładki.
  Demontaż: 2 wkręty od spodu → wyciągasz nośnik z panelem do przodu → zdejmujesz panel do
  góry z uchwytu.
  **Łby śrub M4 uchwytu** stoją przed uchwytem, między nim a tylną ścianką panelu — muszą
  się schować w kanale gniazda T panelu (tak jak przy montażu fabrycznym; najlepiej użyj
  śrub dołączonych do uchwytu). Model zakłada łeb grzybkowy **ISO 7380 M4×12** (Ø7.6 × 2.2)
  i kanał ≥ 2.5 mm (`bracket_screw_head_h`, `bar_head_room` — ZMIERZ). Gdy łeb jest wyższy
  niż kanał, generator zatrzyma się z komunikatem. Imbus DIN 912 (łeb 4 mm) się **nie** nada.
  Stopki nośnika nie mają wtopek, bo mają tylko 7.7 mm w głąb (wtopka zostawiłaby ~1.4 mm
  ścianki, a obie ścianki to powierzchnie bazujące) — wkręt 3.0 w otwór Ø2.5 zostawia
  2.6 mm. Wylot otworu w spodzie ma podcięcie Ø3.8 × 0.6, więc wypchnięty materiał nie
  podnosi nośnika z półki. Podglądy: `13_nosnik_rozstrzelony.png`, `14_nosnik_wsuwanie_od_przodu.png`,
  `15/16_przekroj_nosnik_*.png`.
- **Wybrzuszenie panelu** od spodu, wokół pokrętła (~11 mm w dół, na całą głębokość korpusu),
  wchodzi w gniazdo w półce ramy, otwarte od przodu. Dlatego półka ma 16 mm (`bar_z0`), a cięcie
  ramy jest w x = −36, poza gniazdem (podgląd `23_gniazdo_wybrzuszenia.png`).
- **Pokrętło Ø40** jest większe niż pasek 24 mm: wycięcie Ø42 + stożkowe podcięcie na
  palce. Pokrętło wystaje 16 mm przed ramę, więc jest za co chwycić.
- **Kable:**
  - **HDMI — tylko wewnątrz ramy:** adapter kątowy 90° **w płaszczyźnie ekranu** (HDMI
    „w dół” / „w górę” / „w lewo-prawo”, nie „do tyłu”) albo **zestaw HDMI na taśmie FPC**
    (polecane: cienka taśma, gniazdo-adapter przy płytce). Kabel idzie we wnęce w dół do
    otworu kablowego w środku pokrywy, który leży naprzeciw przelotu wkładki.
    Wtyk HDMI skierowany do tyłu **się nie zmieści**: za pokrywą do daszka ramki jest
    tylko ~14 mm, a wtyk HDMI z kablem potrzebuje 35–45 mm i kabel nie zegnie się o 90° na
    kilkunastu milimetrach.
  - **USB-C ekranu (dotyk, zasilanie):** najlepiej też wewnątrz (kable kątowe w płaszczyźnie
    ekranu). Wyjątkowo cienki kabel USB-C z wtykiem kątowym **do tyłu** może wyjść przez okna
    w pokrywie (prawa strona patrząc z przodu), biec za pokrywą w pasie ~7 mm nad żebrami
    i wejść do przelotu **od góry** (czoło wkładki ma tam dwa wycięcia). Uważaj na promień
    gięcia kabla.
  Proste wtyki się **nie zmieszczą**: od krawędzi płytki do krawędzi szyby jest 34.7 mm.
- **USB-C ładowania panelu:** gniazdo jest **27,5 mm od środka paska, po prawej stronie
  pokrętła** (patrząc z przodu; `usb_c_mirror=False`). Przy `usb_c_mirror=True` (strona
  nieznana) w półce pod panelem są **dwa lustrzane kanały** (x od
  ±13,5 do ±41,5 mm) na kątowy wtyk (12 × 7 mm, wys. 8 mm, korpus 15 mm do tyłu), każdy
  z luzem **±8 mm** na boki — wtyk wejdzie niezależnie od strony. Środek półki pod
  pokrętłem (27 mm) zostaje pełny. Niewykorzystany kanał nie szkodzi (spód panelu, z
  przodu prawie niewidoczny), może posłużyć na drugi kabel. Gdy znasz stronę: w
  `params.py` ustaw `usb_c_mirror=False`, znak `usb_c_x` (+ = prawo patrząc z przodu) i
  `usb_c_tol≈2`, potem `python build.py`. Każdy kanał jest **otwarty do przodu** (wycięcie pod panelem widoczne z
  przodu): panel z pokrętłem Ø40 i z **już wpiętym** wtykiem wsuwa się razem z nośnikiem
  **od frontu**, przez otwór w ramie. Od tyłu panelu włożyć się nie da (pokrętło Ø40 zaczepia o
  półkę i szybę). Każdy kanał prowadzi do swojego wycięcia w dole pokrywy i dalej do
  przelotu wkładki (podgląd: `out/preview/12_przekroj_usb_c.png`).

### Zasilanie panelu po USB-C

Panel ma akumulator Li-ion. Zasilaj go z **5 V przełączanego zapłonem** (np. przetwornica
12→5 V za stykiem ACC albo port USB, który gaśnie po wyjęciu kluczyka), **nie** ze stałego
plusa — inaczej akumulator będzie stale doładowywany na postoju w nagrzanym aucie
(70–90 °C pod szybą), co szybko go niszczy. Użyj kabla **USB-C kątowego 90°**, wtyk
skierowany do tyłu.

## Druk — Creality Ender-3, Cura, PETG

> **Pierwszy raz drukujesz?** Poradniki od zera: najpierw próbny komplet z PLA
> ([`DRUK_PLA_PRZYMIARKA.md`](DRUK_PLA_PRZYMIARKA.md)), potem docelowy z PETG
> ([`DRUK_KROK_PO_KROKU.md`](DRUK_KROK_PO_KROKU.md)). Używana drukarka:
> [`PRZYGOTOWANIE_UZYWANEGO_ENDER3.md`](PRZYGOTOWANIE_UZYWANEGO_ENDER3.md) (reset do fabrycznych).
> Poniżej skrót ustawień dla PETG.

**Drukuj pliki z `out/druk_ender3/`** — to komplet pod stół **220 × 220**, w którym **żaden
wydruk nie trwa dłużej niż ~6 h w PLA i ~6 h 40 min w PETG w profilach „szybkich”
(warstwa 0,28; ~6 h / ~7 h przy 0,2)**: wkładka 01 jest pocięta na 5 części **01A–01E**, rama 03
na połówki **03A + 03B** + listwę górną **03C**, pokrywa 05 na **05A + 05B + 05C**, a nośnik 06 (251 mm) leży **po przekątnej** (obrócony o 45° już w pliku STL — Cura
zachowuje ten obrót; nie klikaj „ułóż na stole”/„lay flat”). Pełne `out/01_wkladka_din.stl`,
`out/03_rama.stl` i `out/05_pokrywa.stl` są dla drukarki ze stołem ≥ 270 mm (`params.py`:
`bed_x/bed_y`).

> **Najpierw przymiarka z PLA?** Instrukcja: [`DRUK_PLA_PRZYMIARKA.md`](DRUK_PLA_PRZYMIARKA.md)
> (profil Cura dla PLA, kolejność, czasy, co sprawdzić w aucie i jak nanieść poprawki).
> PLA mięknie już od ~55 °C — w aucie tylko na próbę, docelowo PETG.

**Cura:** wybierz gotowy profil **Creality Ender-3** (stół 220 × 220 × 250, stół grzany).
Na Ender-3 Pro / V2 — ich własny profil, wymiary te same.

Wspólne dla PETG (dysza 0.4):

| Ustawienie | Wartość | Po co |
|---|---|---|
| Warstwa | 0.2 mm (pierwsza 0.28 mm) | |
| Ścianki | **6 obrysów (2.4 mm)**, 5 warstw góra/dół | wtopki i wkręty trzymają w pełnym materiale |
| Wypełnienie | 30 % gyroid (łapacze 02: **100 %**) | |
| Dysza | **235–240 °C** | fabryczny hotend Ender-3 ma rurkę PTFE do samej dyszy — nie przekraczaj ~240 °C |
| Stół | **75–80 °C** | |
| Wentylator | 30–50 % (pierwsze 3 warstwy 0 %) | PETG bez chłodzenia ciągnie nitki, z pełnym słabiej się skleja |
| Prędkość | 40–50 mm/s, pierwsza warstwa 20 mm/s | |
| Retrakcja (Bowden) | 5–6 mm, 25–35 mm/s; Z-hop 0.2 mm | mniej nitek („pajęczyn”) |
| Kompensacja „stopy słonia” (Initial Layer Horizontal Expansion) | −0.15 mm | lico ramy i pasowania szyn |
| Podpory | **wyłączone**, oprócz ramy 03A/03B: **Touching Buildplate**, kąt 60°, Zig Zag 15 % (rama leży tyłem, licem do góry; podpory tylko wewnątrz) | włącz „Enable Bridge Settings” |
| Stół | szyba: **cienka warstwa kleju w sztyfcie** (PETG przykleja się do czystego szkła tak mocno, że potrafi je wyszczerbić); mata BuildTak/PEI: bez kleju, odczekaj do ostygnięcia | |

Poziomowanie: Ender-3 nie ma czujnika — **wypoziomuj stół na ciepło** (75 °C) kartką papieru
w 4 rogach i na środku przed każdą dużą częścią (03A, 03B, 01A–01D). Pierwsza warstwa PETG ma być
lekko spłaszczona, ale nie „rozmazana” (za blisko = dysza zbiera materiał i robi kulki).

| Nr | Plik w `out/druk_ender3/` | Ułożenie (STL już tak ustawiony) | Brim | Uwagi |
|---|---|---|---|---|
| **03A + 03B** | `03A_rama_lewa` (103 × 178) + `03B_rama_prawa` (169 × 178) | **tyłem w dół, lico do góry** (ślady stołu na niewidocznym tyle) | **10 mm** | każda połówka osobno; **podpory od stołu** (półka szyby, tył półki pod panelem, rant okna), 4 obrysy / 20 % |
| **03C** | `03C_listwa_gorna` (261 × 12.5, gr. 2.5) | płasko, po przekątnej | 5 mm | górna półka ramy dzielonej (nad pokrywą), ~40 min |
| **05A–05C** | `05A_pokrywa_lewa` (85 × 169), `05B_pokrywa_srodek` (109 × 169), `05C_pokrywa_prawa` (79 × 169) | stroną wewnętrzną w dół (szyny i żebra do góry) | 4 mm | szyny mają fazy 45° — bez podpór; drukuj po jednej (05A albo 05C możesz razem z drobnicą) |
| **01A–01E** | `01A_wkladka_czolo` … `01E_wkladka_tyl` (192 × 55–66, wys. 21–32) | stroną bliżej czoła w dół (pióro do góry) | 5 mm | uszy dolne (01B) skos 45°, sufit wpustu faza 45°, okna łapaczy i kanały obrotu to mostki ≤ 25 mm — bez podpór; wyjątek: 01A ma podpory pod przerwami czoła (`slicer/podpory_01a.py`) |
| 02L, 02P | łapacze ×2 | płasko, przodem ramienia w dół | 3 mm | **100 % wypełnienia** (ramię pracuje na zginanie) |
| 04 | tulejki ×4 | pionowo | — | albo kupne dystanse nylonowe 12 mm |
| 06 | `06_nosnik_paska` | **stojąco**, spodem na stole, **po przekątnej** (45°) | 5 mm | 251 × 11.4 mm, wys. 24 — wysoka i wąska: brim obowiązkowo, prędkość 30–40 mm/s |

Szacunek z PrusaSlicera (ustawienia jak wyżej, przyspieszenia fabryczne Ender-3; Cura pokaże
podobne), 13 wydruków:

| Profil | Komplet | Najdłuższy wydruk | Reszta |
|---|---|---|---|
| PETG 0.2 mm (01A–01D i rama: 4 obrysy / 20 %) | ~61 h, ~0,78 kg | ~7–9 h (03B z podporami) | ≤ 6½ h |
| PETG szybki 0.28 mm (4 obrysy / 15 %) | ~42 h, ~0,7 kg | ~6 h 40 min (03B) | ≤ 5 h |
| PLA 0.2 mm (3 obrysy / 15 %) | ~50 h, ~0,6 kg | ~7 h 20 min (03B) | ≤ 5 h 25 min |
| PLA szybki 0.28 mm (3 obrysy / 10 %) | ~36 h, ~0,6 kg | ~6 h (03B) | ≤ 4 h 25 min |

Profile i tabele: [`DRUK_KROK_PO_KROKU.md`](DRUK_KROK_PO_KROKU.md) (PETG),
[`DRUK_PLA_PRZYMIARKA.md`](DRUK_PLA_PRZYMIARKA.md) (PLA).

**PETG w aucie:** mięknie od ok. 75–80 °C. W kieszeni DIN (cień, za ramką) to wystarcza;
rama 03 stoi licem do kabiny, więc latem używaj osłony przeciwsłonecznej na szybę. Jeśli
po upałach coś się odkształci — te same pliki wydrukujesz później z ASA (inne temperatury,
zamknięta obudowa).

**Rama dzielona 03A + 03B:** cięcie przy x = −36 mm (na lewo od gniazda na wybrzuszenie
panelu, żeby złącze trafiło w pełną półkę; gniazdo USB-C jest po prawej). Ramy nie da się pociąć
na 3 części — to „obrazek” z dużym oknem, część środkowa bez boków rozpadłaby się na pasy.
Jeśli zmierzone gniazdo USB-C wypadnie przy cięciu, generator każe zmienić `frame_split_xs`.
Połówki łączą się **jaskółczym ogonem wsuwanym pionowo** w półce dolnej i w całej grubości
górnej ścianki (4 mm); posmaruj złącze klejem (**cyjanoakryl w żelu** albo **epoksyd 5-min** —
PETG klei się słabo, przetrzyj styki papierem ściernym 240 i alkoholem), wsuń i wkręć wkręt
**3×10 od dołu** (otwór Ø2.5 × 11 mm) oraz opcjonalnie **3×4 od góry** (otwór 3.5 mm —
dłuższy wszedłby we wnękę ekranu). Podgląd: `out/preview/21_rama_dzielona.png`.

**Rama dzielona leży tyłem na stole (lico do góry)**, żeby nierówności stołu nie odbiły się
na licu. Wystająca 9 mm do tyłu górna półka (pod wkręty M3 z góry) uniosłaby wtedy całą
ramę nad stół, więc w ramie dzielonej to osobna **listwa 03C** (261 × 9 × 2.5 mm): 4 jaskółcze
ogony (`tab_tongue_xs` = ±56, ±110) wsuwa się **z góry** w gniazda w tylnej krawędzi górnej
ścianki obu połówek (luz `tab_fit` 0.15 mm), więc listwa spina połówki także u góry.
Dociskają ją te same 3 wkręty M3 z góry we wtopki w pasie pokrywy. Rama w całości
(`out/03_rama`, duży stół) ma półkę jak dawniej i drukuje się licem w dół.

**Pokrywa dzielona 05A + 05B + 05C:** cięcia przy x = ±51.5 mm (między szyną a oknem tulei
uchwytu, po obu stronach). Na każdym cięciu część lewa ma 3 wpusty „jaskółczy ogon” w płycie
(z = 75, 105, 140), część prawa — gniazda z luzem 0.15 mm. Złóż je na płasko, **dociskając
prostopadle do płyty**, na klej jak wyżej (najlepiej na płaskim stole, żeby płyta wyszła
równa). Każda część ma **własny wkręt do ramy** (05A: górny −80, dolny −100 i lewa szyna;
05B: górny 0; 05C: górny +80, dolny +100 i prawa szyna), więc złącza tylko ustawiają
i usztywniają — nie przenoszą obciążeń. Podgląd: `out/preview/20_pokrywa_dzielona.png`.
Miejsca cięć: `cover_split_xs`, wpusty: `cover_tab_zs` w `params.py` (generator sprawdza,
czy nie trafiają w szyny, otwory i wkręty).

**Wkładka dzielona 01A–01E:** 4 cięcia w poprzek tulei, w y = −17, 0, 28 i 56 mm od lica
otworu (`insert_split_ys`). Cięcia omijają gniazda szyn i śruby blokujące (01A), uszy dolne
kołnierza (całe w 01B), obudowy łapaczy (całe w 01D) i wtopkę rozpórki (01E) — generator
pilnuje tego sam. Na każdym styku część bliżej czoła ma **pióro**: wewnętrzną połowę ścianki
tulei (1.5 mm) wysuniętą o 4 mm (`insert_tongue_l`); następna część ma w tym miejscu **wpust**
z luzem 0.2 mm (`insert_tongue_fit`) i fazą 45° na końcu (sufit wpustu drukuje się bez
podpór). Pióro ustawia części względem siebie, więc otwory śrub łapaczy, rozpórki i kanały
języczków same się pokrywają; trzyma klej. Sklejaj po kolei od 01A, na płaskim stole, czołem
w dół, i sprawdzaj prostopadłość kątownikiem. Wkładka pracuje w kieszeni na ściskanie
(kołnierz ↔ łapacze, rozpórka), a szyny z ciężarem ramy siedzą w jednej części (01A).
Za obudowami łapaczy wkładka ma **żebra tylne** (przedłużenie wewnętrznych ścianek obudów
do końca tulei): kanały języczków rozcinają górne narożniki tulei na całej długości, więc
bez żeber górna ścianka w 01E byłaby osobnym kawałkiem. Podgląd: `out/preview/22_wkladka_dzielona.png`.

**Wtopki (heat-set inserts)** — lutownicą ~220–230 °C (PETG), wciskać prosto, powoli:

| Gdzie | Wtopka | Otwór w modelu |
|---|---|---|
| 05: szyny (dół), 2 szt. | M4 × 8.1, Ø zewn. ~5.6–6.0 | Ø5.6 × 10 |
| 05: tuleje odbojników, 2 szt. | M4 × 8.1 | Ø5.6 × 9 |
| 03: półka ramy (tył), 2 szt. | M3 × 5.7, Ø zewn. ~4.5 | Ø4.0 × 6.7 |
| 05: górny pas pokrywy, 3 szt. | M3 × 5.7 | Ø4.0 × 6.7 |
| 01: tuleja rozpórki (tył dna), 1 szt. | M4 × 8.1 | Ø5.6 × 10 (od tyłu) |

Wtopki wtapiaj **przed** pierwszą przymiarką szyn w gniazda: jeśli wtopka wypchnie
ściankę szyny, szyna zatnie się w gnieździe (luz 0.3 mm) — wtedy zeszlifuj/rozwierć.

Jeśli masz inne wtopki — zmień `lock_insert_d`, `insert_m3_d` w `params.py`.

## Czy to się da wydrukować?

Tak — **każda część to osobna bryła**, bez podpór oprócz połówek ramy 03A/03B (leżą tyłem
na stole, podpory od stołu tylko wewnątrz ramy), a pliki są już ustawione na stół. Komplet `out/druk_ender3/` mieści się na **Ender-3 (220 × 220 × 250)** z podanym
brimem (sprawdzają to testy `test_ender3_set_fits_220_bed`,
`test_split_frame_halves_fit_with_real_brim`, `test_split_cover_*`, `test_split_insert_*`); pełne części z `out/`
— na stole ≥ 270 × 205 (`test_parts_fit_printer_bed_in_print_pose`):

| Nr | Plik (`out/druk_ender3/`) | Szt. | Ułożenie na stole | Obrys X × Y, wysokość | Brim | Ender-3 |
|---|---|---|---|---|---|---|
| 01A–01E | `01A_wkladka_czolo` … `01E_wkladka_tyl` | 1 × 5 | stroną bliżej czoła w dół | 192 × 54…66, wys. 21–32 | 5 mm | tak |
| 02L, 02P | `02L_lapacz_lewy`, `02P_lapacz_prawy` | 1 + 1 | płasko, przodem ramienia w dół | 23.3 × 12.6, wys. 14 | 3 mm | tak |
| 03A + 03B | `03A_rama_lewa` + `03B_rama_prawa` | 1 + 1 | tyłem w dół, lico do góry (podpory) | 103 × 178 i 169 × 178, wys. 33.5 | 10 mm | tak |
| 03C | `03C_listwa_gorna` | 1 | płasko, po przekątnej | 261 × 12.5, wys. 2.5 | 5 mm | tak |
| 04 | `04_tulejka` | 4 | pionowo | Ø6, wys. 11.85 | — | tak (lub kupne 12 mm) |
| 05A–05C | `05A_pokrywa_lewa`, `05B_pokrywa_srodek`, `05C_pokrywa_prawa` | 1 + 1 + 1 | stroną wewnętrzną w dół | 85 / 109 / 79 × 168.6, wys. 16.5 | 4 mm | tak |
| 06 | `06_nosnik_paska` | 1 | stojąco, po przekątnej (45°) | 251 × 11.4 → na stole 186 × 186, wys. 24 | 5 mm | tak |
| 01 / 03 / 05 | `out/01_wkladka_din`, `out/03_rama`, `out/05_pokrywa` (w całości) | — | — | 265.9 × 178 / 260.4 × 172.6 | — | **nie** — tylko stół ≥ 270 mm |

Na jednym stole razem: łapacze 02 + tulejki 04 + 05A albo 05C; reszta osobno (krótkie wydruki
to właśnie po jednej części).

## Montaż w aucie

Numery = części z tabeli wyżej. Zespół górny (03 rama + ekran + 04 tulejki + 05 pokrywa)
składasz **przy desce, z kablami już przeciągniętymi przez wkładkę 01 i podłączonymi** —
po zamknięciu pokrywy 05 do wtyków ekranu nie ma dostępu.

1. Wtopki: 2× M4 w dole szyn 05, 2× M4 w tulejach odbojników 05, 3× M3 w górnym pasie
   pokrywy 05, 2× M3 w półce ramy 03, 1× M4 w tulei rozpórki 01 (od tyłu tulei).
2. **Łapacze 02L/02P** (na stole): nakrętka M4 w gniazdo w piaście łapacza (od tyłu). Łapacz
   wsuń **od tyłu tulei 01** w obudowę (ramię w kanale: prawe 02P do góry, lewe 02L w dół).
   Śruba **M4×65** imbus od czoła 01 przez kanał Ø8 i otwór w obudowie w nakrętkę łapacza,
   wkręć tak, żeby wystawała za piastą, i na koniec śruby nakręć drugą **nakrętkę
   samokontrującą M4** (DIN 985) tak, żeby za nią **wystawały ~2 mm gwintu** (nylon musi
   złapać gwint) — od tej chwili łapacz nie spadnie. **Próba na stole:** kręć śrubę w prawo i
   patrz w okna w bokach tulei — oba ramiona muszą wyjść na zewnątrz (poziomo), dopiero potem
   ramię jedzie do przodu. Jeśli ramię się nie obraca, nakrętka w piaście ma za mały opór
   (wymień na nową DIN 985). Potem śrubę odkręć tak, by ramię było schowane i cofnięte (do
   nakrętki). Rozpórka: śruba M4×50 łbem do przodu, od tyłu przez wtopkę, wkręcona tyle, żeby
   gwint wystawał 0–1 mm za tył tulei rozpórki (koniec z nakładką ~77 mm); gumowa nakładka na
   końcu. **Odbojniki:** gumowe nóżki M4 we wtopki 05, czoło gumy 15.0 mm za tyłem pokrywy.
3. **Dopasowanie uszu (raz, przed ostatecznym montażem):** wsuń 01 w kieszeń do oporu
   (kołnierz oprze się o języczki w górnych narożnikach i o półkę pod otworem). Przez otwory
   pilotowe Ø2.5 w 4 uszach sprawdź, czy trafiają w otwory ramki (2 wkręty w narożnikach,
   Torx i pusty otwór pod otworem). Jeśli nie — zaznacz (szpilka/wiertło 2.5 przez otwór
   ramki), wyjmij 01 i **rozwierć ucho na miejscu** (pilnik okrągły / wiertło stopniowo):
   na wkręty **3.5 mm** do Ø4.0, na **3.9–4.2 mm** do Ø4.5. Kanał na łeb od czoła ma Ø11 (górne
   narożniki) / Ø12 (pod otworem), więc przy łbie Ø8 otwór możesz przesunąć o ±1.5 / ±2 mm. Użyj wkrętów **dłuższych niż oryginalne o 5 mm**
   (kołnierz ma 5 mm), z łbem walcowym/soczewkowym Ø ≤ 8.
4. Wsuń 01 do oporu i wkręć 4 wkręty uszu (długim wkrętakiem przez kanały od czoła).
5. Dokręć **łapacze**: śruby M4×65 w prawo (imbus 3 mm przez kanały w czole 01) — ramię
   najpierw obraca się na zewnątrz do ogranicznika, potem jedzie do przodu i dociąga.
   Opór **od razu** (po ćwierć obrotu) = ramię się nie obróciło (nie wyszło za krawędź) —
   odkręć, zajrzyj w okno i popraw. Dokręcaj na zmianę lewy/prawy z wyczuciem (PETG — ramię
   ma 8 mm), aż 01 siedzi sztywno.
6. **Rozpórka** (przed kablami): wkrętakiem imbusowym 3 mm z trzonkiem ≥ 80 mm (albo bit z
   przedłużką) od czoła przez przelot kabli (na osi, przy dnie) kręć łeb śruby rozpórki w
   lewo — koniec z nakładką jedzie do tyłu — aż nakładka oprze się o panel na dole kieszeni,
   + ćwierć obrotu. Kropla kleju do gwintów (średni) na gwint we wtopce, żeby się nie odkręcił.
   Potem przeciągnij kable (HDMI lub taśma FPC, USB dotyk, zasilanie ekranu, USB-C ładowania
   panelu) przez przelot 01 — z tyłu/dołem tulei (góra kieszeni jest zabudowana).
7. Ekran: pianka 1 mm (pasek ~3 mm) na wewnętrzny rant ramy 03, szyba od tyłu do kieszeni 03.
   (Rama dzielona: najpierw sklej 03A + 03B i wkręć wkręt 3×10 od dołu, opcjonalnie 3×4 od góry;
   listwę 03C wsuń z góry w gniazda połówek po założeniu pokrywy i przykręć 3 wkrętami M3.
   Pokrywę 05A + 05B + 05C i wkładkę 01A–01E skleja się jeszcze przed montażem, patrz „Druk”.)
8. Na płytce ekranu: adapter HDMI kątowy (w płaszczyźnie ekranu) albo taśma FPC, kable
   USB-C kątowe. Podłącz kable wychodzące z 01.
9. Przełóż kable ekranu przez **otwór kablowy w środku pokrywy 05**, a kabel USB-C panelu
   przez **wycięcie w dole 05 po stronie gniazda** i dalej kanałem pod panelem w 03 tak,
   żeby wtyk wystawał z przodu przez wycięcie pod otworem panelu.
10. Pokrywa 05 do ramy 03: wsuń od tyłu — górna krawędź w rowek 03, pogrubiony pas pod półkę 03.
   Przykręć 3× M3×8 **z góry** przez półkę 03 we wtopki 05 i 2× M3×10 od tyłu przez 05 w
   półkę 03 pod panelem.
11. Ekran do pokrywy 05: 4× M2.5 przez fasolki 05 i tulejki 04 (11.85 mm) w słupki — **M2.5×20**
   z podkładką pod łbem
   (podkładka 0.5 + pokrywa 4 + tulejka 11.85 → ~3.6 mm gwintu w słupku; sprawdź głębokość gwintu słupka).
12. Sprawdź ustawienie gumowych nóżek odbojników (czoło gumy 15.0 mm za tyłem 05 — potem nie
   będzie do nich dostępu). Zespół 03+05 na szyny od góry w gniazda 01 (szyny schodzą przed
   daszkiem ramki, guma nóżek ociera o daszek na ostatnich mm), zjedź do oporu (kable luzem wchodzą w
   przelot), od dołu 01 2× M4×16 we wtopki szyn 05 (blokada).
13. **Panel na nośniku 06 — na stole, poza ramą:**
    a) uchwyt 175 przyłóż do przodu 06 i przykręć 2× M4×12 z **niskim łbem**
       (ISO 7380 albo śruby od uchwytu; nakrętki M4 w sześciokątnych gniazdach z tyłu tulei
       06) — łby muszą wejść w kanał gniazda T panelu,
    b) panel nasuń na uchwyt **z góry** (gniazda T otwarte od dołu) do oporu,
    c) wepnij kątowy wtyk USB-C w gniazdo w spodzie panelu (korpus do tyłu), kabel odbiornika
       panelu poprowadź nad uchwytem do wycięcia w górnej krawędzi 06.
14. **Wsuń 06 z panelem od przodu** przez otwór panelu w ramie 03 (pokrętło zostaje z
    przodu): wtyk USB-C przejeżdża wycięciem w półce 03, kable wpuść w przelot. Dopchnij, aż
    06 oprze się o pokrywę 05 (tuleje 06 wejdą w okna 05). Przykręć 06 do 03: od spodu ramy 03
    **2× wkręt 3.0×16 do tworzyw** w otwory stopek 06 (łby chowają się w
    pogłębieniach; dokręcaj z wyczuciem — gwint jest w PETG).
    Demontaż odwrotnie: 2× wkręty od spodu 03 → 06 z panelem do przodu → panel do góry.
15. Sprawdź, czy rama nie kiwa się pod naciskiem u góry. Jeśli tak — zdejmij Część 2 (kroki 14,
    12 odwrotnie), wykręć nóżki o pół obrotu i załóż ponownie.

## Lista zakupów (śruby i drobnica)

Gdzie wchodzi każda pozycja, pokazują rysunki krok po kroku: [SRUBY.md](SRUBY.md).

| Co | Ilość | Do czego (numery części) |
|---|---|---|
| Śruba M4×65 imbus (DIN 912) + nakrętka samokontrująca M4 (DIN 985) | 2 + 4 | łapacze: **01 → 02L/02P** (od czoła wkładki; DIN 985 w piaście — jej opór obraca ramię — i druga na końcu śruby, ~2 mm gwintu za nią) |
| Wkręty do ramki (3.5 albo 3.9–4.2 mm, łeb walcowy/soczewkowy Ø ≤ 8), **o 5 mm dłuższe** niż oryginalne | 4 | uszy kołnierza **01 → ramka** (2 górne narożniki, Torx i pusty otwór pod otworem) |
| Śruba M4×50 imbus (DIN 912) + gumowa nakładka/kapturek ~Ø9 × 4 na koniec gwintu | 1 + 1 | rozpórka tylna **01 → panel** na dole kieszeni (łbem do przodu) |
| Wkrętak imbusowy 3 mm z trzonkiem ≥ 80 mm (albo bit 3 mm + przedłużka) | 1 | rozpórka tylna (łeb ~60 mm za czołem 01) i łapacze |
| Śruba M4×16 imbus | 2 | blokada szyn: **01 → 05** (od dołu wkładki we wtopki szyn) |
| Śruba M4×12 **łeb grzybkowy ISO 7380** (łeb ≤ 2.2 mm; albo śruby dołączone do uchwytu) + nakrętka M4 | 2 + 2 | **uchwyt panelu 175 → 06** (nakrętki w tulejach 06; łby w gnieździe T panelu) |
| Wkręt do tworzyw 3.0×16 (PT/Delta, łeb walcowy/soczewkowy Ø ≤ 6) | 2 | **06 → 03 od spodu** (przez półkę 03 w stopki 06) |
| Śruba M3×10 (łeb cylindryczny/grzybkowy) | 2 | **05 → 03** dół (od tyłu, we wtopki półki 03) |
| Śruba M3×8 (łeb grzybkowy, czarna) | 3 | **03 → 05** góra (z góry przez półkę 03 we wtopki 05) |
| Śruba M2.5×20 + podkładka M2.5 (Ø6 × 0.5) | 4 + 4 | **ekran → 05** przez tulejki **04** (fasolka ma 3.6 mm szerokości, łeb ~4.7: bez podkładki prawie nie ma oparcia) |
| Wtopki M4 × 8.1 | 5 | **05**: szyny (2), odbojniki (2); **01**: rozpórka (1) |
| Wtopki M3 × 5.7 | 5 | **03**: półka ramy (2); **05**: górny pas pokrywy (3) |
| Tulejka dystansowa M2.5, 11.85 mm (druk **04**) lub nylon 12 mm | 4 | słupki ekranu ↔ 05 |
| Nóżki gumowe z gwintem M4, stopka Ø ≤ 12 (albo śruba M4×20 + kapturek gumowy) | 2 | tuleje odbojników **05** → czoło daszka nad otworem (ustawiane na stole) |
| Taśma piankowa 1 mm × 3–5 mm (EPDM/PE, jednostronna) | ~0.8 m | szyba ↔ rant **03** |
| Adapter HDMI kątowy 90° **w płaszczyźnie ekranu** (w dół/w górę/w bok — NIE do tyłu) lub zestaw HDMI FPC (taśma) | 1 | ekran |
| Kable USB-C kątowe 90° (cienkie) | 2–3 | dotyk/zasilanie ekranu, ładowanie panelu (wtyk wys. ≤ 8 mm) |
| Wkręt 3×10 + wkręt 3×4 (rama dzielona) + klej: cyjanoakryl w żelu albo epoksyd 5-min | 1 + 1 | **03A ↔ 03B**, **05A ↔ 05B ↔ 05C** i **01A ↔ … ↔ 01E** (złącza części) |

## Pliki

- `params.py` — wszystkie wymiary (komentarze PL, `# ZMIERZ` = do sprawdzenia),
- `parts.py` — numeracja części (`PART_NUMBERS`, `PARTS`, stałe nazw plików `WKLADKA` … `NOSNIK`)
  i funkcje budujące części (`build_insert`, `build_claw`, `build_frame`,
  `build_cover`, `build_spacer`, `build_carrier`, `build_all`, `print_pose`),
- `build.py` — eksport STL/STEP + złożenie + `LISTA_CZESCI.txt`, `preview.py` — podglądy PNG
  (z etykietami numerów części),
- `DRUK_KROK_PO_KROKU.md` — poradnik druku na Ender-3 dla początkujących (PETG, komplet docelowy),
- `out/gcode_petg/` — gotowe G-code PETG pod lustro 200 × 200 × 4 mm w lewym przednim rogu stołu;
  generuje je `slicer/gcode.sh`, granice i klipsy sprawdza `slicer/sprawdz_szklo.py`,
- `PRZYGOTOWANIE_UZYWANEGO_ENDER3.md` + `kalibracja/*.gcode` — używany Ender-3: przegląd,
  reset ustawień do fabrycznych, kalibracja podajnika (e-steps) i PID dyszy,
- `DRUK_PLA_PRZYMIARKA.md` — próbny komplet z PLA: profil Cury, kolejność i czasy, co sprawdzić
  w aucie, jak nanieść poprawki,
- `out/druk_ender3/` — **komplet STL do druku na Ender-3**, każdy wydruk ≤ ~5 h 20 min w PLA (wkładka
  01A–01E, połówki ramy 03A/03B + listwa 03C, pokrywa 05A–05C, nośnik po przekątnej) + STEP części dzielonych,
- `out/` — gotowe pliki `NN_*.stl/.step` (NN = numer części), `out/LISTA_CZESCI.txt`,
  `out/preview/` — podglądy (przód, przekroje, tył, izometrie,
  złożenie w kieszeni z makietą wg pomiarów, wkładka z łapaczami, przekrój łapaczy,
  przekrój przez gniazdo USB-C, nośnik 06: rozstrzelony, wsuwanie od przodu, przekroje przez
  śrubę M4 uchwytu i wkręt 3.0 od spodu, `17` wkładka od dołu z uszami i rozpórką, `18`
  przekrój poziomy przez łapacz, `19` wsuwanie Części 2 przed daszkiem, `20` pokrywa dzielona 05A–05C, `21` rama dzielona 03A + 03B, `22` wkładka dzielona 01A–01E); `out/preview/wymiary/` —
  rysunki wymiarowe części 01–06 (patrz „Rysunki z wymiarami”).

Pochylenie (`tilt_deg`) jest przygotowane jako parametr, ale na razie musi być 0 —
inna wartość zatrzyma generator z komunikatem (szyny wymagałyby przeliczenia).
