"""Podglądy PNG (prosty rasteryzator z buforem głębokości: numpy + matplotlib).

Nie wymaga OpenGL — działa na każdym komputerze z requirements.txt.
Rzuty są ortogonalne, osie opisane w milimetrach (układ złożenia).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

import parts as P
from params import Params

COLORS = {
    "czesc1": (0.85, 0.55, 0.20),   # wkładka — pomarańczowa
    "klin": (0.80, 0.20, 0.20),     # kliny — czerwone
    "czesc2_": (0.30, 0.32, 0.36),  # rama — grafit
    "czesc2b": (0.35, 0.50, 0.70),  # pokrywa — niebieska
    "czesc2c": (0.9, 0.85, 0.3),
    "czesc2d": (0.25, 0.62, 0.35),  # nośnik panelu — zielony
    "MAKIETA_uchwyt": (0.75, 0.75, 0.80),
    "MAKIETA_sruba": (0.15, 0.15, 0.15),
    "MAKIETA_ekran": (0.08, 0.10, 0.14),
    "MAKIETA_panel": (0.55, 0.55, 0.58),
    "MAKIETA_deska": (0.80, 0.78, 0.74),
}


def _color(name: str):
    for k in ("klin", "czesc2b", "czesc2c", "czesc2d", "czesc2_", "czesc1"):
        if k in name:
            return COLORS[k]
    return COLORS.get(name, (0.6, 0.6, 0.6))


def mesh_of(shape, tol=0.25):
    verts, tris = shape.tessellate(tol, 0.4)
    v = np.array([[q.X, q.Y, q.Z] for q in verts], dtype=float)
    f = np.array(tris, dtype=np.int64).reshape(-1, 3)
    return v, f


def render(meshes, view_dir, up=(0, 0, 1), px_per_mm=4.0, margin=8.0, cut=None):
    """meshes: lista (v, f, rgb). Zwraca (obraz RGB, extent w mm).

    cut: (oś, wartość) — ściany leżące w płaszczyźnie przekroju są kreskowane kolorem."""
    d = np.asarray(view_dir, float)
    d /= np.linalg.norm(d)
    right = np.cross(d, up)
    right /= np.linalg.norm(right)
    tup = np.cross(right, d)
    allv = np.vstack([m[0] for m in meshes])
    U, W = allv @ right, allv @ tup
    u0, u1 = U.min() - margin, U.max() + margin
    w0, w1 = W.min() - margin, W.max() + margin
    nx, ny = int((u1 - u0) * px_per_mm), int((w1 - w0) * px_per_mm)
    zbuf = np.full((ny, nx), np.inf)
    img = np.ones((ny, nx, 3)) * 0.97
    nbuf = np.zeros((ny, nx, 3))
    ibuf = np.full((ny, nx), -1)
    light = -d + 0.6 * tup - 0.4 * right
    light /= np.linalg.norm(light)
    for mi, (v, f, rgb) in enumerate(meshes):
        sx = (v @ right - u0) * px_per_mm
        sy = (w1 - v @ tup) * px_per_mm
        sz = v @ d
        tri = v[f]
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        nn = np.linalg.norm(n, axis=1)
        ok = nn > 1e-12
        n[ok] /= nn[ok, None]
        n[n @ d > 0] *= -1  # w stronę kamery
        shade = 0.35 + 0.65 * np.clip(n @ light, 0, 1)
        base = np.tile(np.asarray(rgb, float), (len(f), 1))
        if cut is not None:
            ax, val = cut
            on = np.all(np.abs(tri[:, :, ax] - val) < 1e-3, axis=1)
            base[on] = np.clip(np.asarray(rgb) * 0.6 + 0.35, 0, 1)
            shade[on] = 1.0
        col = base * shade[:, None]
        X, Y, Z = sx[f], sy[f], sz[f]
        for t in range(len(f)):
            if not ok[t]:
                continue
            xs, ys, zs = X[t], Y[t], Z[t]
            xa, xb = max(int(np.floor(xs.min())), 0), min(int(np.ceil(xs.max())), nx - 1)
            ya, yb = max(int(np.floor(ys.min())), 0), min(int(np.ceil(ys.max())), ny - 1)
            if xa > xb or ya > yb:
                continue
            den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
            if abs(den) < 1e-9:
                continue
            gx, gy = np.meshgrid(np.arange(xa, xb + 1) + 0.5, np.arange(ya, yb + 1) + 0.5)
            l0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
            l1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
            l2 = 1 - l0 - l1
            m = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
            if not m.any():
                continue
            z = l0 * zs[0] + l1 * zs[1] + l2 * zs[2]
            zb = zbuf[ya:yb + 1, xa:xb + 1]
            m &= z < zb - 1e-6
            if not m.any():
                continue
            zb[m] = z[m]
            img[ya:yb + 1, xa:xb + 1][m] = col[t]
            nbuf[ya:yb + 1, xa:xb + 1][m] = n[t]
            ibuf[ya:yb + 1, xa:xb + 1][m] = mi
    # krawędzie: skok normalnej, głębokości albo zmiana części
    edge = np.zeros((ny, nx), bool)
    for sl_a, sl_b in (((slice(None), slice(1, None)), (slice(None), slice(None, -1))),
                       ((slice(1, None), slice(None)), (slice(None, -1), slice(None)))):
        both = (ibuf[sl_a] >= 0) & (ibuf[sl_b] >= 0)
        dn = both & (np.sum(nbuf[sl_a] * nbuf[sl_b], axis=2) < 0.85)
        za = np.where(np.isfinite(zbuf[sl_a]), zbuf[sl_a], 1e6)
        zb_ = np.where(np.isfinite(zbuf[sl_b]), zbuf[sl_b], 1e6)
        dz = np.abs(za - zb_) > 1.5
        di = ibuf[sl_a] != ibuf[sl_b]
        e = dn | dz | di
        edge[sl_a] |= e
    img[edge] *= 0.25
    return img, (u0, u1, w0, w1)


def _save(img, extent, path, title, xlabel, ylabel, notes=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    h, w = img.shape[:2]
    fig_w = 14.0
    fig_h = max(4.0, fig_w * h / w + 1.2)
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=110)
    ax.imshow(img, extent=extent, origin="upper", interpolation="lanczos")
    ax.set_title(title, fontsize=12)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.grid(alpha=0.25)
    if notes:
        for x, y, s in notes:
            ax.annotate(s, (x, y), fontsize=8, color="crimson",
                        bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="crimson", alpha=0.85))
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def render_all(p: Params, parts: dict, outdir: Path) -> list[Path]:
    import build as B
    outdir.mkdir(parents=True, exist_ok=True)
    out = []
    real = [(n, s) for n, s in parts.items() if "tulejka" not in n]
    meshes_parts = [(*mesh_of(s), _color(n)) for n, s in real]
    spacers = [(*mesh_of(P.build_spacer(p, x, z)), _color("czesc2c")) for x, z in p.standoffs()]
    scr = (*mesh_of(B.mock_screen(p)), COLORS["MAKIETA_ekran"])
    bar = (*mesh_of(B.mock_bar(p)), COLORS["MAKIETA_panel"])

    # 1) przód — sama obudowa (bez makiet) i z makietami
    img, ext = render(meshes_parts, (0, 1, 0), px_per_mm=4)
    out.append(_save(img, ext, outdir / "01_przod.png",
                     "Widok z przodu — rama (Część 2), za nią wkładka DIN", "X [mm]", "Z [mm]"))
    img, ext = render(meshes_parts + [scr, bar], (0, 1, 0), px_per_mm=4)
    out.append(_save(img, ext, outdir / "02_przod_z_ekranem.png",
                     "Widok z przodu z makietą ekranu i panelu przycisków", "X [mm]", "Z [mm]"))

    # 2) przekroje boczne: przez środek (pokrętło, przelot kabli) i przez szynę
    for idx, (cx, opis) in enumerate(((0.0, "x=0 (pokrętło, przelot kabli)"),
                                      (p.rail_x, f"x={p.rail_x:g} (szyna T + gniazdo, śruba blokująca)"),
                                      (p.wedge_screw_x, f"x={p.wedge_screw_x:g} (śruba klina)")), start=3):
        keep = P.box(cx, 1000, -1000, 1000, -1000, 1000)
        ms = []
        for n, s in list(real) + [("MAKIETA_ekran", B.mock_screen(p)), ("MAKIETA_panel", B.mock_bar(p))]:
            c = s & keep
            if c.volume > 1e-3:
                ms.append((*mesh_of(c), _color(n)))
        img, ext = render(ms, (1, 0, 0), px_per_mm=5, cut=(0, cx))
        out.append(_save(img, ext, outdir / f"0{idx}_przekroj_{idx - 2}.png",
                         f"Przekrój boczny {opis}; lewo = przód auta (Y+), prawo = kierowca",
                         "-Y [mm] (0 = lico kieszeni DIN)", "Z [mm] (0 = dno kieszeni)"))

    # 3) tył
    img, ext = render(meshes_parts + spacers, (0, -1, 0), px_per_mm=4)
    out.append(_save(img, ext, outdir / "06_tyl.png",
                     "Widok z tyłu (od strony deski): pokrywa z szynami, żebra, odbojniki, wkładka DIN",
                     "-X [mm]", "Z [mm]"))

    # 4) izometria rozstrzelona (Część 2 odsunięta w górę i do przodu)
    expl = []
    for n, s in real:
        if n.startswith("czesc2"):
            s = P.Pos(0, -30, 95) * s
        expl.append((*mesh_of(s), _color(n)))
    img, ext = render(expl, (-0.9, -1.4, -0.8), px_per_mm=3)
    out.append(_save(img, ext, outdir / "07_izometria_tyl_rozstrzelona.png",
                     "Izometria od tyłu, rozstrzelona: Część 2 (rama+pokrywa) nad wkładką — wsuwanie w dół",
                     "", ""))
    img, ext = render(meshes_parts + [scr, bar], (0.9, 1.6, -0.7), px_per_mm=3)
    out.append(_save(img, ext, outdir / "08_izometria_przod.png", "Izometria od przodu", "", ""))

    # 5) złożenie w kieszeni (deska przecięta w połowie, żeby było widać tuleję)
    dash = B.mock_dash(p) & P.box(-1000, -20, -1000, 1000, -1000, 1000)
    ms = meshes_parts + [scr, bar, (*mesh_of(dash), COLORS["MAKIETA_deska"])]
    img, ext = render(ms, (1.3, 1.2, -0.6), px_per_mm=3)
    out.append(_save(img, ext, outdir / "09_zlozenie_w_kieszeni.png",
                     "Złożenie w kieszeni 1DIN (deska przecięta przy x=-20 mm)", "", ""))

    # 6) wkładka z klinami (z przodu-góry) + kliny rozparte
    ins = [(*mesh_of(s), _color(n)) for n, s in real if n.startswith("czesc1")]
    img, ext = render(ins, (0.7, 1.0, -0.9), px_per_mm=4)
    out.append(_save(img, ext, outdir / "10_wkladka_din.png",
                     "Część 1: wkładka DIN — gniazda szyn T, przelot kabli, kliny rozporowe w oknach",
                     "", ""))
    keep = P.box(-1000, 1000, -1000, 1000, -1000, p.wedge_screw_z)
    ms = []
    for n, s in (("czesc1", parts["czesc1_wkladka_din"]), ("klin", P.build_wedge(p, 1, extended=True)),
                 ("klin", P.build_wedge(p, -1))):
        ms.append((*mesh_of(s & keep), _color(n)))
    img, ext = render(ms, (0, 0, -1), up=(0, 1, 0), px_per_mm=4, cut=(2, p.wedge_screw_z))
    out.append(_save(img, ext, outdir / "11_kliny_przekroj.png",
                     f"Przekrój poziomy z={p.wedge_screw_z:g}: prawy klin ROZPARTY (+{p.wedge_slope * p.wedge_travel:g} mm),"
                     " lewy cofnięty; śruby M4 od czoła wkładki", "X [mm]", "Y [mm] (góra obrazka = głąb deski)"))

    # 7) przekrój przez gniazdo USB-C (wtyk kątowy wpięty w panel, kanał do pokrywy)
    cx = p.usb_c_x
    keep = P.box(cx, 1000, -1000, 1000, -1000, 1000)
    ms = []
    for n, s in list(real) + [("MAKIETA_panel", B.mock_bar(p, plug=True))]:
        c = s & keep
        if c.volume > 1e-3:
            ms.append((*mesh_of(c), _color(n)))
    img, ext = render(ms, (1, 0, 0), px_per_mm=5, cut=(0, cx))
    lustro = f" (+ lustrzane w x={-cx:g})" if len(P.usb_socket_xs(p)) > 1 else ""
    out.append(_save(img, ext, outdir / "12_przekroj_usb_c.png",
                     f"Przekrój przez gniazdo USB-C x={cx:g}{lustro}: wtyk kątowy pod panelem; "
                     "lewo = przód auta", "-Y [mm] (0 = lico kieszeni DIN)", "Z [mm] (0 = dno kieszeni)"))

    # 8) nośnik panelu (Część 2d): montaż poza ramą, rozstrzelony
    car = parts["czesc2d_nosnik_panelu"]
    br = B.mock_bracket(p, heads=False)
    bar_only = B.mock_bar_only(p, plug=True)
    screws = []
    for bx in (-p.bracket_hole_spacing / 2, p.bracket_hole_spacing / 2):   # M4x12 uchwytu
        screws.append(P.cyl_y(bx, p.bracket_cz, p.bracket_screw_head_d,
                              p.bar_back_y - max(p.bracket_screw_head_h, 0.5), p.bar_back_y)
                      + P.cyl_y(bx, p.bracket_cz, 4.0, p.bar_back_y, p.bar_back_y + 12.0))
    m3 = []
    for cx in P.usb_layouts(p)["carrier"]:                                 # wkręt 3.0x16 od spodu
        m3.append(P.cyl_z(cx, p.carrier_screw_y, 5.5, p.carrier_cbore_h - 3.0, p.carrier_cbore_h)
                  + P.cyl_z(cx, p.carrier_screw_y, 3.0, p.carrier_cbore_h, p.carrier_cbore_h + 16.0))
    ex = -28.0
    ms = [(*mesh_of(car), _color("czesc2d")),
          (*mesh_of(P.Pos(0, ex, 0) * br), COLORS["MAKIETA_uchwyt"]),
          (*mesh_of(P.Pos(0, 2 * ex, p.bracket_engage + 40.0) * bar_only), COLORS["MAKIETA_panel"])]
    ms += [(*mesh_of(P.Pos(0, 1.6 * ex, 0) * s), COLORS["MAKIETA_sruba"]) for s in screws]
    ms += [(*mesh_of(P.Pos(0, 0, -25.0) * s), COLORS["MAKIETA_sruba"]) for s in m3]
    img, ext = render(ms, (0.25, 1.0, -0.35), px_per_mm=4)
    out.append(_save(img, ext, outdir / "13_nosnik_rozstrzelony.png",
                     "Nośnik panelu (zielony) poza ramą: 1) uchwyt 175 → 2x M4×12, 2) panel Z GÓRY, "
                     "3) całość od przodu w ramę, 4) 2x wkręt 3.0×16 od spodu",
                     "", ""))

    # 9) wsuwanie nośnika z panelem od przodu (rama + pokrywa złożone), widok z przodu-z boku
    unit = [car, B.mock_bar(p, bracket=True, plug=True)]
    ms = [(*mesh_of(s), _color(n)) for n, s in real if n.startswith("czesc2") and "nosnik" not in n]
    ms += [(*mesh_of(P.Pos(0, -45.0, 0) * unit[0]), _color("czesc2d")),
           (*mesh_of(P.Pos(0, -45.0, 0) * unit[1]), COLORS["MAKIETA_panel"])]
    img, ext = render(ms, (0.8, 1.4, -0.9), px_per_mm=3)
    out.append(_save(img, ext, outdir / "14_nosnik_wsuwanie_od_przodu.png",
                     "Nośnik + uchwyt + panel z wpiętym USB-C wsuwane OD PRZODU przez otwór w ramie "
                     "(wysunięte 45 mm)", "", ""))

    # 10) przekroje: przez tuleję M4 uchwytu i przez wkręt 3.0 od spodu
    seated = list(real) + [("MAKIETA_panel", B.mock_bar(p, bracket=False, plug=True)),
                           ("MAKIETA_uchwyt", br)] + [("MAKIETA_sruba", s) for s in screws + m3]
    for idx, (cx, opis) in enumerate(((p.bracket_hole_spacing / 2,
                                       f"x={p.bracket_hole_spacing / 2:g} (śruba M4 uchwytu, nakrętka w tulei nośnika)"),
                                      (P.usb_layouts(p)["carrier"][1],
                                       f"x={P.usb_layouts(p)['carrier'][1]:g} (wkręt 3.0 do tworzyw od spodu ramy w stopkę nośnika)")),
                                     start=15):
        keep = P.box(cx, 1000, -1000, 1000, -1000, 1000)
        ms = []
        for n, s in seated:
            c = s & keep
            if c.volume > 1e-3:
                ms.append((*mesh_of(c), _color(n)))
        img, ext = render(ms, (1, 0, 0), px_per_mm=5, cut=(0, cx))
        out.append(_save(img, ext, outdir / f"{idx}_przekroj_nosnik_{idx - 14}.png",
                         f"Przekrój {opis}; lewo = przód auta", "-Y [mm] (0 = lico kieszeni DIN)",
                         "Z [mm] (0 = dno kieszeni)"))
    return out
