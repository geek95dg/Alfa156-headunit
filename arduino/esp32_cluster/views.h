/*
 * Ekranik 2" — wygląd: sześć widoków, karty i banery (240x320, pionowo)
 *
 * render() rysuje CAŁĄ klatkę do bufora za każdym razem; co się naprawdę
 * zmieniło, wykrywa dopiero esp32_cluster.ino, porównując wiersze z tym, co
 * już wisi na panelu. Dzięki temu tutaj nie ma żadnego śledzenia zmian.
 *
 *   y   0..27   nagłówek: nazwa widoku i kropki | temperatura i zegar
 *   y  28..271  widok
 *   y 272..319  dolny pasek: kontrolki | podpowiadany bieg | tempomat
 *
 * Okienko oryginalnej obudowy w zegarach (30 x 39 mm) jest mniejsze niż obraz
 * (30,6 x 40,8 mm) i zasłania jego brzeg: SAFE_X kolumn i SAFE_Y wierszy
 * z każdej strony. Nic, co się czyta, nie może tam leżeć (test_window).
 *
 * CZYSTY C++: test/render_views.cpp zapisuje te same klatki do plików.
 */
#pragma once

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "gfx.h"
#include "inputs.h"
#include "protocol.h"
#include "ui_state.h"

enum { SAFE_X = 3, SAFE_Y = 7 };

struct Theme {
    Color bg, card, line, text, mid, dim, accent, arrow, road;
    bool  italic;       // pochylone liczby i strzałki
    bool  stripe;       // kolorowa kreska pod nagłówkiem
};

// Kolejność jak THEME w src/dashboard/esp32_telemetry.py.
static const Theme THEMES[3] = {
    {rgb(0x0a0a0a), rgb(0x18181b), rgb(0x2c2c30), rgb(0xf4f4f5), rgb(0xa1a1aa), rgb(0x62626c),
     rgb(0xf59e0b), rgb(0xf59e0b), rgb(0x3f3f46), false, false},                      // Heritage
    {rgb(0x0b1220), rgb(0x131d33), rgb(0x22304a), rgb(0xf8fafc), rgb(0x94a3b8), rgb(0x55647c),
     rgb(0x3b82f6), rgb(0xf8fafc), rgb(0x334155), false, false},                      // Modern
    {rgb(0x080808), rgb(0x181818), rgb(0x2e2e2e), rgb(0xfafafa), rgb(0xa3a3a3), rgb(0x636363),
     rgb(0xff5f00), rgb(0xff5f00), rgb(0x3a3a3a), true, true},                        // Autodelta
};

static const Color GREEN = rgb(0x22c55e), BLUE = rgb(0x3b82f6), AMBER = rgb(0xf59e0b),
                   RED = rgb(0xef4444), SKY = rgb(0x38bdf8), OFF = rgb(0x3f3f46), BLACK = 0;

static const char *const VIEW_NAMES[VIEW_COUNT] = {"AUTO",     "NAWIGACJA", "MUZYKA",
                                                   "SPALANIE", "SILNIK",    "PRĘDKOŚĆ"};
#define DASH "\xE2\x80\x94"
#define ELLIPSIS "\xE2\x80\xA6"
#define DEGREE "\xC2\xB0"

struct Frame {
    Canvas            *c;
    const Theme       *t;
    const ClusterData *d;       // bez BCM wszystkie pola są puste
    const InputState  *in;
    const UiState     *ui;
    uint32_t           now;
};

// --- napisy z liczb ------------------------------------------------------------

struct Text { char s[24]; };

inline Text whole(const Num &n)
{
    Text out;
    if (n.ok) {
        // U+2212 zamiast łącznika: minus ma być widoczny
        snprintf(out.s, sizeof(out.s), "%s%ld", n.v < 0 ? "\xE2\x88\x92" : "",
                 static_cast<long>(n.v < 0 ? -n.v : n.v));
    } else {
        snprintf(out.s, sizeof(out.s), DASH);
    }
    return out;
}

inline Text tenths(const Num &n)
{
    Text out;
    if (n.ok) {
        const long a = labs(static_cast<long>(n.v));
        snprintf(out.s, sizeof(out.s), "%s%ld,%ld", n.v < 0 ? "\xE2\x88\x92" : "", a / 10, a % 10);
    } else {
        snprintf(out.s, sizeof(out.s), DASH);
    }
    return out;
}

inline Text minutes(uint32_t seconds)
{
    Text out;
    const unsigned long h = seconds / 3600u;
    const unsigned long m = seconds / 60u % 60u;
    if (h > 0) {
        snprintf(out.s, sizeof(out.s), "%lu:%02lu:%02lu", h, m, static_cast<unsigned long>(seconds % 60u));
    } else {
        snprintf(out.s, sizeof(out.s), "%lu:%02lu", m, static_cast<unsigned long>(seconds % 60u));
    }
    return out;
}

// Odległość jak w nawigacji: co 10 m, potem 0,1 km, potem pełne kilometry.
inline void distance(const Num &m, Text *value, const char **unit)
{
    *unit = "";
    if (!m.ok || m.v < 0) {
        snprintf(value->s, sizeof(value->s), DASH);
        return;
    }
    const int32_t near = (m.v + 5) / 10 * 10;
    if (near < 1000) {
        *unit = "m";
        *value = whole({true, near});
    } else {
        *unit = "km";
        const int32_t km10 = (m.v + 50) / 100;
        *value = km10 >= 100 ? whole({true, (m.v + 500) / 1000}) : tenths({true, km10});
    }
}

// Liczba z małą jednostką od x; zwraca prawy koniec. Bez wartości nie ma też jednostki.
inline int value_unit(const Frame *f, const Font *font, int x, int base, const char *value,
                      const char *unit, Color col)
{
    x = draw_text(f->c, font, x, base, value, col, f->t->italic);
    if (strcmp(value, DASH) == 0 || *unit == '\0') {
        return x;
    }
    return draw_text(f->c, &F_BODY, x + 4, base, unit, f->t->mid);
}

inline int value_unit_width(const Font *font, const char *value, const char *unit)
{
    const int w = text_width(font, value);
    return (strcmp(value, DASH) == 0 || *unit == '\0') ? w : w + 4 + text_width(&F_BODY, unit);
}

inline void value_right(const Frame *f, const Font *font, int right, int base, const char *value,
                        const char *unit, Color col)
{
    value_unit(f, font, right - value_unit_width(font, value, unit), base, value, unit, col);
}

inline void value_center(const Frame *f, const Font *font, int cx, int base, const char *value,
                         const char *unit, Color col)
{
    value_unit(f, font, cx - value_unit_width(font, value, unit) / 2, base, value, unit, col);
}

// Strzałka „▸” między biegami; w kroju jej nie ma.
inline void small_arrow(Canvas *c, int x, int cy, int size, Color col)
{
    for (int i = 0; i < size; i++) {
        const int half = (size - i) * 2 / 3;
        fill_rect(c, x + i, cy - half, 1, 2 * half + 1, col);
    }
}

// --- symbole ---------------------------------------------------------------------

inline const SymbolArt *find_symbol(const char *name)
{
    const SymbolArt *warn = &SYMBOLS[0];
    for (const SymbolArt &s : SYMBOLS) {
        if (strcmp(s.name + 3, name) == 0) {        // za "al_"
            return &s;
        }
        if (strcmp(s.name, "al_warn") == 0) {
            warn = &s;
        }
    }
    return warn;                                    // nowszy BCM, starszy firmware
}

inline const ArrowArt *find_arrow(const char *name)
{
    const ArrowArt *ring = nullptr;
    const ArrowArt *neutral = &ARROWS[0];
    for (const ArrowArt &a : ARROWS) {
        if (strcmp(a.name, name) == 0) {
            return &a;
        }
        if (strcmp(a.name, "rb_0") == 0) {
            ring = &a;
        } else if (strcmp(a.name, "neutral") == 0) {
            neutral = &a;
        }
    }
    // Rondo z dalszym zjazdem: sam pierścień z numerem w środku.
    return (strncmp(name, "rb_", 3) == 0 && ring != nullptr) ? ring : neutral;
}

inline void draw_maneuver(const Frame *f, int x, int y, bool half)
{
    const ArrowArt *a = find_arrow(f->d->nav);
    draw_mask(f->c, &a->road, x, y, f->t->road, half, f->t->italic, ARROW_SIZE);
    draw_mask(f->c, &a->arrow, x, y, f->t->arrow, half, f->t->italic, ARROW_SIZE);
    if (strncmp(f->d->nav, "rb_", 3) == 0 && f->d->nav[3] > '0') {
        // Środek pierścienia: (50, 46) na siatce 100 x 100.
        const Font *font = half ? &F_LABEL : &F_TITLE;
        const int k = half ? 2 : 1;
        draw_center(f->c, font, x + ARROW_SIZE / 2 / k, y + ARROW_SIZE * 46 / 100 / k + font->cap / 2,
                    f->d->nav + 3, f->t->text);
    }
}

// --- szkielet ekranu ---------------------------------------------------------------

inline void draw_header(const Frame *f)
{
    Canvas *c = f->c;
    const Theme *t = f->t;
    if (t->stripe) {
        fill_rect(c, 0, 26, SCREEN_W, 2, t->accent);
    } else {
        fill_rect(c, 0, 27, SCREEN_W, 1, t->line);
    }
    const int base = 19;
    int x = 8;
    if (f->d->call == 3) {
        // Trwająca rozmowa ważniejsza niż nazwa widoku
        Text talk = minutes((f->now - f->d->call_ms) / 1000u);
        x = draw_text(c, &F_LABEL, x, base, "ROZMOWA ", GREEN);
        x = draw_text(c, &F_SMALL, x, base, talk.s, GREEN);
    } else {
        x = draw_text(c, &F_LABEL, x, base, VIEW_NAMES[f->ui->view], t->accent, t->italic);
    }
    if (f->ui->over > 0) {
        // Przekroczony próg kierowcy: znak ograniczenia zamiast kropek
        Text limit = whole({true, f->ui->over});
        const int w = text_width(&F_LABEL, limit.s) + 12;
        box(c, x + 8, 8, w, 17, 8, 2, RED, rgb(0xffffff));
        draw_text(c, &F_LABEL, x + 14, 20, limit.s, BLACK);
    } else if (f->d->call != 3) {
        x += 7;
        for (int i = 0; i < VIEW_COUNT; i++) {
            const bool here = i == f->ui->view;
            fill_round(c, x, 13, here ? 12 : 4, 4, 2, here ? t->accent : t->dim);
            x += (here ? 12 : 4) + 3;
        }
    }
    draw_right(c, &F_SMALL, SCREEN_W - 8, base, f->d->clock, t->text);
    if (f->d->ext.ok) {
        char out[32];
        snprintf(out, sizeof(out), "%s" DEGREE, whole(f->d->ext).s);
        draw_right(c, &F_SMALL, SCREEN_W - 50, base, out, f->d->ext.v <= 3 ? SKY : t->mid);
    }
}

inline void draw_footer(const Frame *f)
{
    static const Color LIT[5] = {AMBER, RED, RED, AMBER, GREEN};
    Canvas *c = f->c;
    const Theme *t = f->t;
    fill_rect(c, 0, 272, SCREEN_W, 1, t->line);
    for (int i = 0; i <= TELLTALE_COUNT; i++) {
        const bool cruise = i == TELLTALE_COUNT;
        const bool on = cruise ? f->d->cruise : input_active(f->in, static_cast<uint8_t>(i));
        const int x = cruise ? 146 : 6 + i * 27;
        if (on) {
            fill_round(c, x, 283, 26, 26, 4, mix(LIT[i], t->bg, 3));
        }
        draw_mask(c, &LAMPS[i], x + 2, 285, on ? LIT[i] : OFF);
    }
    if (f->d->hint.ok) {
        // Podpowiadany bieg widać na każdym widoku
        small_arrow(c, 118, 296, 7, GREEN);
        draw_text(c, &F_HEAD, 128, 303, whole(f->d->hint).s, GREEN);
    }
    if (f->d->cruise && f->d->set_speed.ok) {
        draw_text(c, &F_TITLE, 178, 304, whole(f->d->set_speed).s, GREEN, t->italic);
    } else {
        draw_text(c, &F_TITLE, 178, 304, DASH, t->dim);
    }
}

// --- widoki ------------------------------------------------------------------------

inline void tile(const Frame *f, int x, int y, int w, int h, const char *label, const char *value,
                 const char *unit, Color col)
{
    box(f->c, x, y, w, h, 8, 1, f->t->line, f->t->card);
    draw_text(f->c, &F_SMALL, x + 9, y + 18, label, f->t->mid);
    value_unit(f, &F_NUM, x + 9, y + h - 10, value, unit, col);
}

struct Style { const char *name; Color col; };

inline Style driving_style(const ClusterData *d, const Theme *t)
{
    switch (d->style) {
    case 1: return {"ECO", GREEN};
    case 2: return {"NORMALNY", BLUE};
    case 3: return {"DYNAMICZNY", AMBER};
    case 4: return {"SPORT", RED};
    default: return {DASH, t->dim};
    }
}

// Chwilowe spalanie; na postoju l/100 km nie istnieje, więc litry na godzinę.
inline void instant(const ClusterData *d, Text *value, const char **unit)
{
    const bool standing = !d->inst.ok && d->flow.ok;
    *value = tenths(standing ? d->flow : d->inst);
    *unit = standing ? "l/h" : "l/100";
}

inline void view_auto(const Frame *f)
{
    Canvas *c = f->c;
    const Theme *t = f->t;
    const ClusterData *d = f->d;
    const Style style = driving_style(d, t);

    Text value;
    const char *unit;
    instant(d, &value, &unit);
    draw_text(c, &F_SMALL, 10, 60, "Spalanie", t->mid);
    draw_text(c, &F_SMALL, 10, 75, "chwilowe", t->mid);
    value_right(f, &F_BIG, 230, 75, value.s, unit, t->text);
    draw_bar(c, 10, 87, 220, 7, d->inst.ok ? d->inst.v * 5 : 0, d->style != 0 ? style.col : t->accent, t->line);

    tile(f, 10, 104, 107, 58, "Silnik", whole(d->cool).s, DEGREE "C",
         d->cool.ok && d->cool.v > 105 ? RED : t->text);
    tile(f, 123, 104, 107, 58, "Zasięg", whole(d->range).s, "km", t->text);

    draw_text(c, &F_BODY, 10, 194, "Na zewnątrz", t->mid);
    value_right(f, &F_NUM, 230, 196, whole(d->ext).s, DEGREE "C",
                d->ext.ok && d->ext.v <= 3 ? SKY : t->text);

    draw_text(c, &F_BODY, 10, 232, "Styl jazdy", t->mid);
    draw_right(c, &F_HEAD, 230, 233, style.name, style.col, t->italic);
    for (int i = 0; i < 4; i++) {
        fill_round(c, 10 + i * 56, 246, 52, 7, 3, i < d->style ? style.col : t->line);
    }
}

inline void view_nav(const Frame *f)
{
    Canvas *c = f->c;
    const Theme *t = f->t;
    const ClusterData *d = f->d;
    if (d->nav[0] == '\0') {
        const ArrowArt *a = find_arrow("neutral");
        draw_mask(c, &a->arrow, (SCREEN_W - ARROW_SIZE) / 2, 60, t->road);
        draw_center(c, &F_HEAD, SCREEN_W / 2, 208, "Brak prowadzenia", t->mid);
        draw_wrapped(c, &F_SMALL, 20, 200, 230, 16, 2, "Włącz trasę w mapach na Android Auto", t->dim, true);
        return;
    }
    draw_maneuver(f, (SCREEN_W - ARROW_SIZE) / 2, 30, false);
    Text value;
    const char *unit;
    distance(d->navm, &value, &unit);
    value_center(f, &F_BIG, SCREEN_W / 2, 190, value.s, unit, t->text);
    char line[64];
    copy_text(line, sizeof(line), d->navtxt, static_cast<int>(strlen(d->navtxt)));
    if (d->navs.ok && d->navs.v >= 60 && strlen(line) < 36) {
        const size_t n = strlen(line);
        snprintf(line + n, sizeof(line) - n, " · %ld min", static_cast<long>((d->navs.v + 30) / 60));
    }
    draw_wrapped(c, &F_BODY, 8, 224, 212, 18, 1, line, t->accent, true);
    draw_wrapped(c, &F_HEAD, 8, 224, 237, 23, 2, d->street, t->text, true);
}

inline const char *source_name(const char *code)
{
    return strcmp(code, "BT") == 0    ? "BLUETOOTH"
           : strcmp(code, "AA") == 0  ? "ANDROID AUTO"
           : strcmp(code, "BCM") == 0 ? "ODTWARZACZ"
                                      : "MUZYKA";
}

inline void view_music(const Frame *f)
{
    Canvas *c = f->c;
    const Theme *t = f->t;
    const ClusterData *d = f->d;
    // Baner u góry: okładka znika, a tytuł zostaje na swoim miejscu.
    if (f->ui->banner == BANNER_NONE) {
        box(c, 12, 42, 58, 58, 10, 1, t->line, t->card);
        draw_mask(c, &find_symbol("music")->small, 27, 57, d->playing ? t->accent : t->dim);
        draw_text(c, &F_LABEL, 82, 68, source_name(d->source), t->mid);
        draw_text(c, &F_SMALL, 82, 87, d->title[0] == '\0' ? "" : d->playing ? "gra" : "pauza",
                  d->playing ? t->accent : t->dim);
    }
    const int base = draw_wrapped(c, &F_TITLE, 12, 216, 136, 27, 2, d->title[0] != '\0' ? d->title : DASH, t->text,
                                  false);
    draw_wrapped(c, &F_BODY, 12, 216, base, 20, 1, d->artist, t->mid, false);
    if (d->duration_s > 0) {
        const uint32_t pos = position_now(d, f->now);
        draw_bar(c, 12, 215, 216, 6, static_cast<int>(pos * 1000ull / d->duration_s), t->accent, t->line);
        draw_text(c, &F_SMALL, 12, 240, minutes(pos).s, t->mid);
        draw_right(c, &F_SMALL, 228, 240, minutes(d->duration_s).s, t->mid);
    }
}

inline void view_fuel(const Frame *f)
{
    Canvas *c = f->c;
    const Theme *t = f->t;
    const ClusterData *d = f->d;
    Text value;
    const char *unit;
    instant(d, &value, &unit);
    draw_text(c, &F_SMALL, 12, 50, "Chwilowe", t->mid);
    value_unit(f, &F_BIG, 12, 91, value.s, unit, t->text);
    draw_bar(c, 12, 104, 216, 7, d->inst.ok ? d->inst.v * 5 : 0, t->accent, t->line);

    const struct { const char *label; const Num *num; } rows[4] = {
        {"Ta trasa", &d->avg}, {"Ostatnie 100 km", &d->avg100}, {"Od tankowania", &d->avgref}, {"Zasięg", &d->range}};
    for (int i = 0; i < 4; i++) {
        const int base = 142 + i * 36;
        if (i > 0) {
            fill_rect(c, 12, base - 26, 216, 1, t->line);
        }
        draw_text(c, &F_SMALL, 12, base, rows[i].label, t->mid);
        value_right(f, &F_TITLE, 228, base + 2, (i == 3 ? whole(*rows[i].num) : tenths(*rows[i].num)).s,
                    i == 3 ? "km" : "l/100", t->text);
    }
}

inline void gauge(const Frame *f, int y, const char *label, const char *value, const char *unit, int part,
                  Color col, const char *note, bool alarm)
{
    const Theme *t = f->t;
    draw_text(f->c, &F_BODY, 12, y + 24, label, t->mid);
    value_right(f, &F_NUM, 228, y + 26, value, unit, alarm ? col : t->text);
    draw_bar(f->c, 12, y + 36, 216, 7, part, col, t->line);
    draw_text(f->c, &F_SMALL, 12, y + 59, note, col);
}

inline void view_engine(const Frame *f)
{
    const ClusterData *d = f->d;
    const Theme *t = f->t;

    // Progi temperatury jak na ekranie A1 (A1_ZONE_DEFAULTS w web_viewer.py)
    const int32_t temp = d->cool.v;
    const bool hot = d->cool.ok && temp > 105;
    const Color tcol = !d->cool.ok ? t->dim : hot ? RED : temp > 100 ? AMBER : temp < 80 ? SKY : GREEN;
    const char *tnote = !d->cool.ok  ? ""
                        : hot        ? "za gorąco, zatrzymaj się"
                        : temp > 100 ? "gorąco"
                        : temp < 80  ? "rozgrzewa się"
                                     : "w normie";
    gauge(f, 34, "Płyn chłodzący", whole(d->cool).s, DEGREE "C", (temp - 40) * 1000 / 80, tcol, tnote, hot);

    char want[48] = "";
    if (d->boostw.ok) {
        snprintf(want, sizeof(want), "sterownik żąda %s", tenths(d->boostw).s);
    }
    gauge(f, 112, "Doładowanie", tenths(d->boost).s, "bar", d->boost.ok ? d->boost.v * 1000 / 15 : 0, t->accent,
          want, false);

    const int32_t volts = d->batt.v;
    const bool weak = d->batt.ok && (volts < 118 || volts > 150);
    const Color bcol = !d->batt.ok ? t->dim : weak ? RED : volts < 132 ? AMBER : GREEN;
    const char *bnote = !d->batt.ok   ? ""
                        : volts > 150 ? "za wysokie napięcie"
                        : volts < 118 ? "rozładowany"
                        : volts < 132 ? "bez ładowania"
                                      : "ładowanie";
    gauge(f, 190, "Akumulator", tenths(d->batt).s, "V", (volts - 110) * 1000 / 40, bcol, bnote, weak);
}

inline const char *compass_point(int32_t deg)
{
    static const char *const NAMES[8] = {"N", "NE", "E", "SE", "S", "SW", "W", "NW"};
    return NAMES[((deg % 360 + 360 + 22) / 45) % 8];
}

inline void view_speed(const Frame *f)
{
    Canvas *c = f->c;
    const Theme *t = f->t;
    const ClusterData *d = f->d;
    const bool banner = f->ui->banner != BANNER_NONE;    // cyfra schodzi pod baner
    draw_center(c, banner ? &F_XL : &F_HUGE, SCREEN_W / 2, banner ? 148 : 122, whole(d->speed).s,
                f->ui->over > 0 ? RED : t->text, t->italic);
    draw_center(c, &F_BODY, SCREEN_W / 2, banner ? 166 : 145, "km/h", t->mid);

    draw_bar(c, 20, 172, 200, 6, d->rpm.ok ? d->rpm.v / 5 : 0, d->rpm.ok && d->rpm.v >= 4200 ? RED : t->accent,
             t->line);
    const int x = draw_text(c, &F_HEAD, 20, 200, whole(d->rpm).s, t->text);
    draw_text(c, &F_SMALL, x + 4, 200, "obr./min", t->mid);
    if (d->gear.ok) {
        const Color col = d->hint.ok ? GREEN : t->text;
        Text next = whole(d->hint);
        const int w = d->hint.ok ? text_width(&F_TITLE, next.s) + 17 : 0;
        const int left = 220 - w - text_width(&F_TITLE, whole(d->gear).s);
        draw_right(c, &F_SMALL, left - 6, 200, "bieg", t->mid);
        const int end = draw_text(c, &F_TITLE, left, 201, whole(d->gear).s, col);
        if (d->hint.ok) {
            small_arrow(c, end + 5, 193, 7, GREEN);
            draw_text(c, &F_TITLE, end + 17, 201, next.s, GREEN);
        }
    }

    char deg[16] = "";
    if (d->head.ok) {
        snprintf(deg, sizeof(deg), "%ld" DEGREE, static_cast<long>(d->head.v));
    }
    box(c, 10, 212, 107, 52, 8, 1, t->line, t->card);
    draw_text(c, &F_SMALL, 19, 229, "Kierunek", t->mid);
    const int hx = draw_text(c, &F_TITLE, 19, 255, d->head.ok ? compass_point(d->head.v) : DASH, t->text);
    draw_text(c, &F_SMALL, hx + 6, 255, deg, t->mid);

    Text run = tenths(d->acc);
    if (d->running) {
        run = tenths({true, static_cast<int32_t>((f->now - d->run_ms) / 100u)});
    }
    box(c, 123, 212, 107, 52, 8, 1, d->running ? t->accent : t->line, t->card);
    draw_text(c, &F_SMALL, 132, 229, "0–100 km/h", t->mid);
    value_unit(f, &F_TITLE, 132, 255, run.s, "s", d->running ? t->accent : t->text);
}

// --- banery -------------------------------------------------------------------------

inline void banner_box(const Frame *f, Color col)
{
    box(f->c, 6, 32, 228, 62, 9, 1, col, f->t->card);
    fill_round(f->c, 6, 32, 9, 62, 4, col);
}

inline void draw_banner(const Frame *f)
{
    Canvas *c = f->c;
    const Theme *t = f->t;
    const ClusterData *d = f->d;
    if (f->ui->banner == BANNER_SPEED) {
        banner_box(f, RED);
        Text limit = whole({true, f->ui->over});
        box(c, 22, 40, 46, 46, 23, 5, RED, rgb(0xffffff));
        draw_center(c, &F_BODY, 45, 68, limit.s, BLACK);
        draw_text(c, &F_HEAD, 78, 59, "Za szybko", RED);
        char line[48];
        snprintf(line, sizeof(line), "Jedziesz %s km/h", whole(d->speed).s);
        draw_text(c, &F_SMALL, 78, 79, line, t->text);
    } else if (f->ui->banner == BANNER_ALERT) {
        const bool cold = strcmp(d->alert_icon, "snow") == 0 || strcmp(d->alert_icon, "rain") == 0;
        const Color col = cold ? SKY : AMBER;
        banner_box(f, col);
        draw_mask(c, &find_symbol(d->alert_icon)->small, 22, 49, col);
        draw_wrapped(c, &F_BODY, 58, 172, 52, 16, 1, d->alert_title, col, false);
        draw_wrapped(c, &F_SMALL, 58, 172, 69, 15, 2, d->alert_text, t->text, false);
    } else if (f->ui->banner == BANNER_NAV) {
        box(c, 6, 32, 228, 62, 9, 1, t->accent, t->card);
        draw_maneuver(f, 10, 34, true);
        Text value;
        const char *unit;
        distance(d->navm, &value, &unit);
        value_unit(f, &F_NUM, 76, 64, value.s, unit, t->text);
        draw_wrapped(c, &F_SMALL, 76, 152, 83, 15, 1, d->street[0] != '\0' ? d->street : d->navtxt, t->mid, false);
    }
}

// --- karty ---------------------------------------------------------------------------

inline void card_frame(const Frame *f, int y, int h, Color edge)
{
    dim_all(f->c, BLACK, 12);
    box(f->c, 14, y, 212, h, 14, 2, edge, f->t->bg);
}

// Inicjały z nazwy kontaktu: pierwsze litery dwóch pierwszych słów.
inline void initials(const char *name, char *out, int cap)
{
    int n = 0;
    int words = 0;
    bool start = true;
    for (int pos = 0; words < 2;) {
        const int from = pos;
        const int cp = utf8_next(name, &pos);
        if (cp < 0) {
            break;
        }
        if (start && cp != ' ' && n + pos - from < cap) {
            memcpy(out + n, name + from, static_cast<size_t>(pos - from));
            n += pos - from;
            words++;
        }
        start = cp == ' ';
    }
    out[n] = '\0';
}

inline void card_call(const Frame *f)
{
    Canvas *c = f->c;
    const Theme *t = f->t;
    const ClusterData *d = f->d;
    const Color col = d->call == 1 ? t->accent : GREEN;
    card_frame(f, 46, 214, col);
    draw_center(c, &F_LABEL, SCREEN_W / 2, 72,
                d->call == 1 ? "POŁĄCZENIE PRZYCHODZĄCE" : d->call == 2 ? "DZWONIĘ" : "ROZMOWA", col);
    box(c, 88, 84, 64, 64, 32, 2, col, t->card);
    char who[12];
    initials(d->call_name, who, sizeof(who));
    if (who[0] != '\0') {
        draw_center(c, &F_TITLE, SCREEN_W / 2, 124, who, t->text);
    } else {
        draw_mask(c, &find_symbol("call")->small, 106, 102, col);
    }
    const char *name = d->call_name[0] != '\0'     ? d->call_name
                       : d->call_number[0] != '\0' ? d->call_number
                                                   : "Numer ukryty";
    const int base = draw_wrapped(c, &F_HEAD, 24, 192, 176, 23, 2, name, t->text, true);
    if (d->call_name[0] != '\0') {
        draw_center(c, &F_BODY, SCREEN_W / 2, base, d->call_number, t->mid);
    }
    if (d->call == 1) {
        draw_center(c, &F_SMALL, SCREEN_W / 2, 243, "odbierz na głównym ekranie", t->mid);
    }
}

inline void card_doors(const Frame *f)
{
    Canvas *c = f->c;
    const Theme *t = f->t;
    card_frame(f, 9, 259, RED);
    const int x = (SCREEN_W - CAR_W) / 2;
    const int y = 12;
    draw_mask(c, &CAR_BODY, x, y, t->card);
    draw_mask(c, &CAR_LINES, x, y, t->dim);
    draw_mask(c, &CAR_OUTLINE, x, y, rgb(0xb4b4bc));
    const uint8_t open = inputs_open_mask(f->in);
    for (int i = 0; i < PANEL_COUNT; i++) {
        if ((open >> i) & 1) {
            draw_mask(c, &CAR_OPEN[i], x, y, RED);
        }
    }
    static const char *const NAMES[PANEL_COUNT] = {"MASKA",         "LEWY PRZÓD", "PRAWY PRZÓD",
                                                   "LEWY TYŁ",      "PRAWY TYŁ",  "BAGAŻNIK"};
    const char *label = "OTWARTE";
    if ((open & (open - 1)) == 0) {               // dokładnie jeden panel
        for (int i = 0; i < PANEL_COUNT; i++) {
            label = ((open >> i) & 1) ? NAMES[i] : label;
        }
    }
    draw_center(c, &F_BODY, SCREEN_W / 2, 256, label, RED);
}

inline void card_alert(const Frame *f)
{
    Canvas *c = f->c;
    const Theme *t = f->t;
    const ClusterData *d = f->d;
    const bool calm = strcmp(d->alert_icon, "engine") == 0 || strcmp(d->alert_icon, "wrench") == 0;
    const Color col = calm ? AMBER : RED;
    card_frame(f, 34, 232, col);
    draw_mask(c, &find_symbol(d->alert_icon)->large, 96, 44, col);
    int base = draw_wrapped(c, &F_HEAD, 24, 192, 116, 22, 3, d->alert_title, col, true);
    draw_wrapped(c, &F_BODY, 24, 192, base + 4, 19, (240 - base) / 19, d->alert_text, t->text, true);
    draw_center(c, &F_LABEL, SCREEN_W / 2, 257, "guzik na manetce zamyka", t->dim);
}

// --- cała klatka -----------------------------------------------------------------------

inline void render(Canvas *c, const ClusterData *data, const InputState *in, const UiState *ui, uint32_t now)
{
    // Po utracie BCM stare liczby znikają; kontrolki i drzwi działają dalej.
    static const ClusterData EMPTY = {};
    const bool online = bcm_online(data, now);
    const Theme *t = &THEMES[data->theme < 3 ? data->theme : 0];
    const Frame frame = {c, t, online ? data : &EMPTY, in, ui, now};
    const Frame *f = &frame;

    fill_rect(c, 0, 0, SCREEN_W, SCREEN_H, t->bg);
    draw_header(f);
    if (!online) {
        draw_mask(c, &find_symbol("warn")->large, 96, 96, t->dim);
        draw_center(c, &F_HEAD, SCREEN_W / 2, 178, "Czekam na radio", t->mid);
        draw_wrapped(c, &F_SMALL, 20, 200, 200, 16, 2, "Kontrolki i drzwi działają bez niego", t->dim, true);
    } else {
        switch (ui->view) {
        case VIEW_NAV:    view_nav(f); break;
        case VIEW_MUSIC:  view_music(f); break;
        case VIEW_FUEL:   view_fuel(f); break;
        case VIEW_ENGINE: view_engine(f); break;
        case VIEW_SPEED:  view_speed(f); break;
        default:          view_auto(f); break;
        }
        draw_banner(f);
    }
    switch (ui->card) {
    case CARD_CALL:  card_call(f); break;
    case CARD_DOORS: card_doors(f); break;
    case CARD_ALERT: card_alert(f); break;
    default: break;
    }
    draw_footer(f);         // na końcu: karta nie może przyciemnić kontrolek
}
