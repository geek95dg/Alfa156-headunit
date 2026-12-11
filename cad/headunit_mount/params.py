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
    # Drukarka (Anycubic 4Max Pro) i ogólne luzy
    # ------------------------------------------------------------------
    bed_x: float = 270.0            # stół X
    bed_y: float = 205.0            # stół Y
    bed_z: float = 205.0            # wysokość robocza
    brim_margin: float = 2.0        # min. zapas z każdej strony: brim (max 1.2 przy pełnej ramie) + odstęp omijania Cury (~0.6)
    fit: float = 0.3                # luz pasowań ruchomych (szyny, kliny)
    wall: float = 2.4               # minimalna ścianka (6 obrysów dyszą 0.4)
    first_layer_chamfer: float = 0.6  # fazka krawędzi leżących na stole

    # ------------------------------------------------------------------
    # Kieszeń 1DIN (ISO 7736) — radio wyjęte, kieszeń pusta
    # ------------------------------------------------------------------
    din_w: float = 182.0            # ZMIERZ szerokość otworu kieszeni
    din_h: float = 53.0             # ZMIERZ wysokość otworu kieszeni
    din_depth: float = 160.0        # ZMIERZ głębokość kieszeni
    decor_offset: float = 7.0       # ZMIERZ o ile ramka dekoracyjna wystaje przed lico kieszeni (5-7)
    sleeve_clr_side: float = 0.5    # luz tulei na bok (z każdej strony)
    sleeve_clr_top: float = 1.0     # luz tulei od góry (dół leży na dnie kieszeni)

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
    # Rama (Część 2) — wymiary zewnętrzne wynikają z szyby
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
    front_chamfer: float = 1.5      # fazka obwodu frontu (leży na stole przy druku)
    back_fillet: float = 1.0        # zaokrąglenie tylnej krawędzi
    split_frame: bool = False       # True = rama z dwóch połówek (jaskółczy ogon + wkręty)
    split_x: float = 60.0           # gdzie ciąć (z dala od gniazda USB-C i pokrętła)

    # ------------------------------------------------------------------
    # Panel przycisków (Część 2, pasek pod ekranem)
    # ------------------------------------------------------------------
    bar_w: float = 255.0            # front panelu
    bar_h: float = 24.0
    bar_d: float = 20.0             # ZMIERZ głębokość korpusu
    bar_z0: float = 12.0            # dolna krawędź panelu nad dnem kieszeni (= góra półki)
    bar_recess: float = 1.5         # front panelu cofnięty za lico ramy
    bar_clr: float = 0.3            # luz otworu na panel (boki)
    bar_clr_top: float = 0.6        # luz nad panelem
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
    # otwarte od dołu). Uchwyt przykręca się do nośnika (Część 2d) POZA ramą, potem panel z góry.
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
    usb_c_x: float = 27.5           # ZMIERZ 27,5 mm od środka paska (zmierzone); strona nieznana -> usb_c_mirror
    usb_c_y: float = 10.0           # ZMIERZ odległość osi gniazda od frontu panelu
    usb_c_tol: float = 8.0          # luz na boki ±8 mm (otwór szerszy o tyle); gdy strona i miejsce pewne -> ~2
    # True = wytnij też lustrzane gniazdo w -usb_c_x: wtyk wejdzie niezależnie od tego, po której
    # stronie pokrętła jest gniazdo. Niewykorzystane wycięcie nie szkodzi (spód panelu, niewidoczne)
    # albo może posłużyć na kabel. Po ustaleniu strony: False i znak usb_c_x (+ = prawo patrząc z przodu).
    usb_c_mirror: bool = True
    usb_plug_w: float = 12.0        # wtyk kątowy: szerokość
    usb_plug_l: float = 7.0         # wtyk kątowy: wymiar w głąb przy gnieździe
    usb_plug_run: float = 15.0      # długość korpusu wtyku zagiętego do tyłu
    usb_plug_h: float = 8.0         # wysokość korpusu pod panelem (kątowe overmoldy 7-8 mm + wystawanie)
    usb_cable_w: float = 6.0        # kanał na sam kabel (gdy gniazdo jest daleko od środka)

    # ------------------------------------------------------------------
    # Nośnik panelu (Część 2d): płyta za uchwytem 175, wsuwana razem z panelem OD PRZODU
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
    carrier_cbore_h: float = 4.0    # głębokość pogłębienia (łeb ~2.4 mm schowany)
    carrier_notch_w: float = 20.0   # wycięcie w górnej krawędzi na kabel odbiornika panelu
    carrier_notch_h: float = 6.0    # wysokość wycięcia (od góry nośnika w dół)

    # ------------------------------------------------------------------
    # Pokrywa tylna (Część 2B) z szynami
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
    bumper_x: float = 75.0          # odbojniki (gumowe nóżki M4) +/- x
    bumper_z: float = 150.0         # wysokość odbojników
    bumper_boss_d: float = 12.0
    bumper_boss_l: float = 10.0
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
    # Wkładka DIN (Część 1)
    # ------------------------------------------------------------------
    nose_len: float = 14.0          # ile wkładka wystaje przed ramkę dekoracyjną (gniazda szyn)
    sleeve_depth: float = 100.0     # długość tulei w kieszeni (od lica)
    sleeve_wall: float = 3.0
    front_block: float = 8.0        # pełny blok tulei za licem (y 0..8)
    passage_w: float = 80.0         # przelot kabli przez wkładkę
    passage_z0: float = 4.0
    passage_z1: float = 48.0
    top_notch: bool = True          # przelot otwarty od góry przed ramką dekor. (kable zza pokrywy)
    top_notch_pillar: float = 8.0   # słupek dzielący wycięcie na 2 (krótsze mostki przy druku)
    # zderzaki głębokości: opierają się o czoło ramki dekoracyjnej (wkładka nie wjedzie za głęboko)
    stop_tab_ext: float = 4.0       # ZMIERZ ile zderzak wystaje poza obrys tulei (ramka musi zachodzić na kieszeń)
    stop_tab_flat: float = 1.5      # prosty odcinek zderzaka (reszta to skos 45 st. — druk bez podpór)
    crush_rib_h: float = 1.3        # żeberka zgniatane na górze (wcisk ~0.3)
    side_rib_h: float = 0.9         # żeberka na bokach (wcisk ~0.4)
    side_holes_y: tuple = (72.0, 92.0)  # opcjonalne otwory na wkręty w bokach (po nawierceniu kieszeni)
    # kliny rozporowe
    wedge_window_y0: float = 13.5   # okno w ścianie bocznej
    wedge_window_y1: float = 50.5
    wedge_z0: float = 12.0          # okno w pionie
    wedge_z1: float = 40.0
    wedge_y0: float = 24.0          # klin w pozycji cofniętej (y)
    wedge_len: float = 26.0
    wedge_front_t: float = 5.0      # grubość klina z przodu
    wedge_slope: float = 0.3        # nachylenie rampy (dx/dy) -> 3 mm na 10 mm skoku
    wedge_travel: float = 10.0      # skok klina do przodu
    wedge_screw_x: float = 84.0     # oś śruby M4 klina (+/-)
    wedge_screw_z: float = 26.0
    wedge_nut_y: float = 44.0       # nakrętka M4 w klinie (pozycja cofnięta)
    ramp_x0: float = 70.0           # rampa (stała, w tulei) od x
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
    def knob_cut_d(self) -> float:
        return self.knob_d + 2 * self.knob_clr

    # --- głębokości (Y) ---
    @property
    def nose_y(self) -> float:        # czoło wkładki (Część 1)
        return -(self.decor_offset + self.nose_len)

    @property
    def cover_back_y(self) -> float:  # tył pokrywy = tył ramy
        return self.nose_y - self.rail_gap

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

    def with_(self, **kw) -> "Params":
        return replace(self, **kw)


DEFAULT = Params()
