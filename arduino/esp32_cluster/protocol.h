/*
 * Ekranik 2" — dane z BCM: linie KLUCZ:wartość po USB CDC
 *
 * Klucze muzyki i tempomatu opisuje src/dashboard/esp32_link.py, pozostałe
 * src/dashboard/esp32_telemetry.py. Tutaj tylko rozbiór tekstu na pola.
 *
 * CZYSTY C++ (test/test_host.cpp). Zasady:
 *   - pusta albo niezrozumiała wartość = „nie wiem”, pole gaśnie do kreski;
 *   - nieznany klucz jest pomijany, więc BCM może być nowszy niż firmware;
 *   - za długa linia i za długi tekst są obcinane, nigdy nie piszą poza bufor;
 *   - każda niepusta linia jest dowodem, że BCM żyje.
 */
#pragma once

#include <stdint.h>
#include <string.h>

enum {
    PROTO_LINE_MAX = 320,
    BCM_TIMEOUT_MS = 5000,     // cisza dłuższa niż tyle = BCM nie działa
    SECONDS_MAX = 86400
};

struct Num {
    bool    ok;
    int32_t v;                 // część pól w dziesiątych, patrz ClusterData
};

struct ClusterData {
    char title[96], artist[64], source[8];
    bool playing;
    uint32_t position_s, duration_s, position_ms;   // position_ms: kiedy przyszło POS
    bool cruise;
    Num  set_speed;

    Num speed, rpm, gear, hint, over, cool, range, ext, head;
    Num inst, flow, avg, avg100, avgref, batt, boost, boostw, acc;   // dziesiąte
    uint8_t style;             // 0 nie wiem, 1 eco .. 4 sport
    bool running;              // trwa pomiar 0-100
    uint32_t run_ms;

    char nav[16], navtxt[48], street[96];
    Num  navm, navs;

    uint8_t call;              // 0 brak, 1 przychodzące, 2 dzwonię, 3 rozmowa
    uint32_t call_ms;          // początek tego stanu
    char call_name[48], call_number[24];

    uint32_t alert_id;         // 0 = nie ma
    uint8_t alert_level;       // 1 baner, 2 karta
    char alert_icon[10], alert_title[64], alert_text[144];

    uint8_t theme;
    char clock[6];

    uint8_t view_steps;        // VIEW:NEXT czekające na obsługę
    bool seen;
    uint32_t last_rx_ms;
};

// --- składanie linii z bajtów ---------------------------------------------------

struct LineAssembler {
    char     buf[PROTO_LINE_MAX];
    uint16_t len;
};

// Dokłada bajt; true = w buf leży pełna linia (bez CR i LF).
inline bool line_feed(LineAssembler *a, char c)
{
    if (c == '\n') {
        a->buf[a->len] = '\0';
        a->len = 0;
        return true;
    }
    if (c != '\r' && a->len < PROTO_LINE_MAX - 1) {
        a->buf[a->len++] = c;
    }
    return false;
}

// --- rozbiór wartości -------------------------------------------------------------

// Kopia n bajtów z przycięciem do bufora, bez połówki znaku UTF-8 na końcu.
inline void copy_text(char *dst, int cap, const char *src, int n)
{
    if (n > cap - 1) {
        n = cap - 1;
        while (n > 0 && (src[n] & 0xC0) == 0x80) {
            n--;
        }
    }
    if (n > 0) {
        memcpy(dst, src, static_cast<size_t>(n));
    }
    dst[n > 0 ? n : 0] = '\0';
}

// "-12.3" -> liczba całkowita razy 10^digits; nadmiarowe miejsca odpadają.
// Limit (już po przemnożeniu) pilnuje, żeby wynik * 1000 mieścił się w int32.
inline Num parse_num(const char *s, int digits, int32_t limit = 2000000)
{
    Num out = {false, 0};
    const bool minus = *s == '-';
    if (minus) {
        s++;
    }
    bool any = false;
    int after = -1;                        // -1 = jeszcze przed kropką
    for (; *s != '\0'; s++) {
        if (*s == '.' && after < 0) {
            after = 0;
            continue;
        }
        if (*s < '0' || *s > '9') {
            return out;
        }
        any = true;
        if (after >= digits) {
            continue;
        }
        out.v = out.v * 10 + (*s - '0');
        if (after >= 0) {
            after++;
        }
        if (out.v > limit) {
            out.v = 0;
            return out;
        }
    }
    for (int k = after < 0 ? 0 : after; k < digits; k++) {
        out.v *= 10;
    }
    if (!any || out.v > limit) {
        out.v = 0;
        return out;
    }
    out.v = minus ? -out.v : out.v;
    out.ok = true;
    return out;
}

// Kolejna część tekstu rozdzielonego '|'; ostatnia bierze resztę.
inline const char *copy_part(char *dst, int cap, const char *s)
{
    const char *bar = strchr(s, '|');
    copy_text(dst, cap, s, bar != nullptr ? static_cast<int>(bar - s) : static_cast<int>(strlen(s)));
    return bar != nullptr ? bar + 1 : s + strlen(s);
}

inline void parse_call(ClusterData *d, const char *s, uint32_t now)
{
    char state[4];
    s = copy_part(state, sizeof(state), s);
    const Num n = parse_num(state, 0);
    const uint8_t call = (n.ok && n.v >= 0 && n.v <= 3) ? static_cast<uint8_t>(n.v) : 0;
    if (call != d->call) {
        d->call = call;
        d->call_ms = now;
    }
    s = copy_part(d->call_name, sizeof(d->call_name), s);
    copy_part(d->call_number, sizeof(d->call_number), s);
}

inline void parse_alert(ClusterData *d, const char *s)
{
    char part[12];
    s = copy_part(part, sizeof(part), s);
    const Num id = parse_num(part, 0);
    s = copy_part(part, sizeof(part), s);
    d->alert_level = part[0] == '2' ? 2 : 1;
    s = copy_part(d->alert_icon, sizeof(d->alert_icon), s);
    s = copy_part(d->alert_title, sizeof(d->alert_title), s);
    copy_part(d->alert_text, sizeof(d->alert_text), s);
    // Numer 0 od BCM jest możliwy, a u nas znaczy „nie ma”: stąd +1.
    d->alert_id = id.ok && id.v >= 0 ? static_cast<uint32_t>(id.v) + 1 : 0;
}

struct NumKey  { const char *key; Num ClusterData::*field; uint8_t digits; };
struct TextKey { const char *key; char *(*field)(ClusterData *); int cap; };

static const NumKey NUM_KEYS[] = {
    {"SETSPD", &ClusterData::set_speed, 0}, {"SPEED", &ClusterData::speed, 0},
    {"RPM", &ClusterData::rpm, 0},          {"GEAR", &ClusterData::gear, 0},
    {"HINT", &ClusterData::hint, 0},        {"OVER", &ClusterData::over, 0},
    {"COOL", &ClusterData::cool, 0},        {"RANGE", &ClusterData::range, 0},
    {"EXT", &ClusterData::ext, 0},          {"HEAD", &ClusterData::head, 0},
    {"INST", &ClusterData::inst, 1},        {"FLOW", &ClusterData::flow, 1},
    {"AVG", &ClusterData::avg, 1},          {"AVG100", &ClusterData::avg100, 1},
    {"AVGREF", &ClusterData::avgref, 1},    {"BATT", &ClusterData::batt, 1},
    {"BOOST", &ClusterData::boost, 1},      {"BOOSTW", &ClusterData::boostw, 1},
    {"ACC", &ClusterData::acc, 1},          {"NAVM", &ClusterData::navm, 0},
    {"NAVS", &ClusterData::navs, 0},
};

#define TEXT_KEY(key, member) \
    {key, [](ClusterData *d) -> char * { return d->member; }, static_cast<int>(sizeof(ClusterData::member))}
static const TextKey TEXT_KEYS[] = {
    TEXT_KEY("TITLE", title),   TEXT_KEY("ARTIST", artist), TEXT_KEY("SRC", source),
    TEXT_KEY("NAV", nav),       TEXT_KEY("NAVTXT", navtxt), TEXT_KEY("STREET", street),
    TEXT_KEY("CLOCK", clock),
};
#undef TEXT_KEY

enum LineKind : uint8_t { LINE_OTHER = 0, LINE_PING };

// Jedna linia (zakończona zerem) -> pola d. PING wymaga odpowiedzi PONG.
inline LineKind apply_line(ClusterData *d, const char *line, uint32_t now)
{
    if (line[0] == '\0') {
        return LINE_OTHER;
    }
    d->seen = true;
    d->last_rx_ms = now;
    const char *colon = strchr(line, ':');
    if (colon == nullptr) {
        return strcmp(line, "PING") == 0 ? LINE_PING : LINE_OTHER;
    }
    char key[8];
    if (colon - line >= static_cast<int>(sizeof(key))) {
        return LINE_OTHER;
    }
    copy_text(key, sizeof(key), line, static_cast<int>(colon - line));
    const char *val = colon + 1;

    for (const NumKey &k : NUM_KEYS) {
        if (strcmp(key, k.key) == 0) {
            d->*(k.field) = parse_num(val, k.digits);
            return LINE_OTHER;
        }
    }
    for (const TextKey &k : TEXT_KEYS) {
        if (strcmp(key, k.key) == 0) {
            copy_text(k.field(d), k.cap, val, static_cast<int>(strlen(val)));
            return LINE_OTHER;
        }
    }
    const Num n = parse_num(val, 0);
    const bool on = n.ok && n.v != 0;
    if (strcmp(key, "POS") == 0) {
        d->position_s = n.ok && n.v > 0 && n.v <= SECONDS_MAX ? static_cast<uint32_t>(n.v) : 0;
        d->position_ms = now;
    } else if (strcmp(key, "DUR") == 0) {
        d->duration_s = n.ok && n.v > 0 && n.v <= SECONDS_MAX ? static_cast<uint32_t>(n.v) : 0;
    } else if (strcmp(key, "PLAY") == 0) {
        if (on != d->playing) {
            // Punkt odniesienia paska: po pauzie nie może skoczyć o jej czas.
            d->playing = on;
            d->position_ms = now;
        }
    } else if (strcmp(key, "CRUISE") == 0) {
        d->cruise = on;
    } else if (strcmp(key, "STYLE") == 0) {
        d->style = n.ok && n.v >= 0 && n.v <= 4 ? static_cast<uint8_t>(n.v) : 0;
    } else if (strcmp(key, "THEME") == 0) {
        d->theme = n.ok && n.v >= 0 && n.v <= 2 ? static_cast<uint8_t>(n.v) : 0;
    } else if (strcmp(key, "RUN") == 0) {
        if (on && !d->running) {
            d->run_ms = now;
        }
        d->running = on;
    } else if (strcmp(key, "CALL") == 0) {
        parse_call(d, val, now);
    } else if (strcmp(key, "ALERT") == 0) {
        parse_alert(d, val);
    } else if (strcmp(key, "VIEW") == 0 && strcmp(val, "NEXT") == 0 && d->view_steps < 20) {
        d->view_steps++;
    }
    return LINE_OTHER;
}

inline bool bcm_online(const ClusterData *d, uint32_t now)
{
    return d->seen && now - d->last_rx_ms < BCM_TIMEOUT_MS;
}

// Pozycja utworu dosuwana lokalnie między kolejnymi POS.
inline uint32_t position_now(const ClusterData *d, uint32_t now)
{
    uint32_t pos = d->position_s + (d->playing ? (now - d->position_ms) / 1000u : 0u);
    return d->duration_s > 0 && pos > d->duration_s ? d->duration_s : pos;
}
