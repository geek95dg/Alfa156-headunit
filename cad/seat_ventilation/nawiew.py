"""Nawiew do wentylowanego fotela: adapter na wentylator 40 x 40 i mała, płaska rura z otworami.

Na fotel są dwa takie same komplety: jeden wentylator na siedzisko, drugi na oparcie. Droga powietrza:
kratka (41) -> wentylator -> kierownica (40) -> rurka karbowana -> wlot (42) -> rury (43) i koniec (44),
złączone mufami (45) -> otwory w górnej ściance -> siatka 3D -> perforowana skóra.

Wentylator: Nidec V40S12BS4A5-57T09, wymiary z katalogu bliźniaczego W40S12BS4A5.
WYMIARY RURKI I FOTELA SĄ ZAŁOŻONE, nie zmierzone (patrz README.md). Zmiana:

    python nawiew.py --set hose_od=32 --set hose_id=25

Każda część jest zbudowana od razu w położeniu do druku (spód na Z0), bez podpór. Rura
drukuje się górną ścianką (tą z otworami) w dół, więc w modelu „góra” fotela to -Z.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, fields, replace
from math import cos, pi, radians, sin
from pathlib import Path

from build123d import (Align, Axis, Box, Circle, Cone, Cylinder, Part, Plane, Polygon, Pos,
                       RectangleRounded, Rot, Spline, Vector, chamfer, export_step, export_stl,
                       extrude, loft, sweep)

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
CC = (Align.CENTER, Align.CENTER, Align.MIN)


@dataclass(frozen=True)
class Params:
    # --- wentylator (katalog Nidec UltraFlo, W40S12BS4A5) ---
    fan_size: float = 40.0      # bok ramki
    fan_t: float = 28.0         # grubość; wpływa tylko na makietę i długość śrub
    fan_holes: float = 32.0     # rozstaw otworów
    fan_bore: float = 38.0      # wylot: w katalogu kwadrat 38,55 ze ściętymi rogami
    fan_screw_d: float = 3.6    # przelot na M3
    # --- rurka karbowana (założona 25/19) ---
    hose_od: float = 25.0
    hose_id: float = 19.0
    hose_gap: float = 0.5       # luz gniazda na średnicy
    socket_len: float = 18.0
    socket_wall: float = 2.2
    # --- kierownica 40 i kratka 41 ---
    flange: float = 44.0
    flange_t: float = 5.0
    cone_len: float = 20.0      # przejście z wylotu wentylatora na rurkę
    ear_x: float = 30.0         # otwory do przykręcenia, od osi
    grille_t: float = 2.4
    filter_t: float = 5.0       # kieszeń na gąbkę filtra
    # --- rura z otworami 42-45 ---
    w: float = 36.0             # szerokość: mieści się między kośćmi siedzeniowymi
    h: float = 13.0             # grubość
    wall: float = 2.0
    top_t: float = 2.4          # ścianka z otworami, od strony siedzącego
    bot_t: float = 2.0
    edge: float = 3.0           # ścięcie górnych krawędzi
    tubes: int = 2              # ile odcinków 43 w jednej rurze
    tube_len: float = 90.0      # odcinek 43 i koniec 44
    end_r: float = 10.0         # zaokrąglenie zamkniętego końca
    neck: float = 24.0          # przejście z rurki na płaską rurę
    ribs: int = 2
    rib_t: float = 1.6
    hole_d: float = 4.0
    hole_pitch: float = 18.0
    sleeve_len: float = 20.0
    sleeve_wall: float = 1.6
    sleeve_gap: float = 0.4     # luz na stronę; pozwala ugiąć złącze o parę stopni
    stop: float = 2.0           # próg w środku mufy

    @property
    def bore(self) -> float:
        """Światło gniazda: równe światłu rurki, żeby nie dławić."""
        return self.hose_id

    @property
    def sock_r(self) -> float:
        return (self.hose_od + self.hose_gap) / 2

    @property
    def sock_out(self) -> float:
        return self.sock_r + self.socket_wall

    @property
    def total_len(self) -> float:
        """Część leżąca pod siedzącym (bez wlotu 42)."""
        return (self.tubes + 1) * (self.tube_len + self.stop)

    @property
    def channel(self) -> float:
        """Szerokość kanału między żebrami = rozpiętość mostów w druku."""
        return (self.w - 2 * self.wall - self.ribs * self.rib_t) / (self.ribs + 1)

    def check(self) -> None:
        """Odrzuca zestawy wymiarów, z których wyszłaby zła część."""
        err = []
        if self.hose_id >= self.hose_od:
            err.append("hose_id musi być mniejsze od hose_od")
        if self.hose_od + self.hose_gap <= self.bore + 2:
            err.append("za mały próg, o który opiera się rurka")
        if 2 * self.sock_out - self.h > self.neck:
            err.append(f"rurka {self.hose_od:g} mm za gruba na przejście bez podpór: zwiększ neck")
        if self.ribs < 1 or self.tubes < 0:
            err.append("potrzebne co najmniej 1 żebro i 0 odcinków rury")
        if self.channel > 14:
            err.append("kanały szersze niż 14 mm: dodaj żebro (ribs)")
        if self.h - self.top_t - self.bot_t < 6:
            err.append("za niski kanał powietrza: zwiększ h")
        if self.fan_holes + 8 > self.flange or self.fan_size > self.flange:
            err.append("kołnierz mniejszy niż wentylator: zwiększ flange")
        if self.fan_holes / 2 * 2 ** 0.5 - self.fan_bore / 2 < self.fan_screw_d / 2 + 0.8:
            err.append("otwory śrub wchodzą w wylot: zmniejsz fan_bore")
        if self.ear_x < self.flange / 2 + 5:
            err.append("uszy za blisko kołnierza: zwiększ ear_x")
        if self.tube_len > 180:
            err.append("część dłuższa niż 180 mm nie zmieści się na lustrze")
        if err:
            raise ValueError("; ".join(err))


def _box(x0, x1, y0, y1, z0, z1) -> Part:
    return Pos((x0 + x1) / 2, (y0 + y1) / 2, z0) * Box(x1 - x0, y1 - y0, z1 - z0, align=CC)


def _cyl(x, y, z0, z1, d) -> Part:
    return Pos(x, y, z0) * Cylinder(d / 2, z1 - z0, align=CC)


def _cone(z0, z1, r0, r1) -> Part:
    if abs(r0 - r1) < 1e-6:
        return _cyl(0, 0, z0, z1, 2 * r0)
    return Pos(0, 0, z0) * Cone(r0, r1, z1 - z0, align=CC)


def _socket(p: Params, z: float) -> tuple[Part, Part]:
    """Gniazdo rurki od wysokości z w górę: (materiał, wycięcie). Zaciska je opaska 4,8 mm."""
    top = z + p.socket_len
    add = _cyl(0, 0, z, top, 2 * p.sock_out)
    cut = _cyl(0, 0, z, top + 1, 2 * p.sock_r)
    # ząbek wchodzący w rowek karbowania (45 stopni z obu stron)
    zr, t = top - 4.0, 0.6
    cut -= (_cyl(0, 0, zr - t, zr + t, 2 * p.sock_r + 1)
            - _cone(zr - t, zr, p.sock_r, p.sock_r - t) - _cone(zr, zr + t, p.sock_r - t, p.sock_r))
    # cztery nacięcia, żeby opaska mogła ścisnąć gniazdo, i rowek na nią
    for a in (45, 135):
        cut += Rot(0, 0, a) * _box(-p.sock_out - 1, p.sock_out + 1, -0.8, 0.8, z + 6.0, top + 1)
    g0 = top - 6.9 - 2.5
    cut += _cyl(0, 0, g0, g0 + 5.4, 2 * p.sock_out + 5) - _cyl(0, 0, g0, g0 + 5.4, 2 * p.sock_out - 1.4)
    return add, cut


# ----------------------------------------------------------------------
def fan_screws(p: Params) -> list[tuple[float, float]]:
    d = p.fan_holes / 2
    return [(x, y) for x in (-d, d) for y in (-d, d)]


def build_duct(p: Params) -> Part:
    """40: kierownica. Kołnierz na stole, gniazdo rurki u góry."""
    zc = p.flange_t + p.cone_len
    s = extrude(RectangleRounded(p.flange, p.flange, 4.0), p.flange_t)
    for sx in (-1, 1):          # uszy do ramy fotela
        s += _box(*sorted((0, sx * p.ear_x)), -8, 8, 0, 4) + _cyl(sx * p.ear_x, 0, 0, 4, 16)
    s += _cone(0, zc, p.fan_bore / 2 + 2.4, p.sock_out)
    add, cut = _socket(p, zc)
    s += add
    # światło: gładkie zwężenie do średnicy rurki
    s -= _cone(0, zc, p.fan_bore / 2, p.bore / 2)
    s -= cut
    # przelot i miejsce na nakrętkę; przy grubej rurce kieszeń kończy się (dachem 45 stopni) pod gniazdem
    free = p.sock_out < p.fan_holes / 2 * 2 ** 0.5 - 3.3
    zt = zc + 60 if free else p.flange_t + 10
    for x, y in fan_screws(p):
        s -= _cyl(x, y, -1, p.flange_t + 1, p.fan_screw_d) + _cyl(x, y, p.flange_t, zt, 6.6)
        s -= Pos(x, y, 0) * _cone(zt, zt + 3.2, 3.3, 0.1)
    for sx in (-1, 1):
        s -= _cyl(sx * p.ear_x, 0, -1, 9, 5.3)
    return s


def build_grille(p: Params) -> Part:
    """41: kratka na wlot, z kieszenią na gąbkę filtra. Od strony wentylatora na stole."""
    top = p.grille_t + p.filter_t
    s = extrude(RectangleRounded(p.flange, p.flange, 4.0), top)
    pocket = Pos(0, 0, p.grille_t) * extrude(RectangleRounded(p.fan_size, p.fan_size, 2.0), top)
    s -= pocket
    r = p.fan_bore / 2
    bars = Part()
    n, pitch = int(r // 6), 6.0
    for k in range(-n, n + 1):
        bars += _box(-r - 1, r + 1, k * pitch - 0.8, k * pitch + 0.8, 0, p.grille_t)
    bars += _box(-1.2, 1.2, -r - 1, r + 1, 0, p.grille_t)
    s -= _cyl(0, 0, -1, p.grille_t + 0.01, 2 * r) - bars
    for x, y in fan_screws(p):  # słupki śrub przechodzą przez narożniki filtra
        s += _cyl(x, y, 0, top, 7.6)
        s -= _cyl(x, y, -1, top + 1, p.fan_screw_d)
    return s


# ----------------------------------------------------------------------
def _shell(p: Params, x0: float, x1: float, closed: bool, inset: float) -> Part:
    """Bryła obrysu dystrybutora: inset=0 zewnątrz, inset=wall wnętrze. Koniec x1 może być zamknięty."""
    z0, z1 = (0.0, p.h) if inset == 0 else (p.top_t, p.h - p.bot_t)
    # ścięcie wnętrza tak dobrane, żeby skośna ścianka miała grubość `wall`
    c = p.edge if inset == 0 else max(p.edge - (p.wall + p.top_t - p.wall * 2 ** 0.5), 0.5)
    c2 = 1.5 if inset == 0 else 0.5
    far = x1 - inset if closed else x1 + 40
    near = x0 - 40
    half = p.w / 2 - inset
    s = Pos((near + far) / 2, 0, z0) * extrude(
        RectangleRounded(far - near, 2 * half, max(p.end_r - inset, 1.0)), z1 - z0)
    s = chamfer(s.faces().sort_by(Axis.Z)[0].edges(), c)
    s = chamfer(s.faces().sort_by(Axis.Z)[-1].edges(), c2)
    return s & _box(x0 - (inset and 1), x1 + (inset and 1), -p.w, p.w, -1, p.h + 1)


def rib_ys(p: Params) -> list[float]:
    step = p.channel + p.rib_t
    return [(k - (p.ribs - 1) / 2) * step for k in range(p.ribs)]


def channel_ys(p: Params) -> list[float]:
    step = p.channel + p.rib_t
    return [(k - p.ribs / 2) * step for k in range(p.ribs + 1)]


def _ribs(p: Params, x0: float, x1: float) -> Part:
    """Żebra niosą nacisk siedzącego; okna z dachem 45 stopni wyrównują ciśnienie między kanałami."""
    out = Part()
    z0, z1 = p.top_t, p.h - p.bot_t
    ww = min(10.0, 2 * (z1 - z0 - 4.0))
    zs = z1 - 1.0 - ww / 2
    for k, y in enumerate(rib_ys(p)):
        rib = _box(x0, x1, y - p.rib_t / 2, y + p.rib_t / 2, z0 - 0.5, z1 + 0.5)
        x = x0 + 10 + (k % 2) * 10
        while x < x1 - 7:
            prof = Polygon((x - ww / 2, z0), (x + ww / 2, z0), (x + ww / 2, zs), (x, zs + ww / 2),
                           (x - ww / 2, zs), align=None)
            rib -= Pos(0, y, 0) * extrude(Plane.XZ * prof, 2, both=True)
            x += 20
        out += rib
    return out


def outlet_xy(p: Params, x0: float, x1: float) -> list[tuple[float, float]]:
    """Otwory wylotowe na osiach kanałów, co drugi kanał przesunięty; poza mufami."""
    pts = []
    n = max(int((x1 - x0) // p.hole_pitch) + 1, 1)
    for k, y in enumerate(channel_ys(p)):
        off = p.hole_pitch / 4 * (1 if k % 2 else -1)
        for i in range(n):
            x = (x0 + x1) / 2 + (i - (n - 1) / 2) * p.hole_pitch + off
            if x0 <= x <= x1:
                pts.append((x, y))
    return pts


def tube_outlets(p: Params) -> list[tuple[float, float]]:
    m = p.sleeve_len / 2 + p.hole_d / 2 + 2
    return outlet_xy(p, m, p.tube_len - m)


def _drill(p: Params, pts) -> Part:
    """Otwory z lejkiem od strony skóry, żeby pianka ich nie zatkała."""
    c = Part()
    r = p.hole_d / 2
    for x, y in pts:
        c += _cyl(x, y, -1, p.top_t + 0.5, p.hole_d) + Pos(x, y, 0) * _cone(-0.01, 1.6, r + 1.6, r)
    return c


def build_tube(p: Params) -> Part:
    """43: odcinek rury, otwarty z obu stron. Górną ścianką na stole."""
    n = p.tube_len
    s = _shell(p, 0, n, False, 0) - _shell(p, 0, n, False, p.wall) + _ribs(p, 0, n)
    return s - _drill(p, tube_outlets(p))


def build_end(p: Params) -> Part:
    """44: zamknięty koniec rury. Otwarta strona w X0."""
    n = p.tube_len
    s = _shell(p, 0, n, True, 0) - _shell(p, 0, n, True, p.wall) + _ribs(p, 0, n - p.wall - 8)
    return s - _drill(p, tube_outlets(p))


def _profile(p: Params, off: float):
    """Przekrój rury w płaszczyźnie XY (góra na Y0) odsunięty o off na zewnątrz."""
    w, h0, h1 = p.w / 2 + off, -off, p.h + off
    k = off * (2 - 2 ** 0.5)
    c, d = max(p.edge + k, 0.5), max(1.5 + k, 0.5)
    if off < 0:                 # wnętrze: ścianki górna i dolna mają własne grubości
        h0, h1 = p.top_t, p.h - p.bot_t
        c = p.edge - (p.wall + p.top_t - p.wall * 2 ** 0.5)
    return Polygon((-w, h0 + c), (-w + c, h0), (w - c, h0), (w, h0 + c), (w, h1 - d), (w - d, h1),
                   (-w + d, h1), (-w, h1 - d), align=None)


def build_inlet(p: Params) -> Part:
    """42: wlot, z okrągłej rurki na płaską rurę. Stoi płaskim końcem na stole, gniazdo u góry.

    Góra jest równa z rurą, całe pogrubienie idzie w dół, w piankę."""
    z0, z1 = p.sleeve_len / 2 + 2, p.sleeve_len / 2 + 2 + p.neck
    axis = Pos(0, p.sock_out, 0)
    s = extrude(_profile(p, 0), z0) + loft([Pos(0, 0, z0) * _profile(p, 0),
                                            Pos(0, p.sock_out, z1) * Circle(p.sock_out)])
    add, cut = _socket(p, z1)
    s += axis * add
    s -= Pos(0, 0, -1) * extrude(_profile(p, -p.wall), z0 + 1)
    s -= loft([Pos(0, 0, z0) * _profile(p, -p.wall), Pos(0, p.sock_out, z1) * Circle(p.bore / 2)])
    s -= axis * cut
    for y in rib_ys(p):         # żebra niosą nacisk w części prostej
        s += _box(y - p.rib_t / 2, y + p.rib_t / 2, p.top_t - 0.5, p.h - p.bot_t + 0.5, 0, z0)
    return s


def build_sleeve(p: Params) -> Part:
    """45: mufa na styk dwóch części. Stoi na stole, oś kanału pionowo (Z)."""
    def prof(off: float, z0: float, z1: float) -> Part:
        return Pos(0, 0, z0) * extrude(_profile(p, off), z1 - z0)

    g, n, m = p.sleeve_gap, p.sleeve_len + p.stop, (p.sleeve_len + p.stop) / 2
    s = prof(g + p.sleeve_wall, 0, n) - prof(g, -1, n + 1)
    # próg pośrodku: obie części dochodzą do niego; schodki po 0,2 mm (45 stopni) nie wymagają podpór
    deep, z = g + 1.0, m - p.stop / 2
    k = 7
    for i in range(1, k + 1):
        lo = z + (i - 1) * deep / k
        hi = lo + deep / k if i < k else m + p.stop / 2
        s += prof(g + 0.5, lo, hi) - _inset(p, deep * i / k - g, m - 4, m + 4)
    return s


def _inset(p: Params, d: float, z0: float, z1: float) -> Part:
    """Obrys rury zmniejszony o d (ujemne: powiększony)."""
    a = _profile(p, max(-d, 0.0))
    s = Pos(0, 0, z0) * extrude(a, z1 - z0)
    if d > 0:
        s = (Pos(0, d, 0) * s) & (Pos(0, -d, 0) * s) & (Pos(d, 0, 0) * s) & (Pos(-d, 0, 0) * s)
    return s


def build_probe(p: Params) -> Part:
    """46: samo gniazdo rurki, do szybkiej przymiarki."""
    add, cut = _socket(p, 2.4)
    return _cyl(0, 0, 0, 2.5, 2 * p.sock_out) + add - cut - _cyl(0, 0, -1, 4, p.bore)


# ----------------------------------------------------------------------
def print_parts(p: Params) -> dict[str, Part]:
    """Zestawy na stół; wszystkie razem to jeden komplet, czyli jeden wentylator."""
    tube, end, sl, dy = build_tube(p), build_end(p), build_sleeve(p), p.w + 14
    # koniec leży, a wlot i mufy stoją za nim w dwóch kolumnach (z dala od klipsów na lewej krawędzi)
    small, row = [end], p.w / 2 + 12
    stand = [build_inlet(p)] + [sl] * (p.tubes + 1)
    for i in range(0, len(stand), 2):
        pair = stand[i:i + 2]
        for k, q in enumerate(pair):
            small.append(Pos(p.w / 2 + k * (p.w + 16), row, 0) * q)
        row += max(q.bounding_box().max.Y for q in pair) + 14
    return {
        "40_kierownica_41_kratka": Part(children=[build_duct(p), Pos(0, p.flange + 14, 0) * build_grille(p)]),
        f"43_rura_x{p.tubes}": Part(children=[Pos(0, i * dy, 0) * tube for i in range(p.tubes)]),
        "42_wlot_44_koniec_45_mufy": Part(children=small),
        "46_probka_rurki": build_probe(p),
    }


def assembly(p: Params, spread: float = 0.0) -> dict[str, Part]:
    """Złożona rura górą do góry: górna ścianka na Z0, wlot od strony -X, zamknięty koniec w +X."""
    up = Rot(180, 0, 0)
    # przekrój z XY (góra na Y0) stawiam pionowo: Y modelu -> -Z, Z modelu -> X
    lay = Plane(origin=(0, 0, 0), x_dir=(0, 1, 0), z_dir=(1, 0, 0)).location * Rot(0, 0, 180)
    out = {"42": Pos(-p.stop - 2 * spread, 0, 0) * (Rot(0, 0, 180) * (lay * build_inlet(p)))}
    x = 0.0
    for i in range(p.tubes + 1):
        out[f"45{i}"] = Pos(x - p.stop - p.sleeve_len / 2 - spread, 0, 0) * (lay * build_sleeve(p))
        out["44" if i == p.tubes else f"43{i}"] = Pos(x, 0, 0) * (up * (
            build_end(p) if i == p.tubes else build_tube(p)))
        x += p.tube_len + p.stop + 2 * spread
    return out


# ---- obliczenia ------------------------------------------------------
def outlet_area(p: Params) -> float:
    """Łączne pole otworów wylotowych jednej rury [mm2]."""
    return (p.tubes + 1) * len(tube_outlets(p)) * pi * p.hole_d ** 2 / 4


def duct_area(p: Params) -> float:
    """Przekrój kanałów wewnątrz rury [mm2]."""
    return (p.w - 2 * p.wall - p.ribs * p.rib_t) * (p.h - p.top_t - p.bot_t)


def pressure_loss(p: Params, q_ls: float, hose_m: float = 0.8) -> dict[str, float]:
    """Szacunek strat ciśnienia [Pa] przy przepływie q [l/s], bez pianki i skóry (te są nieznane)."""
    q, half_rho = q_ls / 1000, 0.6
    dyn = half_rho * (q / (pi * (p.hose_id / 2000) ** 2)) ** 2
    v2 = half_rho * (q / (duct_area(p) * 1e-6)) ** 2
    return {
        "filtr i kratka": half_rho * (q / 1.0e-3) ** 2 * 3,
        "kierownica": 0.1 * dyn,
        "rurka karbowana": (0.08 * hose_m * 1000 / p.hose_id + 0.8) * dyn,   # tarcie + dwa łuki
        "wlot i rura": 0.3 * dyn + 0.5 * v2,
        "otwory": half_rho * (q / (0.62 * outlet_area(p) * 1e-6)) ** 2,
    }


# krzywa wentylatora W40S12BS4A5-5x przy 12 V, odczytana z wykresu w katalogu: (l/s, Pa)
FAN_CURVE = ((0.0, 465), (1.67, 375), (2.5, 320), (3.33, 283), (5.0, 235), (6.67, 218), (8.33, 206),
             (10.0, 152), (12.7, 0))


def operating_point(p: Params, hose_m: float = 0.8) -> tuple[float, float]:
    """Przepływ [l/s] i ciśnienie [Pa], przy których wentylator pokonuje opór toru (bez pianki i skóry)."""
    def fan(q):
        for (q0, p0), (q1, p1) in zip(FAN_CURVE, FAN_CURVE[1:]):
            if q <= q1:
                return p0 + (p1 - p0) * (q - q0) / (q1 - q0)
        return 0.0
    lo, hi = 0.0, FAN_CURVE[-1][0]
    for _ in range(40):
        q = (lo + hi) / 2
        lo, hi = (q, hi) if fan(q) > sum(pressure_loss(p, q, hose_m).values()) else (lo, q)
    return lo, fan(lo)


def outflow_spread(p: Params, q_ls: float = 2.0) -> float:
    """Ile razy więcej powietrza daje najsilniejszy otwór niż najsłabszy (bilans wzdłuż rury)."""
    n = len(channel_ys(p))
    rows = (p.tubes + 1) * len(tube_outlets(p)) // n
    a, duct = n * pi * p.hole_d ** 2 / 4 * 0.62e-6, duct_area(p) * 1e-6
    dh = 4 * p.channel * (p.h - p.top_t - p.bot_t) / 2 / (p.channel + p.h - p.top_t - p.bot_t) / 1000
    # od zamkniętego końca w stronę wlotu: ciśnienie spada, gdy strumień zwalnia, rośnie przez tarcie
    ps, q, flows = 100.0, 0.0, []
    step = p.total_len / rows / 1000
    for _ in range(rows):
        out = a * (ps / 0.6) ** 0.5
        flows.append(out)
        v0, v1 = q / duct, (q + out) / duct
        q += out
        ps += 0.04 * step / dh * 0.6 * v1 ** 2 - 0.7 * 0.6 * (v1 ** 2 - v0 ** 2)
    return max(flows) / min(flows)      # przy stałych współczynnikach nie zależy od przepływu


def stress(p: Params, force: float = 1000.0, dia: float = 50.0) -> dict[str, float]:
    """Naprężenia [MPa] od kolana (siła na kole o średnicy dia) wprost na rurę, bez pianki."""
    q = force / (pi * dia ** 2 / 4)
    plate = 6 * (q * p.channel ** 2 / 12) / p.top_t ** 2 * 3        # x3: spiętrzenie przy otworze
    # najgorszy przypadek: odcinek wisi na mufach, pod spodem nie ma pianki; bez żeber (mają okna)
    hi = p.h - p.top_t - p.bot_t
    parts = [((p.w - 2 * p.edge) * p.top_t, p.top_t / 2, p.w * p.top_t ** 3 / 12),
             (p.w * p.bot_t, p.h - p.bot_t / 2, p.w * p.bot_t ** 3 / 12),
             (2 * p.wall * hi, p.top_t + hi / 2, 2 * p.wall * hi ** 3 / 12)]
    a = sum(t[0] for t in parts)
    c = sum(t[0] * t[1] for t in parts) / a
    inertia = sum(t[2] + t[0] * (t[1] - c) ** 2 for t in parts)
    beam = force / 4 * (p.tube_len - dia / 2) * max(c, p.h - c) / inertia
    return {"ścianka między żebrami": plate, "zginanie odcinka": beam}


# ---- makiety i podglądy ----------------------------------------------
def mock_fan(p: Params) -> Part:
    s = extrude(RectangleRounded(p.fan_size, p.fan_size, 3), p.fan_t) - _cyl(0, 0, -1, p.fan_t + 1, p.fan_bore)
    s += _cyl(0, 0, 2, p.fan_t - 2, 22)
    for k in range(5):
        a = radians(72 * k)
        s += Pos(14 * cos(a), 14 * sin(a), p.fan_t / 2) * (
            Rot(0, 0, 72 * k) * (Rot(40, 0, 0) * Box(9.5, 1.4, 18)))
    for x, y in fan_screws(p):
        s -= _cyl(x, y, -1, p.fan_t + 1, 4.3)
    return s


def mock_hose(p: Params, length: float) -> Part:
    """Prosty odcinek rurki od Z0 w górę; na zewnątrz karby co 5 mm."""
    ri = p.hose_id / 2
    s = _cyl(0, 0, 0, length, p.hose_od - 2.6)
    z = 0.8
    while z + 2.6 <= length:
        s += _cyl(0, 0, z, z + 2.6, p.hose_od)
        z += 5.0
    return s - _cyl(0, 0, -1, length + 1, 2 * ri)


COL = {"40": (0.24, 0.42, 0.68), "42": (0.55, 0.38, 0.62), "43": (0.80, 0.42, 0.20), "44": (0.92, 0.64, 0.32),
       "45": (0.30, 0.55, 0.45), "46": (0.55, 0.55, 0.60)}
GRILLE_COL, FAN_COL, HOSE_COL = (0.45, 0.65, 0.85), (0.20, 0.20, 0.23), (0.55, 0.57, 0.60)


def seat_scheme(p: Params, tube: dict[str, Part]) -> list[tuple[Part, tuple, str]]:
    """Schemat fotela: tubka siedziska leży wzdłuż +X, oparcia stoi; obie zasilane przez szczelinę z tyłu."""
    r = p.hose_od / 2
    x_in = -p.stop - p.sleeve_len / 2 - 2 - p.neck - p.socket_len + 4   # koniec wlotu 42

    def pipe(*pts):
        path = Spline(*pts, tangents=[Vector(*pts[1]) - Vector(*pts[0]), Vector(*pts[-1]) - Vector(*pts[-2])])
        return sweep(Plane(origin=path @ 0, z_dir=path % 0) * Circle(r), path=path)

    def groove(block, x0):
        return (block - _box(x0, p.total_len + 2, -p.w / 2 - 2, p.w / 2 + 2, -p.h - 1, 60)
                - _box(x0, 0, -p.w / 2 - 2, p.w / 2 + 2, -2 * p.sock_out - 2, 60))
    foam, foam2 = (0.93, 0.86, 0.62), (0.88, 0.80, 0.55)
    cush = groove(_box(-60, 400, -230, 230, -70, 15), -61)
    backr = groove(_box(-60, 480, -210, 210, -60, 15), -61)
    tilt = Pos(-150, 0, 75) * Rot(0, -100, 0) * Rot(180, 0, 0)     # oparcie: +X w górę, góra rury do siedzącego
    tilt = tilt * Rot(180, 0, 0) if (tilt * Pos(0, 0, 50)).position.X < (tilt * Pos(0, 0, 0)).position.X else tilt
    out = [(cush, foam, "siedzisko"), (tilt * backr, foam2, "oparcie")]
    out += [(s, COL[k[:2]], "rura 1" if k == "430" else "") for k, s in tube.items()]
    out += [(tilt * s, COL[k[:2]], "rura 2" if k == "430" else "") for k, s in tube.items()]
    fan = [(build_duct(p), COL["40"]), (Pos(0, 0, -p.fan_t) * mock_fan(p), FAN_COL),
           (Pos(0, 0, -p.fan_t) * (Rot(180, 0, 0) * build_grille(p)), GRILLE_COL)]
    zd = p.flange_t + p.cone_len
    ends = [(x_in, 0, -p.sock_out), tuple((tilt * Pos(x_in, 0, -p.sock_out)).position)]
    dirs = [(-1, 0, 0), tuple(Vector(*ends[1]) - (tilt * Pos(x_in + 1, 0, -p.sock_out)).position)]
    for i, (e, d) in enumerate(zip(ends, dirs)):
        at = Pos(140, -285 + i * 105, -150) * Rot(0, -90, 0)       # wentylatory pod siedziskiem, wylotem w tył
        out += [(at * s, c, f"wentylator {i + 1}" if c == FAN_COL else "") for s, c in fan]
        q = (at * Pos(0, 0, zd)).position
        out.append((pipe(tuple(q), (q.X - 60, q.Y, q.Z), tuple(Vector(*e) + Vector(*d) * 45), e), HOSE_COL, ""))
    return out


def previews(p: Params) -> list[Path]:
    sys.path.insert(0, str(HERE.parents[1]))
    from cad.headunit_mount import preview as V
    pv = OUT / "preview"
    pv.mkdir(parents=True, exist_ok=True)

    def m(s, rgb, *lab):
        return (*V.mesh_of(s, 0.1), rgb, *lab)

    duct, grille, fan = build_duct(p), Rot(180, 0, 0) * build_grille(p), mock_fan(p)
    hose = mock_hose(p, 60)
    zs = p.flange_t + p.cone_len
    half = Box(600, 600, 600, align=(Align.CENTER, Align.MIN, Align.CENTER))
    lay = Rot(0, 90, 0)              # oś przepływu poziomo

    def stack(g):
        """Kratka, wentylator, kierownica i rurka w osi, z odstępem g."""
        return [(Pos(0, 0, -p.fan_t - 2 * g) * grille, GRILLE_COL, "41 kratka"),
                (Pos(0, 0, -p.fan_t - g) * fan, FAN_COL, "wentylator"),
                (duct, COL["40"], "40 kierownica"),
                (Pos(0, 0, zs + g * 1.6) * hose, HOSE_COL, "rurka")]

    a0, a1 = assembly(p), assembly(p, 16)
    names = {"42": "42 wlot", "430": "43 rura", "44": "44 koniec", "450": "45 mufa"}
    # fotel: schemat warstw, wymiary pianki założone
    cover, yw, xe = 15.0, p.w / 2 + 1, p.total_len

    def layer(x0, x1, half_w, z0, z1):
        return _box(x0, x1, -half_w, half_w, z0, z1)
    foam = layer(-60, 400, 130, -60, cover) - layer(-61, xe + 1, yw, -p.h - 1, cover + 1)
    foam -= layer(-61, xe + 1, 75, cover - 8, cover + 1) + layer(-61, 0, yw, -2 * p.sock_out - 1, 0)
    mesh = layer(0, xe, yw, 0.2, cover - 8) + layer(0, xe, 75, cover - 8, cover)
    mat, skin = layer(0, 380, 110, cover, cover + 2), layer(-60, 400, 130, cover + 2, cover + 4)
    for i in range(-7, 8):
        mat -= layer(-1, 381, 3, cover - 1, cover + 3).translate((0, i * 14, 0))
    for i in range(-10, 11):
        skin -= layer(0, xe, 0.8, cover, cover + 5).translate((0, i * 7, 0))
    x_end = -p.stop - p.sleeve_len / 2 - 2 - p.neck
    pipe = Pos(x_end, 0, -p.sock_out) * (Rot(0, -90, 0) * mock_hose(p, 60))
    seat = [(foam, (0.93, 0.86, 0.62), "pianka"), (mesh, (0.62, 0.80, 0.90), "siatka 3D"),
            (mat, (0.80, 0.25, 0.20), ""), (skin, (0.25, 0.20, 0.18), ""),
            (pipe, HOSE_COL, "rurka"), *[(s, COL[k[:2]], names.get(k, "")) for k, s in a0.items()]]
    whole = seat_scheme(p, a0)
    back = Box(900, 900, 900, align=(Align.CENTER, Align.MIN, Align.CENTER))
    # przekrój poprzeczny przez rząd otworów pierwszego odcinka
    x_cut = min(x for x, _ in tube_outlets(p))
    cutx = Pos(x_cut, 0, 0) * Box(900, 900, 900, align=(Align.MIN, Align.CENTER, Align.CENTER))

    def lab(s, c, n):
        return m(s, c, *([n] if n else []))
    top = "od góry: skóra (czarna), mata grzewcza (czerwona), siatka 3D. Grubości pianki założone"
    return [
        V.shot([m(lay * s, c, n) for s, c, n in stack(18)], pv / "01_adapter_rozstrzelony.png",
               "Adapter na wentylator: kolejność składania", view_dir=(0.5, 1.0, -0.6), px_per_mm=8),
        V.shot([m((lay * s) & half, c, n) for s, c, n in stack(0)], pv / "02_adapter_przekroj.png",
               "Adapter: przekrój, powietrze płynie w prawo", "[mm]", "[mm]", view_dir=(0, 1, 0), px_per_mm=10),
        V.shot([lab(s, COL[k[:2]], names.get(k, "")) for k, s in a1.items()],
               pv / "03_rura_rozstrzelona.png", "Rura z otworami: części 42-45, otworami do góry",
               view_dir=(0.35, 1.0, -0.8), px_per_mm=5),
        V.shot([m(s, COL[k[:2]]) for k, s in a0.items()], pv / "04_rura_zlozona.png",
               "Rura złożona, wejście rurki z lewej", view_dir=(0.6, 1.0, -0.7), px_per_mm=5),
        V.shot([m(s & Pos(0, 0, -p.h / 2) * Box(900, 900, 900, align=(Align.CENTER, Align.CENTER, Align.MAX)),
                  COL[k[:2]]) for k, s in a0.items()],
               pv / "05_rura_wnetrze.png", "Rura przecięta w połowie grubości: kanały i żebra",
               view_dir=(0.0, 0.5, -1.0), px_per_mm=5),
        V.shot([lab(s & cutx, c, n) for s, c, n in seat if s.bounding_box().max.X > x_cut], pv / "06_fotel_w_poprzek.png",
               f"Siedzisko w poprzek, {top}", "[mm]", "[mm]", view_dir=(1, 0, 0), px_per_mm=6),
        V.shot([lab(s & back, c, n) for s, c, n in seat], pv / "07_fotel_wzdluz.png",
               f"Siedzisko wzdłuż (tył z lewej), {top}", "[mm]", "[mm]", view_dir=(0, 1, 0), px_per_mm=4),
        V.shot([lab(s, c, n) for s, c, n in whole], pv / "08_komplet_na_fotel.png",
               "Komplet na jeden fotel bez skóry, siatki i maty: 2 wentylatory, 2 rury (schemat)",
               view_dir=(-0.62, 1.0, -0.62), px_per_mm=2.2)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--set", action="append", default=[], metavar="NAZWA=MM", help="zmiana wymiaru z Params")
    known = {f.name: f.type for f in fields(Params)}
    over = {}
    for item in ap.parse_args().set:
        k, _, v = item.partition("=")
        if k not in known:
            ap.error(f"nieznany wymiar: {k}")
        over[k] = int(v) if known[k] == "int" else float(v)
    p = replace(Params(), **over)
    p.check()
    OUT.mkdir(parents=True, exist_ok=True)
    for n, s in print_parts(p).items():
        export_step(s, str(OUT / f"{n}.step"))
        export_stl(s, str(OUT / f"{n}.stl"), tolerance=0.03)
        b = s.bounding_box().size
        print(f"{n}: {b.X:.1f} x {b.Y:.1f} x {b.Z:.1f} mm, {s.volume / 1000:.1f} cm3")
    print(f"długość rury {p.total_len:.0f} mm, otwory razem {outlet_area(p):.0f} mm2, "
          f"rurka {pi * p.hose_id ** 2 / 4:.0f} mm2")
    for q in (1.0, 2.0, 3.0):
        d = pressure_loss(p, q)
        print(f"{q} l/s: {sum(d.values()):.0f} Pa  " + ", ".join(f"{k} {v:.0f}" for k, v in d.items()))
    print("pełne obroty: {:.1f} l/s przy {:.0f} Pa".format(*operating_point(p)))
    print("naprężenia [MPa]: " + ", ".join(f"{k} {v:.1f}" for k, v in stress(p).items()))
    print(f"najsilniejszy otwór daje {outflow_spread(p):.2f} raza tyle co najsłabszy")
    for f in previews(p):
        print(f)


if __name__ == "__main__":
    main()
