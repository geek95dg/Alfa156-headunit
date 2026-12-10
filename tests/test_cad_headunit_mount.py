"""Testy geometrii obudowy ekranu (cad/headunit_mount).

Wymagają build123d (osobny venv, patrz cad/headunit_mount/README.md); w głównym
venv projektu cały plik jest pomijany (SKIP).
"""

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
    return parts["czesc2_rama"]


@pytest.fixture(scope="module")
def cover(parts):
    return parts["czesc2b_pokrywa"]


@pytest.fixture(scope="module")
def insert(parts):
    return parts["czesc1_wkladka_din"]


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


def test_parts_fit_printer_bed_in_print_pose(parts, p):
    for name, part in parts.items():
        posed = P.print_pose(name, part)
        bb = posed.bounding_box()
        assert abs(bb.min.Z) < 1e-6, name
        size = (bb.size.X, bb.size.Y, bb.size.Z)
        assert _fits(size, p, p.brim_margin), (name, size)


def test_split_frame_halves_fit_with_real_brim(split_frames, p):
    for half in split_frames:
        bb = P.print_pose("rama", half).bounding_box()
        assert _fits((bb.size.X, bb.size.Y, bb.size.Z), p, 8.0)


def test_split_halves_rebuild_whole_frame(split_frames, frame):
    assert inter(split_frames[0], split_frames[1]) < EPS
    total = split_frames[0].volume + split_frames[1].volume
    assert total == pytest.approx(frame.volume, rel=0.01)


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


def test_sleeve_fits_din_pocket(insert, p):
    assert p.sleeve_w <= p.din_w - 2 * p.sleeve_clr_side + 1e-9
    assert p.sleeve_h <= p.din_h - p.sleeve_clr_top + 1e-9
    # korpus (bez żeberek zgniatanych) mieści się w kieszeni z luzem
    body = insert & P.box(-500, 500, 0, p.sleeve_depth, 10, 40)
    bb = body.bounding_box()
    assert bb.size.X <= p.din_w - 2 * p.sleeve_clr_side + 1e-6
    top = insert & P.box(10, 50, 0, p.sleeve_depth, -10, 100)  # między żeberkami
    assert top.bounding_box().max.Z <= p.din_h - p.sleeve_clr_top + 1e-6
    # żeberka zgniatane wystają minimalnie (wcisk <= 0.5 mm)
    full = (insert & P.box(-500, 500, 0, 500, -50, 300)).bounding_box()  # część w kieszeni
    assert p.din_h < full.max.Z <= p.din_h + 0.5
    assert full.max.X <= p.din_w / 2 + 0.5
    assert full.max.Y <= p.din_depth


def test_assembly_bottom_at_pocket_floor(parts):
    zmins = {n: s.bounding_box().min.Z for n, s in parts.items()}
    assert min(zmins.values()) == pytest.approx(0.0, abs=1e-6)
    assert zmins["czesc1_wkladka_din"] == pytest.approx(0.0, abs=1e-6)
    assert zmins["czesc2_rama"] == pytest.approx(0.0, abs=1e-6)


def test_no_interference_between_parts(parts):
    names = [n for n in parts if "tulejka" not in n]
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
    # szyny w całości przed ramką dekoracyjną (wsuwanie z góry nad listwą)
    assert cover.bounding_box().max.Y <= -p.decor_offset - 1.0


def test_wedges_expand_outward(insert, p):
    for side in (-1, 1):
        w = P.build_wedge(p, side, extended=True)
        assert inter(w, insert) < EPS
        bb = w.bounding_box()
        out = (bb.max.X if side > 0 else -bb.min.X) - p.sleeve_w / 2
        assert out >= 2.0
        assert out <= (p.din_w - p.sleeve_w) / 2 + 3.0


def test_cable_passage_continuous(parts, p):
    solids = [s for n, s in parts.items() if "tulejka" not in n]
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


def test_usb_c_default_measured_position(p):
    """Zmierzone 27,5 mm od środka, strona nieznana -> dwa lustrzane gniazda ±8 mm."""
    assert p.usb_c_x == pytest.approx(27.5) and p.usb_c_mirror
    u = P.usb_layouts(p)
    slots = sorted(k["slot"] for k in u["sockets"])
    assert slots == [(-41.5, -13.5), (13.5, 41.5)]
    # między wycięciami zostaje pełna półka pod pokrętłem
    assert slots[1][0] - slots[0][1] >= 25.0
    assert P.usb_layout(p)["slot"] == (13.5, 41.5)  # zgodność wstecz: zmierzone gniazdo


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
            other = P.box(-a1 + 1, -a0 - 1, q.bar_front_y + 2, q.bar_front_y + 15,
                          q.bar_z0 - 3, q.bar_z0 - 0.5)
            assert inter(frame, other) > 0.9 * vol(other)


def test_usb_c_mirror_split_frame():
    q = DEFAULT.with_(split_frame=True)
    halves = P.build_frame(q)
    assert all(len(h.solids()) == 1 and h.is_valid for h in halves)


def test_usb_c_bad_positions_rejected():
    with pytest.raises(ValueError):
        P.usb_layouts(DEFAULT.with_(usb_c_x=200))
    with pytest.raises(ValueError):
        P.usb_layouts(DEFAULT.with_(usb_c_x=60, split_frame=True))
    # lustrzane gniazdo też trafia w złącze ramy dzielonej
    with pytest.raises(ValueError):
        P.usb_layouts(DEFAULT.with_(usb_c_x=-60, split_frame=True))
    P.usb_layouts(DEFAULT.with_(usb_c_x=-60, usb_c_mirror=False, split_frame=True))
    # wkręty M3 nie mają gdzie uciec -> czytelny błąd
    with pytest.raises(ValueError):
        P.usb_layouts(DEFAULT.with_(usb_c_x=100, usb_c_tol=60))


@pytest.mark.parametrize("ux", (27.5, -27.5))
def test_bar_with_plug_slides_in_from_front(parts, p, ux):
    """Montaż panelu: rama+pokrywa złożone, panel z pokrętłem i WPIĘTYM wtykiem USB-C
    (w każdym z możliwych gniazd) wsuwany od przodu na uchwyt — cała droga bez kolizji."""
    from cad.headunit_mount import build as B
    q = p.with_(usb_c_x=ux)
    bar = B.mock_bar(q, bracket=False, plug=True)
    assert len(bar.solids()) >= 1
    for x in (ux, -ux):  # oba wtyki są w makiecie
        plug = B.mock_plug(q, x)
        assert inter(bar, plug) > 0.9 * vol(plug)
    for dy in (0.0, -1.0, -3.0, -6.0, -10.0, -15.0, -20.0, -30.0):
        moved = P.Pos(0, dy, 0) * bar
        for n in ("czesc2_rama", "czesc2b_pokrywa"):
            assert inter(parts[n], moved) < EPS, (n, dy)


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


def test_insert_depth_stop_on_trim(insert, p):
    from cad.headunit_mount import build as B
    dash = B.mock_dash(p) & P.box(-500, 500, -50, 1.0, -50, 300)  # ramka + lico (bez żeberek wcisku)
    assert inter(insert, dash) < EPS
    assert inter(P.Pos(0, 0.5, 0) * insert, dash) > EPS  # głębiej nie wejdzie
    front = insert & P.box(-500, 500, -p.decor_offset - 1.0, -p.decor_offset - 0.01, -10, 100)
    bb = front.bounding_box()
    assert bb.max.X > p.din_w / 2 + 2.0 and bb.max.Z > p.din_h + 2.0


def test_set_parser():
    from cad.headunit_mount import build as B
    kw = B.parse_set(["side_holes_y=70,90", "decor_offset=5", "split_frame=tak"])
    assert kw == {"side_holes_y": (70.0, 90.0), "decor_offset": 5.0, "split_frame": True}
    for bad in (["nie_ma=1"], ["decor_offset"], ["decor_offset=abc"]):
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
    scr, bar = B.mock_screen(p), B.mock_bar(p)
    for n in ("czesc2_rama", "czesc2b_pokrywa"):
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
    lane_y = (yb + p.rib_h + 0.5, -p.decor_offset - 1.5)  # nad żebrami, przed ramką dekor.
    assert lane_y[1] - lane_y[0] >= 7.0  # kabel HDMI ~7 mm
    rods = [
        P.box(x0 + 2, x0 + 8, p.cover_in_y - 2, lane_y[1], z0 + 2, z0 + 8),       # przez okno
        P.box(x0 + 2, x0 + 8, *lane_y, p.din_h + 4, z0 + 8),                       # w dół
        P.box(8, x0 + 8, *lane_y, p.din_h + 4, p.din_h + 10),                      # w bok
        P.box(8, 16, *lane_y, 30, p.din_h + 10),                                   # w dół do przelotu
        P.box(8, 16, p.nose_y + 1, p.sleeve_depth + 1, 30, 36),                    # w głąb tulei
    ]
    solids = [s for n, s in parts.items() if "tulejka" not in n]
    for i, rod in enumerate(rods):
        for s in solids:
            assert inter(s, rod) < EPS, i
