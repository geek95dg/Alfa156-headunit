"""Inline the shared parts into each concept so every HTML is self-contained
(only the fonts/ folder next to it is referenced)."""
import pathlib
import re
import sys

T = pathlib.Path(__file__).parent
OUT = pathlib.Path(sys.argv[1])
for src in sorted((T / "src").glob("*.html")):
    html = src.read_text(encoding="utf-8")
    html = re.sub(r"/\*@include ([\w.]+)\*/|//@include ([\w.]+)",
                  lambda m: (T / "parts" / (m.group(1) or m.group(2))).read_text(encoding="utf-8"), html)
    (OUT / src.name).write_text(html, encoding="utf-8")
    print("built", OUT / src.name)
