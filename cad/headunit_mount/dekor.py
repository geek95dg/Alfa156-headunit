"""07 — nowy górny dekor konsoli (zamiast 3 zegarów i kieszeni 1DIN).

Wariant „bez kieszeni”: górę oryginalnego dekoru (3 zegary + ramka 1DIN) odcinasz
tuż pod kieszenią, nad pokrętłami nawiewu, a w jej miejsce wkręcasz tę część.
Obudowa ekranu (rama 03, pokrywa 05, nośnik 06, tulejki 04) zostaje BEZ ZMIAN —
zjeżdża z góry po szynach „T” w gniazda na licu dekoru, tak jak wcześniej w czoło
wkładki 01. Wkładka 01 i łapacze 02 w tym wariancie nie są potrzebne.

Bryła (układ złożenia z params.py: X w prawo, Y w głąb deski, Z w górę, 0 = dno
dawnej kieszeni DIN):

* skorupa o obrysie górnej części oryginału (widok z przodu: góra z zaokrąglonymi
  narożnikami, boki zwężające się w dół do szerokości dolnej części dekoru),
* lico pionowe w płaszczyźnie dawnego daszka zegarów (y = -brow_protrusion), pod
  obudową ekranu (z < 0) skos do lica dolnej części dekoru na linii cięcia,
* boki wchodzące w deskę do ``dek_back_y`` (jak boki oryginału),
* 2 gniazda szyn „T” (otwarte od góry) z blokadą M4 od dołu — identyczne jak w 01,
* 4 tuleje na ORYGINALNE wkręty dekoru (te same punkty co uszy wkładki 01:
  ``ears_top`` i ``ears_low``), wkręcane od przodu przed założeniem ekranu,
* okno kablowe w licu (schowane za obudową ekranu),
* 2 języczki po bokach do wklejenia za dolną część oryginału (łączenie na cięciu).

Na Ender-3 (220 x 220) część jest za szeroka, więc drukuje się ją z dwóch połówek
07A (lewa) + 07B (prawa) sklejanych na x = 0 z nakładkami od tyłu.
"""

from __future__ import annotations

import math

from build123d import Axis, Part, Rot, fillet

try:  # działa i jako pakiet (testy), i jako skrypt
    from . import parts as P
    from .params import DEFAULT, Params
except ImportError:  # pragma: no cover
    import parts as P
    from params import DEFAULT, Params

DEKOR = "07_dekor_gorny"
DEKOR_CZ = ("07A_dekor_lewy", "07B_dekor_prawy")
DEKOR_TITLES = {
    DEKOR: "Dekor górny (zamiast zegarów i kieszeni 1DIN)",
    DEKOR_CZ[0]: "Dekor górny — połówka lewa (patrząc z przodu)",
    DEKOR_CZ[1]: "Dekor górny — połówka prawa (patrząc z przodu)",
}


# ----------------------------------------------------------------------
# Geometria pomocnicza
# ----------------------------------------------------------------------
def half_width(p: Params, z: float) -> float:
    """Połowa szerokości obrysu dekoru na wysokości ``z`` (widok z przodu)."""
    if z >= p.dek_taper_z:
        return p.dek_w_top / 2
    k = (z - p.dek_cut_z) / (p.dek_taper_z - p.dek_cut_z)
    return (p.dek_w_cut + k * (p.dek_w_top - p.dek_w_cut)) / 2


def _outline(p: Params, inset: float, z_bottom: float, y0: float, y1: float) -> Part:
    """Obrys dekoru (XZ) pomniejszony o ``inset``, wyciągnięty wzdłuż Y; dolna krawędź
    w ``z_bottom`` (poniżej cięcia przedłużona tym samym skosem boków)."""
    zt = p.dek_top_z - inset
    k = (p.dek_w_top - p.dek_w_cut) / 2 / (p.dek_taper_z - p.dek_cut_z)  # skos boku dx/dz
    xb = half_width(p, p.dek_cut_z) - inset - k * (p.dek_cut_z - z_bottom)
    xt = p.dek_w_top / 2 - inset
    pts = [(-xb, z_bottom), (xb, z_bottom), (xt, p.dek_taper_z), (xt, zt),
           (-xt, zt), (-xt, p.dek_taper_z)]
    body = P.prism_y(pts, y0, y1)
    r = p.dek_corner_r - inset
    if r > 0.5:
        top = [e for e in body.edges().filter_by(Axis.Y)
               if abs(e.center().Z - zt) < 1e-3]
        body = fillet(top, r)
    return body


def _slope_inner(p: Params) -> tuple[tuple[float, float], tuple[float, float]]:
    """Wewnętrzna linia skosu lica (y, z): punkt na licu pionowym i punkt pod cięciem."""
    ay, az = p.dek_face_y, 0.0
    by, bz = p.dek_low_face_y, p.dek_cut_z
    dy, dz = by - ay, bz - az
    n = math.hypot(dy, dz)
    ny, nz = -dz / n, dy / n               # normalna do wnętrza (+Y, +Z)
    if ny < 0:
        ny, nz = -ny, -nz
    t = p.dek_t
    a2 = (ay + t * ny, az + t * nz)
    # przecięcie z wewnętrzną powierzchnią lica pionowego (y = face_y + t)
    s = (ay + t - a2[0]) / dy
    top = (ay + t, a2[1] + s * dz)
    s2 = (bz - 6.0 - a2[1]) / dz
    bot = (a2[0] + s2 * dy, bz - 6.0)
    return top, bot


def slope_y(p: Params, z: float) -> float:
    """Y przedniej powierzchni lica dekoru na wysokości ``z`` (pionowe lub skos)."""
    if z >= 0:
        return p.dek_face_y
    k = z / p.dek_cut_z
    return p.dek_face_y + k * (p.dek_low_face_y - p.dek_face_y)


def screw_points(p: Params) -> list[tuple[float, float]]:
    """Oryginalne wkręty dekoru (x, z): 2 w górnych narożnikach dawnej kieszeni, 2 pod nią."""
    return p.ears_top() + p.ears_low()


# ----------------------------------------------------------------------
# 07 — dekor górny
# ----------------------------------------------------------------------
def check_dekor(p: Params) -> None:
    # obudowa ekranu (wszystko za nią) musi zostać przed licem dekoru
    if p.dek_face_y < p.cover_back_y + p.rail_depth - 1e-6:
        raise ValueError("lico dekoru wchodzi w szyny pokrywy 05 — zmniejsz brow_protrusion")
    w_low = 2 * half_width(p, -p.ear_low_dz)
    for x, z in screw_points(p):
        hw = half_width(p, z) - p.dek_wall
        if abs(x) + p.dek_boss_d / 2 > hw + 0.01:
            raise ValueError(f"tuleja wkrętu x={x} wychodzi poza ściankę boczną dekoru")
    if p.dek_cut_z > -p.ear_low_dz - p.dek_boss_d / 2:
        raise ValueError("linia cięcia przecina tuleje dolnych wkrętów — obniż dek_cut_z")
    if w_low < p.din_w:
        raise ValueError("dekor węższy niż dawna kieszeń DIN — sprawdź dek_w_*")


def build_dekor(p: Params = DEFAULT) -> Part:
    check_dekor(p)
    fy, t, wl = p.dek_face_y, p.dek_t, p.dek_wall
    yb, zc, zt = p.dek_back_y, p.dek_cut_z, p.dek_top_z

    # --- skorupa: obrys (XZ) ∩ profil boczny (YZ), minus to samo pomniejszone ---
    side_out = [(fy, zt + 1), (fy, 0.0), (p.dek_low_face_y, zc), (yb, zc), (yb, zt + 1)]
    (iy0, iz0), (iy1, iz1) = _slope_inner(p)
    side_in = [(fy + t, zt + 2), (iy0, iz0), (iy1, iz1), (yb + 2, iz1), (yb + 2, zt + 2)]
    hw = p.dek_w_top / 2 + 5
    outer = _outline(p, 0.0, zc, fy - 1, yb) & P.prism_x(side_out, -hw, hw)
    inner = _outline(p, wl, zc - 8, fy - 2, yb + 2) & P.prism_x(side_in, -hw, hw)
    body = outer - inner

    adds = []
    # --- gniazda szyn T (jak czoło wkładki 01): bloki przed licem ---
    for s in (-1, 1):
        x0 = s * p.rail_x
        adds.append(P.box(x0 - p.dek_sock_w / 2, x0 + p.dek_sock_w / 2,
                          p.nose_y, fy + t / 2, 0.0, p.dek_sock_top))
    # --- tuleje oryginalnych wkrętów (od lica do płaszczyzny oparcia) ---
    for x, z in screw_points(p):
        adds.append(P.cyl_y(x, z, p.dek_boss_d, slope_y(p, z) + 0.5, p.dek_seat_y))
    # --- języczki do wklejenia za dolną część oryginału (po bokach, poza pokrętłami) ---
    ty0 = p.dek_low_face_y + p.trim_t + 0.2
    for s in (-1, 1):
        xi = half_width(p, zc) - wl + 0.6
        adds.append(P.box(s * p.dek_tab_x0, s * xi, ty0, ty0 + p.dek_tab_t,
                          zc - p.dek_tab_h, zc + 8.0))
    for a in adds:
        body = body + a

    cuts = []
    # okno kablowe (schowane za obudową ekranu: x ±133, z 0..174)
    wz0, wz1 = p.dek_win_z
    cuts.append(P.rrect_y(0, (wz0 + wz1) / 2, p.dek_win_w, wz1 - wz0, 8.0, fy - 2, fy + t + 1))
    for s in (-1, 1):
        x0 = s * p.rail_x
        # gniazdo szyny (otwarte od góry, dno = oparcie szyny)
        cuts.append(P.prism_z(P.rail_poly(p, x0, grow=p.fit), p.rail_z0, p.dek_sock_top + 1))
        # śruba blokująca M4 od dołu (łeb schowany w bloku)
        cuts.append(P.cyl_z(x0, p.lock_y, p.screw_m4_clear, -1, p.rail_z0 + 0.01))
        cuts.append(P.cyl_z(x0, p.lock_y, p.screw_m4_head_d, -1, 4.0))
    # wkręty oryginalne: od przodu pogłębienie na łeb aż do dna dek_screw_floor przed oparciem
    for x, z in screw_points(p):
        y_face = slope_y(p, z)
        cuts.append(P.cyl_y(x, z, p.dek_cb_d, y_face - 30, p.dek_seat_y - p.dek_screw_floor))
        cuts.append(P.cyl_y(x, z, p.dek_screw_d, y_face - 30, p.dek_seat_y + 1))
    for c in cuts:
        body = body - c
    return P._single(body)


def _splice_plates(p: Params) -> list[Part]:
    """Nakładki klejone od tyłu na styku połówek (x = 0), należą do połówki lewej."""
    fy, t = p.dek_face_y, p.dek_t
    w = p.dek_splice_w / 2
    y0, y1 = fy + t - 0.01, fy + t + p.dek_splice_t
    wz0, wz1 = p.dek_win_z
    zt_in = p.dek_top_z - p.dek_wall
    return [P.box(-w, w, y0, y1, wz1 + 1.0, zt_in - 1.0),
            P.box(-w, w, y0, y1, 1.0, wz0 - 1.0)]


def build_dekor_split(p: Params = DEFAULT) -> list[Part]:
    """07A (lewa) + 07B (prawa), cięcie x = 0; nakładki od tyłu przy lewej połówce."""
    whole = build_dekor(p)
    big = 400.0
    left = whole & P.box(-big, 0.0, -big, big, -big, big)
    for pl in _splice_plates(p):
        left = left + pl
    right = whole & P.box(0.0, big, -big, big, -big, big)
    return [P._single(left), P._single(right)]


def dekor_print_pose(part: Part) -> Part:
    """Do druku: TYŁEM (+Y) na stół, lico i gniazda szyn do góry (jak rama 03A/03B)."""
    from build123d import Location
    posed = Rot(-90, 0, 0) * part
    bb = posed.bounding_box()
    return Location((-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z)) * posed
