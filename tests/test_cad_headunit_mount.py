"""Testy geometrii obudowy ekranu (cad/headunit_mount).

Wymagają build123d (osobny venv, patrz cad/headunit_mount/README.md); w głównym
venv projektu cały plik jest pomijany (SKIP).
"""

import math
import re
from pathlib import Path

import pytest

pytest.importorskip("build123d")

from cad.headunit_mount import parts as P  # noqa: E402
from cad.headunit_mount.params import DEFAULT  # noqa: E402

pytestmark = pytest.mark.timeout(600)

EPS = 1e-2  # mm^3 — dopuszczalna „objętość” styku powierzchni


@pytest.fixture(scope="module")
def p():
    return DEFAULT


@pytest.fixture(scope="module")
def parts(p):
    return P.build_all(p)


@pytest.fixture(scope="module")
def frame(parts):
    return parts[P.RAMA]


@pytest.fixture(scope="module")
def cover(parts):
    return parts[P.POKRYWA]


@pytest.fixture(scope="module")
def insert(parts):
    return parts[P.WKLADKA]


@pytest.fixture(scope="module")
def carrier(parts):
    return parts[P.NOSNIK]


@pytest.fixture(scope="module")
def split_frames():
    return P.build_frame(DEFAULT.with_(split_frame=True))


def vol(shape):
    return 0.0 if shape is None else sum(s.volume for s in shape.solids())


def inter(a, b):
    return vol(a & b)


# ----------------------------------------------------------------------
def test_each_part_is_single_valid_solid(parts, split_frames):
    for name, part in list(parts.items()) + [("split_l", split_frames[0]), ("split_r", split_frames[1])]:
        assert len(part.solids()) == 1, name
        assert part.is_valid, name
        assert part.volume > 100, name


def _fits(size, p, brim):
    sx, sy, sz = size
    ok_xy = (sx + 2 * brim <= p.bed_x and sy + 2 * brim <= p.bed_y) or \
            (sy + 2 * brim <= p.bed_x and sx + 2 * brim <= p.bed_y)
    return ok_xy and sz <= p.bed_z


BIG_BED = dict(bed_x=270.0, bed_y=205.0, bed_z=205.0)   # np. Anycubic 4Max Pro: pełna rama i pokrywa


def test_parts_fit_printer_bed_in_print_pose(parts, p):
    """Pełne części (03 rama, 05 pokrywa w całości) — na dużym stole 270 x 205; nośnik 06
    stojąco wzdłuż X. Pełna rama mieści się tam tylko BEZ zapasu na szlif (sand_allow = 0):
    266 + 2 x 2 mm brimu = 270 mm."""
    big = p.with_(**BIG_BED)
    full = P.build_all(p.with_(sand_allow=0.0))
    for name in parts:
        part = full[name]
        posed = P.print_pose(name, part)
        bb = posed.bounding_box()
        assert abs(bb.min.Z) < 1e-6, name
        size = (bb.size.X, bb.size.Y, bb.size.Z)
        assert _fits(size, big, p.brim_margin), (name, size)


@pytest.fixture(scope="module")
def ender(p):
    return P.ender_set(p)


def test_ender3_set_fits_220_bed(ender, p):
    """Komplet druk_ender3/ mieści się na stole 220 x 220 (rama z brimem 8 mm, reszta 2 mm);
    STL są już obrócone tak, jak mają leżeć (nośnik 06 po przekątnej)."""
    assert (p.bed_x, p.bed_y) == (220.0, 220.0)
    assert tuple(ender) == P.ENDER_SET
    for name, part in ender.items():
        brim = 8.0 if P.part_number(name) == "03" else p.brim_margin
        posed = P.bed_pose(name, part, p, brim)
        bb = posed.bounding_box()
        assert abs(bb.min.Z) < 1e-6, name
        assert bb.size.X + 2 * brim <= p.bed_x + 1e-6 and bb.size.Y + 2 * brim <= p.bed_y + 1e-6, \
            (name, bb.size.X, bb.size.Y)
        assert bb.size.Z <= p.bed_z
        assert len(part.solids()) == 1 and part.is_valid, name
    # nośnik 251 mm leży po przekątnej, reszta prosto
    flat = P.print_pose(P.NOSNIK, ender[P.NOSNIK]).bounding_box()
    assert P.bed_angle(flat.size.X, flat.size.Y, p, p.brim_margin) == 45.0


def test_whole_frame_and_cover_rejected_on_220_bed(parts, p):
    for name in (P.RAMA, P.POKRYWA):
        with pytest.raises(ValueError, match="nie mieści się"):
            P.bed_pose(name, parts[name], p)


def test_split_cover_rebuilds_whole_cover(ender, cover):
    pieces = [ender[n] for n in P.POKRYWA_CZ]
    for a, b in zip(pieces, pieces[1:]):
        assert inter(a, b) < EPS
    # luz wpustów 0.15 mm na stronę ubywa z objętości — reszta bez zmian
    total = sum(x.volume for x in pieces)
    assert total == pytest.approx(cover.volume, rel=0.003)
    assert total < cover.volume


def test_split_cover_tabs_lock_and_each_piece_screwed(ender, p):
    """Na każdym cięciu część lewa ma wpusty wchodzące w prawą (blokują X i Z); skrajne części
    mają po szynie, każda część ma własny wkręt do ramy."""
    pieces = [ender[n] for n in P.POKRYWA_CZ]
    xs = p.cover_split_xs
    assert len(pieces) == len(xs) + 1 == 3
    yc = (p.cover_in_y + p.cover_back_y) / 2
    for k, s in enumerate(xs):
        left, right = pieces[k], pieces[k + 1]
        assert left.bounding_box().max.X == pytest.approx(s + P.COVER_TAB[2], abs=0.05)
        assert right.bounding_box().min.X == pytest.approx(s, abs=0.05)
        for zc in p.cover_tab_zs:
            probe = P.box(s + 1, s + 3, yc - 0.5, yc + 0.5, zc - 1, zc + 1)
            assert inter(left, probe) > 0.5 * vol(probe) and inter(right, probe) < EPS, (s, zc)
    for piece, sign in ((pieces[0], -1), (pieces[-1], 1)):
        rail = P.prism_z(P.rail_poly(p, sign * p.rail_x), p.rail_z0 + 5, p.rail_z1 - 5)
        assert inter(piece, rail) > 0.9 * vol(rail), sign
    screws = list(P.usb_layouts(p)["screws"]) + list(p.top_screw_xs)
    edges = (-1e3,) + tuple(xs) + (1e3,)
    for a, b in zip(edges, edges[1:]):
        assert any(a < x < b for x in screws), (a, b)


def test_split_cover_rejects_bad_cut(p):
    with pytest.raises(ValueError, match="szyna"):
        P.check_cover_split(p.with_(cover_split_xs=(-65.0, 51.5)))
    with pytest.raises(ValueError, match="okno tulei"):
        P.check_cover_split(p.with_(cover_split_xs=(-51.5, 42.0)))
    with pytest.raises(ValueError, match="wpust"):
        P.check_cover_split(p.with_(cover_tab_zs=(25.0,)))
    with pytest.raises(ValueError, match="rosnąco"):
        P.check_cover_split(p.with_(cover_split_xs=(51.5, -51.5)))


def test_split_cover_in_build_all(p):
    parts_split = P.build_all(p.with_(split_cover=True))
    assert P.POKRYWA not in parts_split
    assert set(P.POKRYWA_CZ) <= set(parts_split)


def test_split_frame_halves_fit_with_real_brim(split_frames, p):
    for name, half in zip((P.RAMA_L, P.RAMA_P), split_frames):
        bb = P.print_pose(name, half).bounding_box()
        assert _fits((bb.size.X, bb.size.Y, bb.size.Z), p, 8.0)


def test_split_halves_named_left_right_from_front(p):
    """03A = lewa, 03B = prawa patrząc z przodu (X+ w prawo); ten sam podział w build_all."""
    sp = p.with_(split_frame=True)
    parts_split = P.build_all(sp)
    assert P.RAMA not in parts_split
    left, right = parts_split[P.RAMA_L], parts_split[P.RAMA_P]
    sx = sp.frame_split_xs[0]
    assert left.bounding_box().center().X < sx < right.bounding_box().center().X
    assert left.bounding_box().min.X < sx < 0 < right.bounding_box().max.X


def test_split_halves_rebuild_whole_frame(split_frames, frame, p):
    """03A + 03B + listwa 03C = rama w całości (bez luzów ogonów listwy)."""
    strip = P.build_tab_strip(p.with_(split_frame=True))
    assert inter(split_frames[0], split_frames[1]) < EPS
    for half in split_frames:
        assert inter(half, strip) < EPS
    total = split_frames[0].volume + split_frames[1].volume + strip.volume
    assert total == pytest.approx(frame.volume, rel=0.01)


def test_split_frame_prints_back_down(split_frames, p):
    """Rama dzielona leży TYŁEM na stole (płaski tył, nic nie wystaje za y = cover_back_y),
    lico (y = frame_y0) na górze wydruku — odciski stołu nie trafią na widoczną stronę."""
    for name, half in zip(P.RAMA_CZ, split_frames):
        assert half.bounding_box().max.Y == pytest.approx(p.cover_back_y, abs=1e-6)
        posed = P.print_pose(name, half)
        bb = posed.bounding_box()
        assert abs(bb.min.Z) < 1e-6
        assert bb.size.Z == pytest.approx(p.cover_back_y - p.frame_y0, abs=1e-6)
        # pierwsza warstwa: tylna ścianka ramy (pierścień), co najmniej kilka cm^2
        first = inter(posed, P.box(-500, 500, -500, 500, 0.0, 0.2)) / 0.2
        assert first > 500.0, (name, first)


def test_tab_strip_tongues_lock_both_halves(split_frames, p):
    """Listwa 03C: płaska (2.5 mm), ogony w gniazdach OBU połówek (z luzem, bez kolizji),
    otwory na 3 wkręty M3 w osiach wkrętów pokrywy; leży spodem na stole."""
    sp = p.with_(split_frame=True)
    strip = P.build_tab_strip(sp)
    top_in = p.glass_z1 + p.glass_clr
    bb = strip.bounding_box()
    assert bb.min.Z == pytest.approx(top_in + p.groove_depth) and bb.max.Z == pytest.approx(p.frame_h)
    assert bb.max.Y == pytest.approx(p.cover_back_y + p.top_tab_d)
    halves = dict(zip(P.RAMA_CZ, split_frames))
    for x in p.tab_tongue_xs:
        tongue = P.box(x - 1, x + 1, p.cover_back_y - p.tab_tongue_l + 0.3, p.cover_back_y - 0.3,
                       bb.min.Z + 0.2, bb.max.Z - 0.2)
        assert inter(strip, tongue) > 0.95 * vol(tongue), x
        owner = P.RAMA_L if x < p.frame_split_xs[0] else P.RAMA_P
        # za ogonem (w głąb ramy) jest materiał połówki — ogon nie wysunie się do tyłu
        behind = P.box(x - 4.5, x + 4.5, p.cover_back_y - p.tab_tongue_l - 1.2,
                       p.cover_back_y - p.tab_tongue_l - 0.3, bb.min.Z + 0.2, bb.max.Z - 0.2)
        assert inter(halves[owner], behind) > 0.95 * vol(behind), x
    for sx in p.top_screw_xs:
        hole = P.cyl_z(sx, p.top_screw_y, p.screw_m3_clear - 0.2, bb.min.Z - 1, bb.max.Z + 1)
        assert inter(strip, hole) < EPS, sx
    posed = P.print_pose(P.LISTWA, strip).bounding_box()
    assert posed.size.Z == pytest.approx(p.frame_h - top_in - p.groove_depth)
    with pytest.raises(ValueError):
        P.build_tab_strip(sp.with_(tab_tongue_xs=(0.0,)))      # na wkręcie M3
    with pytest.raises(ValueError):
        P.build_tab_strip(sp.with_(tab_tongue_xs=(-38.0,)))    # na cięciu ramy


# ----------------------------------------------------------------------
# Wkładka dzielona 01A–01E (krótkie wydruki)
# ----------------------------------------------------------------------
def test_split_insert_rebuilds_whole_insert(ender, insert, p):
    pieces = [ender[n] for n in P.WKLADKA_CZ]
    assert len(pieces) == len(p.insert_split_ys) + 1 == 5
    for a, b in zip(pieces, pieces[1:]):
        assert inter(a, b) < EPS
    total = sum(x.volume for x in pieces)
    # luz pióra i faza wpustu ubywają z objętości (~1.3 %), nic nie przybywa
    assert total < insert.volume
    assert total == pytest.approx(insert.volume, rel=0.02)
    # części leżą kolejno w Y: część k kończy się na cięciu + pióro, następna zaczyna na cięciu
    for k, c in enumerate(p.insert_split_ys):
        assert pieces[k].bounding_box().max.Y == pytest.approx(c + p.insert_tongue_l, abs=0.05)
        assert pieces[k + 1].bounding_box().min.Y == pytest.approx(c, abs=0.05)


def test_split_insert_tongue_enters_groove(ender, p):
    """Pióro (wewnętrzna połowa ścianki górnej, x = 30) części bliżej czoła siedzi we wpuście
    następnej części; zewnętrzna połowa ścianki należy do części dalszej."""
    pieces = [ender[n] for n in P.WKLADKA_CZ]
    t, f = p.sleeve_wall, p.insert_tongue_fit
    Hs = p.sleeve_h
    for k, c in enumerate(p.insert_split_ys):
        y0, y1 = c + 0.5, c + p.insert_tongue_l - 0.5
        inner = P.box(25, 35, y0, y1, Hs - t + 0.1, Hs - t / 2 - f - 0.1)     # pióro
        outer = P.box(25, 35, y0, y1, Hs - t / 2 + 0.1, Hs - 0.4)             # zewn. połowa ścianki
        assert inter(pieces[k], inner) > 0.95 * vol(inner), c
        assert inter(pieces[k + 1], inner) < EPS, c
        assert inter(pieces[k + 1], outer) > 0.95 * vol(outer), c


def test_split_insert_pieces_short_and_on_bed(ender, p):
    """Każda część wkładki leży stroną bliżej czoła na stole i jest niska (krótki wydruk)."""
    for n in P.WKLADKA_CZ:
        bb = P.bed_pose(n, ender[n], p).bounding_box()
        assert abs(bb.min.Z) < 1e-6 and bb.size.Z < 35.0, (n, bb.size.Z)


def test_split_insert_rejects_bad_cut(p):
    with pytest.raises(ValueError, match="gniazdo szyny"):
        P.check_insert_split(p.with_(insert_split_ys=(-25.0, 0.0, 28.0, 56.0)))
    with pytest.raises(ValueError, match="łapacza"):
        P.check_insert_split(p.with_(insert_split_ys=(-17.0, 0.0, 40.0, 56.0)))
    with pytest.raises(ValueError, match="rozpórki"):
        P.check_insert_split(p.with_(insert_split_ys=(-17.0, 0.0, 28.0, 66.0)))
    with pytest.raises(ValueError, match="cięcia"):
        P.check_insert_split(p.with_(insert_split_ys=(-17.0, 0.0, 28.0)))


def test_insert_rear_rib_holds_top_wall(insert, p):
    """Za obudowami łapaczy górna ścianka tulei trzyma się boków przez żebra tylne
    (kanały języczków rozcinają górne narożniki na całej długości)."""
    hx0 = P.claw_housing_box(p)[0]
    for s in (-1, 1):
        rib = P.box(*sorted((s * (hx0 + 0.3), s * (hx0 + p.claw_housing_wall - 0.3))),
                    p.sleeve_depth - 10, p.sleeve_depth - 1, p.sleeve_wall + 1, p.sleeve_h - p.sleeve_wall - 1)
        assert inter(insert, rib) > 0.95 * vol(rib), s


def test_glass_pocket_holds_glass_with_clearance(frame, p):
    assert p.pocket_w >= p.glass_w + 2 * p.glass_clr - 1e-9
    assert p.pocket_h >= p.glass_h + 2 * p.glass_clr - 1e-9
    gz0, gz1 = p.glass_z0 - p.glass_clr + 0.02, p.glass_z1 + p.glass_clr - 0.02
    region = P.box(-p.pocket_w / 2 + 0.02, p.pocket_w / 2 - 0.02,
                   p.frame_y0 + p.lip_t + 0.02, p.cover_in_y - 0.02, gz0, gz1)
    assert inter(frame, region) < EPS
    # i da się ją włożyć od tyłu: cała droga do tylnej krawędzi wolna
    path = P.box(-p.glass_w / 2, p.glass_w / 2, p.glass_front_y, p.cover_back_y + 1, p.glass_z0, p.glass_z1)
    assert inter(frame, path) < EPS


def test_lip_overlaps_glass_but_not_active_area(frame, p):
    aa_margin = 2.0
    gz = (p.glass_z0 + p.glass_z1) / 2
    aa = P.box(-p.aa_w / 2 - aa_margin, p.aa_w / 2 + aa_margin, p.frame_y0 - 1, p.glass_front_y,
               gz - p.aa_h / 2 - aa_margin, gz + p.aa_h / 2 + aa_margin)
    assert inter(frame, aa) < EPS
    # rant zachodzi na szybę (trzyma ją od przodu) — z każdej strony
    lip_zone = P.box(-p.glass_w / 2, p.glass_w / 2, p.frame_y0, p.frame_y0 + p.lip_t,
                     p.glass_z0, p.glass_z1)
    assert inter(frame, lip_zone) > 0.5 * p.lip_overlap * (p.glass_w + p.glass_h)
    assert p.lip_overlap >= 2.0


def test_knob_clearance_cut(frame, p):
    assert p.knob_cut_d >= p.knob_d + 2 * p.knob_clr - 1e-9
    assert p.knob_cut_d >= 40.0 + 2 * p.knob_clr - 1e-9
    knob = P.cyl_y(0, p.knob_cz, p.knob_cut_d - 0.05, p.frame_y0 - 1, p.bar_front_y)
    assert inter(frame, knob) < EPS


def test_measured_pocket_and_sleeve(insert, p):
    """Kieszeń zmierzona: 181.5 x 55; tuleja = kieszeń - luz (181.0 x 54.0) + żeberka zgniatane."""
    assert (p.din_w, p.din_h) == (181.5, 55.0)
    assert p.sleeve_w == pytest.approx(181.0) and p.sleeve_h == pytest.approx(54.0)
    assert p.sleeve_depth <= p.panel_y - 2.0 and p.sleeve_depth == pytest.approx(78.0)
    body = insert & P.box(-500, 500, 0, p.sleeve_depth, 10, 30)  # bez żeberek i uszu
    assert body.bounding_box().size.X <= p.din_w - 2 * p.sleeve_clr_side + 1e-6
    top = insert & P.box(10, 50, 0, p.sleeve_depth, -10, 100)  # między żeberkami
    assert top.bounding_box().max.Z <= p.din_h - p.sleeve_clr_top + 1e-6
    # żeberka zgniatane wystają minimalnie (wcisk <= 0.5 mm)
    full = (insert & P.box(-p.din_w / 2 + 0.5, p.din_w / 2 - 0.5, 0, 500, -50, 300)).bounding_box()
    assert p.din_h < full.max.Z <= p.din_h + 0.5
    side = (insert & P.box(-500, 500, 0, p.side_edge_y, 0, 40)).bounding_box()
    assert p.din_w / 2 < side.max.X <= p.din_w / 2 + 0.5
    assert full.max.Y <= p.din_depth
    # czoło wkładki przed licem mieści się pod daszkiem
    nose = (insert & P.box(-500, 500, -100, 0, -50, 300)).bounding_box()
    assert nose.max.Z <= p.din_h - 0.5


def test_assembly_bottom_at_pocket_floor(parts, p):
    """Dół ramy i tulei = dno kieszeni; pod nim tylko uszy dolne kołnierza 01 (na półce ramki,
    za dołem ramy)."""
    zmins = {n: s.bounding_box().min.Z for n, s in parts.items() if n != P.WKLADKA}
    assert min(zmins.values()) == pytest.approx(0.0, abs=1e-6)
    assert zmins[P.RAMA] == pytest.approx(0.0, abs=1e-6)
    ins = parts[P.WKLADKA]
    assert ins.bounding_box().min.Z == pytest.approx(-p.ear_low_drop)
    sleeve = ins & P.box(-500, 500, 0, 500, -50, 300)
    assert sleeve.bounding_box().min.Z == pytest.approx(0.0, abs=1e-6)


def test_no_interference_between_parts(parts):
    names = [n for n in parts if n != P.TULEJKA]
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            assert inter(parts[a], parts[b]) < EPS, (a, b)


def test_rails_mate_with_slots_within_clearance(cover, insert, p):
    assert inter(cover, insert) < EPS
    d = p.fit + 0.05
    for dx in (-d, d):
        assert inter(P.Pos(dx, 0, 0) * cover, insert) > EPS, dx
    # szyna opiera się na dnie gniazda (Część 2 nie opadnie niżej)
    assert inter(P.Pos(0, 0, -0.1) * cover, insert) > EPS
    # do góry można ją wysunąć (gniazda otwarte od góry): przesunięcie w górę bez kolizji
    assert inter(P.Pos(0, 0, 30) * cover, insert) < EPS
    # szyny w całości przed daszkiem (wsuwanie z góry przed daszkiem)
    assert cover.bounding_box().max.Y <= p.brow_y + 1e-6


def test_cable_passage_continuous(parts, p):
    solids = [s for n, s in parts.items() if n != P.TULEJKA]
    main = P.box(-4, 4, p.cover_in_y - 3, p.sleeve_depth + 1, 36, 44)
    for s in solids:
        assert inter(s, main) < EPS


USB_CASES = [(ux, mir) for ux in (27.5, -27.5) for mir in (True, False)] + \
    [(ux, True) for ux in (-100.0, -60.0, 0.0, 60.0, 100.0)] + [(100.0, False), (-60.0, False)]


def _usb_check(q, frame, cover, insert):
    """Wtyk mieści się w KAŻDYM gnieździe w całym zakresie +/- usb_c_tol, kabel dochodzi
    do przelotu, wtopki M3 pokrywy zostają w pełnym materiale."""
    u = P.usb_layouts(q)
    for k in u["sockets"]:
        ux = k["x"]
        for dx in (-q.usb_c_tol, 0.0, q.usb_c_tol):
            x = max(k["slot"][0] + q.usb_plug_w / 2, min(k["slot"][1] - q.usb_plug_w / 2, ux + dx))
            plug = P.box(x - q.usb_plug_w / 2 + 0.05, x + q.usb_plug_w / 2 - 0.05,
                         q.bar_front_y + q.usb_c_y - q.usb_plug_l / 2,
                         q.bar_front_y + q.usb_c_y + q.usb_plug_run, q.bar_z0 - q.usb_plug_h, q.bar_z0)
            assert inter(frame, plug) < EPS, (ux, dx)
        # kabel: od gniazda w bok (jeśli trzeba), przez pokrywę do przelotu wkładki i w głąb
        xc, yc, zc = k["target"], k["y0"] + 2.0, (k["z0"] + q.bar_z0) / 2
        r = 1.5
        rods = [P.box(min(ux, xc) - r, max(ux, xc) + r, yc - r, yc + r, zc - r, zc + r),
                P.box(xc - r, xc + r, yc - r, q.front_block + 5, zc - r, zc + r)]
        for rod in rods:
            for s in (frame, cover, insert):
                assert inter(s, rod) < EPS, ux
    for sx in u["screws"]:
        ring = P.cyl_y(sx, q.cover_screw_z, q.insert_m3_d + 2.4, q.cover_in_y - q.insert_m3_l,
                       q.cover_in_y - 0.1) - P.cyl_y(sx, q.cover_screw_z, q.insert_m3_d + 0.1,
                                                     q.cover_in_y - 10, q.cover_in_y + 1)
        assert inter(frame, ring) > 0.95 * vol(ring), sx
        bolt = P.cyl_y(sx, q.cover_screw_z, 2.9, q.cover_in_y - q.insert_m3_l, q.cover_back_y + 1)
        assert inter(frame, bolt) < EPS and inter(cover, bolt) < EPS, sx
        # otwór w pokrywie ma pełny materiał wokół (nie wpada w wycięcie kablowe)
        ring_c = P.cyl_y(sx, q.cover_screw_z, q.screw_m3_clear + 2.0, q.cover_in_y + 0.1,
                         q.cover_back_y - 0.1) - P.cyl_y(sx, q.cover_screw_z, q.screw_m3_clear + 0.1,
                                                         q.cover_in_y - 1, q.cover_back_y + 1)
        assert inter(cover, ring_c) > 0.9 * vol(ring_c), sx
    _carrier_screw_check(q, frame, P.build_carrier(q))


def _carrier_screw_check(q, frame, carrier):
    """Wkręty M3 nośnika od spodu ramy: przelot przez pełną półkę (nie przez wycięcie USB-C),
    łeb w pogłębieniu, otwór pod wkręt 3.0 w stopce nośnika ze ścianką >= p.wall."""
    cs = P.usb_layouts(q)["carrier"]
    assert len(cs) == 2 and cs[0] < 0 < cs[1]
    y = q.carrier_screw_y
    for cx in cs:
        assert q.bracket_w / 2 < abs(cx) < q.bar_w / 2
        # przelot w półce (od łba w pogłębieniu do spodu nośnika) — bez kolizji
        bolt = P.cyl_z(cx, y, 2.9, -1, q.bar_z0 - 0.01)
        assert inter(frame, bolt) < EPS, cx
        # otwór pilotowy w stopce: wolny na całej głębokości
        bolt = P.cyl_z(cx, y, q.carrier_pilot_d - 0.1, -1, q.bar_z0 + q.carrier_pilot_depth - 0.1)
        assert inter(frame, bolt) < EPS and inter(carrier, bolt) < EPS, cx
        head = P.cyl_z(cx, y, 5.6, -1, q.carrier_cbore_h - 0.05)
        assert inter(frame, head) < EPS, cx
        # pełny materiał półki wokół przelotu (wkręt dociska nośnik do półki)
        ring_f = P.cyl_z(cx, y, q.screw_m3_clear + 2.0, q.carrier_cbore_h + 0.1, q.bar_z0 - 0.1) - \
            P.cyl_z(cx, y, q.screw_m3_clear + 0.1, -5, 50)
        assert inter(frame, ring_f) > 0.95 * vol(ring_f), cx
        # ścianka wokół otworu pod wkręt w stopce nośnika (>= p.wall z każdej strony)
        ring_c = P.cyl_z(cx, y, q.carrier_pilot_d + 2 * q.wall,
                         q.bar_z0 + q.carrier_pilot_cb_h + 0.1, q.bar_z0 + q.carrier_pilot_depth) - \
            P.cyl_z(cx, y, q.carrier_pilot_d + 0.1, -5, 80)
        assert inter(carrier, ring_c) > 0.98 * vol(ring_c), cx
        # wtopka nośnika i wtopki M3 pokrywy w półce się nie przecinają
        for sx in P.usb_layouts(q)["screws"]:
            assert abs(sx - cx) >= q.insert_m3_d / 2 + q.screw_m3_clear / 2 + 1.2, (sx, cx)


def test_usb_c_default_measured_position(p):
    """Zmierzone 27,5 mm od środka, PO PRAWEJ pokrętła (patrząc z przodu) -> jedno gniazdo
    ±8 mm; przy usb_c_mirror (strona nieznana) dwa lustrzane."""
    assert p.usb_c_x == pytest.approx(27.5) and not p.usb_c_mirror
    u = P.usb_layouts(p)
    assert [k["slot"] for k in u["sockets"]] == [(13.5, 41.5)]
    assert P.usb_layout(p)["slot"] == (13.5, 41.5)
    m = P.usb_layouts(p.with_(usb_c_mirror=True))
    slots = sorted(k["slot"] for k in m["sockets"])
    assert slots == [(-41.5, -13.5), (13.5, 41.5)]
    # między wycięciami zostaje pełna półka pod pokrętłem
    assert slots[1][0] - slots[0][1] >= 25.0


def test_bar_opening_corners_rounded_like_panel(p):
    """Otwór panelu w rancie ma narożniki R = bar_corner_r + luz (panel ma zaokrąglone rogi):
    w samym rogu jest materiał ramy, a panel z zaokrąglonymi rogami nie koliduje z ramą."""
    from cad.headunit_mount import build as B
    assert p.bar_corner_r == pytest.approx(3.0)
    f = P.build_frame_whole(p)
    x = -(p.bar_w / 2 + p.bar_clr)
    y = (p.frame_y0 + 0.3, p.frame_y0 + p.lip_t - 0.3)
    for z in (p.bar_z0 + 0.2, p.bar_open_z1 - 0.4):
        corner = P.box(x, x + 0.4, *y, z, z + 0.2)
        assert inter(f, corner) > 0.95 * vol(corner), z
    # panel (bez wtyku) w swoim miejscu nie wchodzi w ramę
    assert inter(f, B.mock_bar(p, bracket=False)) < EPS


@pytest.mark.parametrize("ux,mirror", USB_CASES)
def test_usb_c_opening_and_cable_route(insert, ux, mirror):
    """Gniazdo USB-C w dowolnym miejscu panelu (i lustrzane): wtyk się mieści, kabel dochodzi
    do przelotu, wtopki M3 pokrywy zostają w pełnym materiale."""
    q = DEFAULT.with_(usb_c_x=ux, usb_c_mirror=mirror)
    frame, cover = P.build_frame_whole(q), P.build_cover(q)
    for part in (frame, cover):
        assert len(part.solids()) == 1 and part.is_valid
    n = len(P.usb_layouts(q)["sockets"])
    assert n == (2 if mirror and ux != 0 else 1)
    _usb_check(q, frame, cover, insert)
    if not mirror and ux != 0:
        # bez lustra po drugiej stronie półka zostaje pełna
        a0, a1 = P.usb_layouts(q)["sockets"][0]["slot"]
        if a0 > 0 or a1 < 0:
            hw = P.bulge_half_w(q, q.bulge_clr) + 0.5    # poza gniazdem na wybrzuszenie
            o0, o1 = (max(a0 + 1, hw), a1 - 1) if a0 > 0 else (a0 + 1, min(a1 - 1, -hw))
            other = P.box(-o1, -o0, q.bar_front_y + 2, q.bar_front_y + 15,
                          q.bar_z0 - 3, q.bar_z0 - 0.5)
            assert inter(frame, other) > 0.9 * vol(other)


def test_usb_c_mirror_split_frame():
    q = DEFAULT.with_(split_frame=True)
    halves = P.build_frame(q)
    assert all(len(h.solids()) == 1 and h.is_valid for h in halves)


def test_usb_c_bad_positions_rejected():
    with pytest.raises(ValueError):
        P.usb_layouts(DEFAULT.with_(usb_c_x=200))
    with pytest.raises(ValueError, match="złącze ramy"):
        P.usb_layouts(DEFAULT.with_(usb_c_x=-20, split_frame=True))
    # lustrzane gniazdo też trafia w złącze ramy dzielonej (cięcie x = -36)
    with pytest.raises(ValueError, match="złącze ramy"):
        P.usb_layouts(DEFAULT.with_(usb_c_x=20, usb_c_mirror=True, split_frame=True))
    P.usb_layouts(DEFAULT.with_(usb_c_x=20, usb_c_mirror=False, split_frame=True))
    # wkręty M3 nie mają gdzie uciec -> czytelny błąd
    with pytest.raises(ValueError):
        P.usb_layouts(DEFAULT.with_(usb_c_x=100, usb_c_tol=60))


@pytest.mark.parametrize("ux", (27.5, -27.5))
def test_bar_with_plug_slides_in_from_front(parts, p, ux):
    """Montaż panelu: rama+pokrywa złożone, panel z pokrętłem i WPIĘTYM wtykiem USB-C
    (w każdym z możliwych gniazd) wsuwany od przodu na uchwyt — cała droga bez kolizji."""
    from cad.headunit_mount import build as B
    q = p.with_(usb_c_x=ux, usb_c_mirror=True)   # oba możliwe gniazda naraz
    bar = B.mock_bar(q, bracket=False, plug=True)
    assert len(bar.solids()) >= 1
    for x in (ux, -ux):  # oba wtyki są w makiecie
        plug = B.mock_plug(q, x)
        assert inter(bar, plug) > 0.9 * vol(plug)
    qparts = {P.RAMA: P.build_frame_whole(q), P.POKRYWA: P.build_cover(q)}
    for dy in (0.0, -1.0, -3.0, -6.0, -10.0, -15.0, -20.0, -30.0):
        moved = P.Pos(0, dy, 0) * bar
        for n in (P.RAMA, P.POKRYWA):
            assert inter(qparts[n], moved) < EPS, (n, dy)


def test_cover_top_held_by_screws(frame, cover, p):
    """Góra pokrywy: wkręty M3 z góry przez półkę ramy we wtopki w pasie pokrywy."""
    assert len(p.top_screw_xs) >= 2
    z1 = p.top_band_z1
    for x in p.top_screw_xs:
        y = p.top_screw_y
        bolt = P.cyl_z(x, y, 2.9, z1 - p.insert_m3_l, p.frame_h + 1)
        assert inter(frame, bolt) < EPS and inter(cover, bolt) < EPS, x
        wall_f = P.cyl_z(x, y, 6.0, z1 + 0.3, p.frame_h - 0.1) - P.cyl_z(x, y, 3.6, 0, 300)
        assert inter(frame, wall_f) > 0.9 * vol(wall_f), x
        wall_c = P.cyl_z(x, y, 6.5, z1 - p.insert_m3_l, z1 - 0.1) - P.cyl_z(x, y, 4.2, 0, 300)
        assert inter(cover, wall_c) > 0.9 * vol(wall_c), x
    # pas pokrywy leży pod półką ramy (bez kolizji przy wsuwaniu pokrywy od tyłu)
    band = cover & P.box(-500, 500, p.cover_back_y, 500, z1 - p.top_band_h + 0.5, 500)
    for dy in (2.0, 5.0, 10.0):
        assert inter(P.Pos(0, dy, 0) * band, frame) < EPS, dy


def test_set_parser():
    from cad.headunit_mount import build as B
    kw = B.parse_set(["ear_low_xs=-42,49", "side_edge_y=33", "split_frame=tak"])
    assert kw == {"ear_low_xs": (-42.0, 49.0), "side_edge_y": 33.0, "split_frame": True}
    for bad in (["nie_ma=1"], ["side_edge_y"], ["side_edge_y=abc"]):
        with pytest.raises(ValueError):
            B.parse_set(bad)


def test_heat_set_holes_deep_enough(p):
    # wtopka M4 8.1 mm + zapas, śruba M4x16 od łba (z=4) nie dobija do dna otworu
    assert p.lock_insert_l >= 8.1 + 1.5
    assert 4.0 + 16.0 <= p.rail_z0 + p.lock_insert_l - 1.0
    # M3 w półce: >= 2.4 mm nad wtopką (siedzi tam panel) i pod otworem w pokrywie
    assert p.bar_z0 - (p.cover_screw_z + p.insert_m3_d / 2) >= 2.4
    assert (p.cover_screw_z - p.screw_m3_clear / 2) - (p.wall + p.cover_fit) >= 2.4


def test_mockups_fit_screen_and_bar(parts, p):
    from cad.headunit_mount import build as B
    scr, bar = B.mock_screen(p), B.mock_bar(p, plug=True)
    for n in (P.RAMA, P.POKRYWA, P.NOSNIK):
        assert inter(parts[n], scr) < EPS, n
        assert inter(parts[n], bar) < EPS, n
    assert p.cavity_depth >= p.cavity_min
    assert p.spacer_len > 1.0


def test_tilt_not_silently_ignored(p):
    with pytest.raises(NotImplementedError):
        P.build_all(p.with_(tilt_deg=10))


def test_rear_cable_route_from_connector_windows(parts, p):
    """Cienkie kable USB-C z wtykiem kątowym do tyłu (NIE HDMI): okno w pokrywie -> za pokrywą
    w dół -> z góry do przelotu (obok słupka dzielącego wycięcie)."""
    wins = P.conn_windows(p)
    assert wins, "brak okien złączy"
    (x0, z0), (x1, z1) = wins[-1]
    yb = p.cover_back_y
    lane_y = (yb + p.rib_h + 0.5, p.brow_face_y - 1.0)  # nad żebrami, przed daszkiem
    assert lane_y[1] - lane_y[0] >= 7.0  # kabel HDMI ~7 mm
    lz = p.bumper_z + p.bumper_foot_d / 2 + 1.0   # poziomo nad tulejami/nóżkami odbojników
    assert lz + 6 < z0 + 8
    rods = [
        P.box(x0 + 2, x0 + 8, p.cover_in_y - 2, lane_y[1], z0 + 2, z0 + 8),       # przez okno
        P.box(x0 + 2, x0 + 8, *lane_y, lz, z0 + 8),                                # w dół
        P.box(8, x0 + 8, *lane_y, lz, lz + 6),                                     # w bok (nad odbojnikiem)
        P.box(8, 16, *lane_y, 30, lz + 6),                                         # w dół do przelotu
        P.box(8, 16, p.nose_y + 1, p.sleeve_depth + 1, 30, 36),                    # w głąb tulei
    ]
    solids = [s for n, s in parts.items() if n != P.TULEJKA]
    for i, rod in enumerate(rods):
        for s in solids:
            assert inter(s, rod) < EPS, i


# ----------------------------------------------------------------------
# Część 2d — nośnik panelu (uchwyt 175 przykręcany poza ramą, panel z góry, całość od przodu)
# ----------------------------------------------------------------------
def test_carrier_single_solid_fits_bed(carrier, p):
    assert len(carrier.solids()) == 1 and carrier.is_valid
    posed = P.print_pose(P.NOSNIK, carrier)
    bb = posed.bounding_box()
    assert abs(bb.min.Z) < 1e-6
    # stojąco: spód (wtopki M3) na stole, długi bok wzdłuż X; brim 5 mm się mieści
    assert bb.size.Z == pytest.approx(p.bar_h)
    assert _fits((bb.size.X, bb.size.Y, bb.size.Z), p.with_(**BIG_BED), 5.0)
    assert P.bed_angle(bb.size.X, bb.size.Y, p, 5.0) is not None   # Ender-3: po przekątnej
    # spód jest płaski (leży na stole i na półce ramy)
    foot = carrier & P.box(-500, 500, -500, 500, p.bar_z0 - 1, p.bar_z0 + 0.2)
    assert vol(foot) > 0.2 * 0.9 * (2 * (p.bar_w / 2 - p.carrier_end_gap) * p.carrier_t)


def test_carrier_bracket_holes(carrier, p):
    """Otwory M4 uchwytu 175: osie w +/-40 mm (rozstaw 80), Z = oś uchwytu, gniazdo nakrętki od tyłu."""
    from cad.headunit_mount import build as B
    assert p.bracket_hole_spacing == pytest.approx(80.0)
    y0, y1 = p.carrier_y0, p.carrier_boss_y1
    for bx in (-40.0, 40.0):
        axis = P.cyl_y(bx, p.bracket_cz, p.screw_m4_clear - 0.2, y0 - 0.5, y1 + 0.5)
        assert inter(carrier, axis) < EPS, bx
        ring = P.cyl_y(bx, p.bracket_cz, p.screw_m4_clear + 3.0, y0 + 0.1, y1 - p.nut_m4_t - 0.6) - \
            P.cyl_y(bx, p.bracket_cz, p.screw_m4_clear + 0.1, y0 - 1, y1 + 1)
        assert inter(carrier, ring) > 0.98 * vol(ring), bx
        nut = P.hex_y(bx, p.bracket_cz, p.nut_m4_af, y1 - p.nut_m4_t, y1 + 0.5)
        assert inter(carrier, nut) < EPS, bx
        # ścianka tulei w narożach gniazda nakrętki >= 2 mm (nakrętka nie rozsadzi tulei)
        af = p.nut_m4_af + 0.3
        corner = af / math.cos(math.radians(30))
        hring = P.cyl_y(bx, p.bracket_cz, corner + 4.0, y1 - p.nut_m4_t, y1 - 0.1) - \
            P.hex_y(bx, p.bracket_cz, af + 0.05, y1 - p.nut_m4_t - 1, y1 + 1)
        assert inter(carrier, hring) > 0.98 * vol(hring), bx
        # otwór uchwytu pokrywa się z otworem nośnika
        hole = P.cyl_y(bx, p.bracket_cz, p.bracket_hole_d - 0.2, p.bar_back_y - 0.5, p.carrier_y0 + 0.5)
        assert inter(B.mock_bracket(p, heads=False), hole) < EPS, bx
    # śruba M4x12 od czoła uchwytu: łapie całą nakrętkę, nie dobija do wkładki
    tip = p.bar_back_y + 12.0
    assert tip >= y1 and tip < p.nose_y


def test_bracket_on_carrier_and_bar_slides_down_from_above(carrier, p):
    """Poza ramą: uchwyt przykręcony do przodu nośnika (styk, bez kolizji), panel nasuwany
    z góry — nośnik nie przeszkadza na całej drodze."""
    from cad.headunit_mount import build as B
    br = B.mock_bracket(p)   # z łbami śrub M4 przed uchwytem
    assert p.bracket_screw_head_h > 0
    assert inter(carrier, br) < EPS
    assert inter(P.Pos(0, 0.1, 0) * br, carrier) > EPS  # uchwyt leży na płycie nośnika
    bar = B.mock_bar_only(p, plug=False)
    for dz in (0.0, 2.0, 5.0, 10.0, p.bracket_engage, p.bracket_engage + 10.0):
        moved = P.Pos(0, 0, dz) * bar
        assert inter(moved, carrier) < EPS, dz
        assert inter(moved, br) < EPS, ("łby M4", dz)
    # bez kanału gniazda T łby by kolidowały — makieta łbów jest naprawdę sprawdzana
    flat = B.mock_bar_only(p.with_(bar_head_room=0.0), plug=False)
    assert inter(flat, br) > EPS


def test_bracket_heads_too_tall_rejected(p):
    with pytest.raises(ValueError, match="gnieździe T"):
        P.build_carrier(p.with_(bracket_screw_head_h=p.bar_head_room + 1.0))


def test_bulge_pocket_in_frame(frame, split_frames, p):
    """Wybrzuszenie panelu od spodu (wokół pokrętła) wchodzi w gniazdo w półce z luzem na
    niepewność wymiarów, pod gniazdem zostaje ścianka, a za panelem półka jest pełna."""
    from cad.headunit_mount import build as B
    bar = B.mock_bar(p, bracket=False)
    # wymiary ze zdjęć (±1.5 mm): panel większy o 1 mm w dół i na promieniu też się mieści
    big = B.mock_bar(p.with_(bulge_drop=p.bulge_drop + 1.0, bulge_r=p.bulge_r + 0.5), bracket=False)
    for part in (frame, *split_frames):
        assert inter(part, bar) < EPS and inter(part, big) < EPS
    assert p.bulge_floor >= p.wall
    # gniazdo i makieta są symetryczne (oba boki z łagodnym przejściem)
    pocket = P.bulge_solid(p, 0, 10, p.bulge_clr)
    hw = P.bulge_half_w(p, p.bulge_clr)
    bb = pocket.bounding_box()
    assert (bb.min.X, bb.max.X) == pytest.approx((-hw, hw))
    right = vol(pocket & P.box(0, 100, -1, 11, -100, 100))
    assert right == pytest.approx(vol(pocket) / 2, rel=1e-3)
    y0, y1 = p.bar_front_y + 2, p.bar_back_y - 1
    floor = P.box(-8, 8, y0, y1, 0.2, p.bulge_floor - 0.3)
    assert inter(frame, floor) > 0.99 * vol(floor)
    beam = P.box(-12, 12, p.bar_back_y + 1.5, p.cover_in_y - 0.5, p.wall + 1, p.bar_z0 - 0.2)
    assert inter(frame, beam) > 0.99 * vol(beam)
    # bez gniazda (stary projekt) panel koliduje z półką
    assert inter(P.build_frame_whole(p.with_(bulge_drop=0.0)), bar) > 100
    # za płytkie dno i złącze ramy w gnieździe -> czytelny błąd
    with pytest.raises(ValueError, match="wybrzuszenie"):
        P.build_frame_whole(p.with_(bar_z0=12.0))
    with pytest.raises(ValueError, match="złącze ramy"):
        P.build_frame_whole(p.with_(split_frame=True, frame_split_xs=(-8.0,)))


@pytest.mark.parametrize("ux", (27.5, -27.5))
def test_carrier_with_bar_slides_in_from_front(parts, p, ux):
    """Nośnik + uchwyt + panel z pokrętłem + WPIĘTE wtyki USB-C (oba możliwe gniazda)
    wsuwane od przodu przez otwór w ramie (rama + pokrywa już złożone)."""
    from cad.headunit_mount import build as B
    q = p.with_(usb_c_x=ux)
    frame, cover = P.build_frame_whole(q), P.build_cover(q)
    unit = [P.build_carrier(q), B.mock_bar(q, bracket=True, plug=True)]
    for dy in (0.0, -0.5, -1.0, -3.0, -5.0, -8.0, -10.0, -15.0, -20.0, -25.0, -30.0, -35.0, -40.0):
        for u in unit:
            moved = P.Pos(0, dy, 0) * u
            assert inter(frame, moved) < EPS, ("rama", dy)
            assert inter(cover, moved) < EPS, ("pokrywa", dy)
    # cały nośnik mieści się w obrysie otworu panelu (X, Z)
    bb = unit[0].bounding_box()
    assert bb.max.X <= p.bar_w / 2 + p.bar_clr and bb.min.Z >= p.bar_z0 - 1e-6
    assert bb.max.Z <= p.bar_open_z1


def test_carrier_seated_and_located(parts, carrier, p):
    """Złożone: nośnik leży na półce ramy, tyłem oparty o pokrywę (stop), tuleje w oknach
    pokrywy, bez kolizji z ramą, pokrywą, wkładką, wtykami USB-C i panelem."""
    from cad.headunit_mount import build as B
    for n, s in parts.items():
        if n != P.NOSNIK and n != P.TULEJKA:
            assert inter(carrier, s) < EPS, n
    assert inter(carrier, B.mock_bar(p, bracket=True, plug=True)) < EPS
    for x in P.usb_socket_xs(p):
        assert inter(carrier, B.mock_plug(p, x)) < EPS, x
    # stopy: w dół (półka ramy) i do tyłu (pokrywa)
    assert inter(P.Pos(0, 0, -0.1) * carrier, parts[P.RAMA]) > EPS
    assert inter(P.Pos(0, 0.1, 0) * carrier, parts[P.POKRYWA]) > EPS
    # tuleje M4 siedzą w oknach pokrywy (luz na boki, nie wystają za pokrywę)
    for dx in (-p.carrier_boss_clr - 0.1, p.carrier_boss_clr + 0.1):
        assert inter(P.Pos(dx, 0, 0) * carrier, parts[P.POKRYWA]) > EPS, dx
    assert carrier.bounding_box().max.Y < p.cover_back_y


def test_bar_position_unchanged(p):
    """Panel stoi tak jak wcześniej względem ramy: front cofnięty 1.5 mm, dół na półce."""
    from cad.headunit_mount import build as B
    assert p.bar_front_y == pytest.approx(p.frame_y0 + 1.5)
    assert p.bar_recess == pytest.approx(1.5)
    # korpus panelu (bez pokrętła i klawiszy przed frontem)
    body = B.mock_bar(p, bracket=False) & P.box(-500, 500, p.bar_front_y + 0.1, 500, -500, 500)
    # spód poza wybrzuszeniem leży na półce, samo wybrzuszenie schodzi o bulge_drop niżej
    side = body & P.box(P.bulge_half_w(p) + 0.1, 500, -500, 500, -500, 500)
    assert side.bounding_box().min.Z == pytest.approx(p.bar_z0)
    assert body.bounding_box().min.Z == pytest.approx(p.bar_z0 - p.bulge_drop)
    bb = body.bounding_box()
    assert bb.max.Z == pytest.approx(p.bar_z0 + p.bar_h)
    assert bb.max.Y == pytest.approx(p.bar_back_y)
    # łańcuch w Y: panel | uchwyt | nośnik | pokrywa — bez luzów i bez wcisku
    assert p.bar_back_y + p.bracket_t + p.carrier_t == pytest.approx(p.cover_in_y)


def test_carrier_screws_from_below(frame, carrier, p):
    _carrier_screw_check(p, frame, carrier)
    # wkręt 3.0x16 z łbem w pogłębieniu: >= 6 mm gwintu w stopce, koniec w otworze pilotowym
    tip = p.carrier_cbore_h + 16.0
    assert p.bar_z0 + 6.0 <= tip <= p.bar_z0 + p.carrier_pilot_depth - 0.5
    assert p.bar_z0 + p.carrier_pilot_depth < p.bar_z0 + p.bar_h - 2.0
    # podcięcie wylotu w spodzie stopki (wypchnięty materiał nie podnosi nośnika z półki)
    for cx in P.usb_layouts(p)["carrier"]:
        rel = P.cyl_z(cx, p.carrier_screw_y, p.carrier_pilot_cb_d - 0.1, p.bar_z0 + 0.05,
                      p.bar_z0 + p.carrier_pilot_cb_h - 0.05)
        assert inter(carrier, rel) < EPS, cx


def test_receiver_cable_path(parts, p):
    """Kabel odbiornika panelu: nad uchwytem, przez wycięcie nośnika, otwór kablowy pokrywy
    do przelotu wkładki."""
    zc = p.bar_z0 + p.bar_h - p.carrier_notch_h / 2 + 0.5
    rod = P.box(-2, 2, p.bar_back_y + 0.2, p.front_block + 5, zc - 1.0, zc + 1.0)
    assert zc - 1.0 > p.bracket_cz + p.bracket_h / 2
    for n, s in parts.items():
        if n != P.TULEJKA:
            assert inter(s, rod) < EPS, n


def test_split_frame_with_carrier_screws(split_frames, p):
    xs = P.usb_layouts(p)["carrier"]
    for half in split_frames:
        for cx in xs:
            assert inter(half, P.cyl_z(cx, p.carrier_screw_y, 2.9, -1, p.bar_z0 + 1)) < EPS


# ----------------------------------------------------------------------
# Numeracja części (01..06) — pliki w out/, LISTA_CZESCI.txt, README
# ----------------------------------------------------------------------
OUT = Path(__file__).resolve().parents[1] / "cad" / "headunit_mount" / "out"
README = OUT.parent / "README.md"
NAME_RE = re.compile(r"^(\d\d)([A-Z]?)_[a-z0-9_]+$")


def test_part_names_carry_numbers(parts):
    assert sorted(P.PART_NUMBERS) == ["01", "02", "03", "04", "05", "06"]
    for name in list(parts) + list(P.ENDER_SET):
        m = NAME_RE.match(name)
        assert m and m.group(1) in P.PART_NUMBERS, name
        assert name in P.PARTS, name
    # kolejność w build_all = kolejność montażu
    nrs = [P.part_number(n) for n in parts]
    assert nrs == sorted(nrs) and set(nrs) == set(P.PART_NUMBERS)
    assert P.ZLOZENIE.startswith("00_")


def test_exported_files_start_with_part_number(parts):
    files = [f for f in OUT.rglob("*") if f.suffix in (".step", ".stl")
             and f.parent.name not in ("testy_pasowania", "dekor", "fornir")]   # próbki T1–T4 i wariant 07 (dekor_build.py) mają własne nazwy
    assert files, "brak plików w out/ — uruchom build.py"
    for f in files:
        if f.stem == P.ZLOZENIE:
            continue
        m = NAME_RE.match(f.stem)
        assert m and m.group(1) in P.PART_NUMBERS, f.name
        assert f.stem in P.PARTS, f.name
    stems = {f.relative_to(OUT).with_suffix("").as_posix() for f in files}
    want = set(parts) | {P.ZLOZENIE} | {f"{P.ENDER_DIR}/{n}" for n in P.ENDER_SET}
    for n in want:
        assert n in stems, n
    for n in parts:
        assert (OUT / f"{n}.stl").exists() and (OUT / f"{n}.step").exists(), n
    # komplet do druku na Ender-3 (STL) + STEP części dzielonych; nic ponad komplet
    ender_files = {f.stem for f in (OUT / P.ENDER_DIR).glob("*.stl")}
    assert ender_files == set(P.ENDER_SET)
    for n in P.WKLADKA_CZ + P.RAMA_CZ + P.POKRYWA_CZ:
        assert (OUT / P.ENDER_DIR / f"{n}.step").exists(), n
    lista = (OUT / "LISTA_CZESCI.txt").read_text(encoding="utf-8")
    for n in parts:
        assert n in lista, n
    assert P.ENDER_DIR in lista
    for n in P.ENDER_SET:
        assert P.part_tag(n) in lista, n


def test_readme_parts_table_numbered():
    text = README.read_text(encoding="utf-8")
    sec = text.split("## Z czego się składa", 1)[1].split("\n## ", 1)[0]
    rows = [r for r in sec.splitlines() if r.startswith("|")]
    assert rows[0].split("|")[1].strip() == "Nr"
    nrs = [r.split("|")[1].strip().strip("*") for r in rows[2:]]
    for nr in P.PART_NUMBERS:
        assert any(x.startswith(nr) for x in nrs), nr
    for name in (P.WKLADKA, P.LAPACZ_L, P.LAPACZ_P, P.RAMA, P.TULEJKA, P.POKRYWA, P.NOSNIK, P.ZLOZENIE):
        assert name in text, name
    assert "czesc" not in text
    assert "klin" not in text.lower()


# ----------------------------------------------------------------------
# Kieszeń zmierzona w aucie: kołnierz z uszami, łapacze 02, rozpórka tylna, daszek
# ----------------------------------------------------------------------
@pytest.fixture(scope="module")
def dash(p):
    from cad.headunit_mount import build as B
    return B.mock_dash(p)


@pytest.fixture(scope="module")
def insert_lowrib(p):
    """Wkładka z żeberkami zgniatanymi bez wcisku (do sprawdzania kolizji z makietą kieszeni)."""
    return P.build_insert(p.with_(crush_rib_h=0.25, side_rib_h=0.2))


def test_flange_ears_at_estimated_positions(insert, p):
    """Uszy kołnierza nad istniejącymi punktami wkrętów: pełny materiał, otwór pilotowy Ø2.5
    w szacowanym środku, kanał na łeb od czoła."""
    assert p.ears_top() == [(-89.0, 48.25), (89.0, 48.25)]
    assert p.ears_low() == [(-44.0, -5.0), (45.5, -5.0)]
    W2 = p.sleeve_w / 2
    for (x, z), cb, ring_d in [(e, p.ear_top_cb_d, 8.5) for e in p.ears_top()] + \
                              [(e, p.ear_low_cb_d, 12.0) for e in p.ears_low()]:
        pilot = P.cyl_y(x, z, p.ear_pilot_d - 0.1, -p.flange_t - 0.5, 0.5)
        assert inter(insert, pilot) < EPS, (x, z)
        ring = P.cyl_y(x, z, ring_d, -p.flange_t + 0.1, -0.1) - P.cyl_y(x, z, p.ear_pilot_d + 0.1, -9, 9)
        assert inter(insert, ring) > 0.99 * vol(ring), (x, z)  # rozwiercone Ø4.5 + 2 mm ścianki dookoła
        head = P.cyl_y(x, z, cb - 0.1, p.nose_y - 0.5, -p.flange_t - 0.05)
        assert inter(insert, head) < EPS, (x, z)
    assert p.flange_t >= 4.0
    # górne uszy: czoło poszerzone poza otwór (rozwiercony otwór nie wyjdzie bokiem), tylko przed
    # licem i pod daszkiem; łeb Ø8 przesunięty o ±1.5 mm mieści się w kanale
    assert abs(p.ears_top()[1][0]) + 4.5 / 2 + 2.0 <= p.din_w / 2 + p.ear_top_lug
    assert p.ear_top_cb_d >= 8.0 + 2 * 1.5
    lug = insert & P.box(W2 + p.side_rib_h + 0.01, 500, -500, 500, -500, 500)
    bb = lug.bounding_box()
    assert bb.max.Y <= 1e-6 and bb.max.Z <= p.din_h - 0.5 and bb.max.X == pytest.approx(p.din_w / 2 + p.ear_top_lug)
    # uszy dolne pod dnem kieszeni (z < 0), za dołem ramy (y > tył ramy)
    low = insert & P.box(-500, 500, -500, 500, -50, -0.01)
    bb = low.bounding_box()
    assert bb.min.Z == pytest.approx(-p.ear_low_drop) and bb.min.Y > p.cover_back_y


def test_flange_seats_on_trim(insert_lowrib, dash, p):
    """Wkładka w kieszeni: bez kolizji z makietą, głębiej nie wejdzie — uszy dolne oparte o półkę
    pod otworem, kołnierz w górnych narożnikach o języczki ramki."""
    assert inter(insert_lowrib, dash) < EPS
    moved = P.Pos(0, 0.5, 0) * insert_lowrib
    for x, z in p.ears_low() + p.ears_top():
        zone = P.box(x - 4, x + 4, -2, 2, z - 4, z + 4)
        assert inter(moved & zone, dash) > EPS, (x, z)


def test_insert_slides_in_with_claws_retracted(insert_lowrib, dash, p):
    """Wsuwanie wkładki od przodu z łapaczami schowanymi: nic nie zaczepia o ścianki, języczki
    w narożnikach (kanały na całej długości) ani daszek."""
    claws = [P.build_claw(p, s, "retracted", deg=d) for s in (-1, 1) for d in (90.0, p.claw_retract_deg)]
    for c in claws:
        assert c.bounding_box().max.X <= p.sleeve_w / 2 and c.bounding_box().min.X >= -p.sleeve_w / 2
        assert inter(c, insert_lowrib) < EPS
    for dy in (-90.0, -70.0, -45.0, -30.0, -12.0, -3.0, 0.0):
        for s in [insert_lowrib] + claws:
            assert inter(P.Pos(0, dy, 0) * s, dash) < EPS, dy


@pytest.mark.parametrize("side", (-1, 1))
def test_claw_reach_travel_and_clamp(insert, p, side):
    from cad.headunit_mount import build as B
    W2 = p.sleeve_w / 2
    # zakres docisku: krawędź side_edge_y +/- claw_clamp_tol (ZMIERZ)
    assert p.claw_y_min == pytest.approx(p.side_edge_y - p.claw_clamp_tol)
    assert p.claw_y_swing >= p.side_edge_y + p.claw_clamp_tol + 0.5
    for ey in (p.claw_y_min, p.side_edge_y, p.side_edge_y + p.claw_clamp_tol):
        c = P.build_claw(p, side, "clamped", edge_y=ey)
        bb = c.bounding_box()
        out = bb.max.X if side > 0 else -bb.min.X
        assert out - W2 >= p.claw_reach                             # wysięg poza tuleję
        assert out >= p.din_w / 2 + p.side_edge_t + 1.0              # zachodzi za całą ściankę
        assert inter(c, insert) < EPS, ey
        d = B.mock_dash(p, edge_y=ey)
        assert inter(c, d) < EPS, ey
        assert inter(P.Pos(0, -0.3, 0) * c, d) > EPS, ey             # ramię dociska krawędź
    # obrót z pozycji schowanej na zewnątrz (cofnięte, za najgłębszą krawędzią) — bez kolizji
    d = B.mock_dash(p, edge_y=p.side_edge_y + p.claw_clamp_tol)
    for deg in range(0, int(p.claw_retract_deg) + 1, 10):
        c = P.build_claw(p, side, "retracted", deg=float(deg))
        assert inter(c, insert) < EPS, deg
        assert inter(c, d) < EPS, deg
    # ograniczniki obrotu: za poziomem i za pozycją schowaną ramię opiera się o tuleję
    assert inter(P.build_claw(p, side, "retracted", deg=-6.0), insert) > EPS
    assert inter(P.build_claw(p, side, "retracted", deg=p.claw_retract_deg + 8.0), insert) > EPS
    # ramię NIEOBRÓCONE (opór nakrętki za mały) nie pojedzie do przodu: staje od razu za
    # kanałem obrotu, więc nie udaje docisku; tylko poziome (0 st.) wchodzi w szczelinę do krawędzi
    for deg in (5.0, 10.0, 45.0, 90.0, p.claw_retract_deg):
        c = P.build_claw(p, side, "retracted", edge_y=p.claw_y_rot - 0.3, deg=deg)
        assert inter(c, insert) > EPS, deg
    assert p.claw_y_rot >= p.side_edge_y + p.claw_clamp_tol


@pytest.mark.parametrize("side", (-1, 1))
def test_claw_captive_and_screw_path(insert, p, side):
    """Łapacz nie wypadnie w deskę: piasta w otworze (nie ucieknie na boki), przód blokuje
    ścianka obudowy, tył — nakrętka samokontrująca na końcu śruby; śruba ma wolną drogę."""
    from cad.headunit_mount import build as B
    ret = P.build_claw(p, side, "retracted")
    for dx, dz in ((1.0, 0), (-1.0, 0), (0, 1.0), (0, -1.0)):
        assert inter(P.Pos(dx, 0, dz) * ret, insert) > EPS, (dx, dz)
    sw = P.build_claw(p, side, "swung")
    dy = p.claw_y_min - p.claw_clr - 0.3 - p.claw_y_swing
    assert inter(P.Pos(0, dy, 0) * sw, insert) > EPS            # przednia ścianka obudowy
    # najdalej do tyłu: piasta oparta o nakrętkę samokontrującą — nadal w kanale tulei
    assert p.claw_screw_l >= p.claw_screw_len
    y_back = p.claw_seat_y + p.claw_screw_l - p.nylock_proud - p.jam_nut_h - p.claw_hub_l
    back = P.build_claw(p, side, "retracted", edge_y=y_back)
    assert inter(back, insert) < EPS
    assert back.bounding_box().max.X <= p.sleeve_w / 2 and back.bounding_box().min.X >= -p.sleeve_w / 2
    # śruba M4x60 z łbem w gnieździe i nakrętką na końcu: bez kolizji z tuleją
    x, z = p.claw_axis(side)
    screw = B.mock_claw_screws(p)[0 if side < 0 else 1]
    assert inter(screw, insert) < EPS
    assert inter(P.Pos(0, 0.3, 0) * screw, insert) > EPS        # łeb oparty o gniazdo
    hub_nut = P.hex_y(x, z, p.nut_m4_af, p.claw_y_swing + p.claw_hub_l - p.jam_nut_h,
                      p.claw_y_swing + p.claw_hub_l)
    assert inter(hub_nut, P.build_claw(p, side, "swung")) < EPS  # gniazdo DIN 985 w piaście
    assert p.claw_hub_l - p.jam_nut_h - 0.4 >= 2 * p.wall                # piasta przed nakrętką


def test_claw_channel_walls(insert, p):
    """Kanały łapaczy: ścianka >= wall do kanałów języczków w narożnikach i do gniazd szyn
    (kanał na łeb DIN 912 Ø7 -> claw_head_cb_d); za wysoki języczek -> błąd, nie cienka ścianka."""
    cuts = P.claw_channel_cuts(p)
    P.check_claw_walls(p, cuts)
    for s in (-1, 1):
        rail = P.prism_z(P.rail_poly(p, s * p.rail_x, grow=p.fit), p.rail_z0, p.sleeve_h + 1)
        assert P.rot_side(cuts[-1], p, s).distance_to(rail) >= p.wall
        for c in cuts:
            assert P.rot_side(c, p, s).distance_to(P.corner_tab_channel(p, s)) >= p.wall
    assert 7.0 + 0.5 <= p.claw_head_cb_d
    with pytest.raises(ValueError):
        P.build_insert(p.with_(corner_tab_h=13.0))


@pytest.mark.parametrize("kw", [dict(side_edge_t=2.0), dict(side_edge_t=5.0), dict(din_w=181.0),
                                dict(din_w=184.0, panel_y=80.0), dict(panel_y=88.0),
                                dict(brow_protrusion=15.0), dict(brow_protrusion=25.0)])
def test_pocket_variants_rebuild_and_check(p, kw):
    """Po przemierzeniu (wartości ZMIERZ) części nadal pasują: wysięg łapaczy, zakres rozpórki,
    daszek — albo generator zatrzymuje się z komunikatem."""
    from cad.headunit_mount import build as B
    q = p.with_(**kw)
    ins = P.build_insert(q)
    assert len(ins.solids()) == 1
    W2 = q.sleeve_w / 2
    for side in (-1, 1):
        c = P.build_claw(q, side, "clamped")
        bb = c.bounding_box()
        out = bb.max.X if side > 0 else -bb.min.X
        assert out - W2 >= q.claw_reach and out >= q.din_w / 2 + q.side_edge_t + 1.0
        assert inter(c, ins) < EPS
        assert inter(c, B.mock_dash(q)) < EPS
    lo, hi = q.brace_tip_range
    assert lo <= q.panel_y <= hi
    assert inter(B.mock_brace(q), ins) < EPS
    assert ins.bounding_box().min.Y == pytest.approx(q.nose_y) and q.nose_y < q.brow_y
    assert q.cover_back_y + max(q.rail_depth, q.bumper_boss_l, q.top_tab_d, q.rib_h) <= q.brow_y + 1e-9


@pytest.mark.parametrize("kw", [dict(side_edge_t=7.0), dict(din_w=187.0), dict(panel_y=95.0),
                                dict(panel_y=75.0)])
def test_pocket_variants_out_of_range_rejected(p, kw):
    with pytest.raises(ValueError):
        P.build_insert(p.with_(**kw))


def test_claw_print_pose_flat(parts):
    for n in (P.LAPACZ_L, P.LAPACZ_P):
        bb = P.print_pose(n, parts[n]).bounding_box()
        assert abs(bb.min.Z) < 1e-6 and bb.size.Z == pytest.approx(DEFAULT.claw_hub_l)
    # L i P to ta sama bryła (obrót), do druku identyczne
    assert parts[P.LAPACZ_L].volume == pytest.approx(parts[P.LAPACZ_P].volume)


def test_rear_brace(insert, dash, p):
    """Rozpórka tylna M4: oś w tyle dna tulei, zakres końca 78..90 (panel 80-85), klucz
    imbusowy od czoła przez przelot kabli, gwint we wtopce przy max wysuwie."""
    from cad.headunit_mount import build as B
    lo, hi = p.brace_tip_range
    assert lo <= 78.0 and hi >= 90.0 and lo <= p.panel_y <= hi
    # łeb DIN 912 do przodu: wolna droga Ø7.5 od czoła do łba (wkrętak imbusowy 3 mm),
    # gniazdo łba przy panelu 80-85 najwyżej ~65 mm od czoła 01
    for tip in (80.0, 85.0):
        head_y = tip - p.brace_cap_l - p.brace_screw_l - p.brace_head_h
        assert head_y - p.nose_y <= 65.0, tip
        key = P.cyl_y(p.brace_x, p.brace_z, 7.5, p.nose_y - 1, head_y)
        assert inter(insert, key) < EPS, tip
    ring = P.cyl_y(p.brace_x, p.brace_z, p.lock_insert_d + 4.0, p.brace_y1 - p.lock_insert_l, p.brace_y1 - 0.1) \
        - P.cyl_y(p.brace_x, p.brace_z, p.lock_insert_d + 0.1, 0, 200)
    assert inter(insert, ring) > 0.9 * vol(ring)
    for tip in (lo, p.panel_y, hi):
        b = B.mock_brace(p, tip)
        assert inter(b, insert) < EPS, tip
        y1 = tip - p.brace_cap_l
        engaged = min(y1, p.brace_y1) - max(y1 - p.brace_screw_l, p.brace_y1 - 8.1)
        assert engaged >= 6.0, tip
    b = B.mock_brace(p)
    assert inter(b, dash) < EPS and inter(P.Pos(0, 0.3, 0) * b, dash) > EPS  # oparta o panel


def test_part2_in_front_of_brow_and_slides_down(parts, dash, p):
    """Część 2 (rama, pokrywa, nośnik, tulejki, ekran, panel): nad z = din_h nic nie wchodzi za
    y = -(20 + 2); zsuwana z góry po szynach nie zahacza o daszek ani o kieszeń."""
    from cad.headunit_mount import build as B
    assert p.brow_y == pytest.approx(-22.0) and p.brow_face_y == pytest.approx(-20.0)
    unit = [parts[n] for n in parts if P.part_number(n) in ("03", "05", "06")]
    unit += [P.build_spacer(p, x, z) for x, z in p.standoffs()]
    unit += [B.mock_screen(p), B.mock_bar(p, plug=True)]
    zone = P.box(-500, 500, p.brow_y + 1e-3, 500, p.din_h, 1000)
    for s in unit:
        assert inter(s, zone) < EPS
    for dz in (0.0, 5.0, 20.0, 45.0, 80.0, 150.0):
        for s in unit:
            assert inter(P.Pos(0, 0, dz) * s, dash) < EPS, dz
    # czoło wkładki (gniazda szyn) wystaje przed daszek
    assert p.nose_y < p.brow_y and parts[P.WKLADKA].bounding_box().min.Y == pytest.approx(p.nose_y)


def test_bumpers_on_brow_preset_and_slide(parts, dash, p):
    """Odbojniki: gumowe nóżki ustawione NA STOLE (po założeniu Części 2 nie ma do nich dostępu)
    opierają się o czoło daszka (zmierzone y = -20) z małym wciskiem; przy zjeździe Części 2
    guma co najwyżej ociera o daszek (wcisk <= bumper_preload), części sztywne zostają przed brow_y."""
    from cad.headunit_mount import build as B
    feet = B.mock_bumper_feet(p)
    y_boss = p.cover_back_y + p.bumper_boss_l
    assert y_boss <= p.brow_y
    assert 0 < p.bumper_face_y - y_boss <= p.bumper_reach - 3.0   # nóżka wykręcona, gwint w tulei
    assert p.bumper_set_from_back == pytest.approx(p.bumper_face_y - p.cover_back_y)
    assert 0 < p.bumper_preload <= 1.0
    # na czole daszka: cała stopka nad otworem (z > din_h), w pasie zmierzonym na zdjęciu (58-72)
    assert p.bumper_z - p.bumper_foot_d / 2 > p.din_h and 58.0 <= p.bumper_z <= 72.0
    for f in feet:
        assert inter(f, dash) > EPS                                  # oparta o daszek
        for dz in (0.0, 5.0, 20.0, 45.0, 80.0, 150.0):
            g = P.Pos(0, -p.bumper_preload - 0.02, dz) * f
            assert inter(g, dash) < EPS, dz                          # tylko guma, max wcisk
        for n in parts:
            if P.part_number(n) in ("01", "02", "03", "06"):
                assert inter(f, parts[n]) < EPS, n


def test_frame_position(frame, p):
    bb = frame.bounding_box()
    assert bb.min.Z == pytest.approx(0.0, abs=1e-6)
    assert bb.size.X == pytest.approx(p.frame_w + 2 * p.sand_allow) and 265 < p.frame_w < 267
    assert bb.max.Z == pytest.approx(p.frame_h + p.sand_allow)
    assert bb.min.Y == pytest.approx(p.frame_y0) and p.frame_y0 == pytest.approx(-68.0)
    assert bb.max.Y <= p.brow_y


def test_sand_allowance_only_on_outside(p):
    """Zapas na szlif (opcja, domyślnie 0 = rama na wymiar) powiększa tylko obrys zewnętrzny
    ramy: wnętrze (kieszeń szyby, okno, otwory, pasowania) jest identyczne jak bez zapasu."""
    assert p.sand_allow == 0.0
    p = p.with_(sand_allow=0.4)
    sanded = P.build_frame_whole(p)
    plain = P.build_frame_whole(p.with_(sand_allow=0.0, sand_allow_bottom=0.0))
    # różnica = tylko skorupka na obwodzie (boki + góra), nic w środku ramy
    extra = sanded - plain
    # rama z zapasem zawiera ramę nominalną; wyjątek: fazka lica na DOLE (bez zapasu) jest
    # i w dolnych narożnikach większa o sand_allow (płaszczyzna fazki wspólna dla całego lica)
    missing = plain - sanded
    assert inter(missing, P.box(-500, 500, -500, 500, p.corner_r + p.sand_allow + 0.01, 500)) < EPS
    assert vol(missing) < 300.0  # ~0.2 cm³ na całej dolnej krawędzi
    # wnętrze obrysu nominalnego (krzyż omija zaokrąglone narożniki i tylną krawędź)
    r, b = p.corner_r + 0.01, p.back_fillet + 0.01
    for inner in (P.box(-p.frame_w / 2 + r, p.frame_w / 2 - r, -500, 500, 0.01, p.frame_h - r),
                  P.box(-p.frame_w / 2 + b, p.frame_w / 2 - b, -500, 500, r, p.frame_h - r)):
        assert inter(extra, inner) < EPS
    assert vol(extra) > 0


# ----------------------------------------------------------------------
# Rysunki wymiarowe (out/preview/wymiary): plik dla każdej części, wymiary = geometria
# ----------------------------------------------------------------------
def test_dimensioned_drawings_match_geometry(parts, p):
    from cad.headunit_mount import preview as PV

    sheets = OUT / "preview" / "wymiary"
    for nr in P.PART_NUMBERS:
        assert list(sheets.glob(f"{nr}_*.png")), f"brak rysunku wymiarowego części {nr} — uruchom build.py"
    shapes = {"01": parts[P.WKLADKA], "02": parts[P.LAPACZ_P], "03": parts[P.RAMA],
              "04": parts[P.TULEJKA], "05": parts[P.POKRYWA], "06": parts[P.NOSNIK]}
    drawn = {}
    for nr, shape in shapes.items():
        d = PV.part_sheet(p, parts, nr)          # bez ścieżki: te same wymiary, bez renderu
        labels = [k for k, _ in d]
        assert len(labels) == len(set(labels)), (nr, labels)
        drawn[nr] = dict(d)
        bb = shape.bounding_box()
        for key, size in (("W", bb.size.X), ("H", bb.size.Z), ("D", bb.size.Y)):
            assert drawn[nr][key] == pytest.approx(size, abs=0.05), (nr, key)
    # wymiary funkcjonalne = parametry
    want = {
        "01": {"tuleja szer.": p.sleeve_w, "tuleja wys.": p.sleeve_h, "głębokość tulei": p.sleeve_depth,
               "czoło -> lico": -p.nose_y, "rozstaw szyn": 2 * p.rail_x, "oś rozpórki z": p.brace_z,
               "rozstaw osi łapaczy": 2 * p.claw_x, "rozstaw uszu górnych": 2 * p.ears_top()[1][0]},
        "02": {"ramię oś -> koniec": p.claw_arm_l, "piasta": p.claw_hub_d},
        "03": {"okno szer.": p.glass_w - 2 * p.lip_overlap, "okno wys.": p.glass_h - 2 * p.lip_overlap,
               "wycięcie pokrętła": p.knob_cut_d, "otwór panelu szer.": p.bar_w + 2 * p.bar_clr,
               "USB-C oś x=+27.5": p.usb_c_x, "USB-C wycięcie x=+27.5": p.usb_plug_w + 2 * p.usb_c_tol},
        "04": {"D": p.spacer_len, "średnica zewn.": p.spacer_od},
        "05": {"rozstaw szyn": 2 * p.rail_x, "szyna długość": p.rail_z1 - p.rail_z0,
               "słupki górne rozstaw": p.glass_w - 2 * p.standoff_up_x,
               "słupki dolne rozstaw": p.glass_w - 2 * p.standoff_lo_x, "otwór kablowy szer.": p.cable_w},
        "06": {"W": p.bar_w - 2 * p.carrier_end_gap, "tuleja M4 P od osi": p.bracket_hole_spacing / 2,
               "rozstaw wkrętów 3.0": 2 * p.carrier_screw_x},
    }
    for nr, kv in want.items():
        for key, val in kv.items():
            assert drawn[nr][key] == pytest.approx(val, abs=0.05), (nr, key)


def test_front_insert_gcode_supports(p):
    """01A: podpory stoją pod oknami i oboma rowkami czoła, a gniazda szyn zostają puste."""
    root = Path(P.__file__).parent / "out/gcode_petg/01A_wkladka_czolo.gcode"
    word = re.compile(r"([XYZE])(-?[\d.]+)")
    x = y = z = e = 0.0
    kind, pts = "", []
    for line in root.read_text(encoding="utf-8").splitlines():
        if line.startswith(";TYPE:"):
            kind = line[6:]
        elif line.startswith("G92"):
            e = 0.0
        elif line.startswith("G1 "):
            w = {k: float(n) for k, n in word.findall(line.split(";")[0])}
            nx, ny, z, ne = w.get("X", x), w.get("Y", y), w.get("Z", z), w.get("E", e)
            if ne > e and (nx, ny) != (x, y) and kind.startswith("Support"):
                # gcode.sh: część obrócona o 45 st. wokół (99, 100)
                for gx, gy in ((x, y), (nx, ny)):
                    dx, dy = gx - 99.0, gy - 100.0
                    pts.append(((dx + dy) * math.sqrt(0.5), (dy - dx) * math.sqrt(0.5), z))
            x, y, e = nx, ny, ne
    slot = min(abs(px) for px, _y in P.rail_poly(p, p.rail_x, grow=p.fit))
    body = [q for q in pts if q[2] > 0.5]               # bez poszerzonej pierwszej warstwy
    assert body and max(abs(q[0]) for q in body) < slot
    groove = p.bracket_hole_spacing / 2
    for s in (-1, 1):
        under = [q for q in body if 5.0 < q[2] < 6.0 and s * q[0] > groove - 7]
        assert max(s * q[0] for q in under) > groove + 5     # cała szerokość rowka
        assert max(q[1] for q in under) > 4                  # i cała głębokość
        beam = [s * q[0] for q in body if q[2] > 12.0 and s * q[0] > 0]
        assert min(beam) < 6 and max(beam) > 32              # belka od słupka do bloku
