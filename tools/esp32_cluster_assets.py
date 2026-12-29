#!/usr/bin/env python3
"""Generator grafik i krojów ekraniku 2" (``arduino/esp32_cluster``).

Tworzy dwa nagłówki C++, których nie edytuje się ręcznie:

  ``assets_fonts.h``  Public Sans w kilku wielkościach, wygładzany (16 stopni),
  ``assets_icons.h``  strzałki manewrów, kontrolki, symbole ostrzeżeń, auto.

Wszystko to maski krycia bez koloru: barwę (motyw, stan kontrolki) dokłada
firmware przy rysowaniu. Jedna maska to strumień bajtów, zapisany krótszym
z dwóch sposobów (pole ``rle``):

  rle=0   dwa piksele na bajt, starszy półbajt pierwszy,
  rle=1   ``(krycie << 4) | (długość - 1)`` — ciąg 1..16 pikseli.

Strzałki są te same, co na ekranie A1 (``screens/a1_nav.js``) i w makietach;
kontrolki i obrys auta pochodzą z ``mockups/esp32_1v8``. Symbole ostrzeżeń
to Material Symbols, ten sam krój, którego używa kiosk.

Użycie::

    pip install pillow
    python tools/esp32_cluster_assets.py          # nadpisuje oba nagłówki
    python tools/esp32_cluster_assets.py --check  # tylko sprawdza, czy aktualne
"""

import argparse
import math
import re
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont, features
except ImportError:                                           # pragma: no cover
    sys.exit("Brak zależności: pip install pillow")

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "arduino" / "esp32_cluster"
TEXT_FONT = REPO / "assets" / "fonts" / "PublicSans-Variable.ttf"
ICON_FONT = REPO / "src/dashboard/web/assets/fonts/material-symbols-latin.ttf"

SS = 8              # nadpróbkowanie przy rysowaniu ścieżek

# --- zestawy znaków --------------------------------------------------------
MINUS = "\u2212"            # prawdziwy minus, nie łącznik ani półpauza
DIGITS = "0123456789–—+., " + MINUS
POLISH = "ĄĆĘŁŃÓŚŹŻąćęłńóśźż"
# Tytuły i ulice bywają też czeskie, niemieckie, francuskie, hiszpańskie...
FOREIGN = "ÄÖÜßäöüÀÁÂÇÈÉÊÍÎÔÚàáâãåæçèéêëìíîïñòôõøùúûýČĎĚŇŘŠŤŮŽčďěľňřšťůžőűășț"
FULL = "".join(map(chr, range(0x20, 0x7F))) + POLISH + FOREIGN + "°·…–—’„”«»×" + MINUS

#: nazwa -> (wielkość px, grubość, znaki)
FONTS = {
    "F_HUGE": (96, 900, "0123456789— "),
    "F_XL": (64, 900, "0123456789— "),
    "F_BIG": (46, 900, DIGITS),
    "F_NUM": (29, 900, DIGITS + ":°hms"),
    "F_TITLE": (23, 800, FULL),
    "F_HEAD": (19, 800, FULL),
    "F_BODY": (15, 700, FULL),
    "F_SMALL": (12, 700, FULL),
    "F_LABEL": (11, 800, FULL),
}


# --- maski -----------------------------------------------------------------
def quantise(img):
    """Obraz L -> (wiersze 0..15, szerokość, wysokość)."""
    return [min(15, (v * 15 + 127) // 255) for v in img.tobytes()]


def pack(levels):
    """Krótszy z dwóch zapisów -> (rle, bajty)."""
    padded = levels + [0] * (len(levels) % 2)
    raw = bytes(padded[i] << 4 | padded[i + 1] for i in range(0, len(padded), 2))
    runs = bytearray()
    i = 0
    while i < len(levels):
        n = 1
        while n < 16 and i + n < len(levels) and levels[i + n] == levels[i]:
            n += 1
        runs.append(levels[i] << 4 | (n - 1))
        i += n
    return (1, bytes(runs)) if len(runs) < len(raw) else (0, raw)


class Blob:
    """Wspólny strumień bajtów wszystkich masek jednego nagłówka."""

    def __init__(self):
        self.data = bytearray()

    def add(self, levels):
        rle, body = pack(levels)
        offset = len(self.data)
        self.data += body
        return offset, rle

    def emit(self, name):
        body = bytes(self.data) + bytes(-len(self.data) % 4)
        words = [int.from_bytes(body[i:i + 4], "little") for i in range(0, len(body), 4)]
        lines = [",".join(f"0x{w:x}" for w in words[i:i + 12]) for i in range(0, len(words), 12)]
        # Słowa 32-bitowe, bo zapis jest o połowę krótszy; ESP32 i host są little-endian.
        return f"static const uint32_t {name}[{len(words)}] = {{\n" + ",\n".join(lines) + "\n};\n"


# --- kroje pisma -----------------------------------------------------------
def build_fonts():
    blob = Blob()
    glyph_rows, fonts = [], []
    for name, (size, weight, chars) in FONTS.items():
        font = ImageFont.truetype(str(TEXT_FONT), size, layout_engine=ImageFont.Layout.BASIC)
        font.set_variation_by_axes([weight])
        ascent, descent = font.getmetrics()
        first = len(glyph_rows)
        # Cyfry mają wspólną szerokość: licznik nie skacze na boki.
        digit = max(round(font.getlength(c)) for c in "0123456789")
        for ch in sorted(set(chars)):
            advance = round(font.getlength(ch))
            x0, y0, x1, y1 = font.getbbox(ch, anchor="ls")
            shift = 0
            if ch.isdigit():
                shift, advance = (digit - advance) // 2, digit
            w, h = max(0, x1 - x0), max(0, y1 - y0)
            offset = rle = 0
            if w and h and ch != " ":
                img = Image.new("L", (w, h))
                ImageDraw.Draw(img).text((-x0, -y0), ch, font=font, fill=255, anchor="ls")
                offset, rle = blob.add(quantise(img))
            else:
                w = h = 0
            glyph_rows.append(f"{{{offset},{ord(ch)},{x0 + shift},{y0},{w},{h},{advance},{rle}}}")
        cap = -font.getbbox("H" if "H" in chars else "0", anchor="ls")[1]
        fonts.append(f"static const Font {name} = {{GLYPHS + {first}, {len(glyph_rows) - first}, "
                     f"{ascent}, {descent}, {cap}}};")
    out = [HEADER.format(what="kroje: Public Sans (OFL, assets/fonts/OFL.txt)"),
           '#include "gfx_types.h"\n', blob.emit("FONT_DATA"),
           f"static const Glyph GLYPHS[{len(glyph_rows)}] = {{"]
    out += ["  " + ",".join(glyph_rows[i:i + 5]) + "," for i in range(0, len(glyph_rows), 5)]
    return "\n".join(out + ["};\n", *fonts, ""]), len(blob.data)


# --- ścieżki SVG -----------------------------------------------------------
TOKEN = re.compile(r"[MLHVCQAZmlhvcsqaz]|-?\d*\.?\d+")
ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "A": 7, "Z": 0}


def arc_points(p0, r, large, sweep, p1):
    """Łuk okręgu od p0 do p1 (nasze rysunki nie mają elips)."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    d = math.hypot(dx, dy)
    if d == 0:
        return [p1]
    r = max(r, d / 2)
    h = math.sqrt(max(0.0, r * r - d * d / 4))
    sign = -1 if large == sweep else 1
    cx = (p0[0] + p1[0]) / 2 - sign * h * dy / d
    cy = (p0[1] + p1[1]) / 2 + sign * h * dx / d
    a0 = math.atan2(p0[1] - cy, p0[0] - cx)
    a1 = math.atan2(p1[1] - cy, p1[0] - cx)
    if sweep and a1 < a0:
        a1 += 2 * math.pi
    if not sweep and a1 > a0:
        a1 -= 2 * math.pi
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / 32), cy + r * math.sin(a0 + (a1 - a0) * i / 32))
            for i in range(1, 33)]


def flatten(d):
    """Ścieżka SVG -> lista (punkty, czy zamknięta)."""
    tokens = TOKEN.findall(d)
    paths, points = [], []
    pos = start = ctrl = (0.0, 0.0)
    i, cmd = 0, ""
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
        kind = cmd.upper()
        args = [float(t) for t in tokens[i:i + ARGS[kind]]]
        i += ARGS[kind]
        rel = cmd.islower()

        def at(k):
            return (args[k] + pos[0], args[k + 1] + pos[1]) if rel else (args[k], args[k + 1])

        if kind == "Z":
            paths.append((points, True))
            points, pos = [], start
            continue
        if kind == "M":
            if points:
                paths.append((points, False))
            pos = start = ctrl = at(0)
            points = [pos]
            cmd = "l" if rel else "L"
            continue
        if not points:
            points = [pos]
        if kind == "H":
            new, curve = (args[0] + (pos[0] if rel else 0), pos[1]), None
        elif kind == "V":
            new, curve = (pos[0], args[0] + (pos[1] if rel else 0)), None
        elif kind == "L":
            new, curve = at(0), None
        elif kind == "C":
            curve, new = (pos, at(0), at(2), at(4)), at(4)
        elif kind == "S":
            mirror = (2 * pos[0] - ctrl[0], 2 * pos[1] - ctrl[1])
            curve, new = (pos, mirror, at(0), at(2)), at(2)
        elif kind == "Q":
            q, new = at(0), at(2)
            curve = (pos, tuple(p + (c - p) * 2 / 3 for p, c in zip(pos, q)),
                     tuple(p + (c - p) * 2 / 3 for p, c in zip(new, q)), new)
        else:
            new, curve = at(5), None
            points += arc_points(pos, args[0], args[3] != 0, args[4] != 0, new)
        if curve:
            for k in range(1, 25):
                t = k / 24
                b = ((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3)
                points.append((sum(w * p[0] for w, p in zip(b, curve)),
                               sum(w * p[1] for w, p in zip(b, curve))))
        elif kind != "A":
            points.append(new)
        ctrl = curve[2] if curve else new
        pos = new
    if points:
        paths.append((points, False))
    return paths


class Pen:
    """Rysuje kształty w układzie SVG na masce w × h pikseli."""

    def __init__(self, w, h, scale, origin=(0.0, 0.0)):
        self.size = (w, h)
        self.k = scale * SS
        self.origin = origin
        self.img = Image.new("L", (w * SS, h * SS))
        self.draw = ImageDraw.Draw(self.img)

    def _map(self, points):
        return [((x - self.origin[0]) * self.k, (y - self.origin[1]) * self.k) for x, y in points]

    def fill(self, d, ink=255):
        for points, _ in flatten(d):
            self.draw.polygon(self._map(points), fill=ink)

    def stroke(self, d, width):
        r = width * self.k / 2
        for points, closed in flatten(d):
            pts = self._map(points + points[:1] if closed else points)
            for a, b in zip(pts, pts[1:]):
                self.draw.line([a, b], fill=255, width=max(1, round(2 * r)))
            for x, y in pts:                       # zaokrąglone końce i złącza
                self.draw.ellipse([x - r, y - r, x + r, y + r], fill=255)

    def circle(self, cx, cy, r, width=None, ink=255):
        (x, y), = self._map([(cx, cy)])
        r *= self.k
        if width is None:
            self.draw.ellipse([x - r, y - r, x + r, y + r], fill=ink)
        else:
            half = width * self.k / 2
            self.draw.ellipse([x - r - half, y - r - half, x + r + half, y + r + half],
                              outline=ink, width=round(2 * half))

    def text(self, cx, baseline, size, weight, text):
        font = ImageFont.truetype(str(TEXT_FONT), round(size * self.k),
                                  layout_engine=ImageFont.Layout.BASIC)
        font.set_variation_by_axes([weight])
        (x, y), = self._map([(cx, baseline)])
        self.draw.text((x, y), text, font=font, fill=255, anchor="ms")

    def mask(self):
        return self.img.resize(self.size, Image.Resampling.BOX)


# --- strzałki manewrów (siatka 100 × 100) ----------------------------------
def _dir(deg):
    r = math.radians(deg)
    return math.sin(r), -math.cos(r)


def _bend(deg, x=50, y=54, arm=30.0, r=12.0):
    """Prosto w górę do (x, y), łuk i ramię pod kątem -> (ścieżka, koniec, kierunek)."""
    dx, dy = _dir(deg)
    end = (x + arm * dx, y + arm * dy)
    if deg == 0:
        return f"M{x} 94 L{end[0]} {end[1]}", end, (dx, dy)
    return (f"M{x} 94 L{x} {y + r} Q{x} {y} {x + r * dx:.2f} {y + r * dy:.2f} "
            f"L{end[0]:.2f} {end[1]:.2f}"), end, (dx, dy)


class Arrow:
    """Dwie maski: szara droga (dokąd NIE jedziemy) i kolorowa strzałka."""

    def __init__(self, size):
        self.road, self.main = (Pen(size, size, size / 100.0) for _ in range(2))

    def way(self, d):
        self.road.stroke(d, 10)

    def arrow(self, d, end, direction, size=15.0):
        self.main.stroke(d, 12)
        (dx, dy), (x, y) = direction, end
        side = size * 0.78
        head = (f"M{x + dx * size} {y + dy * size} L{x - dy * side - dx * 2} {y + dx * side - dy * 2} "
                f"L{x + dy * side - dx * 2} {y - dx * side - dy * 2} Z")
        self.main.fill(head)
        self.main.stroke(head, 3)


def draw_arrow(name, size):
    a = Arrow(size)

    def turn(deg, ghosts):
        x, y, arm = (50, 54, 30) if abs(deg) <= 120 else (50 - 12 * (1 if deg > 0 else -1), 40, 38)
        for g in ghosts:
            a.way(_bend(g, x, y)[0])
        a.arrow(*_bend(deg, x, y, arm))

    turns = {"straight": (0, (-90, 90)), "slight_right": (40, (0,)), "slight_left": (-40, (0,)),
             "right": (90, (0, -90)), "left": (-90, (0, 90)),
             "sharp_right": (140, (0,)), "sharp_left": (-140, (0,))}
    if name in turns:
        turn(*turns[name])
    elif name == "uturn":
        a.arrow("M62 94 L62 46 A14 14 0 0 0 34 46 L34 66", (34, 66), (0, 1))
    elif name == "uturn_right":
        a.arrow("M38 94 L38 46 A14 14 0 0 1 66 46 L66 66", (66, 66), (0, 1))
    elif name.startswith("fork_"):
        s = 1 if name.endswith("right") else -1
        a.way(_bend(-28 * s, 50, 60, 34)[0])
        a.arrow(*_bend(28 * s, 50, 60, 34))
    elif name.startswith("ramp_"):
        s = 1 if name.endswith("right") else -1
        x = 50 - 10 * s
        a.way(f"M{x} 96 L{x} 6")
        a.arrow(*_bend(42 * s, x, 58, 30))
    elif name == "merge":
        a.way("M40 96 L40 6")
        a.arrow("M72 94 C72 70 40 60 40 40 L40 26", (40, 26), (0, -1))
    elif name.startswith("rb_"):
        # Zjazdy 1–3 jak na zwykłym rondzie; rb_0 to sam pierścień, bo
        # kierunek dalszych zjazdów byłby zgadywaniem.
        cx, cy, r = 50, 46, 19
        a.road.circle(cx, cy, r, 10)
        deg = {"rb_1": 90, "rb_2": 0, "rb_3": -90}.get(name)
        if deg is None:
            a.arrow(f"M50 96 L50 {cy + r + 14}", (50, cy + r + 14), (0, -1))
        else:
            for e in (90, 0, -90):
                if e != deg:
                    dx, dy = _dir(e)
                    a.way(f"M{cx + r * dx} {cy + r * dy} L{cx + 41 * dx} {cy + 41 * dy}")
            dx, dy = _dir(deg)
            x, y = cx + (r + 10) * dx, cy + (r + 10) * dy
            large = 1 if 180 - deg > 180 else 0
            a.arrow(f"M50 96 L50 {cy + r} A{r} {r} 0 {large} 0 {cx + r * dx} {cy + r * dy} L{x} {y}",
                    (x, y), (dx, dy))
    elif name == "destination":
        a.way("M50 96 L50 70")
        a.main.fill("M50 74 C38 58 30 50 30 38 A20 20 0 0 1 70 38 C70 50 62 58 50 74Z")
        a.main.circle(50, 38, 7.5, ink=0)
    elif name == "ferry":
        a.main.fill("M22 58 H78 L70 74 H30 Z")
        a.main.stroke("M36 58 V42 H62 V58", 7)
        a.road.stroke("M16 86 q8 -6 17 0 q8 6 17 0 q8 -6 17 0 q8 6 17 0", 5)
    elif name == "neutral":
        a.main.fill("M50 14 L78 82 L50 68 L22 82 Z")
    else:
        raise ValueError(name)
    return a.road.mask(), a.main.mask()


ARROWS = ("straight", "slight_right", "slight_left", "right", "left", "sharp_right", "sharp_left",
          "uturn", "uturn_right", "fork_right", "fork_left", "ramp_right", "ramp_left", "merge",
          "rb_0", "rb_1", "rb_2", "rb_3", "destination", "ferry", "neutral")
ARROW_SIZE = 116


# --- kontrolki (siatka 24 × 24, mockups/esp32_1v8/_icons.py) ----------------
def draw_lamp(name, size):
    p = Pen(size, size, size / 24.0)
    if name in ("abs", "brake"):
        p.circle(12, 12, 7.2, 1.7)
        for d in ("M1.8 8.0a11 11 0 0 0 0 8", "M4.0 9.7a8.6 8.6 0 0 0 0 4.6",
                  "M22.2 8.0a11 11 0 0 1 0 8", "M20.0 9.7a8.6 8.6 0 0 1 0 4.6"):
            p.stroke(d, 1.7)
        if name == "abs":
            p.text(12, 14.7, 7.6, 800, "ABS")
        else:
            p.text(12, 15.6, 10.5, 900, "P")
    elif name == "airbag":
        p.circle(6.8, 6.4, 2.7)
        p.stroke("M4.2 19.2v-6.1c0-2.4 1.7-4 4.1-4h2.5", 1.8)
        p.stroke("M4.2 19.2h7.1", 1.8)
        p.circle(16.9, 13.1, 4.7, 1.8)
    elif name == "immo":
        p.circle(6.7, 12, 4.1, 1.8)
        p.circle(6.7, 12, 1.2)
        for d in ("M10.8 12h9.6", "M16.3 12v3.9", "M19.6 12v2.7"):
            p.stroke(d, 1.8)
    elif name == "cruise":
        p.stroke("M6.34 17.66A8 8 0 1 1 17.66 17.66", 1.7)
        p.stroke("M12 4v1.9", 1.6)
        p.stroke("M12 12l4.5-3.8", 1.9)
        p.circle(12, 12, 1.6)
    elif name == "engine":
        p.stroke("M4 9.5h2V8h3V6.5h5V8h2.5l2 2H21v6h-1.5l-2 2H9l-2-2H6v-2H4Z", 1.7)
        p.stroke("M2 11v4M11 6.5V5h-2M11 5h3", 1.7)
    return p.mask()


LAMPS = ("abs", "brake", "airbag", "immo", "cruise")

#: nasza nazwa -> nazwa w Material Symbols (None = rysunek z draw_lamp)
SYMBOLS = {"snow": "ac_unit", "rain": "rainy", "road": "car_crash", "wrench": "build",
           "break": "coffee", "fuel": "local_gas_station", "temp": "device_thermostat",
           "engine": None, "warn": "warning", "call": "call", "music": "music_note"}


def draw_symbol(name, size):
    if SYMBOLS[name] is None:
        return draw_lamp(name, size)
    font = ImageFont.truetype(str(ICON_FONT), size * SS, layout_engine=ImageFont.Layout.RAQM)
    if font.getlength(SYMBOLS[name]) > size * SS * 1.1:
        raise ValueError(f"w kroju nie ma symbolu {SYMBOLS[name]}")
    img = Image.new("L", (size * SS, size * SS))
    ImageDraw.Draw(img).text((0, size * SS), SYMBOLS[name], font=font, fill=255, anchor="ld")
    return img.resize((size, size), Image.Resampling.BOX)


# --- auto z góry (mockups/esp32_1v8/_gen_screens.py) ------------------------
CAR_SCALE = 1.72
CAR_ORIGIN = (-15.0, -8.0)
CAR_W, CAR_H = round(74 * CAR_SCALE), round(127 * CAR_SCALE)


def car_layers():
    sys.path.insert(0, str(REPO / "mockups" / "esp32_1v8"))
    import _gen_screens as g

    def pen():
        return Pen(CAR_W, CAR_H, CAR_SCALE, CAR_ORIGIN)

    body, lines, outline = pen(), pen(), pen()
    body.fill(g.BODY_PATH)
    for d in (g.BONNET, g.TRUNK, "M6.5 32h31l-3.5 12h-24Z", "M10 44h24v32h-24Z", "M10 76h24l3 12h-30Z"):
        lines.stroke(d, 1)
    for y in (44, 65.5, 86):
        lines.stroke(f"M1.2 {y} h9", 0.9)
        lines.stroke(f"M42.8 {y} h-9", 0.9)
    outline.stroke(g.BODY_PATH, 1.6)
    outline.fill("M1.6 44.5L-2.6 46.5L1.4 49.5Z")
    outline.fill("M42.4 44.5L46.6 46.5L42.6 49.5Z")
    out = {"car_body": body, "car_lines": lines, "car_outline": outline}
    # Kolejność paneli jak InputId w state.h: maska, FL, FR, RL, RR, bagażnik.
    for name, shapes in (("open_bonnet", (g.BONNET, g.BONNET_LID)), ("open_fl", (g.FLAPS["fl"],)),
                         ("open_fr", (g.FLAPS["fr"],)), ("open_rl", (g.FLAPS["rl"],)),
                         ("open_rr", (g.FLAPS["rr"],)), ("open_trunk", (g.TRUNK, g.TRUNK_LID))):
        out[name] = pen()
        for d in shapes:
            out[name].fill(d)
    return {name: p.mask() for name, p in out.items()}


def build_icons():
    blob = Blob()

    def mask(img):
        """Maska przycięta do rysunku -> inicjalizator ``Mask``."""
        box = img.point(lambda v: 255 if v >= 9 else 0).getbbox() or (0, 0, 1, 1)
        cut = img.crop(box)
        offset, rle = blob.add(quantise(cut))
        return f"{{{offset},{box[0]},{box[1]},{cut.width},{cut.height},{rle}}}"

    arrows = [f'    {{"{n}", {mask(road)}, {mask(main)}}},'
              for n in ARROWS for road, main in [draw_arrow(n, ARROW_SIZE)]]
    lamps = [f"    {mask(draw_lamp(n, 22))},  // {n}" for n in LAMPS]
    symbols = [f'    {{"al_{n}", {mask(draw_symbol(n, 28))}, {mask(draw_symbol(n, 48))}}},'
               for n in SYMBOLS]
    layers = car_layers()
    base = [f"static const Mask {n.upper()} = {mask(img)};" for n, img in layers.items()
            if n.startswith("car_")]
    panels = [f"    {mask(img)},  // {n}" for n, img in layers.items() if n.startswith("open_")]
    out = [HEADER.format(what="strzałki, kontrolki, ostrzeżenia, auto"), '#include "gfx_types.h"\n',
           blob.emit("ICON_DATA"),
           f"enum {{ ARROW_SIZE = {ARROW_SIZE}, CAR_W = {CAR_W}, CAR_H = {CAR_H} }};\n",
           f"static const ArrowArt ARROWS[{len(arrows)}] = {{   // droga, strzałka", *arrows, "};\n",
           f"static const Mask LAMPS[{len(lamps)}] = {{   // 22 px", *lamps, "};\n",
           f"static const SymbolArt SYMBOLS[{len(symbols)}] = {{   // 28 px, 48 px", *symbols, "};\n",
           *base, "", f"static const Mask CAR_OPEN[{len(panels)}] = {{", *panels, "};", ""]
    return "\n".join(out), len(blob.data)


HEADER = """// WYGENEROWANE przez tools/esp32_cluster_assets.py — nie edytuj ręcznie.
// Ekranik 2" (240x320), {what}.
#pragma once
"""


def main():
    parser = argparse.ArgumentParser(description="Grafiki i kroje dla arduino/esp32_cluster")
    parser.add_argument("--check", action="store_true", help="nic nie zapisuj, sprawdź aktualność")
    args = parser.parse_args()
    if not features.check("raqm"):
        sys.exit("Pillow bez biblioteki raqm: symbole ostrzeżeń nie dadzą się złożyć")
    stale = False
    for name, build in (("assets_fonts.h", build_fonts), ("assets_icons.h", build_icons)):
        text, size = build()
        path = OUT / name
        if args.check:
            same = path.exists() and path.read_text(encoding="utf-8") == text
            stale |= not same
            print(f"{name}: {'aktualny' if same else 'NIEAKTUALNY'}")
        else:
            path.write_text(text, encoding="utf-8")
            print(f"{name}: {size / 1024:.0f} KB danych, {len(text) / 1024:.0f} KB pliku")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
