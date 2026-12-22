"""Parametry obudowy ekranu 10.1" + panelu przycisków do kieszeni 1DIN (Alfa 156).

WSZYSTKIE wymiary w milimetrach. Jedno miejsce do zmian — reszta (parts.py,
build.py, testy) liczy się z tego pliku.

Wartości oznaczone ``# ZMIERZ`` to założenia / wartości z rysunku, które
trzeba sprawdzić suwmiarką (lista z opisem jak mierzyć: README.md, sekcja
„Lista pomiarów”). Po zmianie wystarczy uruchomić ``python build.py``.

UKŁAD WSPÓŁRZĘDNYCH ZŁOŻENIA (patrząc na deskę rozdzielczą z fotela):
  X — w prawo, 0 = środek kieszeni DIN / środek ramy,
  Y — w głąb deski (do przodu auta), 0 = lico kieszeni DIN; rama jest
      więc na ujemnym Y (bliżej kierowcy),
  Z — w górę, 0 = dno kieszeni DIN = dolna krawędź całego zestawu.
"""

from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Params:
    # ------------------------------------------------------------------
    # Drukarka (docelowo Creality Ender-3: 220 x 220 x 250) i ogólne luzy.
    # Pełna rama 03 (266 mm) i pokrywa 05 (260 mm) się na nim nie mieszczą —
    # do druku idą połówki 03A/03B i 05A/05B (out/druk_ender3/, build.py).
    # Dla większej drukarki (np. 4Max Pro 270 x 205) nadpisz bed_*.
    # ------------------------------------------------------------------
    bed_x: float = 220.0            # stół X
    bed_y: float = 220.0            # stół Y
    bed_z: float = 250.0            # wysokość robocza
    brim_margin: float = 2.0        # min. zapas z każdej strony: brim + odstęp omijania Cury (~0.6)
    fit: float = 0.3                # luz pasowań ruchomych (szyny)
    wall: float = 2.4               # minimalna ścianka (6 obrysów dyszą 0.4)
    first_layer_chamfer: float = 0.6  # fazka krawędzi leżących na stole

    # ------------------------------------------------------------------
    # Kieszeń radia w Alfie 156 (ZMIERZONE przez właściciela, zdjęcia w README)
    # ------------------------------------------------------------------
    din_w: float = 181.5            # szerokość otworu kieszeni (zmierzone)
    din_h: float = 55.0             # wysokość otworu kieszeni (zmierzone)
    din_depth: float = 80.0         # ZMIERZ głębokość do panelu na dole kieszeni (80-85; patrz panel_y)
    # Ramka dekoracyjna: GÓRNY daszek nad kieszenią (z > din_h) wystaje do przodu przed
    # lico otworu. Wszystko z Części 2 (rama, pokrywa, szyny, odbojniki) nad z = din_h
    # musi stać przed nim z zapasem brow_clr — Część 2 zjeżdża po szynach W DÓŁ przed daszkiem.
    brow_protrusion: float = 20.0   # o ile daszek wystaje przed lico otworu (zmierzone)
    brow_clr: float = 2.0           # zapas od daszka (Część 2 przy wsuwaniu z góry)
    # Ścianki boczne kieszeni są tylko na pierwszych side_edge_y mm głębokości, potem KRAWĘDŹ
    # i za nią wolne miejsce, coraz szersze. Za tę krawędź łapią łapacze 02L/02P.
    side_edge_y: float = 35.0       # ZMIERZ głębokość krawędzi ścianki bocznej (od lica otworu)
    side_edge_t: float = 3.0        # ZMIERZ grubość ścianki bocznej przy krawędzi (w bok)
    panel_y: float = 82.0           # ZMIERZ panel na dole kieszeni, o który opiera się rozpórka (80-85)
    panel_h: float = 20.0           # wysokość panelu nad dnem (tylko makieta)
    sleeve_clr_side: float = 0.25   # luz tulei na bok (z każdej strony) -> tuleja 181.0
    sleeve_clr_top: float = 1.0     # luz tulei od góry (dół leży na dnie kieszeni) -> 54.0
    # Wkręty ramki dekoracyjnej (istniejące punkty, zdjęcia). Pozycje SZACOWANE: w kołnierzu
    # są pełne „uszy” z małym otworem pilotowym — rozwierć na miejscu (README).
    ear_top_dx: float = 1.75        # ZMIERZ górne narożniki: oś wkrętu od krawędzi bocznej otworu do środka (1.5-2)
    ear_top_dz: float = 6.75        # ZMIERZ górne narożniki: oś wkrętu pod górną krawędzią otworu (6.5-7)
    # Pod otworem: wkręt Torx (lewy) i pusty otwór (prawy), x od środka otworu (- = lewo z przodu).
    # Pomiar właściciela 2026-12-20 (skala suwmiarki, dokładność ~±1 mm): oś lewego wkrętu
    # 46.7 mm od lewej krawędzi otworu, oś prawego otworu 45.3 mm od prawej krawędzi
    # -> x = -(din_w/2 - 46.7) i +(din_w/2 - 45.3).
    ear_low_xs: tuple = (-44.0, 45.5)
    ear_low_dz: float = 5.0         # ZMIERZ pod otworem: oś wkrętów pod dolną krawędzią otworu
    # języczki ramki z wkrętami w górnych narożnikach (wchodzą w otwór) -> kanały w tulei
    corner_tab_w: float = 8.0       # ZMIERZ szerokość języczka od krawędzi bocznej do środka
    corner_tab_h: float = 12.0      # ZMIERZ wysokość języczka od górnej krawędzi w dół
    corner_tab_t: float = 3.0       # ZMIERZ grubość języczka (w głąb) — tylko makieta
    corner_tab_clr: float = 1.0     # luz kanału na języczek + łeb/koniec wkrętu

    # ------------------------------------------------------------------
    # Ekran MPI1010 10.1" 1540x720 (wartości z rysunku producenta)
    # ------------------------------------------------------------------
    glass_w: float = 260.14         # szyba (cover glass) szer.
    glass_h: float = 130.13         # szyba wys.
    glass_t: float = 1.24           # grubość szyby
    aa_w: float = 232.848           # obszar aktywny (wyśrodkowany)
    aa_h: float = 108.864
    module_t: float = 16.93         # grubość modułu max (z płytką)
    plate_w: float = 246.6          # tylna blacha
    plate_h: float = 124.8
    glass_to_plate: float = 5.85    # od lica szyby do tylnej blachy
    standoff_tip: float = 14.35     # ZMIERZ od lica szyby do końca słupków M2.5
    # słupki M2.5 w widoku Z TYŁU (x od lewej krawędzi szyby, y od góry):
    standoff_up_x: float = 22.07    # ZMIERZ (rozstaw 216.01, symetrycznie)
    standoff_up_y: float = 34.5     # ZMIERZ
    standoff_lo_x: float = 32.07    # ZMIERZ (rozstaw 196.00, symetrycznie)
    standoff_lo_y: float = 91.4     # ZMIERZ (130.13 - 38.7)
    standoff_slot: float = 1.0      # fasolka otworu +/- w pionie
    standoff_hole: float = 3.6      # szerokość fasolki (śruba M2.5 + tolerancja rysunku)
    # płytka sterownika (widok z tyłu) i złącza
    pcb_x0: float = 34.7
    pcb_x1: float = 194.7
    pcb_y0: float = 9.4
    pcb_y1: float = 81.4

    # ------------------------------------------------------------------
    # Rama (03) — wymiary zewnętrzne wynikają z szyby
    # ------------------------------------------------------------------
    glass_clr: float = 0.4          # luz kieszeni szyby na stronę
    border_side: float = 2.5        # ścianka boczna wokół szyby (rama wyjdzie ~266 mm)
    border_top: float = 4.0         # ścianka górna (ma rowek na pokrywę)
    lip_t: float = 2.5              # grubość przedniej ścianki (rant nad szybą)
    lip_overlap: float = 2.5        # ile rant zachodzi na czarną ramkę szyby
    window_chamfer: float = 1.2     # fazka okna od frontu
    foam_t: float = 0.8             # pianka 1 mm ściśnięta do ~0.8 (rant <-> szyba)
    cavity_min: float = 18.0        # min. głębokość od lica szyby do pokrywy (16.93 + 1)
    corner_r: float = 4.0           # promień narożników ramy (widok z przodu)
    front_chamfer: float = 1.5      # fazka obwodu frontu
    back_fillet: float = 1.0        # zaokrąglenie tylnej krawędzi
    # Zapas na szlif (opcja, gdy ramę chcesz szlifować i malować): rama rośnie NA ZEWNĄTRZ
    # o tyle na bokach (±X) i u góry; po szlifie wraca do frame_w. Tylko obrys zewnętrzny —
    # kieszeń szyby, okno, otwory i pasowania się nie zmieniają. Dół (z = 0) = dno kieszeni,
    # więc tam bez zapasu (sand_allow_bottom > 0 tylko, gdy dół ramy jest widoczny).
    # 0 (domyślnie) = rama dokładnie na wymiar, bez szlifowania (np. --set sand_allow=0.4).
    sand_allow: float = 0.0
    sand_allow_bottom: float = 0.0
    # Rama dzielona (Ender-3, krótkie wydruki ≤ ~6 h): 2 części 03A lewa / 03B prawa, cięcie
    # na lewo od środka. Rama to „obrazek” z dużym oknem — część środkowa bez boków rozpadłaby się,
    # więc tylko 2 części. Cięcie x = -36:
    # na lewo od gniazda na wybrzuszenie panelu (±25), żeby złącze u dołu trafiło w pełną półkę
    # (gniazdo USB-C jest po prawej). Złącze: jaskółczy ogon u dołu
    # i u góry (z lewej części w prawą) + wkręt 3x10 od dołu, klej.
    split_frame: bool = False       # True = rama z 2 części (jaskółcze ogony + wkręty)
    frame_split_xs: tuple = (-36.0,)  # gdzie ciąć ramę (patrząc z przodu, rosnąco)
    # Rama dzielona drukuje się TYŁEM na stole (lico do góry — ślady stołu tylko z tyłu).
    # Wystająca do tyłu górna półka (top_tab_d) uniosłaby wtedy resztę ramy nad stół, więc
    # w ramie dzielonej to osobna listwa 03C: wsuwana z góry jaskółczymi ogonami w gniazda
    # w tylnej krawędzi górnej ścianki obu połówek (spina je też u góry), dociskana tymi
    # samymi 3 wkrętami M3 do pasa pokrywy. Ogony omijają wkręty (top_screw_xs) i cięcie.
    tab_tongue_xs: tuple = (-110.0, -56.0, 56.0, 110.0)  # środki ogonów listwy 03C
    tab_tongue_l: float = 3.5       # o ile ogon wchodzi w ramę (w strefie rowka pokrywy)
    tab_tongue_w: tuple = (6.0, 10.0)  # szerokość ogona: u nasady, na końcu
    tab_fit: float = 0.15           # luz ogona w gnieździe (na stronę) i listwy do ramy
    # Pokrywa 05 dzielona (Ender-3, krótkie wydruki): 3 części, cięcia w X między szyną
    # (±56..±74) a oknem tulei uchwytu (±32.7..±47.3), żeby każda część miała własne wkręty
    # do ramy (05A: górny -80, dolny -100, szyna lewa; 05B: górny 0; 05C: górny 80, dolny 100,
    # szyna prawa) — złącza tylko ustawiają i usztywniają (wpusty + klej).
    split_cover: bool = False       # True = pokrywa z 3 części (jaskółcze ogony w płycie)
    cover_split_xs: tuple = (-51.5, 51.5)   # gdzie ciąć pokrywę (patrząc z przodu, rosnąco)
    cover_tab_zs: tuple = (75.0, 105.0, 140.0)  # wysokości wpustów złącza pokrywy

    # ------------------------------------------------------------------
    # Panel przycisków (pasek pod ekranem, w ramie 03)
    # ------------------------------------------------------------------
    bar_w: float = 255.0            # front panelu
    bar_h: float = 24.0
    bar_d: float = 20.0             # ZMIERZ głębokość korpusu
    bar_z0: float = 16.0            # dolna krawędź panelu nad dnem kieszeni (= góra półki); miejsce na wybrzuszenie
    bar_recess: float = 1.5         # front panelu cofnięty za lico ramy
    bar_clr: float = 0.3            # luz otworu na panel (boki)
    bar_clr_top: float = 0.6        # luz nad panelem
    bar_corner_r: float = 3.0       # zmierzone: narożniki panelu (patrząc z przodu) zaokrąglone R ~3
    # WYBRZUSZENIE korpusu od SPODU, wokół pokrętła (walec na całą głębokość panelu, od góry
    # panel jest prosty). Wymiary OSZACOWANE ze zdjęć z 2026-12-22 (dopasowanie perspektywy:
    # 10.7 mm w dół, R ~21; dokładność ok. ±1.5 mm), dlatego wartości są z górką, a luz duży.
    bulge_drop: float = 11.5        # ZMIERZ o ile wybrzuszenie wystaje pod dolną krawędź panelu
    bulge_r: float = 21.5           # ZMIERZ promień wybrzuszenia (patrząc z przodu)
    bulge_blend: float = 6.0        # łagodne przejście wybrzuszenia w prosty spód (zapas na boki)
    bulge_clr: float = 1.5          # luz gniazda w półce wokół wybrzuszenia
    button_protrusion: float = 16.0  # ZMIERZ ile klawisze wystają przed panel (15-16)
    knob_d: float = 40.0            # pokrętło
    knob_protrusion: float = 16.0   # ZMIERZ ile pokrętło wystaje przed panel
    knob_clr: float = 1.0           # luz wycięcia wokół pokrętła (na promień)
    knob_relief: float = 3.0        # stożkowe podcięcie na palce (dodatkowo na promień)
    # uchwyt 175 x 16 na tylnej ściance panelu
    bracket_w: float = 175.0
    bracket_h: float = 16.0
    bracket_t: float = 3.0          # ZMIERZ grubość uchwytu
    bracket_hole_spacing: float = 80.0  # zmierzone
    bracket_hole_d: float = 5.0     # zmierzone -> śruby M4
    # Panel NASUWA SIĘ na przykręcony uchwyt OD GÓRY (gniazda „T” w tylnej ściance panelu są
    # otwarte od dołu). Uchwyt przykręca się do nośnika (06) POZA ramą, potem panel z góry.
    bracket_dz: float = 0.0         # ZMIERZ środek otworów uchwytu względem środka wysokości panelu (panel nasunięty do oporu, + w górę)
    bracket_engage: float = 18.0    # ZMIERZ o ile trzeba podnieść panel, żeby zszedł z uchwytu (długość gniazd T + zapas)
    # Śruby M4 uchwytu wchodzą od PRZODU uchwytu: łby stoją między uchwytem a tylną ścianką panelu
    # i muszą się schować w kanale gniazda T panelu (tak jak przy montażu fabrycznym).
    # Domyślnie łeb grzybkowy ISO 7380 M4 (Ø7.6 x 2.2); przy łbie stożkowym w fazowanym otworze -> 0.
    bracket_screw_head_d: float = 7.6   # średnica łba śruby M4 uchwytu
    bracket_screw_head_h: float = 2.2   # ZMIERZ wysokość łba ponad przodem uchwytu (0 = stożkowy, równo)
    bar_head_room: float = 2.5      # ZMIERZ głębokość kanału gniazda T w tylnej ściance panelu (miejsce na łby)
    bar_head_room_w: float = 10.0   # szerokość tego kanału (tylko makieta/testy)
    # gniazdo ładowania USB-C w spodzie panelu (kabel kątowy na stałe)
    usb_c_x: float = 27.5           # zmierzone: 27,5 mm od środka paska, PO PRAWEJ pokrętła (patrząc z przodu)
    usb_c_y: float = 10.0           # ZMIERZ odległość osi gniazda od frontu panelu
    usb_c_tol: float = 8.0          # luz na boki ±8 mm (otwór szerszy o tyle); gdy strona i miejsce pewne -> ~2
    # True = wytnij też lustrzane gniazdo w -usb_c_x: wtyk wejdzie niezależnie od tego, po której
    # stronie pokrętła jest gniazdo. Niewykorzystane wycięcie nie szkodzi (spód panelu, niewidoczne)
    # albo może posłużyć na kabel. Po ustaleniu strony: False i znak usb_c_x (+ = prawo patrząc z przodu).
    usb_c_mirror: bool = False      # strona ustalona (2026-12-20): gniazdo po prawej pokrętła
    usb_plug_w: float = 12.0        # wtyk kątowy: szerokość
    usb_plug_l: float = 7.0         # wtyk kątowy: wymiar w głąb przy gnieździe
    usb_plug_run: float = 15.0      # długość korpusu wtyku zagiętego do tyłu
    usb_plug_h: float = 8.0         # wysokość korpusu pod panelem (kątowe overmoldy 7-8 mm + wystawanie)
    usb_cable_w: float = 6.0        # kanał na sam kabel (gdy gniazdo jest daleko od środka)

    # ------------------------------------------------------------------
    # Nośnik paska (06): płyta za uchwytem 175, wsuwana razem z panelem OD PRZODU
    # przez otwór panelu w ramie, przykręcana od SPODU ramy 2x wkręt 3.0x16 do tworzyw (bez wtopek)
    # ------------------------------------------------------------------
    carrier_t: float = 5.0          # grubość płyty nośnika (rama robi się o tyle głębsza)
    carrier_clr: float = 0.3        # luz stopek nośnika do tylnej ścianki panelu
    carrier_end_gap: float = 2.0    # nośnik krótszy od panelu o tyle z każdej strony
    carrier_foot_gap: float = 1.0   # luz między końcem uchwytu 175 a stopką nośnika
    carrier_boss_d: float = 13.0    # tuleje M4 uchwytu (gniazdo nakrętki od tyłu; ścianka w narożach sześciokąta ~2.3)
    carrier_boss_clr: float = 0.4   # luz tulei w oknie pokrywy (na promień)
    carrier_boss_gap: float = 0.3   # tuleja kończy się tyle przed tyłem pokrywy
    carrier_screw_x: float = 112.0  # wkręty 3.0x16 do tworzyw od spodu ramy (+/-), poza uchwytem 175
    # BEZ wtopek: stopka ma tylko 7.7 mm w głąb, wtopka M3 zostawiłaby ~1.4 mm ścianki (a obie
    # ścianki to powierzchnie bazujące). Wkręt samogwintujący do tworzyw (PT/Delta) 3.0x16 w
    # otwór Ø2.5 zostawia 2.6 mm ścianki z każdej strony.
    carrier_pilot_d: float = 2.5    # otwór pod wkręt 3.0 do tworzyw w stopce (pionowo od spodu)
    carrier_pilot_depth: float = 12.0  # głębokość otworu (wkręt wchodzi 8 mm + zapas)
    carrier_pilot_cb_d: float = 3.8  # podcięcie wylotu otworu w spodzie (wypchnięty materiał / stopa słonia)
    carrier_pilot_cb_h: float = 0.6
    carrier_cbore_d: float = 6.5    # pogłębienie na łeb wkrętu w spodzie ramy
    carrier_cbore_h: float = 8.0    # głębokość pogłębienia (pod łbem zostaje 8 mm półki -> wkręt 3.0x16)
    carrier_notch_w: float = 20.0   # wycięcie w górnej krawędzi na kabel odbiornika panelu
    carrier_notch_h: float = 6.0    # wysokość wycięcia (od góry nośnika w dół)

    # ------------------------------------------------------------------
    # Pokrywa tylna (05) z szynami
    # ------------------------------------------------------------------
    cover_t: float = 4.0            # grubość pokrywy
    cover_fit: float = 0.25         # luz pokrywy w ramie
    groove_depth: float = 1.5       # rowek w górnej ściance ramy na krawędź pokrywy
    rail_x: float = 65.0            # osie szyn +/- (szkic: rozstaw 130)
    rail_z0: float = 12.0           # dół szyny (opiera się na dnie gniazda)
    rail_z1: float = 48.0           # góra szyny
    rail_gap: float = 0.5           # szczelina pokrywa <-> czoło wkładki
    rail_stem_w: float = 10.0       # szyjka szyny
    rail_stem_in: float = 3.0       # szyjka wchodzi w gniazdo na tyle
    rail_head_w: float = 18.0       # główka (profil „T” z fazami 45 st. — druk bez podpór)
    rail_head_flat: float = 3.0     # prosty odcinek główki
    rail_tip_w: float = 14.0        # czubek główki
    lock_insert_d: float = 5.6      # wtopka M4 (śr. otworu) w dolnym końcu szyny
    lock_insert_l: float = 10.0     # głębokość otworu: wtopka 8.1 + ~2 mm na wypchnięty materiał
    lock_insert_off: float = 3.0    # oś wtopki za początkiem szyjki szyny (bliżej szyjki = grubsza ścianka)
    rib_h: float = 5.0              # żebra na pokrywie
    rib_t: float = 2.4
    # Odbojniki: gumowe nóżki M4 opierają się o CZOŁO DASZKA (jedyna zmierzona powierzchnia w
    # y = -brow_protrusion, pas z ~58-72 nad otworem). Po założeniu Części 2 nie ma do nich
    # dostępu, więc nóżki USTAWIA SIĘ NA STOLE (przed wsunięciem): czoło gumy bumper_set_from_back
    # za tyłem pokrywy -> wcisk bumper_preload w daszek, guma ociera tylko przy zjeździe.
    bumper_x: float = 75.0          # odbojniki (gumowe nóżki M4) +/- x
    bumper_z: float = 65.0          # ZMIERZ oś odbojników: środek czoła daszka nad otworem (z 58-72 ze zdjęcia)
    bumper_boss_d: float = 12.0
    bumper_boss_l: float = 10.0
    bumper_foot_d: float = 12.0     # gumowa nóżka (stopka) — średnica (makieta)
    bumper_preload: float = 0.5     # wcisk gumy w czoło daszka (ugina się, rigid części zostają w y <= brow_y)
    bumper_reach: float = 12.0      # o ile nóżka M4 da się wykręcić z tulei
    cable_w: float = 64.0           # otwór kablowy w pokrywie
    cable_z0: float = 32.0
    cable_z1: float = 50.0
    conn_window: bool = True        # okna w pokrywie na wtyki kątowe HDMI/USB-C skierowane do tyłu
    conn_win_margin: float = 1.5    # okno zaczyna się tyle za krawędzią płytki sterownika
    cover_screw_x: float = 100.0    # wkręty M3 dół pokrywy -> półka ramy
    cover_screw_z: float = 7.0
    insert_m3_d: float = 4.0        # wtopka M3 (otwór)
    insert_m3_l: float = 5.7
    screw_m3_clear: float = 3.4
    # góra pokrywy: pas pogrubiony do tyłu + półka ramy nad nim, 3 wkręty M3 pionowo z góry
    top_tab_d: float = 9.0          # o ile górna ścianka ramy wystaje do tyłu za pokrywę
    top_band_h: float = 10.0        # wysokość pogrubionego pasa na górze pokrywy
    top_screw_xs: tuple = (-80.0, 0.0, 80.0)  # wkręty M3 z góry ramy we wtopki w pasie pokrywy
    nut_m4_af: float = 7.0          # nakrętka M4 (pod klucz)
    nut_m4_t: float = 3.2
    spacer_od: float = 6.0          # tulejki dystansowe M2.5 (drukowane lub kupne)

    # ------------------------------------------------------------------
    # Dekor górny (07, dekor.py) — wariant BEZ kieszeni 1DIN: górę oryginalnego dekoru
    # (3 zegary + ramka DIN) odcinasz pod kieszenią i wkręcasz w to miejsce część 07.
    # Obrys oszacowany ze zdjęć (skala z otworu DIN 181.5 mm) — sprawdź przed drukiem.
    # ------------------------------------------------------------------
    dek_top_z: float = 143.0        # ZMIERZ górna krawędź dekoru (od dolnej krawędzi otworu DIN)
    dek_cut_z: float = -12.0        # ZMIERZ linia cięcia: tyle pod dolną krawędzią otworu (nad pierścieniami pokręteł)
    dek_w_top: float = 224.0        # ZMIERZ szerokość dekoru na wysokości zegarów
    dek_w_cut: float = 204.0        # ZMIERZ szerokość dekoru na linii cięcia
    dek_taper_z: float = 90.0       # ZMIERZ od tej wysokości w dół boki zwężają się do dek_w_cut
    dek_corner_r: float = 24.0      # ZMIERZ promień górnych narożników (widok z przodu)
    dek_back_y: float = 8.0         # ZMIERZ jak głęboko boki dekoru wchodzą w deskę (za lico DIN)
    dek_low_face_y: float = 0.0     # ZMIERZ lico dolnej części oryginału na linii cięcia (0 = lico DIN)
    trim_t: float = 3.0             # ZMIERZ grubość oryginału na linii cięcia
    dek_t: float = 3.0              # grubość lica
    dek_wall: float = 2.5           # grubość boków i góry
    dek_sock_w: float = 28.0        # bloki gniazd szyn (szerokość)
    dek_sock_top: float = 56.0      # góra bloków gniazd (szyny pokrywy: rail_z0..rail_z1)
    dek_boss_d: float = 13.0        # tuleje oryginalnych wkrętów
    dek_screw_d: float = 4.5        # ZMIERZ otwór na oryginalny wkręt (rozwierć, jeśli trzeba)
    dek_cb_d: float = 9.0           # pogłębienie na łeb (od przodu)
    dek_screw_floor: float = 4.0    # dno pogłębienia: tyle materiału pod łbem (jak języczek oryginału)
    dek_seat_y: float = 3.0         # ZMIERZ płaszczyzna oparcia (tył języczków oryginału, za licem DIN)
    dek_win_w: float = 96.0         # okno kablowe w licu (między gniazdami szyn)
    dek_win_z: tuple = (8.0, 128.0)
    dek_tab_x0: float = 89.0        # języczki do wklejenia za dolną część oryginału: od x (poza pokrętłami)
    dek_tab_h: float = 15.0         # ile schodzą pod linię cięcia
    dek_tab_t: float = 2.5
    dek_splice_w: float = 30.0      # nakładki klejone na styku połówek 07A/07B (od tyłu lica)
    dek_splice_t: float = 3.0

    # ------------------------------------------------------------------
    # Wkładka DIN (01): tuleja + czoło z gniazdami szyn + kołnierz z uszami
    # ------------------------------------------------------------------
    sleeve_depth: float = 78.0      # długość tulei w kieszeni (od lica; panel na 80-85)
    sleeve_wall: float = 3.0
    front_block: float = 8.0        # pełny blok tulei za licem (y 0..8)
    passage_w: float = 80.0         # przelot kabli przez wkładkę
    passage_z0: float = 4.0
    passage_z1: float = 48.0
    top_notch: bool = True          # przelot otwarty od góry przed daszkiem (kable zza pokrywy)
    top_notch_pillar: float = 8.0   # słupek dzielący wycięcie na 2 (krótsze mostki przy druku)
    crush_rib_h: float = 1.2        # żeberka zgniatane na górze (wcisk ~0.2 przy 55.0)
    side_rib_h: float = 0.5         # żeberka na bokach, tylko na długości ścianek (wcisk ~0.25)
    # kołnierz: płyta czoła tuż przed licem otworu (y = -flange_t..0) opiera się o języczki
    # w górnych narożnikach i o półkę pod otworem; uszy z otworami na wkręty ramki
    flange_t: float = 5.0           # grubość kołnierza pod łbem wkrętu
    ear_pilot_d: float = 2.5        # otwór pilotowy w środku ucha (do rozwiercenia na miejscu)
    ear_top_cb_d: float = 11.0      # kanał na łeb + wkrętak od czoła (górne narożniki, otwarty do góry)
    ear_top_lug: float = 5.0        # ZMIERZ górne narożniki: ucho wystaje tyle poza bok otworu (płaska ramka obok)
    ear_top_lug_z0: float = 38.0    # dół ucha w górnym narożniku (ucho tylko przed licem, y < 0, pod daszkiem)
    ear_low_cb_d: float = 12.0      # kanał na łeb pod otworem (łeb Ø7 można przesunąć ±2.5)
    ear_low_w: float = 20.0         # szerokość dolnego ucha (zapas na przesunięcie otworu)
    ear_low_drop: float = 12.0      # dolne ucho sięga tyle pod dno kieszeni (z = -12)
    # Wkładka dzielona (krótkie wydruki ≤ ~6 h): cięcia w poprzek tulei (płaszczyzny stałego Y),
    # 5 części 01A..01E układanych jedna na drugiej. Każde cięcie z dala od gniazd szyn (do y -21),
    # obudów łapaczy (y 28.5..54.5) i wtopki rozpórki (y 63..73). Na styku: pióro na wewnętrznej
    # połowie ścianki (część bliżej czoła) wchodzi we wpust z fazą 45 st. (druk bez podpór), klej.
    split_insert: bool = False      # True = wkładka z 5 części (01A czoło ... 01E tył)
    insert_split_ys: tuple = (-17.0, 0.0, 28.0, 56.0)   # gdzie ciąć (y od lica otworu, rosnąco)
    insert_tongue_l: float = 4.0    # długość pióra na styku części wkładki
    insert_tongue_fit: float = 0.2   # luz pióra we wpuście (na stronę)
    # ------------------------------------------------------------------
    # Łapacze 02L/02P (typ „dog-ear”): ramię na śrubie M4 od czoła. Dokręcanie: ramię
    # obraca się (tarcie gwintu) z kanału w tulei NA ZEWNĄTRZ do ogranicznika, potem
    # śruba ciągnie je do przodu i dociska krawędź ścianki kieszeni (side_edge_y) do kołnierza.
    # ------------------------------------------------------------------
    claw_x: float = 81.0            # oś śruby łapacza (+/-)
    claw_z: float = 21.3            # oś śruby prawego łapacza; lewy = obrót o 180 st. (z = H - claw_z); ścianki >= wall do kanałów języczków (sprawdzane)
    claw_arm_l: float = 17.0        # ramię: od osi do końca
    claw_retract_deg: float = 100.0  # ramię schowane: 100 st. (prawe do góry i 10 st. do środka — leży na ograniczniku; lewe wisi pionowo w dół, 10 st. od ogranicznika)
    claw_arm_w: float = 10.0        # szerokość ramienia
    claw_arm_t: float = 8.0         # grubość ramienia (w głąb, Y)
    claw_hub_d: float = 12.6        # piasta (gniazdo nakrętki samokontrującej M4 DIN 985 od tyłu — opór obraca ramię)
    claw_hub_l: float = 14.0        # długość piasty (Y)
    claw_reach: float = 5.0         # min. wysięg poza obrys tulei przy najgłębszej krawędzi
    claw_clamp_tol: float = 3.0     # ZMIERZ krawędź może być side_edge_y +/- tyle (skok docisku)
    claw_swing_clr: float = 1.0     # ramię obraca się tyle za najgłębszą krawędzią
    claw_clr: float = 0.5           # luz ramienia/piasty w kanale
    claw_seat_y: float = 0.0        # gniazdo łba śruby łapacza (kanał od czoła do lica)
    claw_head_cb_d: float = 8.0     # kanał na łeb DIN 912 M4 (Ø7) od czoła (ścianka do gniazda szyny >= wall)
    claw_housing_wall: float = 3.0  # ścianka obudowy łapacza
    jam_nut_h: float = 5.0          # nakrętka samokontrująca M4 (DIN 985): w piaście i na końcu śruby
    nylock_proud: float = 2.0       # gwint wystający za nakrętką samokontrującą (>= 2 zwoje, żeby trzymała)
    claw_screw_l: float = 65.0      # śruba M4x65 (DIN 912) łapacza
    # ------------------------------------------------------------------
    # Rozpórka tylna: śruba M4 (pręt / wkręt dociskowy) we wtopce w tyle dna tulei,
    # z gumowym kapturkiem, wykręcana do tyłu do panelu na dole kieszeni.
    # ------------------------------------------------------------------
    brace_x: float = 0.0
    brace_z: float = 8.0            # oś (wkrętak imbusowy 3 mm od czoła przez przelot kabli)
    brace_boss_d: float = 14.0
    brace_boss_l: float = 14.0
    brace_recess: float = 5.0       # tuleja kończy się tyle przed tyłem tulei (miejsce na kapturek)
    brace_range: float = 12.0       # max wysuw końca (z kapturkiem) za tył tulei -> do y = 90
    brace_cap_l: float = 4.0        # gumowa nakładka/odbojnik na końcu śruby (grubość)
    brace_screw_l: float = 50.0     # śruba M4x50 imbus (DIN 912) ŁBEM DO PRZODU (łeb bliżej czoła -> krótszy klucz)
    brace_head_d: float = 7.0       # łeb DIN 912 M4
    brace_head_h: float = 4.0
    screw_m4_clear: float = 4.5
    screw_m4_head_d: float = 8.5
    screw_m4_head_h: float = 4.5

    # ------------------------------------------------------------------
    # Pochylenie (na przyszłość) — 0 = pionowo, jak ustalono
    # ------------------------------------------------------------------
    tilt_deg: float = 0.0

    # ================== WARTOŚCI WYLICZANE (nie zmieniaj) ==================
    @property
    def pocket_w(self) -> float:      # kieszeń szyby w ramie
        return self.glass_w + 2 * self.glass_clr

    @property
    def pocket_h(self) -> float:
        return self.glass_h + 2 * self.glass_clr

    @property
    def frame_w(self) -> float:
        return self.pocket_w + 2 * self.border_side

    @property
    def bar_open_z1(self) -> float:   # góra otworu na panel
        return self.bar_z0 + self.bar_h + self.bar_clr_top

    @property
    def ledge_h(self) -> float:       # półka pod dolną krawędzią szyby
        return self.wall + 0.1

    @property
    def glass_z0(self) -> float:      # dolna krawędź szyby
        return self.bar_open_z1 + self.ledge_h + self.glass_clr

    @property
    def glass_z1(self) -> float:
        return self.glass_z0 + self.glass_h

    @property
    def frame_h(self) -> float:
        return self.glass_z1 + self.glass_clr + self.border_top

    @property
    def knob_cz(self) -> float:
        return self.bar_z0 + self.bar_h / 2

    @property
    def bulge_cz(self) -> float:      # oś walca wybrzuszenia panelu (Z)
        return self.bar_z0 - self.bulge_drop + self.bulge_r

    @property
    def bulge_floor(self) -> float:   # ile półki zostaje pod gniazdem na wybrzuszenie
        return self.bar_z0 - self.bulge_drop - self.bulge_clr

    @property
    def knob_cut_d(self) -> float:
        return self.knob_d + 2 * self.knob_clr

    # --- głębokości (Y) ---
    @property
    def brow_face_y(self) -> float:   # czoło daszka nad kieszenią
        return -self.brow_protrusion

    @property
    def dek_face_y(self) -> float:    # lico dekoru 07 = płaszczyzna dawnego daszka zegarów
        return self.brow_face_y

    @property
    def brow_y(self) -> float:        # granica dla Części 2 nad z = din_h (daszek + zapas)
        return -(self.brow_protrusion + self.brow_clr)

    @property
    def cover_back_y(self) -> float:  # tył pokrywy = tył ramy
        # szyny (schodzą z góry przed daszkiem), odbojniki, żebra i półka ramy: przed brow_y
        rear = max(self.rail_depth, self.bumper_boss_l, self.top_tab_d, self.rib_h)
        return self.brow_y - rear

    @property
    def nose_y(self) -> float:        # czoło wkładki (01)
        return self.cover_back_y + self.rail_gap

    @property
    def cover_in_y(self) -> float:    # wewn. powierzchnia pokrywy
        return self.cover_back_y - self.cover_t

    @property
    def frame_y0(self) -> float:      # lico ramy
        return self.cover_in_y - (self.bar_recess + self.bar_d + self.bracket_t + self.carrier_t)

    @property
    def frame_d(self) -> float:
        return self.cover_back_y - self.frame_y0

    @property
    def glass_front_y(self) -> float:
        return self.frame_y0 + self.lip_t + self.foam_t

    @property
    def cavity_depth(self) -> float:  # od lica szyby do pokrywy
        return self.cover_in_y - self.glass_front_y

    @property
    def bar_front_y(self) -> float:
        return self.frame_y0 + self.bar_recess

    @property
    def bar_back_y(self) -> float:    # tylna ścianka panelu (= przód uchwytu 175)
        return self.bar_front_y + self.bar_d

    @property
    def carrier_y0(self) -> float:    # przód płyty nośnika (= tył uchwytu 175)
        return self.cover_in_y - self.carrier_t

    @property
    def bracket_cz(self) -> float:    # oś otworów uchwytu (Z)
        return self.knob_cz + self.bracket_dz

    @property
    def carrier_screw_y(self) -> float:  # oś wkrętów M3 nośnika (środek stopki)
        return (self.bar_back_y + self.carrier_clr + self.cover_in_y) / 2

    @property
    def carrier_boss_y1(self) -> float:  # koniec tulei M4 (w oknie pokrywy)
        return self.cover_back_y - self.carrier_boss_gap

    @property
    def spacer_len(self) -> float:    # tulejka między słupkiem a pokrywą
        return self.cover_in_y - (self.glass_front_y + self.standoff_tip)

    @property
    def sleeve_w(self) -> float:
        return self.din_w - 2 * self.sleeve_clr_side

    @property
    def sleeve_h(self) -> float:
        return self.din_h - self.sleeve_clr_top

    # --- uszy kołnierza (X, Z) ---
    def ears_top(self) -> list[tuple[float, float]]:
        x = self.din_w / 2 - self.ear_top_dx
        z = self.din_h - self.ear_top_dz
        return [(-x, z), (x, z)]

    def ears_low(self) -> list[tuple[float, float]]:
        return [(x, -self.ear_low_dz) for x in self.ear_low_xs]

    # --- łapacze ---
    @property
    def claw_y_swing(self) -> float:  # przód ramienia przy obrocie (cofnięty)
        return self.side_edge_y + self.claw_clamp_tol + self.claw_swing_clr

    @property
    def claw_y_min(self) -> float:    # przód ramienia przy najpłytszej krawędzi
        return self.side_edge_y - self.claw_clamp_tol

    @property
    def claw_y_rot(self) -> float:    # przód kanału obrotu: ramię nieobrócone nie pojedzie dalej
        return self.claw_y_swing - self.claw_clr

    @property
    def claw_screw_len(self) -> float:  # minimalna długość śruby M4 łapacza
        # łapacz cofnięty (y_swing) + piasta + 1.5 luzu + nakrętka DIN 985 + gwint wystający za nią
        return self.claw_y_swing + self.claw_hub_l + 1.5 + self.jam_nut_h + self.nylock_proud - self.claw_seat_y

    @property
    def claw_tip_x(self) -> float:    # koniec ramienia (obrócone na zewnątrz)
        return self.claw_x + self.claw_arm_l

    @property
    def bumper_face_y(self) -> float:  # czoło gumy odbojnika (ustawione na stole)
        return self.brow_face_y + self.bumper_preload

    @property
    def bumper_set_from_back(self) -> float:  # ustawienie nóżki: od tyłu pokrywy 05 do czoła gumy
        return self.bumper_face_y - self.cover_back_y

    def claw_axis(self, side: int) -> tuple[float, float]:
        """Oś śruby łapacza (x, z): prawy (+1) w claw_z, lewy obrócony o 180 st. wokół osi Y."""
        return (side * self.claw_x, self.claw_z if side > 0 else self.sleeve_h - self.claw_z)

    # --- szyna: profil (półszerokość, y względem tyłu pokrywy) ---
    def rail_profile(self, grow: float = 0.0) -> list[tuple[float, float]]:
        """Punkty (x, y) prawej połowy profilu szyny; y liczone od tyłu pokrywy.

        ``grow`` poszerza profil (gniazdo = szyna + luz)."""
        sw = self.rail_stem_w / 2 + grow
        hw = self.rail_head_w / 2 + grow
        tw = self.rail_tip_w / 2 + grow
        y_stem = self.rail_gap + self.rail_stem_in
        y_head = y_stem + (hw - sw)       # 45 st.
        y_flat = y_head + self.rail_head_flat
        y_tip = y_flat + (hw - tw) + grow  # 45 st. + luz za czubkiem
        y0 = -grow if grow == 0 else -2.0  # gniazdo zaczyna się przed czołem
        return [(sw, y0), (sw, y_stem), (hw, y_head), (hw, y_flat), (tw, y_tip)]

    @property
    def rail_depth(self) -> float:
        return self.rail_profile()[-1][1]

    def standoffs(self) -> list[tuple[float, float]]:
        """Pozycje słupków M2.5 w układzie złożenia (X, Z) — widok z przodu."""
        cx = self.glass_w / 2
        out = []
        for xr, yr in ((self.standoff_up_x, self.standoff_up_y),
                       (self.standoff_lo_x, self.standoff_lo_y)):
            z = self.glass_z1 - yr
            x = cx - xr              # widok z tyłu jest lustrzany
            out += [(x, z), (-x, z)]
        return out

    @property
    def lock_y(self) -> float:        # oś wtopki/śruby blokującej (Y)
        return self.cover_back_y + self.rail_gap + self.rail_stem_in + self.lock_insert_off

    @property
    def top_band_z1(self) -> float:   # góra pokrywy (krawędź w rowku)
        return self.glass_z1 + self.glass_clr + self.groove_depth - self.cover_fit

    @property
    def top_screw_y(self) -> float:   # oś wkrętów M3 w górnym pasie pokrywy
        return self.cover_back_y + (self.top_tab_d - self.cover_fit) / 2

    @property
    def brace_y1(self) -> float:      # tył tulei rozpórki (wtopka od tyłu)
        return self.sleeve_depth - self.brace_recess

    @property
    def brace_y0(self) -> float:      # przód tulei rozpórki
        return self.brace_y1 - self.brace_boss_l

    @property
    def brace_tip_range(self) -> tuple[float, float]:  # zakres Y końca kapturka
        return (self.brace_y1 + self.brace_cap_l, self.sleeve_depth + self.brace_range)

    def with_(self, **kw) -> "Params":
        return replace(self, **kw)


DEFAULT = Params()
