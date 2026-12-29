/*
 * Ekranik 2" — rysowanie do bufora klatki 240x320 RGB565
 *
 * CZYSTY C++, bez Arduino: ten sam kod rysuje na płytce i na hoście, gdzie
 * test/render_views.cpp zapisuje klatki do plików, żeby układ dało się
 * obejrzeć bez sprzętu. Na panel bufor przenosi dopiero esp32_cluster.ino.
 *
 * Wszystko jest przycinane do ekranu, więc żadna wartość z kabla nie zapisze
 * pamięci poza buforem.
 */
#pragma once

#include <math.h>
#include <stdint.h>
#include <string.h>

#include "assets_fonts.h"
#include "assets_icons.h"
#include "gfx_types.h"

enum { SCREEN_W = 240, SCREEN_H = 320 };

typedef uint16_t Color;

constexpr Color rgb(uint32_t hex)
{
    return static_cast<Color>(((hex >> 8) & 0xF800) | ((hex >> 5) & 0x07E0) | ((hex >> 3) & 0x001F));
}

struct Canvas {
    uint16_t *px;        // SCREEN_W * SCREEN_H, bajty w kolejności procesora
};

// Mieszanie barw: a = krycie 0..15.
inline Color mix(Color fg, Color bg, unsigned a)
{
    const unsigned b = 15 - a;
    const unsigned r = ((fg >> 11) * a + (bg >> 11) * b + 7) / 15;
    const unsigned g = (((fg >> 5) & 63) * a + ((bg >> 5) & 63) * b + 7) / 15;
    const unsigned bl = ((fg & 31) * a + (bg & 31) * b + 7) / 15;
    return static_cast<Color>(r << 11 | g << 5 | bl);
}

inline void plot(Canvas *c, int x, int y, Color col, unsigned a)
{
    if (a == 0 || x < 0 || x >= SCREEN_W || y < 0 || y >= SCREEN_H) {
        return;
    }
    uint16_t *p = c->px + y * SCREEN_W + x;
    *p = (a >= 15) ? col : mix(col, *p, a);
}

inline void fill_rect(Canvas *c, int x, int y, int w, int h, Color col)
{
    const int x1 = x + w > SCREEN_W ? SCREEN_W : x + w;
    const int y1 = y + h > SCREEN_H ? SCREEN_H : y + h;
    for (int yy = y < 0 ? 0 : y; yy < y1; yy++) {
        for (int xx = x < 0 ? 0 : x; xx < x1; xx++) {
            c->px[yy * SCREEN_W + xx] = col;
        }
    }
}

// Prostokąt o zaokrąglonych, wygładzonych rogach.
inline void fill_round(Canvas *c, int x, int y, int w, int h, int r, Color col)
{
    if (w <= 0 || h <= 0) {
        return;
    }
    const int lim = (w < h ? w : h) / 2;
    if (r > lim) {
        r = lim;
    }
    fill_rect(c, x, y + r, w, h - 2 * r, col);
    fill_rect(c, x + r, y, w - 2 * r, r, col);
    fill_rect(c, x + r, y + h - r, w - 2 * r, r, col);
    for (int j = 0; j < r; j++) {
        for (int i = 0; i < r; i++) {
            const float dx = r - i - 0.5f;
            const float dy = r - j - 0.5f;
            const float cover = r + 0.5f - sqrtf(dx * dx + dy * dy);
            const unsigned a = cover <= 0 ? 0 : cover >= 1 ? 15 : static_cast<unsigned>(cover * 15 + 0.5f);
            plot(c, x + i, y + j, col, a);
            plot(c, x + w - 1 - i, y + j, col, a);
            plot(c, x + i, y + h - 1 - j, col, a);
            plot(c, x + w - 1 - i, y + h - 1 - j, col, a);
        }
    }
}

inline void box(Canvas *c, int x, int y, int w, int h, int r, int border, Color edge, Color inside)
{
    fill_round(c, x, y, w, h, r, edge);
    fill_round(c, x + border, y + border, w - 2 * border, h - 2 * border, r - border, inside);
}

inline void dim_all(Canvas *c, Color to, unsigned a)
{
    for (int i = 0; i < SCREEN_W * SCREEN_H; i++) {
        c->px[i] = mix(to, c->px[i], a);
    }
}

// Pasek postępu; part w promilach (0..1000).
inline void draw_bar(Canvas *c, int x, int y, int w, int h, int part, Color col, Color back)
{
    part = part < 0 ? 0 : part > 1000 ? 1000 : part;
    fill_round(c, x, y, w, h, h / 2, back);
    const int len = w * part / 1000;
    if (len > 0) {
        fill_round(c, x, y, len < h ? h : len, h, h / 2, col);
    }
}

// --- maski -------------------------------------------------------------------

// Oddaje kolejne piksele maski (krycie 0..15) wierszami od lewej.
struct MaskReader {
    const uint8_t *p;
    bool    rle;
    uint8_t left;       // rle: ile zostało z ciągu; raw: czy czeka młodszy półbajt
    uint8_t value;

    MaskReader(const uint32_t *data, uint32_t offset, bool packed)
        : p(reinterpret_cast<const uint8_t *>(data) + offset), rle(packed), left(0), value(0) {}

    unsigned next()
    {
        if (rle) {
            if (left == 0) {
                value = *p >> 4;
                left = static_cast<uint8_t>((*p++ & 15) + 1);
            }
            left--;
            return value;
        }
        if (left == 0) {
            value = *p++;
            left = 1;
            return value >> 4;
        }
        left = 0;
        return value & 15;
    }
};

// Pochylenie „kursywy” motywu Autodelta: przesunięcie wiersza o ~10 stopni.
inline int slant(int rows_up)
{
    return rows_up >= 0 ? (rows_up * 18 + 50) / 100 : -((-rows_up * 18 + 50) / 100);
}

// half = narysuj w połowie wielkości (średnia z czterech punktów).
inline void draw_mask(Canvas *c, const Mask *m, int x, int y, Color col, bool half = false,
                      bool italic = false, int field_h = 0)
{
    MaskReader in(ICON_DATA, m->offset, m->rle != 0);
    if (!half) {
        for (int j = 0; j < m->h; j++) {
            const int s = italic ? slant(field_h / 2 - (m->y + j)) : 0;
            for (int i = 0; i < m->w; i++) {
                plot(c, x + m->x + i + s, y + m->y + j, col, in.next());
            }
        }
        return;
    }
    uint8_t sum[130];                      // maska ma najwyżej 255 px szerokości
    const int ox = m->x & 1;
    const int oy = m->y & 1;
    const int cols = (m->w + ox + 1) / 2;
    memset(sum, 0, sizeof(sum));
    for (int j = 0; j < m->h; j++) {
        for (int i = 0; i < m->w; i++) {
            sum[(i + ox) / 2] = static_cast<uint8_t>(sum[(i + ox) / 2] + in.next());
        }
        if (((j + oy) & 1) != 0 || j == m->h - 1) {
            const int row = (m->y + j) / 2;
            const int s = italic ? slant(field_h / 4 - row) : 0;
            for (int i = 0; i < cols; i++) {
                plot(c, x + m->x / 2 + i + s, y + row, col, (sum[i] + 2u) / 4u);
            }
            memset(sum, 0, sizeof(sum));
        }
    }
}

// --- tekst -------------------------------------------------------------------

// Kolejny znak UTF-8 od *pos; -1 na końcu. Uszkodzona sekwencja daje '?'
// i zawsze przesuwa pozycję, więc pętla dobiega do końca napisu.
inline int utf8_next(const char *s, int *pos)
{
    const unsigned char *u = reinterpret_cast<const unsigned char *>(s) + *pos;
    if (u[0] == 0) {
        return -1;
    }
    if (u[0] < 0x80) {
        *pos += 1;
        return u[0];
    }
    const int extra = (u[0] & 0xE0) == 0xC0 ? 1 : (u[0] & 0xF0) == 0xE0 ? 2 : (u[0] & 0xF8) == 0xF0 ? 3 : 0;
    if (extra == 0) {
        *pos += 1;
        return '?';
    }
    int cp = u[0] & (0x3F >> extra);
    for (int k = 1; k <= extra; k++) {
        if ((u[k] & 0xC0) != 0x80) {
            *pos += k;
            return '?';
        }
        cp = (cp << 6) | (u[k] & 0x3F);
    }
    *pos += extra + 1;
    return cp;
}

// Rysunek znaku; brakujący (cyrylica, emoji) zastępuje '?', a w krojach
// z samymi cyframi, gdzie '?' też nie ma, wynik to nullptr = nic.
inline const Glyph *find_glyph(const Font *f, int cp)
{
    for (int attempt = 0; attempt < 2; attempt++, cp = '?') {
        int lo = 0;
        int hi = static_cast<int>(f->count) - 1;
        while (lo <= hi) {
            const int mid = (lo + hi) / 2;
            const int here = f->glyphs[mid].cp;
            if (here == cp) {
                return &f->glyphs[mid];
            }
            if (here < cp) {
                lo = mid + 1;
            } else {
                hi = mid - 1;
            }
        }
    }
    return nullptr;
}

inline int text_width(const Font *f, const char *s)
{
    int w = 0;
    int pos = 0;
    for (int cp; (cp = utf8_next(s, &pos)) >= 0;) {
        const Glyph *g = find_glyph(f, cp);
        w += g != nullptr ? g->advance : 0;
    }
    return w;
}

// Pisze od x, z linią bazową `base`; zwraca x za napisem.
inline int draw_text(Canvas *c, const Font *f, int x, int base, const char *s, Color col,
                     bool italic = false)
{
    int pos = 0;
    for (int cp; (cp = utf8_next(s, &pos)) >= 0;) {
        const Glyph *g = find_glyph(f, cp);
        if (g == nullptr) {
            continue;
        }
        MaskReader in(FONT_DATA, g->offset, g->rle != 0);
        for (int j = 0; j < g->h; j++) {
            const int row = g->yoff + j;
            const int left = x + g->xoff + (italic ? slant(-row - f->cap / 2) : 0);
            for (int i = 0; i < g->w; i++) {
                plot(c, left + i, base + row, col, in.next());
            }
        }
        x += g->advance;
    }
    return x;
}

inline void draw_right(Canvas *c, const Font *f, int right, int base, const char *s, Color col,
                       bool italic = false)
{
    draw_text(c, f, right - text_width(f, s), base, s, col, italic);
}

inline void draw_center(Canvas *c, const Font *f, int cx, int base, const char *s, Color col,
                        bool italic = false)
{
    draw_text(c, f, cx - text_width(f, s) / 2, base, s, col, italic);
}

// Ile bajtów napisu mieści się w max_px; cięcie zawsze na granicy znaku.
inline int text_fit(const Font *f, const char *s, int max_px)
{
    int w = 0;
    int pos = 0;
    int fitted = 0;
    for (int cp; (cp = utf8_next(s, &pos)) >= 0;) {
        const Glyph *g = find_glyph(f, cp);
        w += g != nullptr ? g->advance : 0;
        if (w > max_px) {
            break;
        }
        fitted = pos;
    }
    return fitted;
}

// Następna linia akapitu do `out`: łamie na spacji, a gdy jest ostatnia
// dozwolona i tekst się nie kończy, dopisuje "…". Zwraca resztę tekstu.
inline const char *wrap_line(const Font *f, const char *s, int max_px, bool last, char *out, int cap)
{
    while (*s == ' ') {
        s++;
    }
    int n = text_fit(f, s, max_px);
    bool cut = false;
    if (s[n] != '\0') {
        if (last) {
            cut = true;
            n = text_fit(f, s, max_px - text_width(f, "\xE2\x80\xA6"));
        } else {
            for (int i = n; i > 0; i--) {
                if (s[i] == ' ') {
                    n = i;
                    break;
                }
            }
        }
    }
    if (n > cap - 4) {
        n = cap - 4;                                  // miejsce na "…" i zero
        while (n > 0 && (s[n] & 0xC0) == 0x80) {
            n--;
        }
    }
    const char *rest = s + n;
    while (n > 0 && s[n - 1] == ' ') {
        n--;
    }
    memcpy(out, s, static_cast<size_t>(n));
    memcpy(out + n, cut ? "\xE2\x80\xA6" : "", cut ? 4 : 1);
    // Znak szerszy niż całe pole nie może zapętlić akapitu.
    return (cut || rest == s) ? s + strlen(s) : rest;
}

// Akapit do `lines` linii od linii bazowej `base`; zwraca bazę następnej.
inline int draw_wrapped(Canvas *c, const Font *f, int x, int w, int base, int step, int lines,
                        const char *s, Color col, bool center)
{
    char line[160];
    for (int i = 0; i < lines && *s != '\0'; i++) {
        s = wrap_line(f, s, w, i == lines - 1, line, sizeof(line));
        if (center) {
            draw_center(c, f, x + w / 2, base, line, col);
        } else {
            draw_text(c, f, x, base, line, col);
        }
        base += step;
    }
    return base;
}
