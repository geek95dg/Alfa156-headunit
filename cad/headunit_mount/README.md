# Obudowa 3D: ekran 10.1" + panel przycisków w kieszeni 1DIN (Alfa 156)

Parametryczny model (Python + build123d) uchwytu ekranu **MPI1010 10.1" 1540×720**
i **panelu 6 przycisków z pokrętłem Ø40**, wsuwanego w pustą kieszeń radia 1DIN.
Wszystkie wymiary są w jednym pliku: [`params.py`](params.py). Po zmianie wystarczy
`python build.py` i masz nowe STL/STEP/podglądy.

![przód](out/preview/02_przod_z_ekranem.png)

## Z czego się składa

| Plik (`out/`) | Część | Szt. | Co to jest |
|---|---|---|---|
| `czesc1_wkladka_din` | **Część 1** | 1 | Tuleja w kieszeni DIN (żeberka zgniatane, 2 kliny rozporowe, otwory na wkręty w bokach) + czoło wystające przed ramkę dekoracyjną z **gniazdami szyn T** (otwarte od góry), **przelotem kabli** i **zderzakami głębokości** opartymi o ramkę dekoracyjną |
| `czesc1a_klin_prawy` / `_lewy` | Część 1a | 1+1 | Kliny rozporowe — wjeżdżają po rampie w oknie ściany bocznej, ściągane śrubą M4 od czoła wkładki |
| `czesc2_rama` | **Część 2** | 1 | Rama: rant nad czarną ramką szyby, kieszeń szyby, pasek z otworem na panel, wycięcie Ø42 na pokrętło, półka pod panelem z kanałem na wtyk USB-C (otwartym do przodu), górna ścianka wysunięta do tyłu nad pokrywę (3 wkręty M3) |
| `czesc2b_pokrywa` | Część 2b | 1 | Tył ramy (wkładany w ramę): **szyny T**, fasolki M2.5 na słupki ekranu, 2 okna na tuleje nośnika panelu, otwór kablowy, okna na kable USB-C, żebra, tuleje odbojników, pogrubiony górny pas z 3 wtopkami M3 |
| `czesc2c_tulejka` | Część 2c | 4 | Tulejka dystansowa M2.5 (słupek ekranu ↔ pokrywa), dł. `spacer_len` = **11.85 mm** |
| `czesc2d_nosnik_panelu` | **Część 2d** | 1 | **Nośnik panelu przycisków**: płyta 251 × 24 × 5 mm za uchwytem 175, 2 tuleje Ø13 z gniazdami nakrętek M4 (rozstaw 80), stopki z 2 otworami Ø2.5 pod wkręty 3.0×16 do tworzyw od spodu (bez wtopek), wycięcie na kabel odbiornika. Uchwyt przykręcasz do nośnika **poza ramą**, panel nasuwasz **z góry**, całość wsuwasz w ramę **od przodu** i przykręcasz **od spodu** |
| `opcja_rama_dzielona/` | (opcja) | 1+1 | Rama w dwóch połówkach (jaskółczy ogon), gdy pełna rama nie zmieści się z brimem |
| `zlozenie.step` | — | — | Wszystko w pozycji złożenia + makiety ekranu, panelu i uchwytu 175 (do sprawdzania w Fusion) |

**Dlaczego pokrywa jest osobno?** Szybę trzeba włożyć od tyłu, a szyny muszą być
na tyle ramy. Rama to „wanienka” otwarta od tyłu; pokrywa zamyka ją, nosi szyny i
trzyma ekran za jego 4 słupki. Pokrywę wsuwa się od tyłu: górna krawędź wchodzi w rowek
w górnej ściance ramy, a pogrubiony górny pas pokrywy pod **półkę wysuniętą do tyłu** z
górnej ścianki ramy. Pokrywa jest przykręcona **z obu stron**: na dole 2× M3 od tyłu w
półkę pod panelem, na górze 3× M3 **pionowo z góry** przez półkę ramy we wtopki w pasie
pokrywy. Rowek sam w sobie trzyma tylko w jedną stronę — to wkręty górne nie pozwalają
ramie odchylić się od pokrywy (środek ciężkości ramy jest przed pokrywą).

Główne wymiary (domyślne parametry):

- rama **265.94 × 174.03 mm**, głębokość 33.5 mm (+9 mm półki górnej do tyłu); front ramy
  55 mm przed licem kieszeni (5 mm więcej niż wcześniej — to grubość nośnika panelu),
- dół całego zestawu = dno kieszeni (z = 0), ekran idzie w górę i zasłania 3 zegary,
- widoczna ramka wokół okna 5.4 mm (ścianka 2.5 + luz 0.4 + rant 2.5), pochylenie 0°,
- wnęka za szybą 26.2 mm (od lica szyby do pokrywy; płytka z HDMI ma 16.61–16.93),
- tuleja 181 × 52 mm, 100 mm w głąb kieszeni; czoło wkładki wystaje 21 mm przed lico,
  zderzaki głębokości (4 mm poza obrys tulei) opierają się o czoło ramki dekoracyjnej.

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
| `bracket_dz` | 0.0 | Gdzie są otwory uchwytu w pionie, gdy panel jest nasunięty na uchwyt **do oporu**: od środka wysokości panelu (24 mm) do osi otworów, + w górę. Złóż panel z uchwytem na stole i zmierz od spodu panelu do osi otworów, odejmij 12. Od tego zależy, czy spód panelu wypadnie równo ze spodem nośnika (na półce ramy) |
| `bracket_engage` | 18.0 | O ile trzeba podnieść panel, żeby zszedł z uchwytu (długość gniazd T). Tylko do podglądu/testu — nad nośnikiem poza ramą miejsce jest nieograniczone |
| `bracket_screw_head_h` | 2.2 | Wysokość łba śruby M4 uchwytu ponad przodem uchwytu (ISO 7380 M4 = 2.2; łeb stożkowy w fazowanym otworze = 0) |
| `bar_head_room` | 2.5 | Głębokość kanału gniazda T w tylnej ściance panelu, w którym chowają się łby śrub uchwytu. Zmierz suwmiarką (głębokościomierzem) przy otworze; musi być ≥ `bracket_screw_head_h`, inaczej generator się zatrzyma |
| `usb_c_x` | 27.5 | Położenie gniazda USB-C w spodzie panelu: od **środka panelu** (środek pokrętła) do osi gniazda; **+ w prawo** patrząc na front panelu. **Zmierzone: 27,5 mm**, ale nie wiadomo, po której stronie pokrętła — dlatego domyślnie `usb_c_mirror=True`. Gdy gniazdo jest daleko od środka, generator sam dodaje kanał boczny do przelotu i w razie potrzeby przesuwa wkręty M3 pokrywy (albo zatrzyma się z komunikatem) |
| `usb_c_mirror` | True | Strona nieznana → wycinane są **dwa lustrzane gniazda** (x = +27,5 i −27,5). Gdy sprawdzisz stronę: ustaw `False` i znak `usb_c_x` (**+ = prawo patrząc z przodu**, − = lewo) |
| `usb_c_tol` | 8.0 | Luz wycięcia na boki **±8 mm** (wycięcie 12 + 2×8 = 28 mm). Po ustaleniu strony i sprawdzeniu położenia zmniejsz do **~2** (wycięcie 16 mm) |
| `usb_c_y` | 10.0 | Od frontu panelu do osi gniazda USB-C (w głąb) |
| `usb_plug_h` | 8.0 | Wysokość korpusu Twojego kątowego wtyku USB-C pod spodem panelu (od spodu panelu do najniższego punktu wtyku) |
| `stop_tab_ext` | 4.0 | O ile ramka dekoracyjna **zachodzi** na otwór kieszeni (od krawędzi otworu w ramce do ścianki kieszeni, góra i boki). Zderzaki wkładki muszą wystawać dalej niż ta różnica, żeby oprzeć się o ramkę. Jeśli otwór ramki jest dużo większy niż kieszeń — zwiększ |

Wartości z rysunku producenta (szyba 260.14 × 130.13, obszar aktywny 232.848 × 108.864,
płytka 160 × 72) nie wymagają mierzenia, ale warto potwierdzić szybę suwmiarką.
Uchwyt panelu: rozstaw otworów 80.0 i Ø5.0 — zmierzone.

## Najważniejsze decyzje konstrukcyjne

- **Wsuwanie z góry na szyny T.** Szyny są na pokrywie, gniazda w czole wkładki. Czoło
  wkładki wystaje `nose_len` = 14 mm **przed ramkę dekoracyjną**, bo szyny schodzą z góry
  i nie mogą przejść przez listwę. Gniazda mają fazy 45° (drukują się bez podpór).
  Szyny opierają się na dnie gniazd → dół ramy ląduje dokładnie na z = 0.
- **Blokada:** 2× śruba M4×16 od **dołu** wkładki (łeb schowany w pogłębieniu) wkręcana
  we wtopkę M4 w dolnym końcu szyny (otwór 10 mm głęboki na wtopkę 8.1 mm — śruba nie
  dobija do dna). Rama nie podskoczy na dziurach.
- **Głębokość wkładki** wyznaczają **zderzaki** na czole (2 u góry, 2 z boków) oparte o
  czoło ramki dekoracyjnej — wkładkę wpychasz do oporu, nie trzeba nic mierzyć. Dzięki
  temu szyny zawsze schodzą z góry 2 mm przed ramką dekoracyjną.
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
  pokrywie i tulejki 11.85 mm do swoich słupków — to dociska szybę do pianki.
- **Panel przycisków na nośniku (Część 2d).** Panel nasuwa się na przykręcony uchwyt 175
  **z góry** (gniazda T w tylnej ściance otwarte od dołu). W ramie nad panelem nie ma na to
  miejsca (zaraz nad nim jest półka szyby), a od tyłu panel z pokrętłem Ø40 nie przejdzie —
  dlatego uchwyt nie jest już przykręcany do pokrywy, tylko do osobnego **nośnika**:
  przykręcasz uchwyt do nośnika na stole (2× M4×12 od przodu uchwytu, nakrętki w tulejach od
  tyłu nośnika — **łeb niski**, patrz niżej),
  nasuwasz panel z góry, wpinasz USB-C i wsuwasz całość **od przodu** przez otwór panelu.
  Nośnik leży na półce ramy (z = 12, tak jak panel), tyłem opiera się o pokrywę (to jest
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
- **Pokrętło Ø40** jest większe niż pasek 24 mm: wycięcie Ø42 + stożkowe podcięcie na
  palce. Pokrętło wystaje 16 mm przed ramę, więc jest za co chwycić.
- **Kable:**
  - **HDMI — tylko wewnątrz ramy:** adapter kątowy 90° **w płaszczyźnie ekranu** (HDMI
    „w dół” / „w górę” / „w lewo-prawo”, nie „do tyłu”) albo **zestaw HDMI na taśmie FPC**
    (polecane: cienka taśma, gniazdo-adapter przy płytce). Kabel idzie we wnęce w dół do
    otworu kablowego w środku pokrywy, który leży naprzeciw przelotu wkładki.
    Wtyk HDMI skierowany do tyłu **się nie zmieści**: za pokrywą do ramki dekoracyjnej jest
    tylko ~14 mm, a wtyk HDMI z kablem potrzebuje 35–45 mm i kabel nie zegnie się o 90° na
    kilkunastu milimetrach.
  - **USB-C ekranu (dotyk, zasilanie):** najlepiej też wewnątrz (kable kątowe w płaszczyźnie
    ekranu). Wyjątkowo cienki kabel USB-C z wtykiem kątowym **do tyłu** może wyjść przez okna
    w pokrywie (prawa strona patrząc z przodu), biec za pokrywą w pasie ~7 mm nad żebrami
    i wejść do przelotu **od góry** (czoło wkładki ma tam dwa wycięcia). Uważaj na promień
    gięcia kabla.
  Proste wtyki się **nie zmieszczą**: od krawędzi płytki do krawędzi szyby jest 34.7 mm.
- **USB-C ładowania panelu:** gniazdo jest **27,5 mm od środka paska**, ale nie wiadomo, po
  której stronie pokrętła. Dlatego w półce pod panelem są **dwa lustrzane kanały** (x od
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

## Druk — Anycubic 4Max Pro, Cura, ASA (lub ABS)

**Najpierw ustaw drukarkę w Curze.** Wbudowany profil „Anycubic 4Max” ma stół 220 × 220 —
rama i pokrywa się w nim nie zmieszczą (Cura pokaże je na szaro). Zrób tak:
`Preferencje → Drukarki → (Twoja drukarka) → Ustawienia maszyny`: **Szerokość (X) 270**,
**Głębokość (Y) 205**, **Wysokość (Z) 205**, kształt prostokątny, „Początek w środku” —
**wyłączone** (jeśli Twój firmware nie ma inaczej), podgrzewany stół — tak. Pliki STL mają
dłuższy bok wzdłuż X, więc oś X musi być tą 270 mm (nie obracaj części o 90°).

Wspólne: dysza 0.4, warstwa 0.2 mm, **6 obrysów (2.4 mm)**, 5 warstw góra/dół, wypełnienie
30% gyroid, dysza 245–255 °C, stół 100–110 °C, **obudowa zamknięta**, wentylator 0–15%,
klej/taśma na stół wg Twojej praktyki. Przed drukiem dużych części **nagrzej komorę**:
stół 105–110 °C przez ~10 min z zamkniętymi drzwiczkami. Podpory: **wyłączone** dla
wszystkich części (nawisy ≤ 45° albo krótkie mostki); włącz w Curze „Włącz ustawienia
mostków” (Enable Bridge Settings).

| Część | Ułożenie (STL już tak ustawiony) | Brim | Uwagi |
|---|---|---|---|
| **Rama z ASA — domyślnie: `opcja_rama_dzielona/`** (2 połówki 199 + 73 mm) | licem w dół | **8 mm** | ASA na pierścieniu 266 mm z brimem 2 mm prawie na pewno odklei się w rogach — dlatego przy ASA drukuj ramę dzieloną |
| Rama w całości (`czesc2_rama`) — tylko ABS albo bardzo dobrze nagrzana komora | licem w dół (gładki front) | max **1.2 mm** (3 linie; rama ma 265.94 mm na 270 mm stołu, a Cura dolicza do brimu jeszcze odstęp omijania ~0.6 mm — przy brimie 2 mm część zrobi się szara; albo zmniejsz „Odległość omijania podczas ruchu”) | „mouse ears” się **nie zmieszczą** w osi X (wystają poza stół); Cura nie ma ich wbudowanych (wtyczka Tab+ z Marketplace) — jeśli już, to tylko na rogach od strony Y |
| Pokrywa | stroną wewnętrzną w dół (szyny i żebra do góry) | **4 mm** (zapas 4.78 mm na stronę) | szyny mają fazy 45° — bez podpór |
| Wkładka DIN | czołem w dół (tuleja pionowo, 121 mm) | 5 mm | okna klinów to mostki 28 mm, końce gniazd szyn mostki 15 mm, wycięcia kablowe na górze mostki 30 mm — OK; zderzaki mają skos 45° |
| Kliny ×2 | profilem w dół | 3 mm | gniazdo nakrętki to mostek 3.6 mm |
| Tulejki ×4 | pionowo | — | albo kupne dystanse nylonowe 12 mm |
| Nośnik panelu | **stojąco**, spodem (otwory pod wkręty) na stole — 251 × 11.4 mm, wys. 24 | 5 mm | tuleje M4 Ø13 wystają poziomo 3.7 mm (krótki nawis łukowy, OK), gniazda nakrętek mają płaską górę (mostek ~4 mm) |

**Rama dzielona** (`--split` albo gotowe pliki w `out/opcja_rama_dzielona/`): cięcie przy
x = +60 mm (z dala od pokrętła i USB-C; jeśli zmierzone gniazdo USB-C wypadnie przy
cięciu, generator każe zmienić `split_x`). Połówki łączą się **jaskółczym ogonem wsuwanym
pionowo** w półce dolnej i w całej grubości górnej ścianki (4 mm); połącz je klejem do
ASA/ABS (ASA rozpuszczony w acetonie albo cyjanoakryl) i wkręć wkręt **3×10 od dołu**
(otwór Ø2.5 × 11 mm) oraz opcjonalnie **3×4 od góry** (otwór 3.5 mm — dłuższy wszedłby
we wnękę ekranu). Pokrywa jest w jednym kawałku i dodatkowo usztywnia złącze.

**Wtopki (heat-set inserts)** — lutownicą ~230 °C, wciskać prosto:

| Gdzie | Wtopka | Otwór w modelu |
|---|---|---|
| Szyny (dół), 2 szt. | M4 × 8.1, Ø zewn. ~5.6–6.0 | Ø5.6 × 10 |
| Tuleje odbojników, 2 szt. | M4 × 8.1 | Ø5.6 × 9 |
| Półka ramy (tył), 2 szt. | M3 × 5.7, Ø zewn. ~4.5 | Ø4.0 × 6.7 |
| Górny pas pokrywy, 3 szt. | M3 × 5.7 | Ø4.0 × 6.7 |

Wtopki wtapiaj **przed** pierwszą przymiarką szyn w gniazda: jeśli wtopka wypchnie
ściankę szyny, szyna zatnie się w gnieździe (luz 0.3 mm) — wtedy zeszlifuj/rozwierć.

Jeśli masz inne wtopki — zmień `lock_insert_d`, `insert_m3_d` w `params.py`.

## Czy to się da wydrukować?

Tak — **każda część to osobna bryła do druku bez podpór**, a pliki `out/*.stl` są już
ustawione na stół. Wszystko mieści się na **4Max Pro (270 × 205 × 205)** razem z podanym
brimem (sprawdzają to testy `test_parts_fit_printer_bed_in_print_pose`,
`test_split_frame_halves_fit_with_real_brim`, `test_carrier_single_solid_fits_bed`):

| Plik | Szt. | Ułożenie na stole | Obrys na stole X × Y, wysokość | Brim | Mieści się? |
|---|---|---|---|---|---|
| `czesc1_wkladka_din` | 1 | czołem w dół | 189 × 56, wys. 121 | 5 mm | tak |
| `czesc1a_klin_prawy` / `_lewy` | 1 + 1 | profilem w dół | 12.8 × 26, wys. 27.4 | 3 mm | tak |
| `czesc2_rama` (w całości) | 1 | licem w dół | 265.9 × 174, wys. 42.5 | max 1.2 mm | tak, na styk (ABS; brim + odstęp omijania w Curze ≤ 2 mm) |
| **albo** `opcja_rama_dzielona/` lewa + prawa | 1 + 1 | licem w dół | 199 × 174 i 73 × 174, wys. 42.5 | 8 mm | tak (zalecane przy ASA) |
| `czesc2b_pokrywa` | 1 | stroną wewnętrzną w dół | 260.4 × 168.6, wys. 16.5 | 4 mm | tak |
| `czesc2c_tulejka` | 4 | pionowo | Ø6, wys. 11.85 | — | tak (lub kupne 12 mm) |
| `czesc2d_nosnik_panelu` | 1 | stojąco, spodem na stole | 251 × 11.4, wys. 24 | 5 mm | tak |

Rama i pokrywa muszą leżeć **dłuższym bokiem wzdłuż X** (270 mm). Pełna rama z brimem
1.2 mm (+ ~0.6 mm odstępu omijania w Curze) zostawia ~0 mm zapasu — dlatego przy ASA drukuj **ramę dzieloną** (dwie połówki na
jaskółczy ogon, klej + wkręt), opis wyżej w sekcji „Druk”. Pozostałe części mieszczą się z dużym zapasem
(kliny, tulejki i nośnik można drukować razem na jednym stole).

## Montaż w aucie

Część 2 (rama + ekran + pokrywa) składasz **przy desce, z kablami już przeciągniętymi
przez wkładkę i podłączonymi** — po zamknięciu pokrywy do wtyków ekranu nie ma dostępu.

1. Wtopki: 2× M4 w dole szyn, 2× M4 w tulejach odbojników, 3× M3 w górnym pasie pokrywy,
   2× M3 w półce ramy (nośnik panelu nie ma wtopek).
2. Kliny: nakrętka M4 w gniazdo klina (od zewnętrznej strony), klin w okno, śruba M4×70
   od czoła wkładki przez rampę w nakrętkę — 2–3 obroty, klin ma być cofnięty.
3. Wsuń wkładkę w kieszeń **do oporu** — zderzaki na czole oprą się o ramkę dekoracyjną
   (dół na dnie kieszeni). Przeciągnij kable (HDMI lub taśma FPC, USB dotyk, zasilanie
   ekranu, USB-C ładowania panelu) przez przelot wkładki na zewnątrz. Dokręcaj śruby klinów
   na zmianę, aż wkładka siedzi sztywno — nie przesadzaj (ASA pęknie szybciej niż blacha).
4. Ekran: pianka 1 mm (pasek ~3 mm) na wewnętrzny rant ramy, szyba od tyłu do kieszeni.
5. Na płytce ekranu: adapter HDMI kątowy (w płaszczyźnie ekranu) albo taśma FPC, kable
   USB-C kątowe. Podłącz kable wychodzące z wkładki.
6. Przełóż kable ekranu przez **otwór kablowy w środku pokrywy**, a kabel USB-C panelu
   przez **wycięcie w dole pokrywy po stronie gniazda** i dalej kanałem pod panelem tak,
   żeby wtyk wystawał z przodu przez wycięcie pod otworem panelu.
7. Pokrywa: wsuń od tyłu — górna krawędź w rowek ramy, pogrubiony pas pod półkę ramy.
   Przykręć 3× M3×8 **z góry** przez półkę ramy we wtopki pokrywy i 2× M3×10 od tyłu w
   półkę pod panelem.
8. Ekran do pokrywy: 4× M2.5 przez fasolki i tulejki 11.85 mm w słupki — **M2.5×20**
   (pokrywa 4 + tulejka 11.85 → ~4 mm gwintu w słupku; sprawdź głębokość gwintu słupka).
9. Część 2 na szyny od góry, zjedź do oporu (kable luzem wchodzą w przelot), od dołu
   2× M4×16 (blokada).
10. **Panel na nośniku — na stole, poza ramą:**
    a) uchwyt 175 przyłóż do przodu nośnika (Część 2d) i przykręć 2× M4×12 z **niskim łbem**
       (ISO 7380 albo śruby od uchwytu; nakrętki M4 w sześciokątnych gniazdach z tyłu tulei
       nośnika) — łby muszą wejść w kanał gniazda T panelu,
    b) panel nasuń na uchwyt **z góry** (gniazda T otwarte od dołu) do oporu,
    c) wepnij kątowy wtyk USB-C w gniazdo w spodzie panelu (korpus do tyłu), kabel odbiornika
       panelu poprowadź nad uchwytem do wycięcia w górnej krawędzi nośnika.
11. **Wsuń nośnik z panelem od przodu** przez otwór panelu w ramie (pokrętło zostaje z
    przodu): wtyk USB-C przejeżdża wycięciem w półce, kable wpuść w przelot. Dopchnij, aż
    nośnik oprze się o pokrywę (tuleje wejdą w okna pokrywy). Od spodu ramy wkręć
    **2× wkręt 3.0×16 do tworzyw** w otwory stopek nośnika (łby chowają się w
    pogłębieniach; dokręcaj z wyczuciem — gwint jest w ASA).
    Demontaż odwrotnie: 2× wkręty od spodu → nośnik z panelem do przodu → panel do góry.
12. Wykręć gumowe nóżki tak, żeby oparły się o osłonę zegarów bez naprężania ramy.

## Lista zakupów (śruby i drobnica)

| Co | Ilość | Do czego |
|---|---|---|
| Śruba M4×70 imbus (DIN 912) + nakrętka M4 | 2 + 2 | kliny |
| Śruba M4×16 imbus | 2 | blokada szyn (od dołu) |
| Śruba M4×12 **łeb grzybkowy ISO 7380** (łeb ≤ 2.2 mm; albo śruby dołączone do uchwytu) + nakrętka M4 | 2 + 2 | uchwyt panelu 175 mm → nośnik (nakrętki w tulejach nośnika; łby w gnieździe T panelu) |
| Wkręt do tworzyw 3.0×16 (PT/Delta, łeb walcowy/soczewkowy Ø ≤ 6) | 2 | nośnik panelu, od spodu ramy |
| Śruba M3×10 (łeb cylindryczny/grzybkowy) | 2 | pokrywa → półka ramy (dół) |
| Śruba M3×8 (łeb grzybkowy, czarna) | 3 | półka górna ramy → pokrywa (z góry) |
| Śruba M2.5×20 | 4 | ekran → pokrywa |
| Wtopki M4 × 8.1 | 4 | szyny, odbojniki |
| Wtopki M3 × 5.7 | 5 | półka ramy (2), górny pas pokrywy (3) |
| Tulejka dystansowa M2.5, 11.85 mm (druk) lub nylon 12 mm | 4 | słupki ekranu |
| Nóżki gumowe regulowane z gwintem M4 (albo śruba M4×30 + kapturek gumowy) | 2 | podparcie o zegary |
| Taśma piankowa 1 mm × 3–5 mm (EPDM/PE, jednostronna) | ~0.8 m | szyba ↔ rant |
| Adapter HDMI kątowy 90° **w płaszczyźnie ekranu** (w dół/w górę/w bok — NIE do tyłu) lub zestaw HDMI FPC (taśma) | 1 | ekran |
| Kable USB-C kątowe 90° (cienkie) | 2–3 | dotyk/zasilanie ekranu, ładowanie panelu (wtyk wys. ≤ 8 mm) |
| Wkręty do blachy 4.2×13 (opcja, po nawierceniu kieszeni) | 4 | boki tulei |
| Wkręt 3×10 + wkręt 3×4 (tylko rama dzielona) + klej do ASA | 1 + 1 | złącze połówek |

## Pliki

- `params.py` — wszystkie wymiary (komentarze PL, `# ZMIERZ` = do sprawdzenia),
- `parts.py` — funkcje budujące części (`build_insert`, `build_wedge`, `build_frame`,
  `build_cover`, `build_spacer`, `build_carrier`, `build_all`, `print_pose`),
- `build.py` — eksport STL/STEP + złożenie, `preview.py` — podglądy PNG,
- `out/` — gotowe pliki, `out/preview/` — podglądy (przód, przekroje, tył, izometrie,
  złożenie w kieszeni, kliny, przekrój przez gniazdo USB-C, nośnik panelu: rozstrzelony,
  wsuwanie od przodu, przekroje przez śrubę M4 uchwytu i wkręt M3 od spodu).

Pochylenie (`tilt_deg`) jest przygotowane jako parametr, ale na razie musi być 0 —
inna wartość zatrzyma generator z komunikatem (szyny wymagałyby przeliczenia).
