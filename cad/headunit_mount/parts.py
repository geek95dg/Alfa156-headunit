"""Bryły wszystkich części obudowy (build123d).

Każda funkcja ``build_*`` zwraca bryłę w UKŁADZIE ZŁOŻENIA (patrz params.py):
X w prawo, Y w głąb deski (0 = lico kieszeni DIN), Z w górę (0 = dno kieszeni).
Orientację do druku daje :func:`print_pose`.

Części (numer = kolejność montażu, pliki w out/ zaczynają się od numeru — patrz PARTS):
  01   ``build_insert``   — wkładka DIN (tuleja + czoło z gniazdami szyn, kołnierz z uszami
                            na wkręty ramki, obudowy łapaczy, tuleja rozpórki tylnej)
  02   ``build_claw``     — łapacz „dog-ear” (x2: 02L lewy = 02P obrócony o 180 st. wokół osi Y)
  03   ``build_frame``    — rama: rant nad szybą, kieszeń szyby, pasek panelu
                            (opcja dzielona: 03A lewa + 03B prawa, patrząc z przodu,
                            + 03C listwa górna; drukowane tyłem na stole, licem do góry)
  04   ``build_spacer``   — tulejka dystansowa ekranu M2.5 (x4) słupek ekranu <-> pokrywa
  05   ``build_cover``    — pokrywa tylna ramy z szynami „T”, żebrami, odbojnikami
  06   ``build_carrier``  — nośnik paska (panelu przycisków): uchwyt 175 przykręcany POZA ramą,
                            panel nasuwany z góry, całość wsuwana od przodu i przykręcana od spodu ramy
"""

from __future__ import annotations

import math

from build123d import (
    Align,
    Axis,
    Box,
    Cone,
    Cylinder,
    Location,
    Part,
    Plane,
    Polygon,
    Pos,
    RectangleRounded,
    RegularPolygon,
    Rot,
    chamfer,
    extrude,
    fillet,
)

try:  # działa i jako pakiet (testy), i jako skrypt (python build.py)
    from .params import DEFAULT, Params
except ImportError:  # pragma: no cover
    from params import DEFAULT, Params


# ----------------------------------------------------------------------
# Numeracja części (kolejność montażu). JEDYNE miejsce z nazwami plików —
# build.py, preview.py i testy biorą je stąd.
# ----------------------------------------------------------------------
WKLADKA = "01_wkladka_din"
LAPACZ_L = "02L_lapacz_lewy"
LAPACZ_P = "02P_lapacz_prawy"
RAMA = "03_rama"
TULEJKA = "04_tulejka"
POKRYWA = "05_pokrywa"
NOSNIK = "06_nosnik_paska"
ZLOZENIE = "00_zlozenie"
ENDER_DIR = "druk_ender3"     # komplet STL do druku na stole 220 x 220, każda część ≤ ~6 h

# Części dzielone (krótkie wydruki). Kolejność = rosnące X (rama, pokrywa: od lewej patrząc
# z przodu) albo rosnące Y (wkładka: od czoła w głąb kieszeni). Liczba nazw = liczba cięć + 1.
WKLADKA_CZ = ("01A_wkladka_czolo", "01B_wkladka_kolnierz", "01C_wkladka_tuleja_przod",
              "01D_wkladka_lapacze", "01E_wkladka_tyl")
RAMA_CZ = ("03A_rama_lewa", "03B_rama_prawa")
RAMA_L, RAMA_P = RAMA_CZ
LISTWA = "03C_listwa_gorna"   # górna półka ramy dzielonej jako osobny wydruk (patrz build_tab_strip)
POKRYWA_CZ = ("05A_pokrywa_lewa", "05B_pokrywa_srodek", "05C_pokrywa_prawa")

# Komplet do druku na Ender-3 (stół 220 x 220): zamiast pełnej wkładki, ramy i pokrywy ich części
ENDER_SET = WKLADKA_CZ + (LAPACZ_L, LAPACZ_P) + RAMA_CZ + (LISTWA, TULEJKA) + POKRYWA_CZ + (NOSNIK,)

# numer -> nazwa części (do tabel, podpisów na podglądach i LISTA_CZESCI.txt)
PART_NUMBERS: dict[str, str] = {
    "01": "Wkładka DIN",
    "02": "Łapacz",
    "03": "Rama",
    "04": "Tulejka dystansowa ekranu",
    "05": "Pokrywa tylna z szynami",
    "06": "Nośnik paska",
}

# plik (bez rozszerzenia) -> (szt. do druku, ułożenie na stole)
PARTS: dict[str, tuple[int, str]] = {
    WKLADKA: (1, "czołem w dół (tuleja pionowo)"),
    LAPACZ_L: (1, "przodem ramienia w dół (płasko)"),
    LAPACZ_P: (1, "przodem ramienia w dół (płasko)"),
    RAMA: (1, "licem w dół"),
    TULEJKA: (4, "pionowo"),
    POKRYWA: (1, "stroną wewnętrzną w dół (szyny do góry)"),
    NOSNIK: (1, "stojąco, spodem (otwory pod wkręty) na stole"),
}
for _n in WKLADKA_CZ:
    PARTS[_n] = (1, "stroną bliżej czoła w dół (pióro do góry)")
PARTS[WKLADKA_CZ[0]] = (1, "czołem w dół (pióro do góry)")
PARTS[WKLADKA_CZ[-1]] = (1, "stroną bliżej czoła w dół (wpust na stole)")
for _n in RAMA_CZ:
    PARTS[_n] = (1, "TYŁEM w dół, lico do góry (rama dzielona; podpory od stołu)")
PARTS[LISTWA] = (1, "płasko, spodem w dół (ogony do przodu)")
for _n in POKRYWA_CZ:
    PARTS[_n] = (1, "stroną wewnętrzną w dół (pokrywa dzielona)")

# opis części dzielonych (do tabel i LISTA_CZESCI.txt)
_PIECE_TITLES = {
    "01A": " — część 1/5: czoło z gniazdami szyn",
    "01B": " — część 2/5: kołnierz z uszami",
    "01C": " — część 3/5: tuleja (przód)",
    "01D": " — część 4/5: tuleja z obudowami łapaczy",
    "01E": " — część 5/5: tył z tuleją rozpórki",
    "03A": " — połówka lewa (patrząc z przodu)",
    "03B": " — połówka prawa (patrząc z przodu)",
    "03C": " — listwa górna (nad pokrywą, wkręty M3 z góry)",
    "05A": " — część lewa (patrząc z przodu)",
    "05B": " — część środkowa",
    "05C": " — część prawa (patrząc z przodu)",
}

def part_number(name: str) -> str:
    """Numer części z nazwy pliku: '02L_lapacz_lewy' -> '02' (pierwsze dwie cyfry)."""
    nr = name[:2]
    if nr not in PART_NUMBERS and nr != ZLOZENIE[:2]:
        raise KeyError(f"nazwa bez numeru części: {name!r}")
    return nr


def part_tag(name: str) -> str:
    """Pełne oznaczenie z nazwy pliku: '02L_lapacz_lewy' -> '02L', '03_rama' -> '03'."""
    return name.split("_", 1)[0]


_SUFFIX = {"L": " lewy", "P": " prawy"}


def part_title(name: str) -> str:
    """Nazwa do opisu: '02L_lapacz_lewy' -> 'Łapacz lewy', '03B_rama_srodek' -> 'Rama — część środkowa…'."""
    tag = part_tag(name)
    return PART_NUMBERS[part_number(name)] + _PIECE_TITLES.get(tag, _SUFFIX.get(tag[2:], ""))


# ----------------------------------------------------------------------
# Pomocnicze prymitywy (wszystko w globalnych współrzędnych)
# ----------------------------------------------------------------------
def box(x0, x1, y0, y1, z0, z1) -> Part:
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    z0, z1 = sorted((z0, z1))
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) * Box(x1 - x0, y1 - y0, z1 - z0)


def prism_z(pts, z0, z1) -> Part:
    """Wielokąt (x, y) wyciągnięty wzdłuż Z."""
    return extrude(Plane.XY.offset(z0) * Polygon(*pts, align=None), amount=z1 - z0, dir=(0, 0, 1))


def prism_y(pts_xz, y0, y1) -> Part:
    """Wielokąt (x, z) wyciągnięty wzdłuż Y od y0 do y1."""
    pl = Plane(origin=(0, y0, 0), x_dir=(1, 0, 0), z_dir=(0, 1, 0))
    return extrude(pl * Polygon(*[(x, -z) for x, z in pts_xz], align=None), amount=y1 - y0, dir=(0, 1, 0))


def prism_x(pts_yz, x0, x1) -> Part:
    """Wielokąt (y, z) wyciągnięty wzdłuż X od x0 do x1."""
    pl = Plane(origin=(x0, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0))
    return extrude(pl * Polygon(*pts_yz, align=None), amount=x1 - x0, dir=(1, 0, 0))


def rounded_y(x0, x1, z0, z1, r, y0, y1) -> Part:
    """Prostokąt x0..x1 × z0..z1 z narożnikami zaokrąglonymi R = ``r`` (widok z przodu),
    wyciągnięty wzdłuż Y od y0 do y1 (otwór panelu, obrys panelu i nośnika)."""
    w, h = x1 - x0, z1 - z0
    pl = Plane(origin=((x0 + x1) / 2, y0, (z0 + z1) / 2), x_dir=(1, 0, 0), z_dir=(0, 1, 0))
    if r <= 0:
        return box(x0, x1, y0, y1, z0, z1)
    return extrude(pl * RectangleRounded(w, h, min(r, w / 2 - 0.01, h / 2 - 0.01)), amount=y1 - y0)


def cyl_y(x, z, d, y0, y1) -> Part:
    y0, y1 = sorted((y0, y1))
    return Pos(x, y0, z) * Rot(-90, 0, 0) * Cylinder(
        d / 2, y1 - y0, align=(Align.CENTER, Align.CENTER, Align.MIN))


def cyl_z(x, y, d, z0, z1) -> Part:
    return Pos(x, y, z0) * Cylinder(d / 2, z1 - z0, align=(Align.CENTER, Align.CENTER, Align.MIN))


def cyl_x(y, z, d, x0, x1) -> Part:
    x0, x1 = sorted((x0, x1))
    return Pos(x0, y, z) * Rot(0, 90, 0) * Cylinder(
        d / 2, x1 - x0, align=(Align.CENTER, Align.CENTER, Align.MIN))


def cone_y(x, z, d0, d1, y0, y1) -> Part:
    """Stożek wzdłuż +Y: średnica d0 przy y0, d1 przy y1."""
    return Pos(x, y0, z) * Rot(-90, 0, 0) * Cone(
        d0 / 2, d1 / 2, y1 - y0, align=(Align.CENTER, Align.CENTER, Align.MIN))


def stadium_y(x, z, w, h, y0, y1) -> Part:
    """Otwór „fasolka” (prostokąt z zaokrąglonymi końcami) w płaszczyźnie XZ, przez Y."""
    r = min(w, h) / 2 - 1e-3
    pl = Plane(origin=(x, y0, z), x_dir=(1, 0, 0), z_dir=(0, 1, 0))
    return extrude(pl * RectangleRounded(w, h, r), amount=y1 - y0)


def rrect_y(x, z, w, h, r, y0, y1) -> Part:
    pl = Plane(origin=(x, y0, z), x_dir=(1, 0, 0), z_dir=(0, 1, 0))
    return extrude(pl * RectangleRounded(w, h, r), amount=y1 - y0)


def hex_y(x, z, af, y0, y1) -> Part:
    """Gniazdo sześciokątne (nakrętka) o rozmiarze pod klucz ``af`` wzdłuż Y."""
    r = af / 2 / math.cos(math.radians(30))
    pl = Plane(origin=(x, y0, z), x_dir=(1, 0, 0), z_dir=(0, 1, 0))
    return extrude(pl * RegularPolygon(r, 6, major_radius=True), amount=y1 - y0)


def _single(shape) -> Part:
    """Zwraca jedną bryłę (Part z jednym Solid)."""
    solids = shape.solids()
    if len(solids) == 1:
        return shape if isinstance(shape, Part) else Part(solids[0].wrapped)
    real = [s for s in solids if s.volume > 1.0]
    if len(real) != 1:
        raise ValueError(f"bryła rozpadła się na {len(real)} części — sprawdź parametry")
    return Part(real[0].wrapped)


def rail_poly(p: Params, x_c: float, grow: float = 0.0) -> list[tuple[float, float]]:
    """Pełny (symetryczny) profil szyny/gniazda w XY, w układzie złożenia."""
    half = p.rail_profile(grow)
    yb = p.cover_back_y
    right = [(x_c + x, yb + y) for x, y in half]
    left = [(x_c - x, yb + y) for x, y in reversed(half)]
    return right + left


# ----------------------------------------------------------------------
# USB-C ładowania panelu: wycięcia w półce i położenie wkrętów M3 pokrywy
# ----------------------------------------------------------------------
def usb_socket_xs(p: Params) -> list[float]:
    """Osie gniazd USB-C do wycięcia: usb_c_x i (usb_c_mirror) lustrzane -usb_c_x."""
    ux = p.usb_c_x
    if abs(ux) > p.bar_w / 2:
        raise ValueError(f"usb_c_x={ux} poza panelem (+/-{p.bar_w / 2})")
    xs = [ux]
    if p.usb_c_mirror and abs(ux) > 1e-9:
        xs.append(-ux)
    return xs


def usb_layouts(p: Params) -> dict:
    """Geometria kanałów kabla USB-C pod panelem (wspólna dla ramy, pokrywy i testów).

    Przy ``usb_c_mirror`` (i usb_c_x != 0) są DWA gniazda: w +usb_c_x i w -usb_c_x
    (nie wiadomo, po której stronie pokrętła jest gniazdo panelu).

    Zwraca słownik:
      sockets [dict]   — po jednym na gniazdo:
        x                — oś gniazda,
        slot   (x0, x1)  — wycięcie na wtyk kątowy (+/- usb_c_tol), otwarte też do PRZODU
                           (panel z wpiętym wtykiem wsuwa się od frontu),
        y0, z0           — początek gniazda w Y (od frontu panelu) i dno kanału,
        lane   (x0, x1, y1) albo None — kanał boczny pod panelem, gdy gniazdo jest daleko
                           od środka (kabel musi dojść do przelotu wkładki),
        cross  (x0, x1)  — gdzie kabel przechodzi przez pokrywę (wycięcie w dole pokrywy),
        target           — x, w którym kabel wchodzi w przelot wkładki,
      screws [x, x]    — osie wkrętów M3 pokrywy (odsunięte od WSZYSTKICH wycięć, jeśli trzeba).
    """
    xs = usb_socket_xs(p)
    lim = p.pocket_w / 2
    uw = p.usb_plug_w / 2 + p.usb_c_tol
    y0 = p.bar_front_y + p.usb_c_y - p.usb_plug_l / 2 - 1.0
    z0 = max(p.wall, p.bar_z0 - p.usb_plug_h - 0.5)
    cw = p.usb_cable_w
    tmax = p.passage_w / 2 - 12.0          # kabel musi trafić w przelot wkładki (z zaokrągleniami)
    m = p.insert_m3_d / 2 + 3.0            # odstęp wtopki M3 od wycięć
    screw_lim = lim - p.insert_m3_d / 2 - 1.0

    def clash(x, span):
        return span[0] - m < x < span[1] + m

    socks = []
    for ux in xs:
        socks.append({"x": ux, "slot": (max(ux - uw, -lim), min(ux + uw, lim)),
                      "target": max(-tmax, min(tmax, ux)), "y0": y0, "z0": z0})

    carrier = carrier_screw_xs(p, socks)
    # strefy zakazane dla wtopek M3 (wycięcia na wtyki + wkręty nośnika, scalone gdy się nakładają)
    zones = []
    spans = [s["slot"] for s in socks] + [(c - 1.0, c + 1.0) for c in carrier]
    for a0, a1 in sorted(spans):
        if zones and a0 - m <= zones[-1][1] + m:
            zones[-1] = (zones[-1][0], max(zones[-1][1], a1))
        else:
            zones.append((a0, a1))
    screws = []
    for sgn in (-1, 1):
        x = sgn * p.cover_screw_x
        for a0, a1 in zones:
            if clash(x, (a0, a1)):
                outer, inner = (a1 + m, a0 - m) if a0 + a1 >= 0 else (a0 - m, a1 + m)
                x = outer if abs(outer) <= screw_lim else inner
                break
        screws.append(x)

    for s in socks:
        ux, (a0, a1), target = s["x"], s["slot"], s["target"]
        lane = None
        if a0 > target - cw / 2 or a1 < target + cw / 2:
            lx0, lx1 = (target - cw / 2, a0 + 1.0) if ux > target else (a1 - 1.0, target + cw / 2)
            ly1 = p.cover_in_y + 0.5
            if any(clash(x, (lx0, lx1)) for x in screws):
                # wkręt nad kanałem: kanał boczny biegnie PRZED wtopką (bliżej frontu)
                ly1 = p.cover_in_y - p.insert_m3_l - 1.0 - 1.5
            if ly1 - y0 < cw:
                raise ValueError("USB-C: brak miejsca na kanał boczny przed wtopkami M3 — "
                                 "zmniejsz usb_c_tol albo zmień cover_screw_x")
            lane = (lx0, lx1, ly1)
            cross = (target - cw / 2, target + cw / 2)
        else:
            cross = (a0, a1)
        s["lane"], s["cross"] = lane, cross

    for x in screws:
        if abs(x) > screw_lim or any(clash(x, s["cross"]) or clash(x, s["slot"]) for s in socks) \
                or any(clash(x, (c - 1.0, c + 1.0)) for c in carrier):
            raise ValueError(f"USB-C: wkręt pokrywy x={x:.1f} koliduje z wycięciem — "
                             "zmniejsz usb_c_tol, wyłącz usb_c_mirror albo zmień cover_screw_x")
    if p.split_frame:
        spans = []
        for s in socks:
            spans += [s["slot"], s["cross"]] + ([s["lane"][:2]] if s["lane"] else [])
        spans += [(c - p.carrier_cbore_d / 2, c + p.carrier_cbore_d / 2) for c in carrier]
        # złącze: cięcie + jaskółczy ogon i kołek-wkręt na prawo od cięcia (do sx + 6)
        for sx in p.frame_split_xs:
            if any(sp[0] - 3 < sx + 10 and sp[1] + 3 > sx - 2 for sp in spans):
                raise ValueError(f"USB-C: wycięcie trafia w złącze ramy dzielonej x={sx:g} "
                                 "— zmień frame_split_xs")
    return {"sockets": socks, "screws": screws, "carrier": carrier}


def carrier_screw_xs(p: Params, socks: list[dict]) -> list[float]:
    """Osie wkrętów M3 nośnika panelu (od spodu ramy) — w stopkach poza uchwytem 175.

    Najbliżej ``carrier_screw_x``, ale z dala od wycięć USB-C w półce (wkręt musi iść
    przez pełny materiał półki). Gdy się nie da — ValueError z opisem."""
    lo = p.bracket_w / 2 + p.carrier_foot_gap + p.insert_m3_d / 2 + 2.0
    hi = p.bar_w / 2 - p.carrier_end_gap - p.insert_m3_d / 2 - 2.0
    if lo > hi:
        raise ValueError("nośnik: brak miejsca na stopki poza uchwytem — sprawdź bracket_w i bar_w")
    mc = p.carrier_cbore_d / 2 + 1.5
    spans = []
    cw = p.usb_cable_w
    for k in socks:
        (a0, a1), t = k["slot"], k["target"]
        # wycięcie na wtyk + kanał boczny/przejście kabla do przelotu (wszystko przez półkę)
        spans += [k["slot"], (min(a0, t - cw / 2) - 1.0, max(a1, t + cw / 2) + 1.0)]
    out = []
    for sgn in (-1, 1):
        cands = [lo + i * 0.25 for i in range(int((hi - lo) / 0.25) + 1)] + [hi]
        ok = [x for x in cands if not any(a - mc < sgn * x < b + mc for a, b in spans)]
        if not ok:
            raise ValueError("USB-C: wycięcie trafia w stopkę nośnika panelu (wkręty M3 od spodu) — "
                             "zmień usb_c_x/usb_c_tol albo carrier_screw_x")
        out.append(sgn * min(ok, key=lambda x: abs(x - p.carrier_screw_x)))
    return out


def usb_layout(p: Params) -> dict:
    """Zgodność wstecz: pierwsze (zmierzone) gniazdo + wspólne wkręty M3."""
    u = usb_layouts(p)
    return {**u["sockets"][0], "screws": u["screws"]}


# ----------------------------------------------------------------------
# Wybrzuszenie panelu przycisków (od spodu, wokół pokrętła)
# ----------------------------------------------------------------------
def bulge_half_w(p: Params, grow: float = 0.0) -> float:
    """Połowa szerokości wybrzuszenia (z łagodnym przejściem) na wysokości spodu panelu."""
    r, dz = p.bulge_r + grow, p.bulge_cz - p.bar_z0
    return math.sqrt(max(r * r - dz * dz, 0.0)) + p.bulge_blend


def bulge_solid(p: Params, y0: float, y1: float, grow: float = 0.0) -> Part:
    """Wybrzuszenie poniżej spodu panelu (z < bar_z0): walec + boki styczne do niego,
    zaczynające się ``bulge_blend`` dalej (łagodne przejście). ``grow`` = luz gniazda w półce.

    Obrys to jeden wielokąt (łuk z krótkich odcinków), a nie suma walca i skosów: łączenie
    brył stycznych do siebie w OpenCascade potrafi po cichu zgubić jeden bok."""
    r, hw, dz = p.bulge_r + grow, bulge_half_w(p, grow), p.bulge_cz - p.bar_z0
    # kąt (od osi X w dół) punktu styczności prostej wychodzącej z (hw, bar_z0) do walca
    a0 = math.atan2(dz, hw) + math.acos(min(1.0, r / math.hypot(hw, dz)))
    n = 48
    arc = [a0 + (math.pi - 2 * a0) * i / n for i in range(n + 1)]
    zt = p.bar_z0 + 0.01
    pts = [(-hw, zt), (hw, zt)] + [(r * math.cos(a), p.bulge_cz - r * math.sin(a)) for a in arc]
    # szkic w płaszczyźnie XZ (oś y szkicu = -Z)
    sketch = Plane(origin=(0, y0, 0), x_dir=(1, 0, 0), z_dir=(0, 1, 0)) \
        * Polygon(*[(x, -z) for x, z in pts], align=None)
    return extrude(sketch, amount=y1 - y0)


def check_bulge(p: Params) -> None:
    """Pod gniazdem na wybrzuszenie musi zostać ścianka, a złącze ramy omijać gniazdo."""
    if p.bulge_drop <= 0:
        return
    if p.bulge_floor < p.wall - 1e-9:
        raise ValueError(f"wybrzuszenie panelu: pod gniazdem zostaje {p.bulge_floor:.1f} mm półki "
                         f"(min. {p.wall:g}) — zwiększ bar_z0 albo zmniejsz bulge_clr")
    if p.split_frame:
        hw = bulge_half_w(p, p.bulge_clr)
        for sx in p.frame_split_xs:
            if sx - p.wall < hw and sx + 6.15 + p.wall > -hw:   # jaskółczy ogon: sx .. sx + 6
                raise ValueError(f"złącze ramy x = {sx:g} trafia w gniazdo na wybrzuszenie panelu "
                                 f"(±{hw:.1f}) — zmień frame_split_xs")


# ----------------------------------------------------------------------
# 03 — rama
# ----------------------------------------------------------------------
def build_frame_whole(p: Params = DEFAULT, tab: bool = True) -> Part:
    """Rama w całości. ``tab=False``: bez górnej półki wystającej do tyłu (ta jest wtedy
    osobną listwą 03C, :func:`build_tab_strip`) — tył ramy jest płaski i może leżeć na stole."""
    check_bulge(p)
    W, H = p.frame_w, p.frame_h
    y0, y1 = p.frame_y0, p.cover_back_y
    pw2 = p.pocket_w / 2

    # obrys zewnętrzny powiększony o zapas na szlif (boki, góra, ew. dół); promień narożników
    # rośnie o tyle samo, żeby po zeszlifowaniu zapasu wyszedł nominalny corner_r
    sa, sb = p.sand_allow, p.sand_allow_bottom
    body = box(-W / 2 - sa, W / 2 + sa, y0, y1, -sb, H + sa)
    body = fillet(body.edges().filter_by(Axis.Y), p.corner_r + sa)
    front = body.faces().sort_by(Axis.Y)[0]
    # fazka (rama w całości leży nią na stole); powiększona o zapas, żeby płaszczyzna fazki
    # była ta sama co bez zapasu (po szlifie boków fazka ma nominalne front_chamfer)
    body = chamfer(front.edges(), p.front_chamfer + sa)
    try:
        back = body.faces().sort_by(Axis.Y)[-1]
        body = fillet(back.edges(), p.back_fillet)
    except Exception:  # pragma: no cover - kosmetyka
        pass

    top_in = p.glass_z1 + p.glass_clr
    # górna ścianka wystaje do tyłu nad pogrubiony pas pokrywy (wkręty M3 z góry)
    if tab:
        body = body + box(-pw2, pw2, y1 - 0.5, y1 + p.top_tab_d, top_in, H)
    cuts = [
        # wnętrze: kieszeń szyby + strefa panelu (otwarte od tyłu)
        box(-pw2, pw2, y0 + p.lip_t, y1 + 1, p.bar_z0, top_in),
        # za półką (pod pokrywą) tylko dolna ścianka
        box(-pw2, pw2, p.cover_in_y, y1 + 1, p.wall, p.bar_z0 + 1),
        # rowek na górną krawędź pokrywy
        box(-pw2, pw2, p.cover_in_y - 0.2, y1 + p.top_tab_d + 1, top_in - 0.01, top_in + p.groove_depth),
        # otwór na panel przycisków; narożniki zaokrąglone jak panel (bar_corner_r + luz)
        rounded_y(-(p.bar_w / 2 + p.bar_clr), p.bar_w / 2 + p.bar_clr, p.bar_z0, p.bar_open_z1,
                  p.bar_corner_r + p.bar_clr if p.bar_corner_r > 0 else 0, y0 - 1, y0 + p.lip_t + 0.01),
        # pokrętło Ø40: wycięcie + stożkowe podcięcie na palce
        cyl_y(0, p.knob_cz, p.knob_cut_d, y0 - 1, y0 + p.lip_t),
        cone_y(0, p.knob_cz, p.knob_cut_d + 2 * p.knob_relief + 2, p.knob_cut_d,
               y0 - 1, y0 + p.knob_relief),
    ]
    # gniazdo na wybrzuszenie panelu: otwarte do przodu (panel wsuwa się od frontu), z tyłu
    # kończy się za panelem — pod nośnikiem 06 półka zostaje pełna i spina ramę
    if p.bulge_drop > 0:
        cuts.append(bulge_solid(p, y0 - 1, p.bar_back_y + 1.0, p.bulge_clr))
    # okno ekranu z fazką od frontu
    ww = p.glass_w - 2 * p.lip_overlap
    wh = p.glass_h - 2 * p.lip_overlap
    wz = (p.glass_z0 + p.glass_z1) / 2
    cuts.append(box(-ww / 2, ww / 2, y0 - 1, y0 + p.lip_t + 0.01, wz - wh / 2, wz + wh / 2))
    ch = p.window_chamfer
    cuts.append(extrude(Plane(origin=(0, y0 - 0.01, wz), x_dir=(1, 0, 0), z_dir=(0, 1, 0))
                        * RectangleRounded(ww + 2 * ch, wh + 2 * ch, 0.5),
                        amount=ch, taper=45))
    # gniazdo USB-C pod panelem (+/- usb_c_tol): otwarte do przodu (panel z wpiętym
    # wtykiem wsuwa się od frontu) i do tyłu (kanał do pokrywy); ew. kanał boczny
    # (przy usb_c_mirror dwa gniazda, lustrzane względem pokrętła)
    u = usb_layouts(p)
    zt = p.bar_z0 + 0.01
    for k in u["sockets"]:
        cuts.append(box(*k["slot"], y0 - 1, p.cover_in_y + 0.5, k["z0"], zt))
        if k["lane"]:
            lx0, lx1, ly1 = k["lane"]
            cuts.append(box(lx0, lx1, k["y0"], ly1, k["z0"], zt))
            cuts.append(box(*k["cross"], k["y0"], p.cover_in_y + 0.5, k["z0"], zt))
    # otwory M3 w górnej półce (wkręty z góry w pas pokrywy)
    for sx in p.top_screw_xs:
        cuts.append(cyl_z(sx, p.top_screw_y, p.screw_m3_clear, top_in - 1, H + 1))
    # wtopki M3 w tylnym czole półki (wkręty pokrywy)
    for sx in u["screws"]:
        cuts.append(cyl_y(sx, p.cover_screw_z, p.insert_m3_d,
                          p.cover_in_y - p.insert_m3_l - 1.0, p.cover_in_y + 0.01))
    # wkręty M3 nośnika panelu: od spodu przez półkę (łeb schowany w pogłębieniu)
    for cx in u["carrier"]:
        cuts.append(cyl_z(cx, p.carrier_screw_y, p.screw_m3_clear, -1, p.bar_z0 + 0.01))
        cuts.append(cyl_z(cx, p.carrier_screw_y, p.carrier_cbore_d, -1, p.carrier_cbore_h))

    for c in cuts:
        body = body - c

    # półka pod dolną krawędzią szyby (nad panelem)
    ledge_y1 = y0 + p.lip_t + p.foam_t + p.glass_t + 2.0
    body = body + box(-pw2, pw2, y0 + p.lip_t - 0.01, ledge_y1, p.bar_open_z1,
                      p.glass_z0 - p.glass_clr)
    return _single(body)


def _dovetails(p: Params, sx: float, grow: float = 0.0) -> list[Part]:
    """Wypusty „jaskółczy ogon” na styku części ramy w x = ``sx`` (wsuwane pionowo).

    Wychodzą z części po lewej (x < sx) w część po prawej."""
    yc = p.frame_y0 + 12.0
    root, tip, ln = 8.0 / 2 + grow, 12.0 / 2 + grow, 6.0 + grow
    pts = [(sx - 0.5, yc - root), (sx + ln, yc - tip), (sx + ln, yc + tip), (sx - 0.5, yc + root)]
    top_in = p.glass_z1 + p.glass_clr
    return [prism_z(pts, -1, p.bar_z0 - 0.01),
            prism_z(pts, top_in, p.frame_h + 1)]


def _check_cuts(xs: tuple, names: tuple, what: str) -> None:
    """Cięcia rosnąco i tyle, ile nazw części - 1."""
    if len(xs) != len(names) - 1 or list(xs) != sorted(xs):
        raise ValueError(f"{what}: podaj {len(names) - 1} cięcia rosnąco (są: {xs})")


def _tab_tongues(p: Params, grow: float = 0.0) -> list[Part]:
    """Jaskółcze ogony listwy 03C (pionowe graniastosłupy, w pozycji złożenia).

    Nasada przy tylnej ścianie ramy (y = cover_back_y), koniec ``tab_tongue_l`` w głąb ramy —
    szerszy, więc listwa wsunięta z góry nie odjedzie do tyłu. ``grow`` = luz gniazda.
    Wysokość: od dna rowka pokrywy do wierzchu ramy (gniazdo przechodzi na wylot)."""
    y1 = p.cover_back_y
    r, t = p.tab_tongue_w[0] / 2 + grow, p.tab_tongue_w[1] / 2 + grow
    tip = y1 - p.tab_tongue_l - grow
    z0 = p.glass_z1 + p.glass_clr + p.groove_depth
    out = []
    for x in p.tab_tongue_xs:
        pts = [(x - r, y1 + 0.5), (x - r, y1), (x - t, tip), (x + t, tip), (x + r, y1), (x + r, y1 + 0.5)]
        out.append(prism_z(pts, z0 - (1.0 if grow else 0.0), p.frame_h + (1.0 if grow else 0.0)))
    return out


def check_tab_strip(p: Params) -> None:
    """Ogony listwy 03C: w strefie rowka pokrywy (tam ścianka jest cienka i otwarta od dołu),
    z dala od wkrętów M3 z góry i od cięć ramy."""
    t = p.tab_tongue_w[1] / 2 + p.tab_fit
    if p.cover_back_y - p.tab_tongue_l - p.tab_fit < p.cover_in_y - 0.2 + 0.2:
        raise ValueError("tab_tongue_l: ogon listwy 03C wychodzi poza rowek pokrywy")
    for x in p.tab_tongue_xs:
        for sx in p.top_screw_xs:
            if abs(x - sx) < t + p.screw_m3_clear / 2 + 2.0:
                raise ValueError(f"ogon listwy 03C w x = {x:g} koliduje z wkrętem M3 w x = {sx:g}")
        for cx in p.frame_split_xs:
            if abs(x - cx) < t + 2.0:
                raise ValueError(f"ogon listwy 03C w x = {x:g} na cięciu ramy x = {cx:g}")
        if abs(x) + t > p.pocket_w / 2 - 2.0:
            raise ValueError(f"ogon listwy 03C w x = {x:g} za blisko boku ramy")


def build_tab_strip(p: Params = DEFAULT) -> Part:
    """03C — listwa górna ramy dzielonej: to, co w ramie w całości jest górną ścianką
    wystającą do tyłu nad pas pokrywy (z otworami na 3 wkręty M3), + jaskółcze ogony
    wsuwane z góry w gniazda obu połówek. Pozycja złożenia; drukowana płasko."""
    check_tab_strip(p)
    pw2 = p.pocket_w / 2
    y1 = p.cover_back_y
    z0 = p.glass_z1 + p.glass_clr + p.groove_depth
    strip = box(-pw2, pw2, y1 + p.tab_fit, y1 + p.top_tab_d, z0, p.frame_h)
    for t in _tab_tongues(p):
        strip = strip + t
    for sx in p.top_screw_xs:
        strip = strip - cyl_z(sx, p.top_screw_y, p.screw_m3_clear, z0 - 1, p.frame_h + 1)
    return _single(strip)


def build_frame_tabless(p: Params = DEFAULT) -> Part:
    """Rama w całości bez górnej półki, z gniazdami na ogony listwy 03C (przed cięciem na
    03A/03B; też źródło próbek pasowania T1–T3)."""
    check_tab_strip(p)
    body = build_frame_whole(p, tab=False)
    for t in _tab_tongues(p, grow=p.tab_fit):
        body = body - t
    return _single(body)


def build_frame(p: Params = DEFAULT) -> list[Part]:
    """Rama: jedna bryła albo (split_frame=True) części RAMA_CZ od lewej (patrząc z przodu).

    Na każdym cięciu: jaskółczy ogon u dołu (półka pod panelem) i u góry (nad szybą),
    z części lewej w prawą (luz 0.15 mm na stronę), oraz otwór na wkręt 3x10 od dołu
    (i opcjonalny 3x4 od góry) przez wypust — sklejane. Górna półka jest wtedy osobną
    listwą 03C (gniazda na jej ogony w obu częściach), żeby części leżały tyłem na stole."""
    if not p.split_frame:
        return [build_frame_whole(p)]
    whole = build_frame_tabless(p)
    xs = tuple(p.frame_split_xs)
    _check_cuts(xs, RAMA_CZ, "frame_split_xs")
    big = 1000
    edges = (-big,) + xs + (big,)
    pieces = []
    for k in range(len(edges) - 1):
        a, b = edges[k], edges[k + 1]
        piece = whole & box(a, b, -big, big, -big, big)
        if k > 0:                       # wpust od lewej strony (cięcie a)
            for t in _dovetails(p, a, grow=0.15):
                piece = piece - t
        if k < len(edges) - 2:          # wypust w prawo (cięcie b)
            for t in _dovetails(p, b):
                piece = piece + (t & whole)
        pieces.append(piece)
    # otwory na wkręty-kołki M3 (2.5 mm) w wypustach: od dołu i od góry
    pin_y = p.frame_y0 + 12.0
    out = []
    for piece in pieces:
        for sx in xs:
            for c in (cyl_z(sx + 6.0, pin_y, 2.5, -1, p.bar_z0 - 2),                 # wkręt 3x10 od dołu
                      cyl_z(sx + 6.0, pin_y, 2.5, p.frame_h - 3.5, p.frame_h + 1)):  # 3x4 od góry (opcja)
                piece = piece - c
        out.append(_single(piece))
    return out


# ----------------------------------------------------------------------
# 05 — pokrywa tylna z szynami
# ----------------------------------------------------------------------
def build_cover(p: Params = DEFAULT) -> Part:
    cw2 = p.pocket_w / 2 - p.cover_fit
    yi, yb = p.cover_in_y, p.cover_back_y
    z0 = p.wall + p.cover_fit
    z1 = p.top_band_z1
    body = box(-cw2, cw2, yi, yb, z0, z1)
    body = chamfer(body.faces().sort_by(Axis.Y)[0].edges(), p.first_layer_chamfer)

    # szyny „T” (profil z fazami 45 st.)
    adds = []
    for sx in (-p.rail_x, p.rail_x):
        pts = rail_poly(p, sx)
        pts = [(x, y - 0.5) if abs(y - yb) < 1e-6 else (x, y) for x, y in pts]  # wtop w płytę
        adds.append(prism_z(pts, p.rail_z0, p.rail_z1))
    # żebra usztywniające (tylko nad kieszenią DIN, z dala od wkładki)
    rz0 = p.din_h + 3.0
    rib_y = (yb - 0.5, yb + p.rib_h)
    for rx in (30.0, 85.0, 120.0):
        for s in (-1, 1):
            adds.append(box(s * rx - p.rib_t / 2, s * rx + p.rib_t / 2, *rib_y, rz0, z1 - 3))
    for rz in (rz0 + 2, 110.0, z1 - 9.0):
        adds.append(box(-cw2 + 3, cw2 - 3, *rib_y, rz - p.rib_t / 2, rz + p.rib_t / 2))
    # górny pas pogrubiony do tyłu (pod półką ramy, wtopki M3 na wkręty z góry)
    adds.append(box(-cw2, cw2, yb - 0.5, yb + p.top_tab_d - p.cover_fit, z1 - p.top_band_h, z1))
    # tuleje odbojników (gumowe nóżki M4 na dolnej części zegarów)
    for s in (-1, 1):
        adds.append(cyl_y(s * p.bumper_x, p.bumper_z, p.bumper_boss_d, yb - 0.5, yb + p.bumper_boss_l))
    for a in adds:
        body = body + a

    cuts = []
    for s in (-1, 1):
        # wtopka M4 w dolnym końcu szyny (śruba blokująca od dołu wkładki)
        cuts.append(cyl_z(s * p.rail_x, p.lock_y, p.lock_insert_d,
                          p.rail_z0 - 1, p.rail_z0 + p.lock_insert_l))
        # wtopki odbojników
        cuts.append(cyl_y(s * p.bumper_x, p.bumper_z, 5.6, yb + p.bumper_boss_l - 9.0,
                          yb + p.bumper_boss_l + 1))
        # okna na tuleje M4 nośnika panelu (nakrętki uchwytu 175 siedzą w tulejach nośnika)
        bx = s * p.bracket_hole_spacing / 2
        cuts.append(cyl_y(bx, p.bracket_cz, p.carrier_boss_d + 2 * p.carrier_boss_clr, yi - 1, yb + 1))
    u = usb_layouts(p)
    for sx in u["screws"]:
        # wkręty M3 dół pokrywy -> półka ramy
        cuts.append(cyl_y(sx, p.cover_screw_z, p.screw_m3_clear, yi - 1, yb + 1))
    for sx in p.top_screw_xs:
        # wtopki M3 w górnym pasie (wkręty z góry przez półkę ramy)
        cuts.append(cyl_z(sx, p.top_screw_y, p.insert_m3_d, z1 - p.insert_m3_l - 1.0, z1 + 1))
    # fasolki M2.5 na słupki ekranu
    for x, z in p.standoffs():
        cuts.append(stadium_y(x, z, p.standoff_hole, p.standoff_hole + 2 * p.standoff_slot,
                              yi - 1, yb + 1))
    # otwór kablowy (HDMI/USB/zasilanie + przewody panelu)
    cuts.append(stadium_y(0, (p.cable_z0 + p.cable_z1) / 2, p.cable_w, p.cable_z1 - p.cable_z0,
                          yi - 1, yb + 1))
    # okna na wtyki kątowe (złącza na prawej krawędzi płytki, patrząc z przodu);
    # mostek wokół górnego prawego słupka zostaje
    if p.conn_window:
        for a, b in conn_windows(p):
            cuts.append(box(a[0], b[0], yi - 1, yb + p.rib_h + 1, a[1], b[1]))
    # wycięcia na kabel USB-C ładowania panelu (dół pokrywy) — po jednym na gniazdo
    for k in u["sockets"]:
        cuts.append(box(*k["cross"], yi - 1, yb + 1, z0 - 1, p.bar_z0))
    for c in cuts:
        body = body - c
    return _single(body)


COVER_TAB = (8.0, 12.0, 6.0)   # wpust złącza pokrywy: szerokość u nasady, na końcu, długość [mm]


def _cover_tabs(p: Params, sx: float, grow: float = 0.0) -> list[Part]:
    """Wpusty „jaskółczy ogon” w płaszczyźnie pokrywy (XZ), przez całą grubość w Y, na
    cięciu ``sx``.

    Wychodzą z części po lewej w część po prawej. Części składa się, dociskając je do
    siebie prostopadle do płyty (wzdłuż Y) — wpust blokuje X i Z, klej trzyma Y."""
    root, tip, ln = COVER_TAB[0] / 2 + grow, COVER_TAB[1] / 2 + grow, COVER_TAB[2] + grow
    y0, y1 = p.cover_in_y - 1, p.cover_back_y + p.top_tab_d + 1
    out = []
    for zc in p.cover_tab_zs:
        pts = [(sx - 0.5, zc - root), (sx + ln, zc - tip), (sx + ln, zc + tip), (sx - 0.5, zc + root)]
        out.append(prism_y(pts, y0, y1))
    return out


def cover_features(p: Params) -> list[tuple[str, tuple[float, float], tuple[float, float]]]:
    """Elementy pokrywy, których nie wolno przeciąć złączem: (opis, (x0, x1), (z0, z1))."""
    feats = []
    for s in (-1, 1):
        xs = [x for x, _y in rail_poly(p, s * p.rail_x)]
        feats.append(("szyna", (min(xs), max(xs)), (p.rail_z0, p.rail_z1)))
        r = p.carrier_boss_d / 2 + p.carrier_boss_clr
        bx = s * p.bracket_hole_spacing / 2
        feats.append(("okno tulei uchwytu", (bx - r, bx + r), (p.bracket_cz - r, p.bracket_cz + r)))
        rb = p.bumper_boss_d / 2
        feats.append(("tuleja odbojnika", (s * p.bumper_x - rb, s * p.bumper_x + rb),
                      (p.bumper_z - rb, p.bumper_z + rb)))
    u = usb_layouts(p)
    for sx in u["screws"]:
        r = p.screw_m3_clear / 2 + 1.5
        feats.append(("wkręt dolny M3", (sx - r, sx + r), (p.cover_screw_z - r, p.cover_screw_z + r)))
    for sx in p.top_screw_xs:
        r = p.insert_m3_d / 2 + 1.5
        feats.append(("wtopka górna M3", (sx - r, sx + r), (p.top_band_z1 - p.top_band_h, p.top_band_z1)))
    for k in u["sockets"]:
        feats.append(("wycięcie USB-C", k["cross"], (-1.0, p.bar_z0)))
    feats.append(("otwór kablowy", (-p.cable_w / 2, p.cable_w / 2), (p.cable_z0, p.cable_z1)))
    for x, z in p.standoffs():
        r = p.standoff_hole / 2 + p.standoff_slot + 1.5
        feats.append(("słupek ekranu", (x - r, x + r), (z - r, z + r)))
    if p.conn_window:
        for a, b in conn_windows(p):
            feats.append(("okno złączy", (a[0], b[0]), (a[1], b[1])))
    return feats


def check_cover_split(p: Params) -> None:
    """Cięcia pokrywy i wpusty z dala od szyn, otworów i wkrętów; wszystkie części mieszczą
    się na stole i każda ma własny wkręt do ramy. ValueError z opisem, gdy nie."""
    xs = tuple(p.cover_split_xs)
    _check_cuts(xs, POKRYWA_CZ, "cover_split_xs")
    cw2 = p.pocket_w / 2 - p.cover_fit
    _r, tip, ln = (v / 2 if i < 2 else v for i, v in enumerate(COVER_TAB))
    z0, z1 = p.wall + p.cover_fit, p.top_band_z1
    gap = 1.5   # min. materiał między złączem a elementem
    for s in xs:
        for what, (a, b), (za, zb) in cover_features(p):
            if a - gap < s < b + gap:
                raise ValueError(f"pokrywa dzielona: cięcie x={s:g} trafia w: {what} ({a:.1f}..{b:.1f}) "
                                 "— zmień cover_split_xs")
            for zc in p.cover_tab_zs:
                if a - gap < s + ln and b + gap > s - 0.5 and za - gap < zc + tip and zb + gap > zc - tip:
                    raise ValueError(f"pokrywa dzielona: wpust z={zc:g} (cięcie x={s:g}) trafia w: {what} — "
                                     "zmień cover_tab_zs albo cover_split_xs")
    for zc in p.cover_tab_zs:
        if not (z0 + tip + 2 <= zc <= z1 - tip - 2):
            raise ValueError(f"pokrywa dzielona: wpust z={zc:g} poza płytą pokrywy")
    u = usb_layouts(p)
    screws = list(u["screws"]) + list(p.top_screw_xs)
    edges = (-cw2,) + xs + (cw2,)
    lim = max(p.bed_x, p.bed_y) - 2 * p.brim_margin
    for a, b in zip(edges, edges[1:]):
        if not any(a < x < b for x in screws):
            raise ValueError(f"pokrywa dzielona: część x {a:.1f}..{b:.1f} nie ma własnego wkrętu do ramy "
                             "— zmień cover_split_xs")
        if b - a + COVER_TAB[2] > lim:
            raise ValueError(f"pokrywa dzielona: część {b - a:.1f} mm nie mieści się na stole "
                             "— zmień cover_split_xs")


def build_cover_split(p: Params = DEFAULT) -> list[Part]:
    """Pokrywa w częściach POKRYWA_CZ od lewej (patrząc z przodu), złącza z jaskółczych
    ogonów w płycie (luz 0.15 mm na stronę, sklejane)."""
    check_cover_split(p)
    whole = build_cover(p)
    big = 1000
    edges = (-big,) + tuple(p.cover_split_xs) + (big,)
    out = []
    for k in range(len(edges) - 1):
        a, b = edges[k], edges[k + 1]
        piece = whole & box(a, b, -big, big, -big, big)
        if k > 0:
            for t in _cover_tabs(p, a, grow=0.15):
                piece = piece - t
        if k < len(edges) - 2:
            for t in _cover_tabs(p, b):
                piece = piece + (t & whole)
        out.append(_single(piece))
    return out


def conn_windows(p: Params) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Prostokąty (x0, z0), (x1, z1) okien złączy w pokrywie."""
    x0 = p.glass_w / 2 - p.pcb_x0 + p.conn_win_margin
    x1 = p.pocket_w / 2 - p.cover_fit - 3.0
    z0 = p.glass_z1 - p.pcb_y1 - 2.0
    z1 = p.glass_z1 - p.pcb_y0 - 0.5
    keep = []
    for sx, sz in p.standoffs():
        if x0 - 5 < sx < x1 + 5 and z0 < sz < z1:
            r = p.standoff_hole / 2 + p.standoff_slot + 2.5
            keep.append((sz - r, sz + r))
    out, zc = [], z0
    for k0, k1 in sorted(keep):
        if k0 - zc > 5:
            out.append(((x0, zc), (x1, k0)))
        zc = k1
    if z1 - zc > 5:
        out.append(((x0, zc), (x1, z1)))
    return out


# ----------------------------------------------------------------------
# 01 — wkładka DIN
# ----------------------------------------------------------------------
def rot_side(shape, p: Params, side: int):
    """Geometria prawego łapacza -> lewy: obrót o 180 st. wokół osi Y przez (0, H/2).

    Przy dokręcaniu (śruba w prawo, patrząc od czoła) ramię obraca się zgodnie z ruchem
    wskazówek zegara: prawe z GÓRY na prawo, lewe z DOŁU na lewo — stąd obrót, nie lustro."""
    if side > 0:
        return shape
    h = p.sleeve_h / 2
    return Pos(0, 0, h) * Rot(0, 180, 0) * Pos(0, 0, -h) * shape


def claw_arm_box(p: Params, deg: float, y0: float, y1: float, c: float = 0.0) -> Part:
    """Prostopadłościan ramienia prawego łapacza obróconego o ``deg`` (0 = na prawo,
    90 = do góry), powiększony o luz ``c``, w zakresie Y y0..y1."""
    xs, zs = p.claw_axis(+1)
    hw = p.claw_arm_w / 2 + c
    local = box(-c, p.claw_arm_l + c, y0, y1, -hw, hw)
    return Pos(xs, 0, zs) * Rot(0, -deg, 0) * local


def claw_sweep(p: Params, y0: float, y1: float, c: float | None = None,
               y_slot: float | None = None) -> Part:
    """Kanał obrotu prawego ramienia łapacza: od pozycji schowanej (claw_retract_deg, do góry
    i lekko do środka) do poziomej na zewnątrz (0 st.), w zakresie Y y0..y1, z luzem.
    Krawędzie kanału są ogranicznikami obrotu (0 st. i claw_retract_deg).

    ``y_slot`` (< y0): tylko szczelina POZIOMA (0 st.) sięga do przodu aż do y_slot — ramię,
    które się nie obróciło, nie pojedzie do przodu (od razu staje, nie udaje docisku)."""
    c = p.claw_clr if c is None else c
    xs, zs = p.claw_axis(+1)
    r = p.claw_arm_l + c
    hw = p.claw_arm_w / 2 + c
    quarter = cyl_y(xs, zs, 2 * r, y0, y1) & box(xs, xs + r + 1, y0 - 1, y1 + 1, zs, zs + r + 1)
    ys = y0 if y_slot is None else y_slot
    out = quarter + box(xs - 0.01, xs + r + 3.0, ys, y1, zs - hw, zs + hw)   # poziomo (0 st.) + okno
    deg = 90.0
    while True:
        out = out + claw_arm_box(p, deg, y0, y1, c)
        if deg >= p.claw_retract_deg:
            break
        deg = min(deg + 5.0, p.claw_retract_deg)
    return out


def claw_housing_box(p: Params) -> tuple[float, float, float, float]:
    """Obudowa prawego łapacza: (x0, y0, y1, yf) — od x0 do ściany bocznej, Y y0..y1;
    yf = przód kanału ramienia (= tył przedniej ścianki z otworem na śrubę)."""
    xs, _ = p.claw_axis(+1)
    x0 = xs - p.claw_hub_d / 2 - p.claw_clr - p.claw_housing_wall
    yf = p.claw_y_min - p.claw_clr
    y0 = yf - p.claw_housing_wall
    y1 = p.claw_y_swing + p.claw_hub_l + p.claw_clr + 1.0
    return x0, y0, y1, yf


def claw_channel_cuts(p: Params) -> list[Part]:
    """Wycięcia w tulei dla prawego łapacza (lewy = rot_side): obrót, wkładanie, piasta, śruba."""
    _hx0, _hy0, hy1, yf = claw_housing_box(p)
    xs, zs = p.claw_axis(+1)
    ya = p.claw_y_swing + p.claw_arm_t + p.claw_clr
    yr = p.claw_y_rot
    return [
        claw_sweep(p, yr, ya, y_slot=yf),                                 # obrót ramienia + okno
        claw_arm_box(p, p.claw_retract_deg, yr, hy1 + 1, p.claw_clr),    # wkładanie od tyłu
        cyl_y(xs, zs, p.claw_hub_d + 2 * p.claw_clr, yf, p.sleeve_depth + 1),  # piasta (otwarte do tyłu)
        cyl_y(xs, zs, p.screw_m4_clear, p.claw_seat_y - 0.01, yf + 0.01),  # przelot śruby
        cyl_y(xs, zs, p.claw_head_cb_d, p.nose_y - 1, p.claw_seat_y),     # kanał na łeb od czoła
    ]


def corner_tab_channel(p: Params, s: int) -> Part:
    """Kanał w górnym narożniku tulei na języczek ramki z wkrętem (na całej długości)."""
    cx0 = p.din_w / 2 - p.corner_tab_w - p.corner_tab_clr
    cz0 = p.din_h - p.corner_tab_h - p.corner_tab_clr
    return box(*sorted((s * cx0, s * (p.sleeve_w / 2 + 1))), 0.0, p.sleeve_depth + 1, cz0, p.sleeve_h + 1)


def check_claw_reach(p: Params) -> None:
    """Ramię łapacza musi wyjść poza tuleję o claw_reach i zajść za całą ściankę kieszeni."""
    need = max(p.sleeve_w / 2 + p.claw_reach, p.din_w / 2 + p.side_edge_t + 1.0)
    if p.claw_tip_x < need - 1e-9:
        raise ValueError(
            f"łapacz za krótki: koniec ramienia x={p.claw_tip_x:g}, potrzeba >= {need:g} "
            f"(tuleja {p.sleeve_w / 2:g} + claw_reach, ścianka {p.din_w / 2:g} + side_edge_t + 1) — "
            f"zwiększ claw_arm_l do >= {need - p.claw_x:g}")
    _x, zs = p.claw_axis(+1)
    if zs - (p.claw_arm_w / 2 + p.claw_clr) - p.sleeve_wall < p.wall - 1e-9:
        raise ValueError("kanał prawego łapacza za nisko (dno tulei)")


def check_claw_walls(p: Params, claw_cuts: list[Part]) -> None:
    """Ścianki >= wall między kanałami łapaczy a kanałami języczków w narożnikach i gniazdami szyn."""
    for s in (-1, 1):
        others = {"kanał języczka w narożniku": corner_tab_channel(p, s),
                  "gniazdo szyny": prism_z(rail_poly(p, s * p.rail_x, grow=p.fit), p.rail_z0, p.sleeve_h + 1)}
        for c in claw_cuts:
            c = rot_side(c, p, s)
            for what, o in others.items():
                d = c.distance_to(o)
                if d < p.wall - 1e-6:
                    raise ValueError(
                        f"łapacz {'P' if s > 0 else 'L'}: ścianka {d:.2f} mm do: {what} (< wall {p.wall:g}) — "
                        "zmień claw_z (oba łapacze: prawy w claw_z, lewy w sleeve_h - claw_z), "
                        "corner_tab_h/_clr albo claw_head_cb_d")


def check_brace(p: Params) -> None:
    """Rozpórka tylna: panel w zasięgu, gwint we wtopce przy każdym wysuwie."""
    lo, hi = p.brace_tip_range
    if not lo <= p.panel_y <= hi:
        raise ValueError(f"panel_y={p.panel_y:g} poza zasięgiem rozpórki {lo:g}..{hi:g} "
                         "(zmień brace_range / brace_screw_l / sleeve_depth)")
    for tip in (lo, hi):
        y1 = tip - p.brace_cap_l
        engaged = min(y1, p.brace_y1) - max(y1 - p.brace_screw_l, p.brace_y1 - 8.1)
        if engaged < 6.0:
            raise ValueError(f"rozpórka: przy końcu {tip:g} tylko {engaged:.1f} mm gwintu we wtopce "
                             "(dłuższa śruba brace_screw_l)")


def build_insert(p: Params = DEFAULT) -> Part:
    W2, Hs, t = p.sleeve_w / 2, p.sleeve_h, p.sleeve_wall
    yn, yd = p.nose_y, p.sleeve_depth
    if Hs > p.din_h - 0.3:
        raise ValueError("czoło wkładki musi zmieścić się pod daszkiem (sleeve_h < din_h)")
    check_claw_reach(p)
    check_brace(p)
    body = box(-W2, W2, yn, yd, 0, Hs)
    body = chamfer(body.faces().sort_by(Axis.Y)[0].edges(), p.first_layer_chamfer)

    # uszy dolne (pod otworem, na półce ramki): płyta y -flange_t..0 + skos 45 st. do spodu
    # czoła (drukuje się bez podpór: czoło wkładki leży na stole)
    ft, drop = p.flange_t, p.ear_low_drop
    for ex, _ez in p.ears_low():
        if abs(ex) + p.ear_low_w / 2 > W2:
            raise ValueError(f"ucho dolne x={ex} wychodzi poza tuleję")
        prof = [(0.0, 0.01), (0.0, -drop), (-ft, -drop), (-ft - drop, 0.01)]
        body = body + prism_x(prof, ex - p.ear_low_w / 2, ex + p.ear_low_w / 2)
    # uszy w górnych narożnikach: blok poszerzający czoło na boki (tylko przed licem, y < 0,
    # i pod daszkiem, z < sleeve_h) — wkręt jest 1.75 mm od krawędzi otworu, więc bez tego
    # rozwiercony otwór wyszedłby bokiem. Pionowo w pozycji druku (czoło na stole) — bez podpór.
    lx = p.din_w / 2 + p.ear_top_lug
    if lx > W2:
        for s in (-1, 1):
            lug = box(*sorted((s * (W2 - 0.01), s * lx)), yn, 0.0, p.ear_top_lug_z0, Hs)
            lug = chamfer(lug.faces().sort_by(Axis.Y)[0].edges(), p.first_layer_chamfer)
            body = body + lug

    adds = []
    # żeberka zgniatane: góra (wcisk w sufit kieszeni) i boki (tylko na długości ścianek)
    for rx in (-60.0, 0.0, 60.0):
        adds.append(prism_y([(rx - 1.5, Hs - 0.3), (rx + 1.5, Hs - 0.3), (rx, Hs + p.crush_rib_h)],
                            2.0, yd - 3.0))
    rib_y1 = p.claw_y_min - 2.0
    for s in (-1, 1):
        for rz in (8.0, 32.0):
            adds.append(prism_y([(s * (W2 - 0.3), rz - 1.5), (s * (W2 + p.side_rib_h), rz),
                                 (s * (W2 - 0.3), rz + 1.5)], 2.0, rib_y1))

    # wnętrze tulei i przelot kabli przez czoło
    body = body - box(-W2 + t, W2 - t, p.front_block, yd + 1, t, Hs - t)
    body = body - rrect_y(0, (p.passage_z0 + p.passage_z1) / 2, p.passage_w,
                          p.passage_z1 - p.passage_z0, 6.0, yn - 1, p.front_block + 1)

    # obudowy łapaczy (pełna wysokość wnętrza) + tuleja rozpórki tylnej na dnie
    hx0, hy0, hy1, yf = claw_housing_box(p)
    xw = W2 - t + 0.01
    # przód obudowy skośny 45 st. od ściany bocznej (przy druku czołem w dół bez podpór)
    hpoly = [(hx0, hy0), (hx0, hy1), (xw, hy1), (xw, hy0 - (xw - hx0))]
    for s in (-1, 1):
        adds.append(rot_side(prism_z(hpoly, t - 0.01, Hs - t + 0.01), p, s))
        # żebro tylne: wewnętrzna ścianka obudowy łapacza przedłużona do końca tulei (pełna
        # wysokość wnętrza). Kanały na języczki ramki rozcinają górne narożniki tulei na całej
        # długości, więc bez żebra górna ścianka za obudowami łapaczy wisi tylko na czole —
        # a w wkładce dzielonej (01E) byłaby osobną bryłą. Żebro stoi do środka od śruby
        # łapacza i nakrętki na jej końcu (x ±77..85), z dala od przelotu kabli i rozpórki.
        adds.append(rot_side(box(hx0, hx0 + p.claw_housing_wall, hy1 - 0.01, yd,
                                 t - 0.01, Hs - t + 0.01), p, s))
    # tuleja rozpórki: blok na dnie z przodem skośnym 45 st. (druk bez podpór)
    bz1 = p.brace_z + p.brace_boss_d / 2
    by1 = p.brace_y1
    bprof = [(by1, t - 0.01), (by1, bz1), (p.brace_y0, bz1), (p.brace_y0 - (bz1 - t), t - 0.01)]
    adds.append(prism_x(bprof, p.brace_x - p.brace_boss_d / 2, p.brace_x + p.brace_boss_d / 2))
    for a in adds:
        body = body + a

    cuts = []
    if p.top_notch:
        # przelot otwarty od góry w części przed daszkiem: kable z wtyków kątowych
        # (zza pokrywy) wchodzą tu z góry; dwa okna ze słupkiem pośrodku (krótsze mostki)
        nw, pw = p.passage_w / 2 - 6.0, p.top_notch_pillar / 2
        for s in (-1, 1):
            cuts.append(box(s * pw, s * nw, yn - 1, p.brow_face_y - 1.0, p.passage_z1 - 1.0, Hs + 1))
    claw_cuts = claw_channel_cuts(p)
    check_claw_walls(p, claw_cuts)
    for s in (-1, 1):
        # gniazdo szyny (otwarte od góry, dno = oparcie szyny)
        cuts.append(prism_z(rail_poly(p, s * p.rail_x, grow=p.fit), p.rail_z0, Hs + 1))
        # śruba blokująca M4 od dołu (łeb schowany)
        ly = p.lock_y
        cuts.append(cyl_z(s * p.rail_x, ly, p.screw_m4_clear, -1, p.rail_z0 + 0.01))
        cuts.append(cyl_z(s * p.rail_x, ly, p.screw_m4_head_d, -1, 4.0))
        # rowki na końcówki śrub M4 uchwytu panelu (z tulei nośnika) — otwarte od góry
        bx = s * p.bracket_hole_spacing / 2
        cuts.append(box(bx - 7, bx + 7, yn - 1, yn + 6.0, p.knob_cz - 8, Hs + 1))
        # kanały w górnych narożnikach tulei na języczki ramki z wkrętami — na całej długości
        # (języczki przejeżdżają nimi przy wsuwaniu wkładki)
        cuts.append(corner_tab_channel(p, s))
        cuts += [rot_side(c, p, s) for c in claw_cuts]
    # uszy kołnierza: kanał na łeb + wkrętak od czoła do y = -flange_t, dalej otwór pilotowy;
    # w górnych narożnikach kanał otwarty do góry (bez cienkiego stropu pod daszkiem)
    for (ex, ez), cb in [(e, p.ear_top_cb_d) for e in p.ears_top()] + \
                        [(e, p.ear_low_cb_d) for e in p.ears_low()]:
        cuts.append(cyl_y(ex, ez, cb, yn - 1, -p.flange_t))
        if ez > Hs / 2:
            cuts.append(box(ex - cb / 2, ex + cb / 2, yn - 1, -p.flange_t, ez, Hs + 1))
        cuts.append(cyl_y(ex, ez, p.ear_pilot_d, -p.flange_t - 0.01, 1.0))
    # rozpórka: wtopka M4 od tyłu, przelot śruby do przodu (klucz imbusowy przez przelot kabli)
    cuts.append(cyl_y(p.brace_x, p.brace_z, p.lock_insert_d, p.brace_y1 - p.lock_insert_l, p.brace_y1 + 1))
    cuts.append(cyl_y(p.brace_x, p.brace_z, p.screw_m4_clear, p.brace_y0 - p.brace_boss_d - 1, p.brace_y1))
    for c in cuts:
        body = body - c
    return _single(body)


def insert_features(p: Params) -> list[tuple[str, float, float]]:
    """Elementy wkładki, których nie wolno przeciąć w poprzek: (opis, y0, y1)."""
    ys = [y for _x, y in rail_poly(p, p.rail_x, grow=p.fit)]
    hx0, hy0, hy1, _yf = claw_housing_box(p)
    return [
        ("gniazdo szyny", min(ys), max(ys)),
        ("śruba blokująca szyny", p.lock_y - p.screw_m4_head_d / 2, p.lock_y + p.screw_m4_head_d / 2),
        ("obudowa łapacza", hy0, hy1),
        ("wtopka rozpórki", p.brace_y1 - p.lock_insert_l, p.brace_y1),
        ("ucho dolne kołnierza", -p.flange_t - p.ear_low_drop, 0.0),
    ]


def check_insert_split(p: Params) -> None:
    """Cięcia wkładki: rosnąco, wewnątrz wkładki, z dala od gniazd szyn, łapaczy i wtopek."""
    ys = tuple(p.insert_split_ys)
    _check_cuts(ys, WKLADKA_CZ, "insert_split_ys")
    L = p.insert_tongue_l + p.insert_tongue_fit + p.sleeve_wall / 2 + p.insert_tongue_fit
    edges = (p.nose_y,) + ys + (p.sleeve_depth,)
    for a, b in zip(edges, edges[1:]):
        if b - a < L + 2.0:
            raise ValueError(f"wkładka dzielona: część y {a:g}..{b:g} za krótka na pióro i wpust "
                             "— zmień insert_split_ys")
    # pióro/wpust leżą w ściance tulei: nie mogą zahaczyć o gniazdo szyny, śrubę blokującą
    # ani wtopkę rozpórki; obudowę łapacza i ucho dolne może minąć samo cięcie
    tongue_ok = ("obudowa łapacza", "ucho dolne kołnierza")
    for c in ys:
        for what, a, b in insert_features(p):
            if what in tongue_ok:
                crosses = a + 1e-6 < c < b - 1e-6          # samo cięcie przez element
            else:
                crosses = a < c + L and b > c              # pas pióra/wpustu [c, c+L] zahacza o element
            if crosses:
                raise ValueError(f"wkładka dzielona: cięcie y={c:g} (z piórem do {c + L:.1f}) "
                                 f"trafia w: {what} ({a:.1f}..{b:.1f}) — zmień insert_split_ys")


def _insert_ring(p: Params, off_out: float, off_in: float, y0: float, y1: float,
                 taper: float = 0.0) -> Part:
    """Pierścień w obrysie tulei: od ``off_out`` do ``off_in`` mm do środka od zewnętrznej
    powierzchni ścianek (boki, góra, dół), na długości y0..y1. ``taper`` > 0 ścina
    zewnętrzny brzeg na końcu y1 pod 45 st. (sufit wpustu drukuje się bez podpór)."""
    W2, Hs = p.sleeve_w / 2, p.sleeve_h
    outer = box(-W2 + off_out, W2 - off_out, y0, y1, off_out, Hs - off_out)
    if taper > 0:
        outer = chamfer(outer.faces().sort_by(Axis.Y)[-1].edges(), taper)
    inner = box(-W2 + off_in, W2 - off_in, y0 - 1, y1 + 1, off_in, Hs - off_in)
    return outer - inner


def build_insert_split(p: Params = DEFAULT) -> list[Part]:
    """Wkładka w częściach WKLADKA_CZ (od czoła w głąb kieszeni), cięcia w poprzek tulei.

    Na każdym styku y = c część bliżej czoła ma PIÓRO: wewnętrzną połowę ścianki tulei
    wysuniętą o insert_tongue_l za c; część dalsza ma w tym miejscu WPUST (z luzem
    insert_tongue_fit i z fazą 45 st. na końcu — w pozycji druku to sufit wpustu, bez podpór).
    Pióro ustawia części względem siebie (otwory śrub łapaczy, rozpórki i kanały muszą się
    pokryć), klej trzyma. Każda część drukuje się stroną bliżej czoła na stole."""
    check_insert_split(p)
    whole = build_insert(p)
    t, f, L = p.sleeve_wall, p.insert_tongue_fit, p.insert_tongue_l
    big = 1000
    ys = tuple(p.insert_split_ys)
    edges = (-big,) + ys + (big,)
    out = []
    for k in range(len(edges) - 1):
        a, b = edges[k], edges[k + 1]
        piece = whole & box(-big, big, a, b, -big, big)
        if k > 0:      # wpust od strony czoła (styk a)
            # wpust: prosto do a + L + f, dalej faza 45 st. zwężająca go do wnętrza tulei
            piece = piece - _insert_ring(p, t / 2, t + f, a - 1, a + L + f + t / 2 + f, taper=t / 2 + f)
        if k < len(edges) - 2:   # pióro w głąb (styk b)
            piece = piece + (whole & _insert_ring(p, t / 2 + f, t, b - 0.01, b + L))
        out.append(_single(piece))
    return out


def build_claw(p: Params = DEFAULT, side: int = 1, state: str = "clamped",
               edge_y: float | None = None, deg: float | None = None) -> Part:
    """Łapacz 02 (ramię + piasta z gniazdem nakrętki M4 od tyłu). side=+1 prawy (02P), -1 lewy.

    state:
      ``"retracted"`` — ramię schowane w kanale tulei (prawe do góry, lewe w dół), cofnięte
                        (``deg`` = inny kąt obrotu, 0 = na zewnątrz),
      ``"swung"``     — ramię obrócone na zewnątrz (poziomo), jeszcze cofnięte,
      ``"clamped"``   — obrócone i dociągnięte do krawędzi ``edge_y`` (domyślnie side_edge_y).
    """
    xs, zs = p.claw_axis(+1)
    L, hw, ta = p.claw_arm_l, p.claw_arm_w / 2, p.claw_arm_t
    if state == "clamped":
        yf = p.side_edge_y if edge_y is None else edge_y
        if not p.claw_y_min - 1e-9 <= yf <= p.claw_y_swing - p.claw_swing_clr + 1e-9:
            raise ValueError(f"krawędź y={yf} poza zakresem docisku łapacza")
    elif state in ("swung", "retracted"):
        yf = p.claw_y_swing if edge_y is None else edge_y
    else:
        raise ValueError(state)
    # ramię poziomo (na prawo) + piasta; koniec ramienia zaokrąglony (łatwiej wchodzi w okno)
    arm = box(xs, xs + L - hw, yf, yf + ta, zs - hw, zs + hw) + cyl_y(xs + L - hw, zs, 2 * hw, yf, yf + ta)
    claw = arm + cyl_y(xs, zs, p.claw_hub_d, yf, yf + p.claw_hub_l)
    claw = claw - cyl_y(xs, zs, p.screw_m4_clear, yf - 1, yf + p.claw_hub_l + 1)
    nut_d = p.jam_nut_h + 0.4      # DIN 985 (z pierścieniem nylonowym) — opór obraca ramię
    claw = claw - hex_y(xs, zs, p.nut_m4_af + 0.3, yf + p.claw_hub_l - nut_d, yf + p.claw_hub_l + 1)
    claw = _single(claw)
    if state == "retracted":
        a = p.claw_retract_deg if deg is None else deg
        claw = Pos(xs, 0, zs) * Rot(0, -a, 0) * Pos(-xs, 0, -zs) * claw
    return rot_side(claw, p, side)


# ----------------------------------------------------------------------
# 04 — tulejka dystansowa
# ----------------------------------------------------------------------
def build_spacer(p: Params = DEFAULT, x: float = 0.0, z: float = 0.0) -> Part:
    y1 = p.cover_in_y
    y0 = y1 - p.spacer_len
    return cyl_y(x, z, p.spacer_od, y0, y1) - cyl_y(x, z, 2.9, y0 - 1, y1 + 1)


# ----------------------------------------------------------------------
# 06 — nośnik paska (panelu przycisków)
# ----------------------------------------------------------------------
def build_carrier(p: Params = DEFAULT) -> Part:
    """Nośnik panelu: płyta za uchwytem 175 (tuleje M4 z gniazdami nakrętek) + stopki
    poza końcami uchwytu z otworami pod wkręty 3.0 do tworzyw od spodu (bez wtopek).

    Cały nośnik mieści się w obrysie panelu (x, z), więc wsuwa się z panelem przez otwór
    w ramie od przodu. Siedzi na półce ramy (z = bar_z0), tyłem oparty o pokrywę (stop w Y),
    tuleje M4 wchodzą w okna pokrywy.
    """
    u = usb_layouts(p)
    yb = p.cover_in_y                  # tył płyty (oparcie o pokrywę)
    yp = p.carrier_y0                  # przód płyty (oparcie uchwytu 175)
    yf = p.bar_back_y + p.carrier_clr  # przód stopek
    x1 = p.bar_w / 2 - p.carrier_end_gap
    xf = p.bracket_w / 2 + p.carrier_foot_gap
    z0, z1 = p.bar_z0, p.bar_z0 + p.bar_h
    if abs(p.bracket_dz) > (p.bar_h - p.bracket_h) / 2 + 1e-9:
        raise ValueError("bracket_dz: uchwyt wystaje poza wysokość panelu")
    check_bracket_heads(p)
    body = box(-x1, x1, yp, yb, z0, z1)
    for s in (-1, 1):
        body = body + box(s * xf, s * x1, yf, yp + 0.01, z0, z1)
        body = body + cyl_y(s * p.bracket_hole_spacing / 2, p.bracket_cz, p.carrier_boss_d,
                            yb - 0.5, p.carrier_boss_y1)
    cuts = []
    nut_d = p.nut_m4_t + 0.4
    for s in (-1, 1):
        bx = s * p.bracket_hole_spacing / 2
        cuts.append(cyl_y(bx, p.bracket_cz, p.screw_m4_clear, yp - 1, p.carrier_boss_y1 + 1))
        cuts.append(hex_y(bx, p.bracket_cz, p.nut_m4_af + 0.3, p.carrier_boss_y1 - nut_d,
                          p.carrier_boss_y1 + 1))
    for cx in u["carrier"]:
        cuts.append(cyl_z(cx, p.carrier_screw_y, p.carrier_pilot_d, z0 - 1, z0 + p.carrier_pilot_depth))
        # podcięcie wylotu: materiał wypchnięty przez wkręt nie podnosi nośnika z półki
        cuts.append(cyl_z(cx, p.carrier_screw_y, p.carrier_pilot_cb_d, z0 - 1, z0 + p.carrier_pilot_cb_h))
    # wycięcie na kabel odbiornika panelu: nad uchwytem -> otwór kablowy pokrywy -> przelot
    nw = p.carrier_notch_w / 2
    cuts.append(box(-nw, nw, yp - 1, yb + 1, z1 - p.carrier_notch_h, z1 + 1))
    for c in cuts:
        body = body - c
    # narożniki jak panel (widok z przodu): nośnik przechodzi przez zaokrąglony otwór w ramie
    if p.bar_corner_r > 0:
        body = body & rounded_y(-x1, x1, z0, z1, p.bar_corner_r, yf - 50, yb + 50)
    return _single(body)


# ----------------------------------------------------------------------
# Złożenie i orientacja do druku
# ----------------------------------------------------------------------
def check_bracket_heads(p: Params) -> None:
    """Łby śrub M4 uchwytu (od przodu uchwytu) muszą się zmieścić w kanale gniazda T panelu."""
    if p.bracket_screw_head_h > p.bar_head_room + 1e-9:
        raise ValueError(
            f"Łby śrub uchwytu ({p.bracket_screw_head_h:g} mm) nie mieszczą się w gnieździe T panelu "
            f"({p.bar_head_room:g} mm): użyj niższego łba (ISO 7380 / stożkowy DIN 7991) albo "
            "popraw bracket_screw_head_h / bar_head_room")


def check_tilt(p: Params) -> None:
    if abs(p.tilt_deg) > 1e-9:
        raise NotImplementedError(
            "tilt_deg != 0: pochylenie ramy nie jest jeszcze zaimplementowane "
            "(szyny i gniazda muszą zostać przeliczone). Zostaw 0 albo pochyl w Fusion.")


def build_all(p: Params = DEFAULT) -> dict[str, Part]:
    """Wszystkie części w pozycji złożenia (klucz = nazwa pliku z numerem, kolejność montażu)."""
    check_tilt(p)
    parts: dict[str, Part] = {}
    if p.split_insert:
        parts.update(zip(WKLADKA_CZ, build_insert_split(p)))
    else:
        parts[WKLADKA] = build_insert(p)
    parts[LAPACZ_L] = build_claw(p, -1)
    parts[LAPACZ_P] = build_claw(p, +1)
    frames = build_frame(p)
    if len(frames) == 1:
        parts[RAMA] = frames[0]
    else:
        parts.update(zip(RAMA_CZ, frames))
        parts[LISTWA] = build_tab_strip(p)
    parts[TULEJKA] = build_spacer(p, *p.standoffs()[0])
    if p.split_cover:
        parts.update(zip(POKRYWA_CZ, build_cover_split(p)))
    else:
        parts[POKRYWA] = build_cover(p)
    parts[NOSNIK] = build_carrier(p)
    return parts


def print_pose(name: str, part: Part) -> Part:
    """Ustawienie do druku: płaska powierzchnia na stole (z=0), środek w (0,0).

    ``name`` to nazwa pliku z numerem (np. ``P.RAMA``) — po numerze wybierane jest ułożenie:
    - 01 wkładka, 02 łapacze, 03 rama w całości, 04 tulejka, 05 pokrywa: licem/powierzchnią
      wewnętrzną (-Y) w dół (łapacz leży płasko przodem ramienia na stole),
    - 03A/03B rama dzielona: TYŁEM (+Y) w dół, lico do góry — na licu nie odbije się stół,
    - 03C listwa i 06 nośnik paska: jak w złożeniu, spodem na stole (nośnik stojąco).
    """
    if part_number(name) == "06" or name == LISTWA:
        posed = part
    elif name in RAMA_CZ:
        posed = Rot(-90, 0, 0) * part  # +Y -> -Z (tył na stole)
    else:
        posed = Rot(90, 0, 0) * part   # -Y -> -Z
    bb = posed.bounding_box()
    return Location((-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z)) * posed


def bed_angle(size_x: float, size_y: float, p: Params, brim: float) -> float | None:
    """Obrót wokół Z (st.), przy którym obrys size_x x size_y z brimem mieści się na stole
    p.bed_x x p.bed_y: 0 albo 90, gdy wystarczy; inaczej kąt (co 1 st.) z NAJWIĘKSZYM
    zapasem do krawędzi stołu (długi, wąski nośnik 06: ~45 st., po przekątnej).
    None, gdy nie mieści się wcale."""
    def margin(deg: int) -> float:
        a = math.radians(deg)
        w = size_x * math.cos(a) + size_y * math.sin(a)
        h = size_x * math.sin(a) + size_y * math.cos(a)
        return min(p.bed_x - w, p.bed_y - h) - 2 * brim

    for deg in (0, 90):
        if margin(deg) >= -1e-6:
            return float(deg)
    best = max(range(1, 90), key=margin)
    return float(best) if margin(best) >= -1e-6 else None


def bed_pose(name: str, part: Part, p: Params = DEFAULT, brim: float | None = None) -> Part:
    """print_pose + obrót wokół Z tak, żeby część zmieściła się na stole (Cura zachowuje
    obrót z pliku STL). ValueError, gdy się nie mieści — wtedy trzeba ją podzielić."""
    brim = p.brim_margin if brim is None else brim
    posed = print_pose(name, part)
    bb = posed.bounding_box()
    if bb.size.Z > p.bed_z + 1e-6:
        raise ValueError(f"{name}: wysokość {bb.size.Z:.1f} mm > {p.bed_z:g} mm stołu")
    deg = bed_angle(bb.size.X, bb.size.Y, p, brim)
    if deg is None:
        raise ValueError(f"{name}: {bb.size.X:.1f} x {bb.size.Y:.1f} mm nie mieści się na stole "
                         f"{p.bed_x:g} x {p.bed_y:g} (z brimem {brim:g}) — drukuj część dzieloną")
    if deg:
        posed = Rot(0, 0, deg) * posed
        bb = posed.bounding_box()
        posed = Location((-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z)) * posed
    return posed


def ender_set(p: Params = DEFAULT) -> dict[str, Part]:
    """Komplet części do druku na Ender-3 (ENDER_SET) w pozycji złożenia: części wkładki
    (01A–01E), ramy (03A–03C) i pokrywy (05A–05C) zamiast pełnych — każdy wydruk ≤ ~6 h."""
    parts = build_all(p.with_(split_frame=True, split_cover=True, split_insert=True))
    return {name: parts[name] for name in ENDER_SET}
