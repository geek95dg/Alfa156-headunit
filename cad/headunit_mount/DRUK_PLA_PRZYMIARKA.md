# Przymiarka z PLA: próbny komplet obudowy na Ender-3

Ten poradnik jest do **pierwszego, próbnego wydruku z PLA**: sprawdzasz, czy wszystko
pasuje w aucie (kieszeń, ramka, ekran, panel przycisków), zapisujesz, co trzeba poprawić,
i dopiero potem drukujesz komplet docelowy z PETG
([`DRUK_KROK_PO_KROKU.md`](DRUK_KROK_PO_KROKU.md)).

Podstawy (instalacja Cury, wybór drukarki, poziomowanie stołu kartką, zapis na kartę SD,
przerwanie wydruku, wtopki) są w poradniku PETG, rozdziały 5, 9, 10 i 11. Tutaj jest tylko
to, co dla PLA jest **inne**.

**W skrócie:** 14 plików z [`out/druk_ender3/`](out/druk_ender3/) w 12 wydrukach, filament
**PLA 1,75 mm**, ok. **600 g** i ok. **48 h** pracy drukarki, ale **najdłuższy pojedynczy
wydruk to ok. 5 h 20 min** (każdy zmieści się w jednym popołudniu albo jednej nocy).

> Czasy i gramy pochodzą z próbnego pocięcia tych plików w PrusaSlicerze z ustawieniami
> z rozdziału 2 (przyspieszenia fabryczne Ender-3). Cura pokaże własne liczby, zwykle
> podobne (±20 %). Wierz Curze.

---

## 1. PLA: co trzeba wiedzieć

| | PLA | PETG (docelowo) |
|---|---|---|
| Łatwość druku | **najłatwiejszy**, mało nitek, nie przykleja się za mocno | trudniejszy, ciągnie nitki |
| Dysza / stół | **200–210 °C / 60 °C** | 235–240 °C / 75–80 °C |
| Wentylator | **100 %** (od 3. warstwy) | 40 % |
| Mięknie od | **~55–60 °C** | ~75–80 °C |
| Wymiary | praktycznie takie same jak PETG (oba kurczą się bardzo mało) | |

**Najważniejsze: PLA w aucie tylko na próbę.** W słońcu deska rozdzielcza nagrzewa się
do 70–90 °C, a PLA mięknie już od ~55 °C: rama z ekranem może się wygiąć, a wkładka
„usiąść” w kieszeni. Przymierz, sprawdź, pojeździj chwilę, ale **nie zostawiaj komplet
z PLA w zaparkowanym aucie** w ciepły dzień. Docelowo te same pliki drukujesz z PETG.

PLA jest też **sztywniejszy i bardziej kruchy** niż PETG: przy dokręcaniu łapaczy 02,
rozpórki i wkrętów nie dociągaj „na siłę”, bo plastik pęknie zamiast się ugiąć. Żeberka
zgniatane na wkładce (wcisk 0,2 mm) w PLA dadzą większy opór niż w PETG; jeśli wkładka
nie wchodzi, zeszlifuj je papierem 120 (rozdział 6).

Wszystko, co dla PLA jest potrzebne, masz już z listy zakupów w poradniku PETG (rozdział
2). Dochodzi tylko szpula **PLA 1 kg** (zostanie ~400 g zapasu na poprawki).

---

## 2. Profil Cury „PLA przymiarka” (ustawiasz raz i zapisujesz)

1. W Curze wybierz drukarkę **Creality Ender-3** i materiał **Generic PLA**.
2. Panel ustawień druku → **Custom** → ☰ → **All**, wyszukuj pola po nazwie (lupa).
3. Ustaw:

| Ustawienie w Curze | Wartość | Dlaczego |
|---|---|---|
| `Layer Height` | **0.2** mm | Także rama: na przymiarkę nie potrzeba drobnych warstw. |
| `Initial Layer Height` | **0.28** mm | Lepsza przyczepność, wybacza mały błąd poziomowania. |
| `Wall Line Count` | **3** | Ścianki 1,2 mm wystarczą na próbę i skracają druk. Wymiary części się nie zmieniają. |
| `Top Layers` / `Bottom Layers` | **4** / **4** | |
| `Infill Density` | **15 %** (wydruk nr 1: **100 %**) | Łapacze 02 zawsze pełne (ramię pracuje na zginanie). |
| `Infill Pattern` | **Gyroid** | |
| `Printing Temperature` | **205 °C** | PLA: 200–210 °C (patrz etykieta szpuli). |
| `Printing Temperature Initial Layer` | **210 °C** | |
| `Build Plate Temperature` | **60 °C** | |
| `Build Plate Temperature Initial Layer` | **60 °C** | |
| `Print Speed` | **50** mm/s | |
| `Outer Wall Speed` | **40** mm/s | |
| `Initial Layer Speed` | **20** mm/s | |
| `Enable Retraction` | ✔, `Retraction Distance` **5** mm, `Retraction Speed` **45** mm/s | Bowden w Ender-3. Z Hop niepotrzebny (PLA nie ciągnie nitek jak PETG). |
| `Enable Print Cooling` | ✔, `Fan Speed` **100 %** | PLA lubi mocne chłodzenie: ostre krawędzie, ładne nawisy 45°. |
| `Initial Fan Speed` | **0 %**, `Regular Fan Speed at Layer` **3** | |
| `Generate Support` | **✘ wyłączone** | Części są zaprojektowane do druku bez podpór. |
| `Enable Bridge Settings` | ✔ | |
| `Build Plate Adhesion Type` | **Brim**, `Brim Width` wg tabeli w rozdziale 3 | |
| `Brim Only on Outside` | ✔ | |
| `Initial Layer Horizontal Expansion` | **−0.15** mm | Kompensacja „stopy słonia”: pióra, wpusty i jaskółcze ogony muszą pasować. |

4. Zapisz: **Profile → Create profile from current settings/overrides…** → `PLA przymiarka`.

**Stół (fabryczna mata magnetyczna):** przetrzyj IPA, **bez kleju**. PLA trzyma się maty
dobrze na 60 °C. Część zdejmuj po ostygnięciu stołu: zdejmij matę i lekko ją wygnij.
Poziomowanie kartką rób na ciepło (60 °C), tak jak w poradniku PETG (10.2).

---

## 3. Kolejność wydruków (każdy ≤ ~5 h 20 min)

Pliki z `out/druk_ender3/` są już ułożone i obrócone na stole. **Nie obracaj ich i nie
używaj „Lay flat”** (nośnik 06 ma leżeć po przekątnej).

| Nr | Plik z `out/druk_ender3/` | Szt. | `Brim Width` | `Infill` | Czas (ok.) | PLA (ok.) |
|---|---|---|---|---|---|---|
| **1** | `02L_lapacz_lewy`, `02P_lapacz_prawy`, `04_tulejka` | 1 + 1 + **4** | 3 mm | **100 %** | ~1 h | ~7 g |
| **2** | `01A_wkladka_czolo` | 1 | 5 mm | 15 % | ~4 h 30 min | ~51 g |
| **3** | `01B_wkladka_kolnierz` | 1 | 5 mm | 15 % | ~5 h | ~58 g |
| **4** | `01C_wkladka_tuleja_przod` | 1 | 5 mm | 15 % | **~5 h 20 min** | ~67 g |
| **5** | `01D_wkladka_lapacze` | 1 | 5 mm | 15 % | ~4 h 50 min | ~56 g |
| **6** | `01E_wkladka_tyl` | 1 | 5 mm | 15 % | ~3 h 15 min | ~41 g |
| | → **sklej wkładkę i przymierz w aucie** (rozdział 4 i 5) | | | | | |
| **7** | `05A_pokrywa_lewa` | 1 | 4 mm | 15 % | ~3 h 50 min | ~51 g |
| **8** | `05B_pokrywa_srodek` | 1 | 4 mm | 15 % | ~3 h 55 min | ~55 g |
| **9** | `05C_pokrywa_prawa` | 1 | 4 mm | 15 % | ~3 h 30 min | ~45 g |
| **10** | `03A_rama_lewa` | 1 | 8 mm | 15 % | ~4 h 55 min | ~65 g |
| **11** | `03B_rama_prawa` | 1 | 8 mm | 15 % | **~5 h 15 min** | ~70 g |
| **12** | `06_nosnik_paska` | 1 | 5 mm | 15 % | ~2 h 40 min | ~29 g |
| | **Razem** | | | | **~48 h** | **~600 g** |

Dlaczego wkładka najpierw: od niej zależy, czy cokolwiek pasuje w kieszeni. Jeśli trzeba
coś w niej zmienić, poprawiasz `params.py` **zanim** wydrukujesz pokrywę i ramę (zmiana
w kieszeni potrafi przesunąć też szyny na pokrywie).

Dlaczego tak krótko: wkładka 01 w całości to ~19 h w PLA (~29 h w PETG). Teraz jest pocięta
w poprzek na 5 niskich „plastrów” (21–32 mm wysokości na stole), rama na 2 połówki, a pokrywa
na 3 części. Podglądy: `out/preview/22_wkladka_dzielona.png`, `21_rama_dzielona.png`,
`20_pokrywa_dzielona.png`.

Części wkładki leżą na stole **stroną bliżej czoła w dół**; na górze każdej (oprócz 01E)
wystaje **pióro**: wąski (1,5 mm) pasek ścianki o wysokości 4 mm dookoła tulei. W spodzie
każdej (oprócz 01A) jest pasujący **wpust** ze skosem 45°. To normalne, że pióro wygląda
delikatnie. Nie zrywaj części ze stołu za pióro.

---

## 4. Sklejanie (PLA klei się bardzo dobrze)

Klej: **cyjanoakryl w żelu** (np. Loctite Super Glue Gel). Na przymiarkę wystarczy; PLA
z CA trzyma mocno. Najpierw **wszystko na sucho**, dopiero potem klej.

**Wkładka 01A → 01E** (podgląd `22_wkladka_dzielona.png`):
1. Na sucho: nasuń 01B na pióro 01A, 01C na pióro 01B i tak dalej. Pióro ma wejść we wpust
   z lekkim oporem i części mają się stykać **na całym obwodzie bez szczeliny**. Za ciasno:
   przeszlifuj pióro z zewnętrznej strony papierem 240 (najczęściej winna jest „stopa słonia”
   na spodzie wyższej części; zeskrob ją nożykiem z krawędzi wpustu).
2. Sprawdź, że **otwory się pokrywają**: śruba M4 łapacza przechodzi od czoła 01A przez
   01B i 01C do obudowy w 01D; kanały w górnych narożnikach tworzą prosty rowek przez
   wszystkie części.
3. Klej: kropelki co 2–3 cm na czole pióra i na pełnych powierzchniach styku (01A/01B to
   prawie pełny przekrój), złóż, dociśnij na **płaskim stole czołem 01A w dół** i sprawdź
   kątownikiem, że tuleja stoi prosto. Klej po kolei: 01A + 01B, potem + 01C, + 01D, + 01E.
4. Na przymiarkę możesz też skleić tylko kilkoma kroplami: łatwiej potem rozdzielić, jeśli
   jedną część trzeba będzie wydrukować ponownie.

**Pokrywa 05A + 05B + 05C:** na płaskim stole, wpusty „jaskółczy ogon” w płycie dociskaj
**prostopadle do płyty**. Najpierw na sucho (z lekkim oporem), potem CA.

**Rama 03A + 03B:** złącze jaskółczy ogon wsuwa się **pionowo** (u dołu w półce pod panelem
i u góry nad oknem). Na sucho, potem CA i wkręt **3×10 od dołu** (opcjonalnie 3×4 od góry).
Rama na przymiarkę nie musi być szlifowana ani malowana.

**Wtopki w PLA:** te same co w PETG, ale lutownica na **180–200 °C** (PLA topi się niżej;
za gorąco = wtopka „pływa” i wchodzi krzywo). Reszta jak w poradniku PETG (11.2).

---

## 5. Przymiarka w aucie: co sprawdzić i zapisać

Weź suwmiarkę i kartkę. Przy każdym punkcie zapisz **co nie pasuje i o ile (mm)**.
W kolumnie po prawej jest parametr z `params.py`, który to zmienia.

**Etap A: sama wkładka 01 (po wydruku nr 6, przed resztą)**

| Sprawdź | Dobrze, gdy… | Parametr |
|---|---|---|
| Wkładka wchodzi w kieszeń | wchodzi z oporem na żeberkach, bez luzu na boki i w pionie | `din_w`, `din_h`, `crush_rib_h`, `side_rib_h` |
| Kanały w górnych narożnikach | języczki ramki z wkrętami przejeżdżają nimi bez zaczepiania | `corner_tab_w`, `corner_tab_h` |
| Kołnierz z uszami | czoło przylega do ramki; otwory pilotowe w uszach są nad otworami wkrętów ramki (± 2 mm da się rozwiercić) | `ear_top_dx`, `ear_top_dz`, `ear_low_xs`, `ear_low_dz`, `ear_top_lug` |
| Łapacze 02 (wkręć śruby M4×65) | ramię wychodzi z tulei na zewnątrz i łapie za krawędź ścianki kieszeni, wkładka się dociąga | `side_edge_y`, `side_edge_t` |
| Rozpórka tylna | nakładka dosięga panelu na dole kieszeni | `panel_y` |
| Czoło wkładki pod daszkiem | czoło nie ociera o daszek ramki zegarów | `brow_protrusion` |

**Etap B: cała Część 2 (rama 03 + pokrywa 05 + nośnik 06, z ekranem i panelem)**

| Sprawdź | Dobrze, gdy… | Parametr |
|---|---|---|
| Szyba ekranu w ramie | wchodzi od tyłu, lekki luz, rant zakrywa czarną ramkę szyby | `glass_w`, `glass_h`, `glass_clr`, `lip_overlap` |
| Słupki ekranu w pokrywie | śruby M2.5 trafiają w fasolki, ekran dociśnięty do pianki | `standoff_*`, `standoff_tip` |
| Panel przycisków | panel z pokrętłem przechodzi przez otwór w ramie, nośnik 06 siedzi na półce | `bar_w`, `bar_h`, `bar_d`, `bracket_*` |
| Wtyk USB-C panelu | wtyk kątowy mieści się w kanale pod panelem | `usb_c_x`, `usb_c_mirror`, `usb_c_tol` |
| Wsuwanie z góry na szyny | Część 2 zjeżdża po szynach **przed daszkiem**, nie ociera, dół ramy siada na dnie kieszeni | `brow_protrusion`, `brow_clr` |
| Odbojniki | gumowe nóżki trafiają w czoło daszka | `bumper_z` |
| Kable | HDMI / USB-C ekranu mieszczą się we wnęce za szybą i przechodzą przez otwory | `cable_*`, `conn_window` |

Zrób zdjęcia miejsc, które nie pasują (z suwmiarką w kadrze, jeśli się da).

---

## 6. Naniesienie poprawek

1. **Drobne rzeczy popraw ręcznie na PLA** i sprawdź dalej: za ciasne otwory rozwierć,
   za ciasne żeberka zeszlifuj, zaczepiające krawędzie zeszlifuj. Zapisz, ile zebrałeś (mm),
   bo to jest poprawka do modelu.
2. **Wymiary zmieniasz w `params.py`** (jedno miejsce, reszta liczy się sama), potem
   `python build.py` (README → „Generowanie plików”). Najprościej: napisz mi listę z
   kartki (co, o ile) albo wrzuć zdjęcia, a ja zmienię parametry, przegeneruję pliki
   i sprawdzę testami, że nic się nie zderza.
3. **Drukuj ponownie tylko to, co się zmieniło.** Zwykle:

| Zmieniasz | Drukujesz ponownie |
|---|---|
| kieszeń, żeberka, kanały języczków (`din_*`, `*_rib_h`, `corner_tab_*`) | całą wkładkę 01A–01E |
| uszy kołnierza (`ear_*`) | 01A i 01B |
| łapacze (`side_edge_*`, `claw_*`) | 01A–01D i łapacze 02 |
| rozpórka (`panel_y`, `brace_*`) | 01E |
| ekran, słupki (`glass_*`, `standoff_*`) | rama 03, pokrywa 05, tulejki 04 |
| panel, USB-C (`bar_*`, `bracket_*`, `usb_c_*`) | rama 03, nośnik 06, pokrywa 05 (wycięcia na kabel) |
| daszek (`brow_*`) | prawie wszystko (zmienia głębokość ramy i położenie szyn) |
| odbojniki (`bumper_z`) | pokrywa 05 |

Pliki STL **nie zmieniają nazw** po przegenerowaniu, więc w Curze po prostu otwierasz
nowy plik o tej samej nazwie. Jeśli PLA pasuje bez poprawek, komplet PETG drukujesz z tych
samych plików wg [`DRUK_KROK_PO_KROKU.md`](DRUK_KROK_PO_KROKU.md).

---

## 7. Typowe problemy z PLA

| Objaw | Przyczyna | Co zrobić |
|---|---|---|
| Rogi odstają od stołu (warping) przy ramie 03 | za zimny stół, przeciąg | stół 65 °C, brim 8 mm, osłoń drukarkę od przeciągu (karton), nie otwieraj okna |
| Pióro na wkładce wyszło postrzępione | za szybko / za gorąco przy cienkiej ściance | `Outer Wall Speed` 30 mm/s, 200 °C |
| Pióro nie wchodzi we wpust | „stopa słonia” na spodzie części | `Initial Layer Horizontal Expansion` −0.2; zeskrob krawędź wpustu nożykiem |
| Nawisy 45° zwisają | za słabe chłodzenie | wentylator 100 %, sprawdź, czy kręci się wentylator części (ten z przodu głowicy) |
| Dysza „zahacza” o wydruk, stuki | PLA podwija krawędzie na nawisach | włącz `Z Hop When Retracted` 0.2 mm |
| Wkręt/wtopka rozsadza część | PLA kruchy | otwór rozwierć o 0,1–0,2 mm, wtopkę wtapiaj wolniej, wkręty dokręcaj z wyczuciem |
