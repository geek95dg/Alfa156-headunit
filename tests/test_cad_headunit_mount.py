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
    full = insert.bounding_box()
    assert p.din_h < full.max.Z <= p.din_h + 0.5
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
    usb = P.box(p.usb_c_x - 4, p.usb_c_x + 4, p.bar_front_y + p.usb_c_y, p.front_block + 5, 5, 9)
    for rod in (main, usb):
        for s in solids:
            assert inter(s, rod) < EPS


def test_usb_c_opening_tolerates_unknown_position(frame, p):
    for dx in (-p.usb_c_tol, 0.0, p.usb_c_tol):
        x = p.usb_c_x + dx
        plug = P.box(x - p.usb_plug_w / 2 + 0.05, x + p.usb_plug_w / 2 - 0.05,
                     p.bar_front_y + p.usb_c_y - p.usb_plug_l / 2,
                     p.bar_front_y + p.usb_c_y + p.usb_plug_run, p.bar_z0 - p.usb_plug_h, p.bar_z0)
        assert inter(frame, plug) < EPS, dx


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
    """Wtyki kątowe do tyłu: okno w pokrywie -> za pokrywą w dół -> z góry do przelotu."""
    wins = P.conn_windows(p)
    assert wins, "brak okien złączy"
    (x0, z0), (x1, z1) = wins[-1]
    yb = p.cover_back_y
    lane_y = (yb + p.rib_h + 0.5, -p.decor_offset - 1.5)  # nad żebrami, przed ramką dekor.
    assert lane_y[1] - lane_y[0] >= 7.0  # kabel HDMI ~7 mm
    rods = [
        P.box(x0 + 2, x0 + 8, p.cover_in_y - 2, lane_y[1], z0 + 2, z0 + 8),       # przez okno
        P.box(x0 + 2, x0 + 8, *lane_y, p.din_h + 4, z0 + 8),                       # w dół
        P.box(-4, x0 + 8, *lane_y, p.din_h + 4, p.din_h + 10),                     # w bok
        P.box(-4, 4, *lane_y, 30, p.din_h + 10),                                   # w dół do przelotu
        P.box(-4, 4, p.nose_y + 1, p.sleeve_depth + 1, 30, 36),                    # w głąb tulei
    ]
    solids = [s for n, s in parts.items() if "tulejka" not in n]
    for i, rod in enumerate(rods):
        for s in solids:
            assert inter(s, rod) < EPS, i
