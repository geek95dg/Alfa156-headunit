#!/usr/bin/env python3
"""Build src/dashboard/web/pilot/icons.ttf: the few Material Symbols glyphs the
player / phone page uses, cut out of the dashboard's bundled font.

The page is also opened on a phone, so it gets a few kB instead of the 1 MB
font. After adding an icon to the page add its name to ICONS and run::

    pip install fonttools
    python tools/build_pilot_icons.py

tests/test_web_pilot.py fails when the page uses an icon missing here.
"""

from pathlib import Path

ICONS = (
    "add", "arrow_back", "arrow_downward", "arrow_forward", "arrow_upward", "backspace", "call",
    "chevron_right", "close", "delete", "expand_more", "folder", "keyboard_arrow_down",
    "keyboard_arrow_up", "library_music", "music_note", "open_in_full", "pause", "play_arrow",
    "play_pause", "repeat", "repeat_one", "shuffle", "skip_next", "skip_previous",
    "smart_display", "stop", "vertical_split", "volume_down", "volume_off", "volume_up",
)

WEB = Path(__file__).resolve().parents[1] / "src/dashboard/web"
SOURCE = WEB / "assets/fonts/material-symbols-latin.ttf"
TARGET = WEB / "pilot/icons.ttf"


def build() -> None:
    from fontTools import subset
    from fontTools.ttLib import TTFont

    font = TTFont(SOURCE)
    cmap = font.getBestCmap()
    # The icon of each name: follow the ligature from its first letter, so the
    # subset keeps these icons and not every name the same letters can spell.
    ligatures = {}
    for lookup in font["GSUB"].table.LookupList.Lookup:
        for sub in lookup.SubTable:
            sub = getattr(sub, "ExtSubTable", sub)
            for first, ligs in getattr(sub, "ligatures", {}).items():
                for lig in ligs:
                    ligatures[(first, *lig.Component)] = lig.LigGlyph
    wanted = {name: ligatures[tuple(cmap[ord(c)] for c in name)] for name in ICONS}
    keep = set(wanted.values())
    for lookup in font["GSUB"].table.LookupList.Lookup:
        for sub in lookup.SubTable:
            sub = getattr(sub, "ExtSubTable", sub)
            if hasattr(sub, "ligatures"):
                sub.ligatures = {f: kept for f, ligs in sub.ligatures.items()
                                 if (kept := [x for x in ligs if x.LigGlyph in keep])}
    options = subset.Options(layout_features=["*"], notdef_outline=True)
    cutter = subset.Subsetter(options)
    cutter.populate(text="".join(ICONS), glyphs=sorted(keep))
    cutter.subset(font)
    font.save(TARGET)
    print(f"{TARGET}: {TARGET.stat().st_size} B, {len(ICONS)} icons")


if __name__ == "__main__":
    build()
