"""Okleina z forniru: zaślepka 08 otworu na wtyk USB-C + szablony do wycięcia 1:1.

Lico jest w JEDNYM kawałku: zaślepkę wkleja się na stałe i okleja razem z ramą, a wtyk
ładowania wpina się od dołu, przez otwór wycięty w spodzie ramy (szablon na 3. stronie PDF).

Użycie (z katalogu cad/headunit_mount, w venv z requirements.txt):
    python fornir.py        # -> out/fornir/

Pliki:
  08_zaslepka_usb.stl/.step   — zaślepka wycięcia pod panelem przycisków (STL licem w dół, do druku)
  SZABLONY_FORNIR_A4.pdf      — szablony 1:1 (drukuj w skali 100 %, bez „dopasuj do strony”)
  fornir_*.dxf                — te same kształty dla plotera/lasera

Kształty są brane z płaskich powierzchni bryły ramy 03 (nic nie jest wpisane ręcznie),
więc po zmianie params.py wystarczy uruchomić skrypt ponownie. Instrukcja: FORNIR.md.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if __package__ in (None, "") and str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from build123d import Axis, ExportDXF, Face, GeomType, Part, Pos, Rot, export_step, export_stl  # noqa: E402

try:  # działa i jako pakiet (testy), i jako skrypt
    from . import parts as P
    from .params import DEFAULT, Params
except ImportError:  # pragma: no cover
    import parts as P
    from params import DEFAULT, Params

OUT = HERE / "out" / "fornir"
ZASLEPKA = "08_zaslepka_usb"

PLUG_D = 6.0          # głębokość zaślepki (wtyk kątowy zaczyna się 8 mm za licem ramy)
PLUG_LIP = 1.6        # przednia ścianka na pełną wysokość, za nią zapas na klej
PLUG_CLR = 0.2        # luz do ścianek wycięcia i do spodu panelu
GLUE_GAP = 1.0        # cofnięcie spodu za przednią ścianką: miejsce na klej
TIP_MIN = 1.2         # ostry czubek przy pokrętle ścięty tak, żeby dał się wydrukować
PORT_TOL = 2.0        # otwór w spodzie ramy szerszy od wtyku o tyle z każdej strony
SCREW_HOLE_D = 7.0    # otwór w fornirze na łeb wkrętu M3: łeb opiera się na plastiku, nie na drewnie


# ----------------------------------------------------------------------
# 08 — zaślepka otworu na wtyk USB-C
# ----------------------------------------------------------------------
def build_plug_cover(p: Params = DEFAULT) -> Part:
    """Zaślepka w pozycji złożenia: wypełnia wycięcie pod panelem od lica ramy w głąb.

    Od strony pokrętła powtarza obrys gniazda na wybrzuszenie panelu (z tym samym luzem),
    więc z przodu zostaje równa szczelina jak po lewej stronie. Wtyk i kabel są za nią."""
    k = P.usb_layouts(p)["sockets"][0]
    (a0, a1), s = k["slot"], 1 if k["x"] >= 0 else -1
    y0, y1, z0 = p.frame_y0, p.frame_y0 + PLUG_D, k["z0"]
    plug_front = p.bar_front_y + p.usb_c_y - p.usb_plug_l / 2
    if y1 > plug_front - 1.0:
        raise ValueError(f"zaślepka USB-C: do wtyku zostaje {plug_front - y1:.1f} mm — zmniejsz PLUG_D")
    body = P.box(a0 + PLUG_CLR, a1 - PLUG_CLR, y0, y1, z0 + PLUG_CLR / 2, p.bar_z0 - PLUG_CLR)
    if p.bulge_drop > 0:
        body = body - P.bulge_solid(p, y0 - 1, y1 + 1, p.bulge_clr)
    # spód cofnięty za przednią ścianką: miejsce na klej
    body = body - P.box(a0 - 1, a1 + 1, y0 + PLUG_LIP, y1 + 1, z0 - 1, z0 + GLUE_GAP)
    bb = body.bounding_box()
    tip = bb.min.X if s > 0 else bb.max.X
    body = body - P.box(*sorted((tip - s, tip + s * TIP_MIN)), y0 - 1, y1 + 1, z0 - 1, p.bar_z0 + 1)
    return P._single(body)


def port_hole(p: Params = DEFAULT) -> tuple[float, float, float, float]:
    """(x0, x1, y0, y1) otworu w spodzie ramy 03B pod gniazdem USB-C panelu.

    Przy zaklejonym licu panel wsuwa się od przodu BEZ wtyku, a wtyk wchodzi tędy od dołu.
    Z tyłu otwór sięga do pokrywy, żeby kabel mógł się zgiąć."""
    x, w = P.usb_layouts(p)["sockets"][0]["x"], p.usb_plug_w / 2 + PORT_TOL
    return x - w, x + w, p.bar_front_y + p.usb_c_y - p.usb_plug_l / 2 - 1.5, p.cover_in_y


# ----------------------------------------------------------------------
# Kształty forniru (płaskie powierzchnie ramy, w mm)
# ----------------------------------------------------------------------
def _flat(face: Face, view: Rot) -> Face:
    """Ściana bryły położona na płaszczyźnie XY, lewy dolny róg w (0, 0)."""
    f = view * face
    bb = f.bounding_box()
    return Pos(-bb.min.X, -bb.min.Y, -bb.min.Z) * f


def _biggest(part: Part, axis: Axis, last: bool) -> Face:
    """Największa płaska ściana prostopadła do osi, na skraju bryły."""
    flat = part.faces().filter_by(GeomType.PLANE).filter_by(axis)
    group = flat.group_by(axis)[-1 if last else 0]
    return group.sort_by(lambda f: f.area)[-1]


def veneer_pieces(p: Params = DEFAULT) -> dict[str, tuple[int, str, Face]]:
    """nazwa -> (sztuk, opis, płaski kształt). Widok zawsze od strony, którą widać."""
    frame = P.build_frame_whole(p, tab=False)            # 03A + 03B sklejone, bez listwy
    # lico razem z zaślepką: wycięcie na wtyk wypełnione, zostaje samo gniazdo na wybrzuszenie
    k = P.usb_layouts(p)["sockets"][0]
    fill = P.box(*k["slot"], p.frame_y0, p.frame_y0 + PLUG_D, k["z0"] - 0.5, p.bar_z0)
    if p.bulge_drop > 0:
        fill = fill - P.bulge_solid(p, p.frame_y0 - 1, p.frame_y0 + PLUG_D + 1, p.bulge_clr)
    front = _biggest((frame + fill).clean(), Axis.Y, last=False)
    side = _biggest(frame, Axis.X, last=False)
    # góra: jeden pasek przez ramę i wklejoną listwę 03C, z otworami na 3 wkręty M3
    top = _biggest(frame, Axis.Z, last=True).bounding_box()
    y0, y1 = top.min.Y, p.cover_back_y + p.top_tab_d
    strip = P.box(top.min.X, top.max.X, y0, y1, 0, 1)
    for x in p.top_screw_xs:
        strip = strip - P.cyl_z(x, p.top_screw_y, SCREW_HOLE_D, -1, 2)
    top_face = _biggest(strip, Axis.Z, last=True)
    to_front = Rot(-90, 0, 0)                            # X, Z złożenia -> X, Y arkusza
    return {
        "lico": (1, "lico ramy 03A + 03B + zaślepka 08", _flat(front, to_front)),
        "gora": (1, "góra ramy + listwa 03C", _flat(top_face, Rot())),
        "bok": (2, "bok ramy (lewy = prawy)", _flat(side, Rot(0, 90, 0))),
    }


def outline(wire) -> list[tuple[float, float]]:
    """Obrys drutu jako wielokąt (łuki z krótkich odcinków)."""
    pts: list[tuple[float, float]] = []
    for e in wire.order_edges():
        n = 1 if e.geom_type == GeomType.LINE else 16
        q = [e.position_at(i / n) for i in range(n + 1)]
        # kierunek krawędzi bywa odwrotny do kierunku drutu
        if pts and (q[-1].X - pts[-1][0]) ** 2 + (q[-1].Y - pts[-1][1]) ** 2 < 1e-6:
            q.reverse()
        elif len(pts) == 2 and (q[0].X - pts[-1][0]) ** 2 + (q[0].Y - pts[-1][1]) ** 2 > 1e-6:
            pts.reverse()
            if (q[-1].X - pts[-1][0]) ** 2 + (q[-1].Y - pts[-1][1]) ** 2 < 1e-6:
                q.reverse()
        pts += [(v.X, v.Y) for v in (q[1:] if pts else q)]
    return pts


# ----------------------------------------------------------------------
# PDF 1:1 (A4 poziomo)
# ----------------------------------------------------------------------
A4 = (297.0, 210.0)


def write_pdf(pieces: dict, path: Path, p: Params = DEFAULT) -> None:
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MPath

    def page():
        fig = plt.figure(figsize=(A4[0] / 25.4, A4[1] / 25.4))
        ax = fig.add_axes((0, 0, 1, 1))              # 1 jednostka osi = 1 mm papieru
        ax.set_xlim(0, A4[0])
        ax.set_ylim(0, A4[1])
        ax.axis("off")
        return fig, ax

    def draw(ax, face, x, y, fill="#ead7b8"):
        verts, codes = [], []
        for w in [face.outer_wire(), *face.inner_wires()]:
            pts = [(a + x, b + y) for a, b in outline(w)]
            verts += pts + [pts[0]]
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(pts) - 1) + [MPath.CLOSEPOLY]
        ax.add_patch(PathPatch(MPath(verts, codes), fc=fill, ec="black", lw=0.5))

    def grain(ax, x, y, length=40.0):
        ax.annotate("", (x + length, y), (x, y), arrowprops=dict(arrowstyle="<->", lw=0.8, color="#7a4a10"))
        ax.text(x + length / 2, y + 1.2, "kierunek słoja", fontsize=7, ha="center", color="#7a4a10")

    def ruler(ax, x, y):
        ax.plot([x, x + 100], [y, y], "k-", lw=0.7)
        for i in range(0, 101, 10):
            ax.plot([x + i, x + i], [y, y + (3 if i % 50 == 0 else 1.8)], "k-", lw=0.5)
        ax.text(x + 103, y, "ta linia musi mieć dokładnie 100 mm", fontsize=7, va="bottom")

    with PdfPages(path) as pdf:
        fig, ax = page()
        size = pieces["lico"][2].bounding_box().size
        x, y = (A4[0] - size.X) / 2, 22.0
        draw(ax, pieces["lico"][2], x, y)
        ax.text(A4[0] / 2, y + size.Y * 0.62, "LICO (widok z przodu), 1 szt.", ha="center", fontsize=13, weight="bold")
        ax.text(A4[0] / 2, y + size.Y * 0.53,
                f"{size.X:.1f} × {size.Y:.1f} mm, jeden kawałek razem z zaślepką 08.\n"
                "Tnij z zapasem: 3 mm na zewnątrz i 1 mm w oknach.\n"
                "Zapas zetnij po przyklejeniu, nożykiem po krawędzi plastiku.",
                ha="center", va="center", fontsize=9)
        grain(ax, A4[0] / 2 - 20, y + size.Y * 0.38)
        ruler(ax, 20, 9)
        pdf.savefig(fig)
        plt.close(fig)

        fig, ax = page()
        top, side = pieces["gora"][2], pieces["bok"][2]
        ts, ss = top.bounding_box().size, side.bounding_box().size
        x, y = (A4[0] - ts.X) / 2, 145.0
        draw(ax, top, x, y)
        ax.text(A4[0] / 2, y + ts.Y + 3, f"GÓRA (widok z góry, dół rysunku = przód), 1 szt.: {ts.X:.1f} × {ts.Y:.1f} mm, "
                f"3 otwory Ø{SCREW_HOLE_D:g}", ha="center", fontsize=10, weight="bold")
        grain(ax, x + ts.X / 2 - 20, y + 12)
        for i, name in enumerate(("BOK LEWY", "BOK PRAWY")):
            yy = 88.0 - i * 48.0
            draw(ax, side, x, yy)
            ax.text(x, yy + ss.Y + 3, f"{name}, 1 szt.: {ss.X:.1f} × {ss.Y:.1f} mm", fontsize=10, weight="bold")
            grain(ax, x + ss.X / 2 - 20, yy + 13)
        ruler(ax, 20, 9)
        pdf.savefig(fig)
        plt.close(fig)

        # otwór na wtyk ładowania: prawa połowa spodu ramy, przód u góry strony (patrząc od dołu
        # i z przodem u góry prawa strona zostaje po prawej)
        fig, ax = page()
        x0, x1, y0, y1 = port_hole(p)
        w2, yf, yb = p.frame_w / 2, p.frame_y0, p.cover_back_y
        ox, oy = 90.0, 150.0                              # środek ramy / lico na stronie

        def rect(a, b, c, d, **kw):
            ax.add_patch(plt.Rectangle((ox + a, oy - (d - yf)), b - a, d - c, ec="black", lw=0.6, **kw))

        rect(0, w2, yf, yb, fc="#e4e6ea")
        rect(x0, x1, y0, y1, fc="#f2a79c")
        cx = P.usb_layouts(p)["carrier"][-1]
        ax.add_patch(plt.Circle((ox + cx, oy - (p.carrier_screw_y - yf)), p.carrier_cbore_d / 2, fc="white", ec="black", lw=0.6))
        ax.text(ox + cx, oy - (yb - yf) - 5, "istniejący otwór wkrętu:\nma się pokryć", fontsize=7, ha="center", va="top")
        ax.text(ox + w2 / 2, oy + 3, "PRZÓD (lico)", fontsize=9, ha="center")
        ax.text(ox - 2, oy - 16, "środek ramy", fontsize=7, ha="right")
        ax.text(ox + (x0 + x1) / 2, oy - (yb - yf) - 5, f"wytnij na wylot\n{x1 - x0:g} × {y1 - y0:g} mm", fontsize=8,
                ha="center", va="top", color="#b02010")
        ax.text(A4[0] / 2, 178, "OTWÓR NA WTYK ŁADOWANIA: spód ramy 03B, prawa połowa, widok od dołu", ha="center",
                fontsize=12, weight="bold")
        ax.text(A4[0] / 2, 88, f"Przyłóż prawym bokiem i przodem do krawędzi ramy.\nBez szablonu: od lica {y0 - yf:g} do {y1 - yf:g} mm, "
                f"od prawego boku {w2 - x1:.1f} do {w2 - x0:.1f} mm.", ha="center", fontsize=9)
        ruler(ax, 20, 9)
        pdf.savefig(fig)
        plt.close(fig)


def main() -> None:
    p = DEFAULT
    OUT.mkdir(parents=True, exist_ok=True)
    plug = build_plug_cover(p)
    plug.label = ZASLEPKA
    export_step(plug, OUT / f"{ZASLEPKA}.step")
    posed = Rot(90, 0, 0) * plug                          # lico (-Y) na stole
    bb = posed.bounding_box()
    posed = Pos(-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * posed
    export_stl(posed, OUT / f"{ZASLEPKA}.stl", tolerance=0.05, angular_tolerance=0.2)
    pieces = veneer_pieces(p)
    for name, (qty, opis, face) in pieces.items():
        dxf = ExportDXF()
        dxf.add_shape(face)
        dxf.write(str(OUT / f"fornir_{name}.dxf"))
        s = face.bounding_box().size
        print(f"{name}: {opis} × {qty}, {s.X:.1f} × {s.Y:.1f} mm")
    write_pdf(pieces, OUT / "SZABLONY_FORNIR_A4.pdf", p)


if __name__ == "__main__":
    main()
