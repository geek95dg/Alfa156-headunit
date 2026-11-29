#!/usr/bin/env python3
"""Generator projektu PCB zasilania buforowanego (dwie płytki do wytrawienia).

Rysuje:
    schematics/pcb_power_schematic.svg — schemat ideowy obu płytek + otoczenie
    schematics/pcb_power_layout.svg    — montażówka 1:1 (widok od strony elementów)
    schematics/pcb_power_etch.svg      — mozaika miedzi 1:1 do termotransferu / fotorezystu

Uruchomienie (z katalogu głównego repo):
    python3 schematics/gen_pcb_power.py

Opis projektu, BOM i procedura trawienia: docs/PCB_ZASILANIE.md.
Numery przewodów i oznaczenia elementów są zgodne z §2 (wersja docelowa)
docs/SCHEMATY_POLACZEN.md (K1, D5, D6, C1, F8–F11, F13, F15, M1a/M1b,
M2a/M2b, M3–M6). Płytka A stoi w bagażniku przy banku, płytka B w skrzynce
pod deską za LVD (ZB §8a).
Źródło nastaw i wartości wkładek: docs/ZASILANIE_BUFOROWANE.md.
Po zmianie projektu popraw ten plik i wygeneruj SVG ponownie — nie
edytuj SVG ręcznie.

Arkusze 1:1 (layout i mozaika) mają jednostki w mm i linijkę kontrolną
50 mm — drukuj w skali 100 % i sprawdź linijkę przed trawieniem.
"""

STYLE = '''<style>
 .bg{fill:#ffffff}
 .w{stroke:#16242e;stroke-width:2.2;fill:none;stroke-linecap:round}
 .wp{stroke:#c0392b;stroke-width:2.8;fill:none;stroke-linecap:round}
 .wg{stroke:#3d4f5c;stroke-width:2.4;fill:none;stroke-linecap:round}
 .wo{stroke:#9a6b12;stroke-width:2.4;fill:none;stroke-linecap:round}
 .wd{stroke:#8b9aa6;stroke-width:1.6;fill:none;stroke-dasharray:5 4}
 .sym{stroke:#16242e;stroke-width:2.2;fill:none}
 .symf{stroke:#16242e;stroke-width:2.2;fill:#16242e}
 .blk{fill:#f5f8fa;stroke:#2b3a45;stroke-width:2.2;rx:5}
 .blkm{fill:#eef4fa;stroke:#2b4a8a;stroke-width:2.2;rx:5}
 .blkr{fill:#fdf6e8;stroke:#9a6b12;stroke-width:2.2;rx:5}
 .blkc{fill:#eef8ee;stroke:#2d6a2d;stroke-width:2.2;rx:5}
 .brd{fill:none;stroke:#7a3d8f;stroke-width:2.4;rx:8;stroke-dasharray:9 5}
 .term{fill:#ffffff;stroke:#16242e;stroke-width:2.4}
 .note{fill:#fbfcfd;stroke:#c8d2da;stroke-width:1.5;rx:6}
 .sectb{fill:#2d6a2d;rx:4}
 .ttl{font-size:23px;font-weight:bold;fill:#0d1c26}
 .sub{font-size:13px;fill:#576875}
 .sec{font-size:16px;font-weight:bold;fill:#2d6a2d}
 .sn{font-size:15px;font-weight:bold;fill:#ffffff;text-anchor:middle}
 .r{font-size:12.5px;font-weight:bold;fill:#a8321a}
 .rc{font-size:12.5px;font-weight:bold;fill:#a8321a;text-anchor:middle}
 .re{font-size:12.5px;font-weight:bold;fill:#a8321a;text-anchor:end}
 .v{font-size:11.5px;fill:#40515e}
 .vc{font-size:11.5px;fill:#40515e;text-anchor:middle}
 .ve{font-size:11.5px;fill:#40515e;text-anchor:end}
 .vb{font-size:14px;font-weight:bold;fill:#16242e;text-anchor:middle}
 .lbl{font-size:11.5px;fill:#33424e}
 .lbb{font-size:13px;font-weight:bold;fill:#0d1c26;text-anchor:middle}
 .pin{font-size:11.5px;font-weight:bold;fill:#2b4a8a}
 .pine{font-size:11.5px;font-weight:bold;fill:#2b4a8a;text-anchor:end}
 .pinc{font-size:11.5px;font-weight:bold;fill:#2b4a8a;text-anchor:middle}
 .mref{font-size:14px;font-weight:bold;fill:#a8321a;text-anchor:middle}
 .mname{font-size:12.5px;font-weight:bold;fill:#0d1c26;text-anchor:middle}
 .te{font-size:12.5px;font-weight:bold;fill:#0d1c26;text-anchor:end}
 .tb{font-size:12.5px;font-weight:bold;fill:#0d1c26}
 .gl{font-size:11px;font-weight:bold;fill:#3d4f5c;text-anchor:middle}
 .glo{font-size:11px;font-weight:bold;fill:#9a6b12;text-anchor:middle}
 .nh{font-size:13px;font-weight:bold;fill:#0d1c26}
 .nt{font-size:11.5px;fill:#4a5a66}
 .wn{font-size:11px;font-weight:bold;fill:#0d1c26;text-anchor:middle}
 .wnb{fill:#ffffff;stroke:#8b9aa6;stroke-width:1.2;rx:3}
 .brdl{font-size:14px;font-weight:bold;fill:#7a3d8f}
</style>'''


class Sheet:
    """Arkusz schematu w px — te same idiomy co gen_test_schematics.py."""

    def __init__(self, w, h, title, subtitle):
        self.o = []
        self.W, self.H = w, h
        self.a(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
               f'viewBox="0 0 {w} {h}" font-family="DejaVu Sans, Verdana, sans-serif">')
        self.a(f'<title>{title}</title>')
        self.a(STYLE)
        self.a(f'<rect class="bg" x="0" y="0" width="{w}" height="{h}"/>')
        self.txt(40, 44, title, "ttl")
        self.txt(40, 68, subtitle, "sub")

    def a(self, s):
        self.o.append(s)

    def save(self, path):
        self.a("</svg>")
        open(path, "w", encoding="utf-8").write("\n".join(self.o))

    # ---- prymitywy
    def w(self, x1, y1, x2, y2, c="w"):
        self.a(f'<line class="{c}" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}"/>')

    def path(self, pts, c="w"):
        for i in range(len(pts) - 1):
            self.w(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], c)

    def dot(self, x, y):
        self.a(f'<circle class="symf" cx="{x}" cy="{y}" r="3.8"/>')

    def txt(self, x, y, s, c="lbl"):
        s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.a(f'<text class="{c}" x="{x}" y="{y}">{s}</text>')

    def box(self, x, y, w, h, c="blk"):
        self.a(f'<rect class="{c}" x="{x}" y="{y}" width="{w}" height="{h}"/>')

    def sect(self, x, y, n, t):
        self.a(f'<rect class="sectb" x="{x}" y="{y-20}" width="26" height="26"/>')
        self.txt(x + 13, y - 1, n, "sn")
        self.txt(x + 38, y, t, "sec")

    def wn(self, x, y, n):
        self.a(f'<rect class="wnb" x="{x-12}" y="{y-10}" width="24" height="18"/>')
        self.txt(x, y + 4, str(n), "wn")

    # ---- symbole
    def fuse_h(self, x, y, ref, val):
        self.w(x, y, x + 10, y)
        self.a(f'<rect class="sym" x="{x+10}" y="{y-9}" width="38" height="18" fill="#fff"/>')
        self.w(x + 10, y, x + 48, y)
        self.w(x + 48, y, x + 58, y)
        self.txt(x + 29, y - 17, ref, "rc")
        self.txt(x + 29, y + 27, val, "vc")
        return x + 58

    def fuse_v(self, x, y, ref, val, side=1):
        self.w(x, y, x, y + 10)
        self.a(f'<rect class="sym" x="{x-9}" y="{y+10}" width="18" height="38" fill="#fff"/>')
        self.w(x, y + 10, x, y + 48)
        self.w(x, y + 48, x, y + 58)
        if side > 0:
            self.txt(x + 15, y + 26, ref, "r")
            self.txt(x + 15, y + 41, val, "v")
        else:
            self.txt(x - 15, y + 26, ref, "re")
            self.txt(x - 15, y + 41, val, "ve")
        return y + 58

    def res_v(self, x, y, ref, val, side=1):
        """Rezystor pionowy, wejście y, wyjście y+54."""
        self.w(x, y, x, y + 10)
        self.a(f'<rect class="sym" x="{x-10}" y="{y+10}" width="20" height="34" fill="#fff"/>')
        self.w(x, y + 44, x, y + 54)
        if side > 0:
            self.txt(x + 16, y + 24, ref, "r")
            self.txt(x + 16, y + 39, val, "v")
        else:
            self.txt(x - 16, y + 24, ref, "re")
            self.txt(x - 16, y + 39, val, "ve")
        return y + 54

    def cap_v(self, x, y, ref, val, pol=False, side=1):
        """Wejście w y, wyjście w y+50."""
        self.w(x, y, x, y + 20)
        self.w(x - 17, y + 20, x + 17, y + 20, "sym")
        if pol:
            self.a(f'<path class="sym" d="M {x-17} {y+34} Q {x} {y+24} {x+17} {y+34}"/>')
            self.txt(x + 26 if side < 0 else x - 26, y + 15, "+", "vb")
            self.w(x, y + 30, x, y + 50)
        else:
            self.w(x - 17, y + 30, x + 17, y + 30, "sym")
            self.w(x, y + 30, x, y + 50)
        if side > 0:
            self.txt(x + 24, y + 20, ref, "r")
            self.txt(x + 24, y + 35, val, "v")
        else:
            self.txt(x - 24, y + 20, ref, "re")
            self.txt(x - 24, y + 35, val, "ve")
        return y + 50

    def diode_v(self, x, y, ref, val=None, up=False, side=1):
        """Pionowa dioda, wejście y, wyjście y+50. up=True → katoda u góry."""
        self.w(x, y, x, y + 16)
        # Grot trójkąta zawsze wskazuje kreskę katody.
        if up:
            self.a(f'<polygon class="symf" points="{x-11},{y+34} {x+11},{y+34} {x},{y+16}"/>')
            bar = y + 16
        else:
            self.a(f'<polygon class="symf" points="{x-11},{y+16} {x+11},{y+16} {x},{y+34}"/>')
            bar = y + 34
        self.w(x - 13, bar, x + 13, bar, "sym")
        self.w(x, bar, x, y + 50)
        if side > 0:
            self.txt(x + 20, y + 20, ref, "r")
            if val:
                self.txt(x + 20, y + 35, val, "v")
        else:
            self.txt(x - 34, y + 20, ref, "re")
            if val:
                self.txt(x - 34, y + 35, val, "ve")
        return y + 50

    def tvs_v(self, x, y, ref, val):
        """TVS dwukierunkowy, wejście y, wyjście y+72."""
        self.w(x, y, x, y + 14)
        self.a(f'<polygon class="symf" points="{x-11},{y+32} {x+11},{y+32} {x},{y+14}"/>')
        self.a(f'<path class="sym" d="M {x-14} {y+38} L {x-14} {y+32} L {x+14} {y+32} '
               f'L {x+14} {y+26}"/>')
        self.a(f'<polygon class="symf" points="{x-11},{y+40} {x+11},{y+40} {x},{y+58}"/>')
        self.a(f'<path class="sym" d="M {x-14} {y+34} L {x-14} {y+40} L {x+14} {y+40} '
               f'L {x+14} {y+46}"/>')
        self.w(x, y + 58, x, y + 72)
        self.txt(x + 22, y + 26, ref, "r")
        self.txt(x + 22, y + 41, val, "v")
        return y + 72

    def schottky_h(self, x, y):
        """Schottky pozioma, wejście x, wyjście x+52, katoda po prawej."""
        self.w(x, y, x + 16, y)
        self.a(f'<polygon class="symf" points="{x+16},{y-11} {x+16},{y+11} {x+34},{y}"/>')
        self.a(f'<path class="sym" d="M {x+40} {y-15} L {x+34} {y-15} L {x+34} {y+15} '
               f'L {x+28} {y+15}"/>')
        self.w(x + 34, y, x + 52, y)
        return x + 52

    def battery(self, x, y, ref, val):
        """Pionowo: '+' w y, '−' w y+62."""
        self.w(x, y, x, y + 18)
        self.w(x - 21, y + 18, x + 21, y + 18, "sym")
        self.w(x - 11, y + 27, x + 11, y + 27, "sym")
        self.w(x - 21, y + 36, x + 21, y + 36, "sym")
        self.w(x - 11, y + 45, x + 11, y + 45, "sym")
        self.w(x, y + 45, x, y + 62)
        self.txt(x + 30, y + 15, "+", "vb")
        self.txt(x + 30, y + 52, "−", "vb")
        self.txt(x - 29, y + 26, ref, "re")
        self.txt(x - 29, y + 41, val, "ve")
        return y + 62

    def coil(self, x, y, ref, lab86="86", lab85="85"):
        """Cewka przekaźnika, pionowa. 86 w y, 85 w y+80."""
        self.w(x, y, x, y + 14)
        self.a(f'<rect class="sym" x="{x-14}" y="{y+14}" width="28" height="52" fill="#fff"/>')
        self.w(x, y + 66, x, y + 80)
        self.txt(x + 22, y + 36, ref, "r")
        self.txt(x + 22, y + 51, "cewka", "v")
        self.txt(x - 20, y + 8, lab86, "pine")
        self.txt(x - 20, y + 78, lab85, "pine")
        return y + 80

    def contact(self, x, y, ref, note=None, ny=44, l_left="30", l_right="87"):
        """Styk zwierny NO, poziomy. Zacisk l_left w x, l_right w x+96."""
        self.w(x, y, x + 14, y)
        self.a(f'<circle class="sym" cx="{x+18}" cy="{y}" r="4.5" fill="#fff"/>')
        self.w(x + 21, y - 3, x + 74, y - 24)
        self.a(f'<circle class="sym" cx="{x+78}" cy="{y}" r="4.5" fill="#fff"/>')
        self.w(x + 82, y, x + 96, y)
        self.a(f'<line class="wd" x1="{x+48}" y1="{y-14}" x2="{x+48}" y2="{y+26}"/>')
        self.txt(x + 48, y - 34 if ny > 0 else y - 52, ref, "rc")
        self.txt(x + 14, y + 22, l_left, "pin")
        self.txt(x + 82, y + 22, l_right, "pine")
        if note:
            self.txt(x + 48, y + ny, note, "vc")
        return x + 96

    def switch_h(self, x, y, ref, val):
        self.w(x, y, x + 14, y)
        self.a(f'<circle class="sym" cx="{x+18}" cy="{y}" r="4.5" fill="#fff"/>')
        self.w(x + 21, y - 3, x + 74, y - 26)
        self.a(f'<circle class="sym" cx="{x+78}" cy="{y}" r="4.5" fill="#fff"/>')
        self.w(x + 82, y, x + 96, y)
        self.txt(x + 48, y - 38, ref, "rc")
        self.txt(x + 48, y + 26, val, "vc")
        return x + 96

    def star_gnd(self, x, y, label=None):
        self.w(x, y, x, y + 12)
        self.w(x - 18, y + 12, x + 18, y + 12, "wg")
        self.w(x - 11, y + 19, x + 11, y + 19, "wg")
        self.w(x - 4, y + 26, x + 4, y + 26, "wg")
        if label:
            self.txt(x, y + 42, label, "gl")

    def chassis(self, x, y, label=None):
        """Masa nadwozia (brązowa, kreskowana) — inna niż punkt masy banku."""
        self.w(x, y, x, y + 10, "wo")
        self.w(x - 15, y + 10, x + 15, y + 10, "wo")
        for dx in (-10, -2, 6, 14):
            self.w(x + dx, y + 10, x + dx - 7, y + 21, "wo")
        if label:
            self.txt(x, y + 38, label, "glo")

    def term(self, x, y, t, sub=None, side=1):
        self.a(f'<circle class="term" cx="{x}" cy="{y}" r="7"/>')
        if side > 0:
            self.txt(x - 16, y + 5, t, "te")
            if sub:
                self.txt(x - 16, y + 22, sub, "ve")
        else:
            self.txt(x + 16, y + 5, t, "tb")
            if sub:
                self.txt(x + 16, y + 22, sub, "v")

    def module(self, x, y, w, h, ref, name, sub=None,
               left=(), right=(), cls="blkm"):
        self.box(x, y, w, h, cls)
        self.txt(x + w / 2, y + 25, ref, "mref")
        self.txt(x + w / 2, y + 44, name, "mname")
        if sub:
            self.txt(x + w / 2, y + 62, sub, "vc")
        p = {}
        for i, (k, lab) in enumerate(left):
            py = y + 92 + i * 36
            self.w(x - 18, py, x, py)
            self.txt(x + 10, py + 5, lab, "pin")
            p[k] = (x - 18, py)
        for i, (k, lab) in enumerate(right):
            py = y + 92 + i * 36
            self.w(x + w, py, x + w + 18, py)
            self.txt(x + w - 10, py + 5, lab, "pine")
            p[k] = (x + w + 18, py)
        return p


# ======================================================================
#  SCHEMAT IDEOWY — obie płytki + otoczenie
# ======================================================================
def build_schematic(out_path):
    s = Sheet(1660, 2210,
              "PCB zasilania buforowanego — schemat ideowy dwóch płytek",
              "Płytka A: tor ładowania — strona pojazdu (D5, C1, K1) i dwa wyjścia na 2 × XY-SK120. "
              "Płytka B (pod deską): dystrybucja za LVD (F8–F11, F13, F15), dzielnik z przewodu pomiarowego. "
              "Numery przewodów wg §2 SCHEMATY_POLACZEN.md.")

    # ------------------------------------------------------------------
    s.sect(40, 122, "A", "PŁYTKA A — TOR ŁADOWANIA (100 × 75 mm, jednostronna)")
    RAIL, ACCY, GMA = 250, 580, 720
    BXL, BXR = 250, 1010         # krawędzie płytki A na rysunku

    s.a(f'<rect class="brd" x="{BXL}" y="160" width="{BXR-BXL}" height="610"/>')
    s.txt(BXL + 12, 148, "PŁYTKA A", "brdl")

    # --- akumulator rozruchowy + F1 (poza płytką)
    s.txt(100, 186, "AKUMULATOR", "lbb")
    s.txt(100, 202, "ROZRUCHOWY", "lbb")
    s.battery(100, RAIL, "BT0", "12 V")
    # „−” rozruchowego tylko do nadwozia (ZB §5.6) — nie do punktu masy banku
    s.w(100, RAIL + 62, 100, 400, "wo")
    s.chassis(100, 400, "nadwozie")
    s.w(100, RAIL, 130, RAIL)
    s.wn(118, RAIL - 15, 1)
    x = s.fuse_h(130, RAIL, "F1", "20 A")
    s.txt(192, RAIL + 42, "≤ 30 cm od klemy", "vc")
    s.w(x, RAIL, BXL, RAIL)
    s.wn(216, RAIL - 15, 2)
    s.term(BXL, RAIL, "", None)
    s.txt(BXL + 12, RAIL - 14, "X1.1 +AKU", "pin")

    # --- D5 + C1 na płytce, lokalny węzeł masy z zaciskiem X1.2
    # C1 stoi 130 px za D5, żeby opis „SMCJ20CA” nie wchodził na znak „+”
    # i przewód C1; styk K1 przesunięty za opis C1.
    C1X = 430
    s.path([(BXL, RAIL), (470, RAIL)])
    s.dot(300, RAIL)
    s.dot(C1X, RAIL)
    yy = s.tvs_v(300, RAIL + 10, "D5", "SMCJ20CA")
    s.path([(300, yy), (300, 350)])
    yy = s.cap_v(C1X, RAIL + 46, "C1", "470 µF/35 V", pol=True)
    s.path([(C1X, RAIL), (C1X, RAIL + 46)])
    s.path([(C1X, yy), (C1X, 350)])
    s.term(BXL, 320, "", None)
    s.txt(BXL - 14, 325, "X1.2 −", "pine")
    s.path([(BXL, 320), (272, 320), (272, 350), (C1X + 6, 350)])
    s.dot(300, 350)
    s.dot(C1X, 350)
    s.dot(330, 350)
    s.path([(330, 350), (330, GMA)])

    # --- styk K1
    x = s.contact(470, RAIL, "K1", "T90 · wlutowany", ny=-32)
    n87x = x + 24
    s.w(x, RAIL, n87x, RAIL)
    s.dot(n87x, RAIL)

    # --- bez diody blokującej: XY-SK120 to buck-boost (ZB §5.1) — z 12,5–14,7 V
    #     robi 14,40 V w obie strony, więc nie potrzebuje wejścia wyższego od CV.
    #     Przepływ wsteczny na postoju zatrzymuje rozwarty K1 (ZB §5.4), a nie
    #     dioda. Stąd z K1:87 wychodzą wprost dwa zaciski, po jednym na ładowarkę.
    s.path([(n87x, RAIL), (BXR, RAIL)])
    s.txt(700, RAIL - 22, "bez diody blokującej — XY-SK120", "vc")
    s.txt(700, RAIL - 6, "to buck-boost (ZB §5.1, §5.4)", "vc")
    s.term(BXR, RAIL, "", None)
    s.txt(BXR - 14, RAIL - 14, "X2.1", "pine")
    R1Y, R2Y = 170, 440           # górne krawędzie dwóch gałęzi ładowania
    P1, P2 = R1Y + 92, R2Y + 92   # wysokość zacisków „+” modułów w gałęziach
    s.dot(940, RAIL)
    s.path([(940, RAIL), (940, P2), (BXR, P2)])
    s.term(BXR, P2, "", None)
    s.txt(BXR - 14, P2 - 14, "X2.2", "pine")

    # --- dwie gałęzie poza płytką: XY-SK120 → XH-M603 → FC → złączenie
    JX = 1570                     # pion złączenia gałęzi
    for gi, (ry, py, x2y, wnum) in enumerate(((R1Y, P1, RAIL, "6"),
                                              (R2Y, P2, P2, "6a"))):
        n = gi + 1
        mc = s.module(1060, ry, 170, 170, f"M1{'ab'[gi]}", f"XY-SK120 #{n}",
                      "CV 14,40 V · CC 5,0 A",
                      left=(("in+", "IN +"), ("in-", "IN −")),
                      right=(("out+", "OUT +"), ("out-", "OUT −")), cls="blkc")
        mo = s.module(1290, ry, 150, 170, f"M2{'ab'[gi]}", f"XH-M603 #{n}",
                      "15,30 / 14,00 V",
                      left=(("in+", "DC-IN +"), ("in-", "DC-IN −")),
                      right=(("out+", "OUT +"),), cls="blkr")
        s.path([(BXR, x2y), (1026, x2y), (1026, py), (mc["in+"][0], py)])
        s.wn(1026, x2y - 16 if gi == 0 else py - 16, wnum)
        s.path([(mc["out+"][0], py), (mo["in+"][0], py)])
        ng = mc["in-"][1]
        gy = ry + 202             # wspólna masa gałęzi pod modułami
        s.path([(mc["in-"][0], ng), (mc["in-"][0], gy)], "wg")
        s.path([(mc["out-"][0], ng), (mo["in-"][0], ng)], "wg")
        s.dot(1260, ng)
        s.path([(1260, ng), (1260, gy)], "wg")
        s.path([(mc["in-"][0], gy), (1260, gy)], "wg")
        s.star_gnd(1160, gy, "punkt masy przy banku")
        s.path([(mo["out+"][0], py), (1470, py)])
        x = s.fuse_h(1470, py, f"FC{n}", "7,5 A")
        s.path([(x, py), (JX, py)])
    s.dot(JX, P2)
    s.path([(JX, P1), (JX, 600)])
    y = s.fuse_v(JX, 600, "F12", "30 A", side=-1)
    s.path([(JX, y), (JX, 690), (1600, 690)])
    s.wn(JX, 676, "B")
    s.txt(1640, 714, "6 mm² → BLOK L+ BANKU", "te")
    s.txt(1640, 730, "F12: MIDI 30 A przy bloku (ZB §8.1)", "ve")

    # --- cewka K1 + D6, zasilana z zapłonu albo D+ (X6) przez FK 1 A
    s.term(BXL, ACCY, "", None)
    s.txt(BXL + 12, ACCY - 14, "X6.1", "pin")  # źródło opisane z lewej; dłuższy napis wchodził na pion masy
    s.wn(216, ACCY - 15, 4)
    s.path([(190, ACCY), (BXL, ACCY)])
    # Oba napisy są kotwiczone końcem (text-anchor:end) — x=164 stawia lewy
    # koniec dłuższego na marginesie 40 px, tym samym co tytuł i notatki.
    s.txt(164, ACCY + 4, "zapłon przez FK 1 A", "te")
    s.txt(164, ACCY + 20, "(albo D+ alternatora)", "ve")
    s.path([(BXL, ACCY), (438, ACCY)])
    s.dot(376, ACCY)
    s.diode_v(376, ACCY + 6, "", None, up=True, side=1)
    # opis D6 pod pętlą cewki: z lewej idzie pion masy, z prawej cewka K1
    s.txt(384, ACCY + 100, "D6", "r")
    s.txt(406, ACCY + 100, "1N4007", "v")
    s.txt(384, ACCY + 116, "katoda → 86", "v")
    s.coil(438, ACCY, "K1")
    s.path([(376, ACCY + 56), (376, ACCY + 80), (438, ACCY + 80)])
    s.dot(438, ACCY + 80)
    s.path([(438, ACCY + 80), (438, GMA)])
    # X6.2 — przelot sygnału dalej (drugi zacisk tej samej złączki).
    # Wolno go użyć jako zasilania PC817 tylko wtedy, gdy X6.1 idzie z
    # zapłonu/ACC. Przy D+ na X6.1 przelot podałby D+ na wejście zapłonu
    # Arduino (przy kluczyku na ON „zapłon wyłączony" aż do pracy silnika,
    # M910q nie wstaje z S3) i dociążyłby obwód lampki ładowania.
    s.dot(290, ACCY)
    s.path([(290, ACCY), (290, ACCY + 44), (BXL, ACCY + 44)])
    s.term(BXL, ACCY + 44, "", None)
    s.txt(BXL - 14, ACCY + 49, "X6.2 przelot dalej", "pine")
    s.txt(470, 540, "X6.2 = przelot tylko przy X6.1 z zapłonu/ACC", "v")
    s.txt(470, 556, "(przy D+: wolny — PC817 zapłonu z ISO A7 osobno)", "v")

    # --- masa płytki A
    s.path([(300, GMA), (930, GMA)], "wg")
    s.txt(560, GMA - 32, "POLE MASY PŁYTKI A", "gl")
    s.txt(560, GMA - 16, "(dolny pas miedzi)", "gl")
    s.path([(520, GMA), (520, GMA + 10)], "wg")
    s.a(f'<circle class="term" cx="520" cy="{GMA+20}" r="10"/>')
    s.a(f'<circle class="symf" cx="520" cy="{GMA+20}" r="3"/>')
    s.txt(540, GMA + 16, "GND — śruba M4, oczko 6 mm²", "tb")
    s.txt(540, GMA + 32, "jedyna masa płytki → punkt masy przy banku", "v")
    s.path([(520, GMA + 30), (520, GMA + 68), (300, GMA + 68), (300, GMA + 82)], "wg")
    s.star_gnd(300, GMA + 82, "punkt masy przy banku")
    s.txt(560, GMA + 96, "XY-SK120 nie ma izolacji (masa wejścia = masa wyjścia). Masy obu ładowarek, obu XH-M603 "
                         "i płytki schodzą się w JEDNYM", "v")
    s.txt(560, GMA + 112, "punkcie masy przy banku (ZB §5.6, §8.3) — bez osobnego przewodu masy do klemy „−” "
                          "akumulatora rozruchowego.", "v")
    # ------------------------------------------------------------------
    s.sect(40, 900, "B", "PŁYTKA B — DYSTRYBUCJA POD DESKĄ, ZA LVD (100 × 60 mm, jednostronna)")

    BUS, GB = 1000, 1272
    BBL, BBR = 250, 1340
    # ramka sięga 32 px pod szynę masy, żeby opisy X8.2 / J1.3 były w niej,
    # a nie na przerywanej krawędzi; moduły odbiorników stoją pod ramką
    s.a(f'<rect class="brd" x="{BBL}" y="936" width="{BBR-BBL}" height="{GB+32-936}"/>')
    s.txt(BBL + 12, 926, "PŁYTKA B", "brdl")

    # łańcuch przed płytką, w skrzynce pod deską: para 10 mm² z bagażnika
    # (F7 MIDI 40 A przy bloku L+ banku) → blok wejściowy → LVD → X8.
    # Rozłącznik masy S1 i F7 zostają w bagażniku (ZB §8a).
    s.txt(20, 948, "z bagażnika: F7 MIDI 40 A,", "v")
    s.txt(20, 962, "10 mm² czerwony (przewód 19)", "v")
    s.box(20, BUS - 30, 90, 60, "blkc")
    s.txt(65, BUS - 6, "BLOK", "lbb")
    s.txt(65, BUS + 12, "wejściowy", "vc")
    s.w(110, BUS, 140, BUS)
    s.wn(125, BUS - 16, 20)
    s.box(140, BUS - 26, 64, 52, "blkr")
    s.txt(172, BUS - 4, "M3", "rc")
    s.txt(172, BUS + 14, "LVD", "vc")
    s.txt(172, BUS + 46, "11,00 / 12,60 V", "vc")
    s.w(204, BUS, BBL, BUS)
    s.wn(227, BUS + 24, 21)
    s.term(BBL, BUS, "", None)
    s.txt(BBL + 12, BUS - 14, "X8.1 SZYNA+", "pin")

    # gałąź wzmacniacza — z bloku wejściowego, PRZED LVD, poza płytką
    # (prąd szczytowy ~8–10 A, inline; ZB §2.2, §8.1)
    s.w(45, BUS + 30, 45, 1044)
    y = s.fuse_v(45, 1044, "F14", "ATO 20 A")
    s.w(45, y, 45, 1116)
    s.box(20, 1116, 90, 44, "blkr")
    s.txt(65, 1134, "KA 30 A", "rc")
    s.txt(65, 1152, "cewka ← X14", "vc")
    s.w(45, 1160, 45, 1186)
    s.box(20, 1186, 150, 58, "blkm")
    s.txt(95, 1206, "WZMACNIACZ", "mname")
    s.txt(95, 1222, "TDA7850 → ISO B", "vc")
    s.txt(95, 1238, "4–6 mm², krótko", "vc")
    s.txt(20, 1266, "poza płytką, przed LVD", "v")
    s.txt(20, 1282, "(ZB §2.2, §8.1)", "v")

    # szyna na płytce + sześć odgałęzień
    DVX = 1210                    # pion dzielnika R5/R6
    s.path([(BBL, BUS), (1080, BUS)], "wp")
    drops = [
        (330, "F8", "10 A", "X9", 23, "M4 · STEP-UP 20 V",
         "1200 W, nast. 20,0 V", "→ M910q, 0,5–1 m"),
        (480, "F9", "2 A", "X10", 27, "M5 · LM2596 5 V",
         "podświetlenie", "→ panel PWM+ / GND"),
        (630, "F10", "3 A", "X11", 28, "M6 · MP1584 5 V",
         "logika, Arduino", "→ Nano 5V / GND"),
        (780, "F11", "5 A", "X12", 29, "AUX 12 V",
         "moduł przekaźników", "hub USB"),
        (930, "F13", "2 A", "X13", 30, "WSTRZYK. 5 V",
         "VBUS telefonu", "(opcja, ZB §14.6)"),
        (1080, "F15", "1 A", "X14", "30a", "CEWKA KA",
         "przez moduł 5 V", "na USB M910q"),
    ]
    for dx, fr, fv, xr, wnum, mn, ms, ml in drops:
        s.dot(dx, BUS)
        yy = s.fuse_v(dx, BUS, fr, fv)
        s.path([(dx, yy), (dx, 1252)])
        s.wn(dx, 1200, wnum)
        s.term(dx, 1252, "", None)
        s.txt(dx + 12, 1248, xr, "pin")
        s.path([(dx, 1262), (dx, 1322)])
        s.box(dx - 70, 1322, 140, 62, "blkm")
        s.txt(dx, 1344, mn, "mname")
        s.txt(dx, 1362, ms, "vc")
        if ml:
            s.txt(dx, 1378, ml, "vc")

    # dzielnik pomiaru napięcia banku — z osobnego przewodu 18 (bez prądu),
    # nie z lokalnej szyny: LVD i szyna widzą bank minus spadek na parze
    # 10 mm² (do ~0,3 V przy 20 A, ZB §8a.1)
    SNY = 1040
    s.term(BBR, SNY, "", None)
    s.txt(BBR + 14, SNY - 10, "J1.1 SENSE", "pin")
    s.path([(BBR, SNY), (1440, SNY)])
    s.txt(1450, SNY + 4, "← przewód 18 z bloku L+", "tb")
    s.txt(1450, SNY + 20, "(0,5 mm², 1 A przy banku)", "v")
    s.path([(DVX, SNY), (BBR, SNY)])
    s.dot(DVX, SNY)
    yy = s.res_v(DVX, SNY, "R5", "100 kΩ 1 %", side=-1)
    s.dot(DVX, yy + 12)
    sig = yy + 12
    s.path([(DVX, yy), (DVX, sig)])
    yy = s.res_v(DVX, sig + 6, "R6", "27 kΩ 1 %", side=-1)
    s.path([(DVX, sig), (DVX, sig + 6)])
    s.path([(DVX, yy), (DVX, GB)])
    s.path([(DVX, sig), (BBR, sig)])
    s.term(BBR, sig, "", None)
    s.txt(BBR + 14, sig - 10, "J1.2 V_BANK", "pin")
    s.path([(BBR, sig), (1440, sig)])
    s.txt(1450, sig + 4, "→ ADC sensor-huba", "tb")
    s.txt(1450, sig + 20, "(dzielnik: 15 V → 3,2 V)", "v")
    cx7 = DVX + 44
    yy2 = s.cap_v(cx7, sig, "C7", "100 nF")
    s.path([(DVX, sig), (cx7, sig)])
    s.dot(cx7, sig)
    s.path([(cx7, yy2), (cx7, GB)])

    # masa płytki B — pas górny i prawy (nie dolny pas jak na płytce A);
    # opis między pionami F8 i F9
    s.path([(BBL, GB), (BBR, GB)], "wg")
    s.txt(405, GB + 16, "MASA PŁYTKI B", "gl")
    s.term(BBL, GB, "", None)
    s.txt(BBL + 14, GB + 26, "X8.2 GND", "pin")
    s.w(BBL, GB, 200, GB, "wg")
    s.star_gnd(200, GB, "gwiazda przodu")
    s.term(BBR, GB, "", None)
    s.txt(BBR - 14, GB + 26, "J1.3 GND", "pine")

    # ------------------------------------------------------------------
    s.sect(40, 1470, "C", "ZACISKI — CO POD CO")

    rows_a = [
        ("PŁYTKA A", ""),
        ("X1.1 / X1.2", "„+” z F1 20 A (przewód 2, 6 mm²) · masa (opcjonalna)"),
        ("X2.1 / X2.2", "K1:87 → IN+ XY-SK120 #1 / #2 (przewody 6 i 6a, 2,5 mm²)"),
        ("poza płytką", "XY-SK120 → XH-M603 → FC1/FC2 7,5 A → złączenie → F12 MIDI 30 A → L+"),
        ("X6.1 / X6.2", "zapłon albo D+ przez FK 1 A (przewód 4) · przelot tylko przy zapłonie"),
        ("GND M4", "oczko 6 mm² → punkt masy przy banku"),
    ]
    rows_b = [
        ("PŁYTKA B (pod deską)", ""),
        ("X8.1 / X8.2", "XH-M609 VOUT+ (przewód 21, 4 mm²) · masa → gwiazda przodu (22)"),
        ("X9", "step-up 20 V IN+ (za F8 10 A, przewód 23, 4 mm²)"),
        ("X10 / X11", "LM2596 IN+ (F9 2 A, 27) · MP1584 IN+ (F10 3 A, 28)"),
        ("X12", "AUX 12 V (F11 5 A, 29) — moduł przekaźników, hub"),
        ("X13 / X14", "wstrzykiwacz 5 V (F13 2 A, 30) · cewka KA (F15 1 A, 30a)"),
        ("J1.1–J1.3", "pomiar z banku (18) · V_BANK → ADC · GND sygnałowa"),
    ]
    y0 = 1500
    for i, (a, b) in enumerate(rows_a):
        s.txt(60, y0 + i * 24, a, "tb" if b else "nh")
        s.txt(240, y0 + i * 24, b, "nt")
    for i, (a, b) in enumerate(rows_b):
        s.txt(880, y0 + i * 24, a, "tb" if b else "nh")
        s.txt(1040, y0 + i * 24, b, "nt")

    s.box(40, 1720, 1580, 392, "note")
    notes = [
        ("Dwie XY-SK120 równolegle, każda z własnym XH-M603 (ZB §5.2–§5.4, §6.3).",
         "Każda ładowarka: CV 14,40 V, CC 5,0 A — razem ok. 10 A, netto do banku ok. 5 A przy obciążeniu 4–6 A; "
         "jedna sztuka ledwo pokryłaby same odbiorniki. XH-M603 pracuje W TORZE (DC-IN+ → OUT+): przekaźnik ma "
         "wewnątrz, a napięcie mierzy po stronie OUT, więc nie nadaje się na pilota osobnego przekaźnika mocy "
         "(oscylacja). Płytka modułu realnie ok. 8 A (oszacowanie, nie karta) — stąd jeden moduł na ładowarkę, "
         "każdy niesie 5 A. FC1/FC2 7,5 A przy OUT+ chronią płytki od strony banku. Progi: 15,30 / 14,00 V."),
        ("Bez izolacji galwanicznej — jedna masa, bez diody blokującej.",
         "XY-SK120 ma wspólną masę wejścia i wyjścia. Płytka A ma jedno pole masy; masy ładowarek i XH-M603 idą "
         "prosto do punktu masy przy banku. Dawnej diody MBR2545CT nie ma: buck-boost nie potrzebuje wejścia wyższego "
         "od CV, a bank od instalacji auta na postoju odcina rozwarty K1. Czy XH-M603 bez zasilania rozwiera "
         "przekaźnik i nie bierze prądu z banku — to przyjęcie do sprawdzenia testem ZB §6.4 pkt 6."),
        ("Prąd przez płytkę A i budowa etapami.",
         "Dwie ładowarki biorą z instalacji 11,9–13,0 A (ZB §5.4): stąd F1 20 A i ścieżki AKU/CHGIN wzmocnione "
         "drutem 2,5 mm². Płytka B i bank pracują bez płytki A (ładowanie pominięte); ładowarek bez XH-M603 "
         "nie podłączaj do banku w aucie — to jedyna warstwa nadnapięciowa."),
        ("Czego celowo NIE ma na płytkach.",
         "XH-M603, FC1/FC2, ładowarek, F7 MIDI 40 A i F12 (inline przy banku, ZB §8.1), gałęzi F14 ATO 20 A → KA "
         "(~10 A szczytowo, inline pod deską, przed LVD), drugiego TVS, kondensatora na szynie, kompensacji temperatury."),
        ("Masy i pomiar.", "A: śruba M4 → punkt masy przy banku. B: X8.2 → gwiazda przodu, połączona z bankiem tylko "
         "czarnym 10 mm² (ZB §8.3); otwory na słupkach nylonowych. J1.1 = przewód 18 z bloku L+ — bez spadku "
         "na czerwonym 10 mm²; spadek na czarnym powrocie (≤ ~0,15 V przy 20 A) zostaje, dokładnie w S3 (ZB §8a.2)."),
    ]
    yn = 1748
    for h, t in notes:
        s.txt(60, yn, h, "nh")
        # zawijanie ręczne co ~150 znaków
        words = t.split()
        line, lines = "", []
        for wd in words:
            if len(line) + len(wd) > 148:
                lines.append(line)
                line = wd
            else:
                line = (line + " " + wd).strip()
        lines.append(line)
        for ln in lines:
            yn += 18
            s.txt(78, yn, ln, "nt")
        yn += 30
    # notatki muszą się zmieścić w ramce (1720 + 392) — przy dopisywaniu
    # skróć tekst albo powiększ arkusz, zamiast pozwolić im wyjść na stopkę
    if yn - 30 > 2104:
        raise SystemExit(f"notatki wychodzą poza ramkę (y = {yn - 30})")

    s.txt(40, 2140, "Nastawy: M1a/M1b CV 14,40 V / CC 5,0 A · M2a/M2b 15,30 / 14,00 V · "
                    "M3 (XH-M609) 11,00 / 12,60 V · step-up 20,0 V, próg wejścia 10,5 V (ZB §3, §3.4).", "nh")
    s.txt(40, 2164, "Montaż i trawienie: docs/PCB_ZASILANIE.md · mozaika: pcb_power_etch.svg · "
                    "rozmieszczenie: pcb_power_layout.svg", "nt")
    s.save(out_path)


# ======================================================================
#  MODEL PŁYTKI (mm) — pady, ścieżki, pola, sitodruk
# ======================================================================
#
# Wszystkie współrzędne w mm, widok OD STRONY ELEMENTÓW (top view),
# oś +Y w dół. Miedź jest na spodzie (płytka jednostronna).
# Druk mozaiki 1:1 w tej samej orientacji = strona z tonerem do miedzi
# (termotransfer i fotorezyst — patrz uwagi na arkuszu).
#
# Footprinty wg zweryfikowanych źródeł (datasheet Songle SLA + biblioteka
# KiCad Relay_THT dla T90/L90; KiCad Fuse.pretty dla oprawki ATO):
#   T90/SLA:  COM-A (0,0) · cewka (2.54,±5.1) · COM-B (15.2,−8.9)
#             NO (17.74,+8.9) · NC (25.34,+8.9); styki Φ2,0, cewka Φ1,1
#   ATO 2pin: otwory Φ2,0 w rozstawie 9,2 mm + czop Φ2,4 w (±1.2, 4.6)

class Pcb:
    def __init__(self, name, w, h):
        self.name, self.w, self.h = name, w, h
        self.pads = []      # (x, y, kind, a, b, drill, net, label)
        self.traces = []    # (net, width, [pts])
        self.pours = []     # (net, x, y, w, h)
        self.holes = []     # (x, y, drill, ring)  — otwory odizolowane
        self.silk = []      # ('rect'|'circle'|'line'|'text', ...)
        self.ctext = []     # napisy w miedzi: (x, y, s, h)

    def pad(self, x, y, kind, a, b, drill, net, label=""):
        self.pads.append((x, y, kind, a, b, drill, net, label))

    def trace(self, net, width, pts):
        self.traces.append((net, width, pts))

    def pour(self, net, x, y, w, h):
        self.pours.append((net, x, y, w, h))

    def hole(self, x, y, drill, ring=7.0):
        self.holes.append((x, y, drill, ring))

    # ---------------- kontrola spójności ----------------
    def _pt_on_seg(self, px, py, ax, ay, bx, by, tol):
        vx, vy = bx - ax, by - ay
        ln2 = vx * vx + vy * vy
        if ln2 == 0:
            return abs(px - ax) <= tol and abs(py - ay) <= tol
        t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / ln2))
        dx, dy = px - (ax + t * vx), py - (ay + t * vy)
        return (dx * dx + dy * dy) ** 0.5 <= tol

    def _seg_dist(self, a, b, c, d):
        def pd(p, a, b):
            vx, vy = b[0] - a[0], b[1] - a[1]
            ln2 = vx * vx + vy * vy
            if ln2 == 0:
                return ((p[0] - a[0]) ** 2 + (p[1] - a[1]) ** 2) ** 0.5
            t = max(0.0, min(1.0, ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / ln2))
            return ((p[0] - a[0] - t * vx) ** 2 + (p[1] - a[1] - t * vy) ** 2) ** 0.5
        return min(pd(a, c, d), pd(b, c, d), pd(c, a, b), pd(d, a, b))

    def check(self):
        errs = []
        # 1) każdy pad z siecią leży na ścieżce/polu swojej sieci
        for (x, y, kind, a, b, drill, net, lab) in self.pads:
            if net is None:
                continue
            ok = False
            for (tn, tw, pts) in self.traces:
                if tn != net:
                    continue
                for i in range(len(pts) - 1):
                    if self._pt_on_seg(x, y, *pts[i], *pts[i + 1], tol=0.05):
                        ok = True
            for (pn, px, py, pw, ph) in self.pours:
                if pn == net and px - 0.1 <= x <= px + pw + 0.1 \
                        and py - 0.1 <= y <= py + ph + 0.1:
                    ok = True
            if not ok:
                errs.append(f"{self.name}: pad {lab or net} ({x},{y}) "
                            f"wisi poza ścieżką sieci {net}")
        # 2) ścieżki jednej sieci tworzą jedną spójną całość (z polami)
        for net in {t[0] for t in self.traces}:
            items = [t for t in self.traces if t[0] == net]
            pr = [p for p in self.pours if p[0] == net]
            n = len(items) + len(pr)
            parent = list(range(n))

            def find(i):
                while parent[i] != i:
                    parent[i] = parent[parent[i]]
                    i = parent[i]
                return i

            for i in range(n):
                for j in range(i + 1, n):
                    touch = False
                    if i < len(items) and j < len(items):
                        for p in items[i][2]:
                            for k in range(len(items[j][2]) - 1):
                                if self._pt_on_seg(p[0], p[1], *items[j][2][k],
                                                   *items[j][2][k + 1], tol=0.05):
                                    touch = True
                        for p in items[j][2]:
                            for k in range(len(items[i][2]) - 1):
                                if self._pt_on_seg(p[0], p[1], *items[i][2][k],
                                                   *items[i][2][k + 1], tol=0.05):
                                    touch = True
                    elif i >= len(items) and j >= len(items):
                        _, x1, y1, w1, h1 = pr[i - len(items)]
                        _, x2, y2, w2, h2 = pr[j - len(items)]
                        if not (x1 > x2 + w2 + 0.1 or x2 > x1 + w1 + 0.1 or
                                y1 > y2 + h2 + 0.1 or y2 > y1 + h1 + 0.1):
                            touch = True
                    else:
                        tr = items[i] if i < len(items) else items[j]
                        po = pr[(j if j >= len(items) else i) - len(items)]
                        _, px, py, pw, ph = po
                        for p in tr[2]:
                            if px - 0.1 <= p[0] <= px + pw + 0.1 \
                                    and py - 0.1 <= p[1] <= py + ph + 0.1:
                                touch = True
                    if touch:
                        parent[find(i)] = find(j)
            roots = {find(i) for i in range(n)}
            if len(roots) > 1:
                errs.append(f"{self.name}: sieć {net} rozspójniona "
                            f"({len(roots)} wysp)")
        # 3) prześwit ścieżka ↔ pad innej sieci
        for (tn, tw, pts) in self.traces:
            for (x, y, kind, a, b, drill, net, lab) in self.pads:
                if net == tn:
                    continue
                r = max(a, b) / 2
                for i in range(len(pts) - 1):
                    d = self._seg_dist(pts[i], pts[i + 1], (x, y), (x, y))
                    if d < tw / 2 + r + 0.65:
                        errs.append(f"{self.name}: prześwit {tn}↔pad "
                                    f"{lab or net} ({x},{y}) = "
                                    f"{d - tw/2 - r:.2f} mm")
        # 4) prześwit ścieżka ↔ ścieżka innej sieci
        for i1, (n1, w1, p1) in enumerate(self.traces):
            for (n2, w2, p2) in self.traces[i1 + 1:]:
                if n1 == n2:
                    continue
                for i in range(len(p1) - 1):
                    for j in range(len(p2) - 1):
                        d = self._seg_dist(p1[i], p1[i + 1], p2[j], p2[j + 1])
                        if d < w1 / 2 + w2 / 2 + 0.65:
                            errs.append(f"{self.name}: prześwit {n1}↔{n2} "
                                        f"= {d - w1/2 - w2/2:.2f} mm")
        return errs


# ---------------------------------------------------------------------
def footprint_kf(p, x, y, n, pitch, vert, nets, labels, drill, pad_d, body_len=None):
    """Złączka śrubowa KF: n padów co pitch, pionowo (vert) lub poziomo."""
    L = body_len or (n * pitch + 0.2)
    for i in range(n):
        px, py = (x, y + i * pitch) if vert else (x + i * pitch, y)
        p.pad(px, py, "c", pad_d, pad_d, drill, nets[i], labels[i])
    if vert:
        p.silk.append(("rect", x - 4.8, y - (L - (n - 1) * pitch) / 2,
                       9.6, L, None))
    else:
        p.silk.append(("rect", x - (L - (n - 1) * pitch) / 2, y - 4.8,
                       L, 9.6, None))


def footprint_t90(p, ox, oy, nets):
    """Przekaźnik T90/SLA. Origin = pin COM-A. nets: dict com/no/coil1/coil2."""
    p.pad(ox, oy, "c", 4.0, 4.0, 2.0, None, "K1:COM-A (wolny)")
    p.pad(ox + 2.54, oy - 5.1, "c", 2.2, 2.2, 1.2, nets["coil1"], "K1:86")
    p.pad(ox + 2.54, oy + 5.1, "c", 2.2, 2.2, 1.2, nets["coil2"], "K1:85")
    p.pad(ox + 15.2, oy - 8.9, "c", 4.0, 4.0, 2.0, nets["com"], "K1:30 (COM)")
    p.pad(ox + 17.74, oy + 8.9, "c", 4.0, 4.0, 2.0, nets["no"], "K1:87 (NO)")
    p.pad(ox + 25.34, oy + 8.9, "c", 4.0, 4.0, 2.0, None, "K1:NC (wolny)")
    p.silk.append(("rect", ox - 3.96, oy - 13.2, 31.8, 27.4, "K1"))


def footprint_fuse_ato(p, x, y, net_top, net_bot, ref):
    """Oprawka ATO 2-pin pionowo: otwory Φ2 co 9,2 mm + czop Φ2,4."""
    p.pad(x, y, "o", 6.0, 4.0, 2.0, net_top, f"{ref}:1")
    p.pad(x, y + 9.2, "o", 6.0, 4.0, 2.0, net_bot, f"{ref}:2")
    p.hole(x + 1.2, y + 4.6, 2.4, 3.4)
    p.silk.append(("rect", x - 3.2, y - 3.0, 6.4, 15.2, ref))


# ---------------------------------------------------------------------
def build_board_a():
    """Płytka A: strona pojazdu toru ładowania z dwiema XY-SK120.

    Na płytce zostaje ochrona przepięciowa (D5, C1), przekaźnik ładowania K1
    i dwa zaciski wyjściowe — po jednym na wejście każdej ładowarki. Ładowarki,
    XH-M603, wkładki FC1/FC2 i F12 stoją przy banku jako moduły i oprawki
    inline: płyną przez nie prądy od strony banku (do ~2,2 kA zwarciowo przy
    F12), których ścieżka na laminacie nie ma prawa nieść. XY-SK120 nie ma
    izolacji, więc płytka ma jedną masę.
    """
    p = Pcb("PŁYTKA A — ŁADOWANIE (strona pojazdu)", 100, 75)

    # --- lewa kolumna zacisków
    footprint_kf(p, 9, 8, 2, 7.62, True, ["AKU", "GND"],
                 ["X1.1 +AKU", "X1.2 −"], 1.5, 4.4)
    footprint_kf(p, 9, 27, 2, 5.0, True, ["ACC", "ACC"],
                 ["X6.1 ZAPŁON / D+", "X6.2 przelot (zapłon)"], 1.3, 3.0)

    # --- prawa kolumna: wyłącznie wejście ładowarki
    footprint_kf(p, 90, 8, 2, 7.62, True, ["CHGIN", "CHGIN"],
                 ["X2.1 → XY-SK120 #1 IN+", "X2.2 → XY-SK120 #2 IN+"], 1.5, 4.4)

    # --- elementy
    # D5 = SMCJ20CA w obudowie SMC (DO-214AB) — SMD, lutowana od strony
    # miedzi na dwóch padach bez otworów. Osiowa 1.5KE33CA, dla której był
    # dawny footprint THT, ogranicza dopiero przy ok. 45 V, a XY-SK120
    # przyjmuje najwyżej 36 V (ZB §5.8). Rozstaw 7,0 mm i pady 3,4 × 2,6 mm
    # są przyjęciem z typowych land patternów SMC — porównaj z kartą
    # kupionej diody przed trawieniem.
    p.pad(16, 10.5, "o", 3.4, 2.6, 0, "AKU", "D5:1")
    p.pad(16, 17.5, "o", 3.4, 2.6, 0, "GND", "D5:2")
    p.silk.append(("rect", 13.0, 9.5, 6.0, 9.0, "D5"))
    p.pad(26, 8, "c", 2.4, 2.4, 1.0, "AKU", "C1:+")
    p.pad(26, 13, "c", 2.4, 2.4, 1.0, "GND", "C1:−")
    p.silk.append(("circle", 26, 10.5, 5.2, "C1"))
    footprint_t90(p, 40, 21, {"coil1": "ACC", "coil2": "GND",
                              "com": "AKU", "no": "CHGIN"})
    p.pad(30, 36, "c", 2.2, 2.2, 1.0, "ACC", "D6:k")
    p.pad(30, 46.16, "c", 2.2, 2.2, 1.0, "GND", "D6:a")
    p.silk.append(("rect", 27.9, 37.6, 4.2, 7.0, "D6"))

    # --- ścieżki
    p.trace("AKU", 6, [(9, 8), (50, 8)])
    p.trace("AKU", 3, [(16, 8), (16, 10.5)])
    p.trace("GND", 2.5, [(16, 17.5), (16, 20.7)])
    p.trace("AKU", 6, [(50, 8), (55.2, 8), (55.2, 12.1)])
    p.trace("GND", 3, [(9, 15.62), (11, 20.7), (26, 20.7)])
    p.trace("GND", 2.5, [(26, 13), (26, 20.7)])
    p.trace("GND", 3, [(9, 15.62), (4, 15.62), (4, 66.5)])
    p.trace("ACC", 2, [(9, 27), (9, 32)])
    p.trace("ACC", 2.5, [(9, 32), (34, 32), (34, 15.9), (42.54, 15.9)])
    p.trace("ACC", 2, [(30, 36), (30, 32)])
    p.trace("GND", 2, [(30, 46.16), (30, 66.5)])
    p.trace("GND", 2, [(42.54, 26.1), (42.54, 66.5)])
    # styk 87 przekaźnika wprost na oba zaciski wejść ładowarek — bez diody
    # (XY-SK120 to buck-boost). Cały tor 30 → 87 → X2 ma 6 mm. Prąd roboczy
    # to do 13 A (ZB §5.4: 11,9–13,0 A); miedź liczona z zapasem dla 13,6 A
    # (2 × 72 W / 0,88 / 12,0 V) — sama miedź 35 µm grzeje się wg IPC-2221
    # o ok. 27 °C (4 mm: ok. 53 °C) — i tak wzmacniasz ją drutem 2,5 mm².
    p.trace("CHGIN", 6, [(57.74, 29.9), (57.74, 21), (85, 21), (85, 10), (90, 8)])
    p.trace("CHGIN", 6, [(90, 8), (90, 15.62)])

    # --- pole masy + śruba M4 + otwory montażowe
    p.pour("GND", 3, 66, 94, 6)
    p.pour("GND", 46, 62, 16, 10)
    p.pad(54, 68.5, "c", 11, 11, 4.5, "GND", "GND M4 → PM banku")
    for hx, hy in ((4, 4), (96, 4), (4, 71), (96, 71)):
        p.hole(hx, hy, 3.2)
    p.ctext.append((57, 59.5, "BCM-A", 3.2))
    return p


def build_board_b():
    """Płytka B: dystrybucja szyny za LVD, w skrzynce pod deską (ZB §8a).

    Sześć odgałęzień z jednej szyny: F8 (step-up), F9 (LM2596), F10 (MP1584),
    F11 (AUX), F13 (wstrzykiwacz 5 V telefonu) i F15 (cewka KA przez moduł
    5 V z USB M910q). Dzielnik R5/R6 bierze napięcie z osobnego przewodu
    pomiarowego z banku (J1.1, bez prądu), nie z szyny — szyna widzi bank
    minus spadek na parze 10 mm². Gałąź wzmacniacza (F14 ATO 20 A + KA)
    zostaje poza płytką: prąd szczytowy ~10 A, inline przy bloku wejściowym.
    """
    p = Pcb("PŁYTKA B — DYSTRYBUCJA (pod deską)", 100, 60)

    footprint_kf(p, 9, 10, 2, 7.62, True, ["GND", "BUS"],
                 ["X8.2 GND → gwiazda przodu", "X8.1 SZYNA+ (za LVD)"], 1.5, 4.4)
    # sześć oprawek ATO co 12 mm, każda wprost pod szyną BUS
    fuses = (("F8", 16), ("F9", 28), ("F10", 40), ("F11", 52),
             ("F13", 64), ("F15", 76))
    for ref, x in fuses:
        footprint_fuse_ato(p, x, 27, "BUS", f"{ref}O", ref)
    # zaciski wyjściowe w dolnym rzędzie, pierwszy pad pod osią wkładki
    footprint_kf(p, 12.19, 52, 2, 7.62, False, ["F8O", "F8O"],
                 ["X9 → M4 IN+", ""], 1.5, 4.4)
    outs = (("F9O", 28, "X10 → M5 IN+"), ("F10O", 40, "X11 → M6 IN+"),
            ("F11O", 52, "X12 AUX 12 V"), ("F13O", 64, "X13 → telefon 5 V"),
            ("F15O", 76, "X14 → cewka KA"))
    for net, x, lab in outs:
        footprint_kf(p, x, 52, 2, 5.0, False, [net, net], [lab, ""], 1.3, 3.0)
    # J1 pionowo przy prawej krawędzi: wejście pomiaru, wyjście do ADC, masa
    footprint_kf(p, 95, 24, 3, 5.0, True, ["SENSE", "SIG", "GND"],
                 ["J1.1 SENSE ← bank (przew. 18)", "J1.2 V_BANK → ADC",
                  "J1.3 GND"], 1.3, 3.0)

    p.pad(86, 24, "c", 2.2, 2.2, 1.0, "SENSE", "R5:a")
    p.pad(86, 34.16, "c", 2.2, 2.2, 1.0, "SIG", "R5:b")
    p.silk.append(("rect", 84.4, 25.8, 3.2, 6.6, "R5"))
    p.pad(86, 36, "c", 2.2, 2.2, 1.0, "SIG", "R6:a")
    p.pad(86, 46.16, "c", 2.2, 2.2, 1.0, "GND", "R6:b")
    p.silk.append(("rect", 84.4, 37.8, 3.2, 6.6, "R6"))
    p.pad(91, 38, "c", 2.4, 2.4, 1.0, "SIG", "C7:1")
    p.pad(91, 46.16, "c", 2.4, 2.4, 1.0, "GND", "C7:2")
    p.silk.append(("rect", 89.4, 39.7, 3.2, 4.8, None))
    p.silk.append(("label", 93.0, 43.2, "C7"))

    # szyna 8 mm; odgałęzienia 6 mm do wkładek, za wkładkami 6 mm (F8)
    # albo 4 mm (pozostałe — do 5 A)
    p.trace("BUS", 8, [(9, 17.62), (76, 17.62)])
    for ref, x in fuses:
        p.trace("BUS", 6, [(x, 17.62), (x, 27)])
        p.trace(f"{ref}O", 6 if ref == "F8" else 4, [(x, 36.2), (x, 52)])
    p.trace("F8O", 6, [(12.19, 52), (19.81, 52)])
    for net, x, _ in outs:
        p.trace(net, 4, [(x, 52), (x + 5, 52)])
    # pomiar: J1.1 → R5 → SIG → R6 → GND, C7 na SIG, SIG → J1.2
    p.trace("SENSE", 1.5, [(95, 24), (86, 24)])
    p.trace("SIG", 1.5, [(86, 34.16), (86, 36)])
    p.trace("SIG", 1.5, [(86, 35), (91, 35), (91, 29), (95, 29)])
    p.trace("SIG", 1.5, [(91, 35), (91, 38)])
    # masa: pas górny od X8.2, pion między F15 a dzielnikiem, dół dzielnika
    # i J1.3
    p.trace("GND", 2, [(9, 10), (14, 5), (82, 5), (82, 46.16)])
    p.trace("GND", 2, [(82, 46.16), (95, 46.16), (95, 34)])

    for hx, hy in ((4, 4), (96, 4), (4, 56), (96, 55)):
        p.hole(hx, hy, 3.2)
    p.ctext.append((30, 11.6, "BCM-B", 3.0))
    return p


# ======================================================================
#  ARKUSZE 1:1 (mm)
# ======================================================================
MM_STYLE = '''<style>
 .bg{fill:#ffffff}
 .cu{fill:#111111;stroke:none}
 .cuw{stroke:#111111;fill:none;stroke-linecap:round;stroke-linejoin:round}
 .drl{fill:#ffffff;stroke:none}
 .brd{fill:none;stroke:#111111;stroke-width:0.35}
 .brdg{fill:none;stroke:#98a6b0;stroke-width:0.3}
 .cul{fill:#d8dde2;stroke:none}
 .culw{stroke:#d8dde2;fill:none;stroke-linecap:round;stroke-linejoin:round}
 .drll{fill:#ffffff;stroke:#7d8c99;stroke-width:0.18}
 .sk{fill:none;stroke:#16242e;stroke-width:0.3}
 .ttl{font-size:5px;font-weight:bold;fill:#0d1c26}
 .sub{font-size:2.6px;fill:#576875}
 .h{font-size:3.4px;font-weight:bold;fill:#0d1c26}
 .l{font-size:2.2px;fill:#33424e}
 .lb{font-size:2.4px;font-weight:bold;fill:#0d1c26}
 .r{font-size:2.4px;font-weight:bold;fill:#a8321a}
 .re{font-size:2.4px;font-weight:bold;fill:#a8321a;text-anchor:end}
 .w{font-size:2.2px;fill:#2b4a8a;font-weight:bold}
 .we{font-size:2.2px;fill:#2b4a8a;font-weight:bold;text-anchor:end}
 .n{font-size:2.4px;fill:#4a5a66}
 .nb{font-size:2.6px;font-weight:bold;fill:#0d1c26}
 .ldr{stroke:#7d8c99;stroke-width:0.2;fill:none}
</style>'''


class MmSheet:
    def __init__(self, w, h, title):
        self.o = []
        self.a(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" '
               f'height="{h}mm" viewBox="0 0 {w} {h}" '
               f'font-family="DejaVu Sans, Verdana, sans-serif">')
        self.a(f'<title>{title}</title>')
        self.a(MM_STYLE)
        self.a(f'<rect class="bg" x="0" y="0" width="{w}" height="{h}"/>')

    def a(self, s):
        self.o.append(s)

    def txt(self, x, y, s, c="l"):
        s = str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        self.a(f'<text class="{c}" x="{x}" y="{y}">{s}</text>')

    def save(self, path):
        self.a("</svg>")
        open(path, "w", encoding="utf-8").write("\n".join(self.o))

    def ruler(self, x, y, ln=50):
        self.a(f'<line x1="{x}" y1="{y}" x2="{x+ln}" y2="{y}" '
               f'stroke="#111" stroke-width="0.3"/>')
        for i in range(ln + 1):
            t = 3 if i % 10 == 0 else (2 if i % 5 == 0 else 1.2)
            self.a(f'<line x1="{x+i}" y1="{y}" x2="{x+i}" y2="{y+t}" '
                   f'stroke="#111" stroke-width="{0.3 if i % 10 == 0 else 0.15}"/>')
        for i in range(0, ln + 1, 10):
            # ~0,7 mm na znak: liczba wyśrodkowana na swojej kresce, także „0”
            self.txt(x + i - 0.7 * len(str(i)), y + 6, str(i), "l")
        self.txt(x + ln + 3, y + 3, "mm — po wydruku zmierz: 50 mm ±0,5", "lb")

    def copper(self, b, ox, oy, mirror=False, light=False):
        """Mozaika miedzi. mirror=True → widok od strony miedzi."""
        cu, cuw, drl = ("cul", "culw", "drll") if light else ("cu", "cuw", "drl")
        tr = (f'translate({ox+b.w},{oy}) scale(-1,1)' if mirror
              else f'translate({ox},{oy})')
        self.a(f'<g transform="{tr}">')
        for (net, px, py, pw, ph) in b.pours:
            self.a(f'<rect class="{cu}" x="{px}" y="{py}" width="{pw}" '
                   f'height="{ph}"/>')
        for (net, wd, pts) in b.traces:
            d = "M " + " L ".join(f"{x} {y}" for x, y in pts)
            self.a(f'<path class="{cuw}" stroke-width="{wd}" d="{d}"/>')
        for (x, y, kind, a, bb, drill, net, lab) in b.pads:
            if kind == "c":
                self.a(f'<circle class="{cu}" cx="{x}" cy="{y}" r="{a/2}"/>')
            else:
                self.a(f'<rect class="{cu}" x="{x-a/2}" y="{y-bb/2}" '
                       f'width="{a}" height="{bb}" rx="{min(a,bb)/2}"/>')
        # otwory montażowe: pierścień izolacyjny (biały) + obrys
        for (x, y, drill, ring) in b.holes:
            if ring:
                self.a(f'<circle class="{drl}" cx="{x}" cy="{y}" r="{ring/2}"/>')
        # napisy w miedzi — lustrzane w widoku od elementów, proste na miedzi
        for (x, y, s, hh) in b.ctext:
            self.a(f'<g transform="translate({x},{y}) scale(-1,1)">'
                   f'<text x="{-2*hh*len(s)*0.32}" y="0" font-size="{hh}" '
                   f'font-weight="bold" fill="{"#d8dde2" if light else "#111"}"'
                   f'>{s}</text></g>')
        # wiercenia
        for (x, y, kind, a, bb, drill, net, lab) in b.pads:
            self.a(f'<circle class="{drl}" cx="{x}" cy="{y}" r="{drill/2}"/>')
        for (x, y, drill, ring) in b.holes:
            self.a(f'<circle class="{drl}" cx="{x}" cy="{y}" r="{drill/2}"/>')
            if not light:
                # znacznik środka otworu montażowego: cienki okrąg + krzyżyk
                # w obrębie wiercenia (i tak wypada z wiertłem), żeby na
                # białym tle było widać, gdzie wiercić Φ3,2
                r = drill / 2
                self.a(f'<circle cx="{x}" cy="{y}" r="{r - 0.1:.2f}" fill="none" '
                       f'stroke="#000" stroke-width="0.2"/>')
                self.a(f'<path d="M {x - r:.2f} {y} H {x + r:.2f} M {x} {y - r:.2f} '
                       f'V {y + r:.2f}" stroke="#000" stroke-width="0.2"/>')
        self.a(f'<rect class="brd" x="0" y="0" width="{b.w}" height="{b.h}"/>')
        self.a('</g>')

    def assembly(self, b, ox, oy):
        """Widok montażowy: jasna miedź pod spodem + elementy + opisy."""
        self.copper(b, ox, oy, mirror=False, light=True)
        self.a(f'<g transform="translate({ox},{oy})">')
        for item in b.silk:
            if item[0] == "rect":
                _, x, y, w, h, ref = item
                self.a(f'<rect class="sk" x="{x}" y="{y}" width="{w}" '
                       f'height="{h}" rx="0.8"/>')
                if ref:
                    self.txt(x + 0.8, y - 0.7, ref, "r")
            elif item[0] == "label":
                _, x, y, ref = item
                self.txt(x, y, ref, "r")
            elif item[0] == "circle":
                _, x, y, d, ref = item
                self.a(f'<circle class="sk" cx="{x}" cy="{y}" r="{d/2}"/>')
                if ref:
                    self.txt(x + d / 2 + 0.5, y + 0.8, ref, "r")
        self.a('</g>')
    # opisy zacisków dodaje się osobno na arkuszu (callouty)


def build_pcb_sheets(layout_path, etch_path):
    A, B = build_board_a(), build_board_b()
    errs = A.check() + B.check()
    if errs:
        raise SystemExit("BŁĘDY PROJEKTU PCB:\n" + "\n".join(errs))

    # ---------------- arkusz montażowy ----------------
    s = MmSheet(210, 297, "PCB zasilania — rozmieszczenie elementów 1:1")
    s.txt(12, 12, "PCB ZASILANIA — ROZMIESZCZENIE 1:1 (od strony elementów)", "ttl")
    s.txt(12, 17, "Miedź (szara) jest na spodzie. Opisy X• zgodne ze schematem "
                  "pcb_power_schematic.svg i §2 SCHEMATY_POLACZEN.md.", "sub")

    ax, ay = 42, 26
    s.txt(ax, ay - 2.5, "PŁYTKA A — ŁADOWANIE (bagażnik) · 100 × 75 mm · laminat jednostronny", "h")
    s.assembly(A, ax, ay)
    for (x, y, kind, a, bb, drill, net, lab) in A.pads:
        if not lab or ":" in lab and not lab.startswith(("X", "GND M4")):
            continue
        if x < 50:
            s.a(f'<line class="ldr" x1="{ax+x-a/2-0.4}" y1="{ay+y}" '
                f'x2="{ax-2.5}" y2="{ay+y}"/>')
            s.txt(ax - 3, ay + y + 0.8, lab, "we")
        elif x > 50:
            s.a(f'<line class="ldr" x1="{ax+x+a/2+0.4}" y1="{ay+y}" '
                f'x2="{ax+A.w+2.5}" y2="{ay+y}"/>')
            s.txt(ax + A.w + 3, ay + y + 0.8, lab, "w")
    s.txt(ax, ay + A.h + 4.5, "Ładowarki, XH-M603, FC1/FC2 i F12 stoją przy banku (moduły, oprawki inline). "
                              "D5 (SMC) lutuj od strony miedzi.", "n")
    s.txt(ax, ay + A.h + 8, "K1: T90/SLA-12VDC-SL-A — pady COM-A i NC wiercone, zostają wolne "
                            "(warianty 4/5/6-pin). C1: 470 µF, raster 5,0 mm.", "n")
    s.txt(ax, ay + A.h + 11.5, "GND M4: śruba M4 z oczkiem 6 mm² do punktu masy przy banku. Otwory "
                               "montażowe Φ3,2 odizolowane — słupki nylonowe.", "n")

    bx, by = 42, 130
    s.txt(bx, by - 2.5, "PŁYTKA B — DYSTRYBUCJA (pod deską, za LVD) · 100 × 60 mm · jednostronna", "h")
    s.assembly(B, bx, by)
    for (x, y, kind, a, bb, drill, net, lab) in B.pads:
        if not lab.startswith(("X", "J1")):
            continue
        if y > 44:
            s.a(f'<line class="ldr" x1="{bx+x}" y1="{by+y+bb/2+0.4}" '
                f'x2="{bx+x}" y2="{by+B.h+2.5}"/>')
            s.a(f'<g transform="translate({bx+x-0.8},{by+B.h+4}) rotate(45)">'
                f'<text class="w" x="0" y="0">{lab}</text></g>')
        elif x > 50:
            s.a(f'<line class="ldr" x1="{bx+x+a/2+0.4}" y1="{by+y}" '
                f'x2="{bx+B.w+2.5}" y2="{by+y}"/>')
            s.txt(bx + B.w + 3, by + y + 0.8, lab, "w")
        else:
            s.a(f'<line class="ldr" x1="{bx+x-a/2-0.4}" y1="{by+y}" '
                f'x2="{bx-2.5}" y2="{by+y}"/>')
            s.txt(bx - 3, by + y + 0.8, lab, "we")
    s.txt(bx, by + B.h + 25, "F8 10 A (step-up 20 V) · F9 2 A · F10 3 A · F11 5 A · F13 2 A (telefon) · "
                             "F15 1 A (cewka KA). Oprawki ATO 2-pin: Φ2,0 co 9,2 mm", "n")
    s.txt(bx, by + B.h + 28.5, "+ czop Φ2,4, albo wkładka wlutowana wprost (pady rozwierć w slot 6×2 mm). "
                               "F14 ATO 20 A + KA — poza płytką (inline).", "n")
    s.txt(bx, by + B.h + 32, "J1.1 = przewód pomiarowy z banku (bez prądu) → R5/R6 100/27 kΩ 1 % → "
                             "J1.2 V_BANK do ADC sensor-huba (ZB §13.4).", "n")

    s.txt(12, 232, "ELEMENTY LUTOWANE W PŁYTKI (moduły M1–M6 podłączasz do zacisków — nie wlutowujesz):", "h")
    bom = [
        "PŁYTKA A:  K1 = SLA-12VDC-SL-A (T90 30 A) · D5 = SMCJ20CA (SMC, od strony miedzi) · D6 = 1N4007 · "
        "C1 = 470 µF/35 V low-ESR",
        "           X1/X2 = KF7.62-2P · X6 = KF301-2P · śruba M4 + oczko · bez diody blokującej (XY-SK120)",
        "PŁYTKA B:  6 × oprawka ATO PCB (albo klipsy) · R5 = 100 kΩ 1 % · R6 = 27 kΩ 1 % · C7 = 100 nF · "
        "X8/X9 = KF7.62-2P · X10–X14 = KF301-2P · J1 = KF301-3P",
        "Ścieżki mocy (AKU, CHGIN: do 13 A; BUS, F8) pocynuj grubo i wzmocnij drutem 2,5 mm² "
        "wzdłuż ścieżki. Sieci: patrz pcb_power_etch.svg.",
    ]
    for i, t in enumerate(bom):
        s.txt(12, 237 + i * 3.6, t, "n")
    s.ruler(12, 258)
    s.txt(12, 272, "Wygenerowano: schematics/gen_pcb_power.py · opis projektu: docs/PCB_ZASILANIE.md", "sub")
    s.save(layout_path)

    # ---------------- arkusz do trawienia ----------------
    e = MmSheet(210, 297, "PCB zasilania — mozaika miedzi 1:1 do trawienia")
    e.txt(12, 12, "MOZAIKA MIEDZI 1:1 — DRUK BEZ SKALOWANIA (100 %)", "ttl")
    e.txt(12, 17, "Orientacja: widok od strony elementów. Termotransfer: drukuj tak jak jest, "
                  "toner do miedzi. Fotorezyst: folia tonerem do płytki.", "sub")
    e.txt(12, 21, "Kontrola po wytrawieniu: napisy „BCM-A” i „BCM-B” mają się czytać "
                  "poprawnie, patrząc NA MIEDŹ.", "sub")

    ax, ay = 16, 30
    e.txt(ax, ay - 2.5, "PŁYTKA A · 100 × 75 mm", "h")
    e.copper(A, ax, ay)
    bx, by = 16, 115
    e.txt(bx, by - 2.5, "PŁYTKA B · 100 × 60 mm", "h")
    e.copper(B, bx, by)

    cx = 128
    e.txt(cx, 27.5, "KONTROLA — od strony miedzi (55 %)", "h")
    e.a(f'<g transform="translate({cx},30) scale(0.55)">')
    e.copper(A, 0, 0, mirror=True, light=True)
    e.copper(B, 0, 82, mirror=True, light=True)
    e.a('</g>')

    e.txt(cx, 116, "WIERCENIE", "h")
    drills = [
        ("Φ 1,0", "R5, R6, C7, C1, D6"),
        ("Φ 1,2", "cewka K1"),
        ("Φ 1,3", "KF301 (X6, X10–X14, J1)"),
        ("SMD", "D5 (SMC) — bez wiercenia, od strony miedzi"),
        ("Φ 1,5", "KF7.62 (X1, X2, X8, X9)"),
        ("Φ 2,0", "styki K1 (COM/NO/NC), pady bezpieczników"),
        ("Φ 2,4", "czopy oprawek ATO (bez miedzi)"),
        ("Φ 3,2", "otwory montażowe (odizolowane)"),
        ("Φ 4,5", "śruba masy M4 (płytka A)"),
    ]
    for i, (d, t) in enumerate(drills):
        e.txt(cx, 121 + i * 3.6, d, "lb")
        e.txt(cx + 12, 121 + i * 3.6, t, "n")

    e.ruler(16, 186)
    e.txt(12, 200, "PROCES (termotransfer):", "h")
    steps = [
        "1. Wydruk laserowy 1:1 na papierze kredowym, tryb najciemniejszy. Zmierz linijkę!",
        "2. Laminat przetrzyj acetonem, papierem ściernym 400 na mokro, znów acetonem.",
        "3. Żelazko ~180 °C przez 2–4 min przez kartkę, dociskaj równomiernie.",
        "4. Mocz w wodzie 10 min, zroluj papier palcem. Ubytki popraw markerem permanentnym.",
        "5. Traw w B327 (nadsiarczan sodu, ~45 °C) albo FeCl3. Poruszaj kuwetą.",
        "6. Toner zmyj acetonem. Przewierć otwory wg tabeli (najpierw 1,0, potem rozwiercaj).",
        "7. Ścieżki mocy pocynuj grubą warstwą i przylutuj wzdłuż drut 2,5 mm².",
        "8. Kontrola: omomierzem sąsiednie sieci (zwarcia) i ciągłość każdej ścieżki.",
    ]
    for i, t in enumerate(steps):
        e.txt(12, 205 + i * 3.8, t, "n")
    e.txt(12, 240, "Sieci na płytce A: AKU (X1→K1) · CHGIN (styk 87 → X2.1/X2.2 → 2 × XY-SK120 IN+) · "
                   "ACC (cewka K1) · GND (pole dolne).", "n")
    e.txt(12, 244, "Sieci na płytce B: BUS (X8→6 wkładek) · F8O–F15O (X9–X14) · SENSE (J1.1→R5) · "
                   "SIG (dzielnik→J1.2) · GND (pas górny + pion przy dzielniku).", "n")
    e.txt(12, 252, "Wygenerowano: schematics/gen_pcb_power.py — nie edytuj SVG ręcznie.", "sub")
    e.save(etch_path)


if __name__ == "__main__":
    build_schematic("schematics/pcb_power_schematic.svg")
    build_pcb_sheets("schematics/pcb_power_layout.svg",
                     "schematics/pcb_power_etch.svg")
    print("OK: pcb_power_schematic.svg, pcb_power_layout.svg, pcb_power_etch.svg")
