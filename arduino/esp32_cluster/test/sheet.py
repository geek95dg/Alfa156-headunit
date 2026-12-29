"""Składa klatki PPM z render_views w arkusze PNG: sheet.py <ppm> <wyjście>."""
import sys
from pathlib import Path

from PIL import Image

COLS, SCALE, GAP = 6, 2, 16

for code, theme in enumerate(("heritage", "modern", "autodelta")):
    files = sorted(Path(sys.argv[1]).glob(f"*_{code}.ppm"))
    w, h = 240 * SCALE + GAP, 320 * SCALE + GAP
    sheet = Image.new("RGB", (COLS * w + GAP, -(-len(files) // COLS) * h + GAP), (70, 70, 74))
    for i, path in enumerate(files):
        with Image.open(path) as img:
            big = img.resize((240 * SCALE, 320 * SCALE), Image.Resampling.NEAREST)
        sheet.paste(big, (GAP + i % COLS * w, GAP + i // COLS * h))
    out = Path(sys.argv[2]) / f"ekranik_{theme}.png"
    sheet.save(out)
    print(out)
