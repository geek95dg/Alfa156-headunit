"""Bryły wszystkich części obudowy (build123d).

Każda funkcja ``build_*`` zwraca bryłę w UKŁADZIE ZŁOŻENIA (patrz params.py):
X w prawo, Y w głąb deski (0 = lico kieszeni DIN), Z w górę (0 = dno kieszeni).
Orientację do druku daje :func:`print_pose`.

Części (numer = kolejność montażu, pliki w out/ zaczynają się od numeru — patrz PARTS):
  01   ``build_insert``   — wkładka DIN (tuleja + czoło z gniazdami szyn)
  02   ``build_wedge``    — klin rozporowy (x2: 02L lewy = lustro 02P prawego)
  03   ``build_frame``    — rama: rant nad szybą, kieszeń szyby, pasek panelu
                            (opcja dzielona: 03A lewa + 03B prawa, patrząc z przodu)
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
    mirror,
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
KLIN_L = "02L_klin_lewy"
KLIN_P = "02P_klin_prawy"
RAMA = "03_rama"
RAMA_L = "03A_rama_lewa"      # rama dzielona: połówka LEWA patrząc z przodu (x < split_x, dłuższa)
RAMA_P = "03B_rama_prawa"     # rama dzielona: połówka PRAWA patrząc z przodu (x > split_x)
TULEJKA = "04_tulejka"
POKRYWA = "05_pokrywa"
NOSNIK = "06_nosnik_paska"
ZLOZENIE = "00_zlozenie"
SPLIT_DIR = "opcja_rama_dzielona"

# numer -> nazwa części (do tabel, podpisów na podglądach i LISTA_CZESCI.txt)
PART_NUMBERS: dict[str, str] = {
    "01": "Wkładka DIN",
    "02": "Klin rozporowy",
    "03": "Rama",
    "04": "Tulejka dystansowa ekranu",
    "05": "Pokrywa tylna z szynami",
    "06": "Nośnik paska",
}

# plik (bez rozszerzenia) -> (szt. do druku, ułożenie na stole)
PARTS: dict[str, tuple[int, str]] = {
    WKLADKA: (1, "czołem w dół (tuleja pionowo)"),
    KLIN_L: (1, "profilem w dół"),
    KLIN_P: (1, "profilem w dół"),
    RAMA: (1, "licem w dół"),
    RAMA_L: (1, "licem w dół (opcja: rama dzielona)"),
    RAMA_P: (1, "licem w dół (opcja: rama dzielona)"),
    TULEJKA: (4, "pionowo"),
    POKRYWA: (1, "stroną wewnętrzną w dół (szyny do góry)"),
    NOSNIK: (1, "stojąco, spodem (otwory pod wkręty) na stole"),
}


def part_number(name: str) -> str:
    """Numer części z nazwy pliku: '02L_klin_lewy' -> '02' (pierwsze dwie cyfry)."""
    nr = name[:2]
    if nr not in PART_NUMBERS and nr != ZLOZENIE[:2]:
        raise KeyError(f"nazwa bez numeru części: {name!r}")
    return nr


def part_tag(name: str) -> str:
    """Pełne oznaczenie z nazwy pliku: '02L_klin_lewy' -> '02L', '03_rama' -> '03'."""
    return name.split("_", 1)[0]


_SUFFIX = {"L": " lewy", "P": " prawy",
           "A": " — połówka lewa (patrząc z przodu)", "B": " — połówka prawa (patrząc z przodu)"}


def part_title(name: str) -> str:
    """Nazwa do opisu: '02L_klin_lewy' -> 'Klin rozporowy lewy'."""
    tag = part_tag(name)
    return PART_NUMBERS[part_number(name)] + _SUFFIX.get(tag[2:], "")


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
        if any(sp[0] - 3 < p.split_x + 10 and sp[1] + 3 > p.split_x - 2 for sp in spans):
            raise ValueError("USB-C: wycięcie trafia w złącze ramy dzielonej — zmień split_x")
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
# 03 — rama
# ----------------------------------------------------------------------
def build_frame_whole(p: Params = DEFAULT) -> Part:
    W, H = p.frame_w, p.frame_h
    y0, y1 = p.frame_y0, p.cover_back_y
    pw2 = p.pocket_w / 2

    body = box(-W / 2, W / 2, y0, y1, 0, H)
    body = fillet(body.edges().filter_by(Axis.Y), p.corner_r)
    front = body.faces().sort_by(Axis.Y)[0]
    body = chamfer(front.edges(), p.front_chamfer)  # leży na stole -> fazka, nie zaokrąglenie
    try:
        back = body.faces().sort_by(Axis.Y)[-1]
        body = fillet(back.edges(), p.back_fillet)
    except Exception:  # pragma: no cover - kosmetyka
        pass

    top_in = p.glass_z1 + p.glass_clr
    # górna ścianka wystaje do tyłu nad pogrubiony pas pokrywy (wkręty M3 z góry)
    body = body + box(-pw2, pw2, y1 - 0.5, y1 + p.top_tab_d, top_in, H)
    cuts = [
        # wnętrze: kieszeń szyby + strefa panelu (otwarte od tyłu)
        box(-pw2, pw2, y0 + p.lip_t, y1 + 1, p.bar_z0, top_in),
        # za półką (pod pokrywą) tylko dolna ścianka
        box(-pw2, pw2, p.cover_in_y, y1 + 1, p.wall, p.bar_z0 + 1),
        # rowek na górną krawędź pokrywy
        box(-pw2, pw2, p.cover_in_y - 0.2, y1 + p.top_tab_d + 1, top_in - 0.01, top_in + p.groove_depth),
        # otwór na panel przycisków
        box(-(p.bar_w / 2 + p.bar_clr), p.bar_w / 2 + p.bar_clr, y0 - 1, y0 + p.lip_t + 0.01,
            p.bar_z0, p.bar_open_z1),
        # pokrętło Ø40: wycięcie + stożkowe podcięcie na palce
        cyl_y(0, p.knob_cz, p.knob_cut_d, y0 - 1, y0 + p.lip_t),
        cone_y(0, p.knob_cz, p.knob_cut_d + 2 * p.knob_relief + 2, p.knob_cut_d,
               y0 - 1, y0 + p.knob_relief),
    ]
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


def _dovetails(p: Params, grow: float = 0.0) -> list[Part]:
    """Wypusty „jaskółczy ogon” na styku połówek ramy (wsuwane pionowo)."""
    sx = p.split_x
    yc = p.frame_y0 + 12.0
    root, tip, ln = 8.0 / 2 + grow, 12.0 / 2 + grow, 6.0 + grow
    pts = [(sx - 0.5, yc - root), (sx + ln, yc - tip), (sx + ln, yc + tip), (sx - 0.5, yc + root)]
    top_in = p.glass_z1 + p.glass_clr
    return [prism_z(pts, -1, p.bar_z0 - 0.01),
            prism_z(pts, top_in, p.frame_h + 1)]


def build_frame(p: Params = DEFAULT) -> list[Part]:
    """Rama: jedna bryła albo (split_frame=True) dwie połówki."""
    whole = build_frame_whole(p)
    if not p.split_frame:
        return [whole]
    big = 1000
    tongues = [t & whole for t in _dovetails(p)]
    left = whole & box(-big, p.split_x, -big, big, -big, big)
    for t in tongues:
        left = left + t
    right = whole & box(p.split_x, big, -big, big, -big, big)
    for t in _dovetails(p, grow=0.15):
        right = right - t
    # otwory na wkręty-kołki M3 (2.5 mm) na styku wypustu: od dołu i od góry
    pin_x = p.split_x + 6.0
    pin_y = p.frame_y0 + 12.0
    pins = [cyl_z(pin_x, pin_y, 2.5, -1, p.bar_z0 - 2),      # wkręt 3x10 od dołu
            cyl_z(pin_x, pin_y, 2.5, p.frame_h - 3.5, p.frame_h + 1)]  # wkręt 3x4 od góry (opcja)
    for c in pins:
        left = left - c
        right = right - c
    return [_single(left), _single(right)]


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
def wedge_inner_x(p: Params, y: float) -> float:
    """x wewnętrznej (skośnej) ściany prawego klina w pozycji cofniętej."""
    x_out = p.sleeve_w / 2 - p.fit
    return x_out - p.wedge_front_t - p.wedge_slope * (y - p.wedge_y0)


def build_insert(p: Params = DEFAULT) -> Part:
    W2, Hs, t = p.sleeve_w / 2, p.sleeve_h, p.sleeve_wall
    yn, yd = p.nose_y, p.sleeve_depth
    body = box(-W2, W2, yn, yd, 0, Hs)
    body = chamfer(body.faces().sort_by(Axis.Y)[0].edges(), p.first_layer_chamfer)

    adds = []
    # rampy klinów (stałe, łączą dno z sufitem tulei)
    ry0 = p.front_block - 0.01      # rampa zrośnięta z blokiem czołowym (bez mostka w powietrzu)
    ry1 = p.wedge_y0 + p.wedge_len + 2.0
    x_in = W2 - t
    for s in (-1, 1):
        pts = []
        n = 8
        for i in range(n + 1):
            y = ry0 + (ry1 - ry0) * i / n
            pts.append((min(wedge_inner_x(p, y) - p.fit, x_in + 0.5), y))  # 0.5 w ścianę
        poly = [(p.ramp_x0, ry1), (p.ramp_x0, ry0)] + pts
        poly = [(s * x, y) for x, y in poly]
        if s < 0:
            poly = list(reversed(poly))
        adds.append(prism_z(poly, t - 0.01, Hs - t + 0.01))
    # żeberka zgniatane: góra (wcisk w sufit kieszeni) i boki
    for rx in (-60.0, 0.0, 60.0):
        adds.append(prism_y([(rx - 1.5, Hs - 0.3), (rx + 1.5, Hs - 0.3), (rx, Hs + p.crush_rib_h)],
                            2.0, yd - 3.0))
    for s in (-1, 1):
        for rz in (8.0, Hs - 8.0):
            adds.append(prism_y([(s * (W2 - 0.3), rz - 1.5), (s * (W2 + p.side_rib_h), rz),
                                 (s * (W2 - 0.3), rz + 1.5)], p.wedge_window_y1 + 4.0, yd - 3.0))

    # wnętrze tulei i przelot kabli przez czoło — PRZED dodaniem ramp
    body = body - box(-W2 + t, W2 - t, p.front_block, yd + 1, t, Hs - t)
    body = body - rrect_y(0, (p.passage_z0 + p.passage_z1) / 2, p.passage_w,
                          p.passage_z1 - p.passage_z0, 6.0, yn - 1, p.front_block + 1)
    cuts = []
    if p.top_notch:
        # przelot otwarty od góry w części wystającej przed ramkę dekoracyjną:
        # kable z wtyków kątowych (zza pokrywy) wchodzą tu z góry
        # dwa okna z słupkiem pośrodku -> mostki przy druku ~30 mm zamiast 68
        nw, pw = p.passage_w / 2 - 6.0, p.top_notch_pillar / 2
        for s in (-1, 1):
            cuts.append(box(s * pw, s * nw, yn - 1, -p.decor_offset - 1.0, p.passage_z1 - 1.0, Hs + 1))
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
        # śruby klinów: łeb od frontu, przelot przez blok i rampę
        sx = s * p.wedge_screw_x
        cuts.append(cyl_y(sx, p.wedge_screw_z, p.screw_m4_head_d, yn - 1, yn + p.screw_m4_head_h))
        cuts.append(cyl_y(sx, p.wedge_screw_z, p.screw_m4_clear, yn - 1, ry1 + 1))
        # okno klina w ścianie bocznej
        cuts.append(box(s * (W2 - t - 0.5), s * (W2 + 1), p.wedge_window_y0, p.wedge_window_y1,
                        p.wedge_z0, p.wedge_z1))
        # opcjonalne otwory na wkręty w blachę kieszeni
        for hy in p.side_holes_y:
            cuts.append(cyl_x(hy, Hs / 2, 4.5, s * (W2 - t - 1), s * (W2 + 3)))

    for a in adds:
        body = body + a
    for c in cuts:
        body = body - c
    # zderzaki głębokości (opierają się o czoło ramki dekoracyjnej), spód skos 45 st.
    e, yc = p.stop_tab_ext, -p.decor_offset
    ya = yc - p.stop_tab_flat - e - 0.3
    for s in (-1, 1):
        side = [(W2 - 0.3, ya), (W2 + e, ya + e + 0.3), (W2 + e, yc), (W2 - 0.3, yc)]
        side = [(s * x, y) for x, y in side]
        if s < 0:
            side = list(reversed(side))
        body = body + prism_z(side, 10.0, Hs - 10.0)
        top = [(ya, Hs - 0.3), (ya + e + 0.3, Hs + e), (yc, Hs + e), (yc, Hs - 0.3)]
        x0, x1 = sorted((s * 78.0, s * 88.0))
        body = body + prism_x(top, x0, x1)
    return _single(body)


def build_wedge(p: Params = DEFAULT, side: int = 1, extended: bool = False) -> Part:
    """Klin rozporowy. side=+1 prawy, -1 lewy. extended=True: pozycja rozparta."""
    x_out = p.sleeve_w / 2 - p.fit
    y0, y1 = p.wedge_y0, p.wedge_y0 + p.wedge_len
    pts = [(x_out, y0), (x_out, y1), (wedge_inner_x(p, y1), y1), (wedge_inner_x(p, y0), y0)]
    z0, z1 = p.wedge_z0 + p.fit, p.wedge_z1 - p.fit
    w = prism_z(pts, z0, z1)
    sx, sz = p.wedge_screw_x, p.wedge_screw_z
    dx = p.wedge_slope * p.wedge_travel + 0.5
    d = p.screw_m4_clear + 0.3
    # kanał śruby wydłużony w X (klin przesuwa się na zewnątrz względem śruby)
    w = w - box(sx - dx, sx, y0 - 1, y1 + 1, sz - d / 2, sz + d / 2)
    w = w - cyl_y(sx - dx, sz, d, y0 - 1, y1 + 1) - cyl_y(sx, sz, d, y0 - 1, y1 + 1)
    # gniazdo nakrętki M4, wsuwane od zewnętrznej strony
    nut_r = p.nut_m4_af / 2 / math.cos(math.radians(30))
    w = w - box(sx - nut_r - dx - 0.3, x_out + 1, p.wedge_nut_y, p.wedge_nut_y + p.nut_m4_t + 0.4,
                sz - p.nut_m4_af / 2 - 0.2, sz + p.nut_m4_af / 2 + 0.2)
    w = _single(w)
    if extended:
        w = Pos(p.wedge_slope * p.wedge_travel, -p.wedge_travel, 0) * w
    if side < 0:
        w = mirror(w, Plane.YZ)
    return w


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
    parts[WKLADKA] = build_insert(p)
    parts[KLIN_L] = build_wedge(p, -1)
    parts[KLIN_P] = build_wedge(p, +1)
    frames = build_frame(p)
    if len(frames) == 1:
        parts[RAMA] = frames[0]
    else:
        parts[RAMA_L], parts[RAMA_P] = frames
    parts[TULEJKA] = build_spacer(p, *p.standoffs()[0])
    parts[POKRYWA] = build_cover(p)
    parts[NOSNIK] = build_carrier(p)
    return parts


def print_pose(name: str, part: Part) -> Part:
    """Ustawienie do druku: płaska powierzchnia na stole (z=0), środek w (0,0).

    ``name`` to nazwa pliku z numerem (np. ``P.RAMA``) — po numerze wybierane jest ułożenie:
    - 01 wkładka, 03 rama, 04 tulejka, 05 pokrywa: licem/powierzchnią wewnętrzną (-Y) w dół,
    - 02 kliny: profilem w dół (oś Z bez zmian),
    - 06 nośnik paska: stojąco, spodem (stopki z otworami pod wkręty) na stole — jak w złożeniu.
    """
    if part_number(name) in ("02", "06"):
        posed = part
    else:
        posed = Rot(90, 0, 0) * part   # -Y -> -Z
    bb = posed.bounding_box()
    return Location((-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z)) * posed
