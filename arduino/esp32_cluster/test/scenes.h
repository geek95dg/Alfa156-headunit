// Sceny wspólne dla testów i podglądu: co BCM wysyła i co z tego widać.
#pragma once

#include "../views.h"

struct Scene {
    const char *name;
    uint8_t     view;
    uint16_t    inputs;     // bity InputId
    const char *lines;      // to, co przyszło z BCM ponad BASE
};

static const char *const BASE =
    "CLOCK:23:12\nTHEME:0\nSPEED:87\nRPM:2650\nGEAR:4\nHINT:5\nINST:5.8\nFLOW:5.0\nSTYLE:2\n"
    "COOL:88\nRANGE:630\nEXT:-3\nAVG:6.2\nAVG100:6.0\nAVGREF:6.4\nBATT:14.1\nBOOST:0.9\nBOOSTW:1.0\n"
    "HEAD:47\nRUN:0\nACC:12.4\nSRC:AA\nTITLE:Nocna Autostrada\nARTIST:Zespół Testowy\nPLAY:1\nDUR:222\n"
    "POS:85\nCRUISE:1\nSETSPD:90\n";

static const char *const NAV_LINES =
    "NAVTXT:Rondo, 2. zjazd\nNAVM:350\nNAVS:95\nSTREET:al. Grunwaldzka\nNAV:rb_2\n";

static const Scene SCENES[] = {
    {"1-auto", VIEW_AUTO, 0, ""},
    {"1-auto-postoj", VIEW_AUTO, 0, "INST:\nFLOW:0.7\nSPEED:0\nSTYLE:0\nHINT:\nGEAR:\nEXT:21\nCRUISE:0\nSETSPD:\n"},
    {"2-nawigacja", VIEW_NAV, 0, NAV_LINES},
    {"2-bez-trasy", VIEW_NAV, 0, ""},
    {"3-muzyka", VIEW_MUSIC, 0, ""},
    {"3-muzyka-skret", VIEW_MUSIC, 0, "NAVTXT:W prawo\nNAVM:200\nNAVS:20\nSTREET:ul. Kościuszki\nNAV:right\n"},
    {"4-spalanie", VIEW_FUEL, 0, ""},
    {"5-silnik", VIEW_ENGINE, 1u << IN_BRAKE, ""},
    {"6-predkosc", VIEW_SPEED, 0, "HINT:\n"},
    {"6-podpowiedz-biegu", VIEW_SPEED, 0, ""},
    {"6-pomiar", VIEW_SPEED, 0, "RUN:1\nSPEED:64\n"},
    {"b-prog", VIEW_SPEED, 0, "SPEED:148\nOVER:140\nHINT:\nGEAR:5\n"},
    {"b-przerwa", VIEW_SPEED, 0,
     "ALERT:7|1|break|Czas na przerwę|Dwie godziny jazdy bez dłuższego postoju.\n"},
    {"b-pogoda", VIEW_AUTO, 0, "ALERT:8|1|snow|Możliwa gołoledź|Koło domu za godzinę −1°, mokra droga.\n"},
    {"k-polaczenie", VIEW_MUSIC, 0, "CALL:1|Anna Kowalska|600 123 456\n"},
    {"k-drzwi", VIEW_AUTO, (1u << IN_DOOR_FL) | (1u << IN_TRUNK), ""},
    {"k-usterka", VIEW_AUTO, 0,
     "ALERT:9|2|engine|Nowy błąd silnika P0401|EGR: za mały przepływ spalin. Szczegóły na ekranie Serwis.\n"},
    {"k-przegrzanie", VIEW_ENGINE, 0,
     "COOL:109\nALERT:10|2|temp|Silnik się przegrzewa: 109 °C|Zatrzymaj się bezpiecznie i zgaś silnik.\n"},
};
enum { SCENE_COUNT = sizeof(SCENES) / sizeof(SCENES[0]) };

inline void feed(ClusterData *d, const char *text, uint32_t now)
{
    LineAssembler a = {};
    for (; *text != '\0'; text++) {
        if (line_feed(&a, *text)) {
            apply_line(d, a.buf, now);
        }
    }
}

// Rysuje scenę do px (SCREEN_W * SCREEN_H). theme: "0", "1" albo "2".
inline void draw_scene(const Scene *s, const char *theme, uint16_t *px)
{
    static ClusterData d;
    d = ClusterData();
    const uint32_t now = 100000;
    feed(&d, BASE, now - 3400);
    char line[12];
    snprintf(line, sizeof(line), "THEME:%s", theme);
    apply_line(&d, line, now - 3400);
    feed(&d, s->lines, now - 3400);
    InputState in;
    bool active[INPUT_COUNT];
    for (int i = 0; i < INPUT_COUNT; i++) {
        active[i] = ((s->inputs >> i) & 1u) != 0;
    }
    inputs_init(&in, now);
    inputs_preset(&in, active, now);
    UiState ui = {};
    ui.view = s->view;
    ui_update(&ui, &d, inputs_open_mask(&in), now);
    Canvas c = {px};
    render(&c, &d, &in, &ui, now);
}
