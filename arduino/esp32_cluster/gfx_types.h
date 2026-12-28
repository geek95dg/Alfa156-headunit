// Typy danych graficznych ekraniku 2" (assets_fonts.h, assets_icons.h).
//
// Maska to samo krycie (0..15) bez koloru. Zapis bajtów opisuje
// tools/esp32_cluster_assets.py; dekoduje je MaskReader w gfx.h.
#pragma once

#include <stdint.h>

struct Glyph {
    uint32_t offset;     // bajt w FONT_DATA
    uint16_t cp;         // znak Unicode
    int8_t   xoff;       // od kursora do lewej krawędzi rysunku
    int8_t   yoff;       // od linii bazowej do górnej krawędzi (ujemne = w górę)
    uint8_t  w, h;
    uint8_t  advance;
    uint8_t  rle;
};

struct Font {
    const Glyph *glyphs;    // posortowane po cp
    uint16_t count;
    uint8_t  ascent, descent;
    uint8_t  cap;           // wysokość dużej litery albo cyfry
};

struct Mask {
    uint32_t offset;        // bajt w ICON_DATA
    uint8_t  x, y, w, h;    // położenie w polu rysunku (np. 116x116)
    uint8_t  rle;
};

struct ArrowArt  { const char *name; Mask road, arrow; };
struct SymbolArt { const char *name; Mask small, large; };
