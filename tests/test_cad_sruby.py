"""Mapa śrub (cad/headunit_mount/sruby.py): każda sztuka przechodzi przez swój otwór i trzyma."""

import pytest

pytest.importorskip("build123d")

from cad.headunit_mount import build as B  # noqa: E402
from cad.headunit_mount import parts as P  # noqa: E402
from cad.headunit_mount import sruby as S  # noqa: E402
from cad.headunit_mount.params import DEFAULT as p  # noqa: E402

pytestmark = pytest.mark.timeout(300)
SZT = S.sztuki(p)


def vol(shape):
    return 0.0 if shape is None else sum(s.volume for s in shape.solids())


@pytest.fixture(scope="module")
def czesci():
    e = P.ender_set(p)
    e = {P.part_tag(k): v for k, v in e.items()}
    e["uchwyt"] = B.mock_bracket(p, heads=False)
    return e


def test_counts_match_shopping_list():
    assert dict(S.zakupy(p)) == {
        "M4x65": 2, "M4x16": 2, "M4x12": 2, "M3x8": 3, "M3x10": 2, "M2.5x20": 4, "podkladka": 4, "3x16": 2, "3x10": 1,
        "ucho": 4, "wtopka M4": 4, "wtopka M3": 5, "DIN985": 4, "nakretka M4": 2, "nozka": 2, "tulejka": 4}
    assert dict(S.zakupy(p, opcja=True)) == {"M4x50": 1, "wtopka M4 01E": 1, "nakladka": 1}


@pytest.mark.parametrize("key", [k for k, r in S.RODZAJE.items() if r.kind == "sruba"])
def test_screws_pass_through_every_part(czesci, key):
    """Śruba (trzpień i łeb) nie zahacza o plastik, a łeb ma się o co oprzeć."""
    for q in SZT[key]:
        for tag, part in czesci.items():
            assert vol(q.trzpien(0.05) & part) < 0.05, (key, tag)
            assert vol(q.leb() & part) < 0.05, (key, tag)
        if key not in ("M4x50", "M2.5x20"):      # rozpórka: łeb wisi; ekran: łeb leży na podkładce
            pod_lbem = q._cyl(q.r.head_d, 0, 0.5)
            assert max(vol(pod_lbem & part) for part in czesci.values()) > 2.0, key


@pytest.mark.parametrize("key,grip", [("3x10", {"03A", "03B"}), ("3x16", {"06"}), ("ucho", None)])
def test_plastic_screws_bite_only_where_meant(czesci, key, grip):
    for q in SZT[key]:
        hits = {t for t, part in czesci.items() if vol(q.trzpien() & part) > 1.0}
        if grip is None:                         # uszy: pilot Ø2.5 w 01B, rozwiercany na miejscu
            assert hits == {"01B"}
        else:
            assert hits and hits <= grip, hits
        assert all(vol(q.leb() & part) < 0.05 for part in czesci.values()), key


@pytest.mark.parametrize("screw,thread,least", [
    ("M4x65", "DIN985", 5.0), ("M4x16", "wtopka M4", 6.0), ("M4x12", "nakretka M4", 3.0),
    ("M3x8", "wtopka M3", 4.5), ("M3x10", "wtopka M3", 4.5), ("nozka", "wtopka M4", 5.0),
    ("M4x50", "wtopka M4 01E", 6.0)])
def test_screws_reach_their_threads(screw, thread, least):
    """Oś śruby = oś gwintu, a gwint nachodzi na długości ``least`` mm."""
    for q in SZT[screw]:
        ax = "xyz".index(q.into[1])
        ends = sorted((q.at[ax], q.at[ax] + q.dir[ax] * q.r.dl))
        best = 0.0
        for n in SZT[thread]:
            if n.into[1] != q.into[1] or any(abs(n.at[i] - q.at[i]) > 0.01 for i in range(3) if i != ax):
                continue
            a, b = sorted((n.at[ax], n.at[ax] + n.dir[ax] * n.r.dl))
            best = max(best, min(b, ends[1]) - max(a, ends[0]))
        assert best >= least - 1e-6, (screw, best)


def test_inserts_and_nuts_sit_in_plastic(czesci):
    """Wtopka i nakrętka mieszczą się w gnieździe, a gniazdo jest w plastiku dookoła."""
    for q in SZT["podkladka"]:                   # podkładka leży płasko: miejsce wolne, oparcie pod spodem
        assert all(vol(q._cyl(6, 0, 0.45) & part) < 0.05 for part in czesci.values())
        assert max(vol(q._cyl(6, 0.5, 1.0) & part) for part in czesci.values()) > 4.0
    for key in ("wtopka M3", "wtopka M4", "wtopka M4 01E", "nakretka M4"):
        for q in SZT[key]:
            d = q.r.head_d or q.r.d
            assert sum(vol(q._cyl(d - 0.05, 0.01, q.r.dl) & part) for part in czesci.values()) < 0.05, key
            ring = q._cyl(d + 3, 0.5, q.r.dl) - q._cyl(d + 1.6, 0, q.r.dl + 1)
            assert max(vol(ring & part) for part in czesci.values()) > 0.6 * ring.volume, key


def test_screen_screw_reaches_standoff_through_spacer():
    for q, t in zip(SZT["M2.5x20"], SZT["tulejka"]):
        tip = q.at[1] - q.r.dl
        standoff = p.glass_front_y + p.standoff_tip
        assert t.at[1] - t.r.dl == pytest.approx(standoff)
        assert 3.0 < standoff - tip < 5.0
