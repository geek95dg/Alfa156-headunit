// cmd_parse.h — polecenia z portu szeregowego: składanie linii i ścisła
// biała lista. Czysta logika (bez Arduino.h) — test: test/test_cmd_parse.cpp.
//
// Port szeregowy Pro Micro (USB CDC) czyta host BCM i człowiek z Serial
// Monitora. Obu traktujemy jak niezaufane źródło:
// - linia ma najwyżej CMD_MAX_LEN znaków; dłuższa jest w całości odrzucana
//   (aż do końca linii), a nie obcinana — obcięte „OSD UP 64” mogłoby być
//   innym poprawnym poleceniem;
// - dozwolone są tylko drukowalne znaki ASCII (0x20..0x7E); bajt spoza
//   zakresu unieważnia całą linię;
// - słowa kluczowe bez względu na wielkość liter, rozdzielone spacjami;
// - liczby: same cyfry dziesiętne, najwyżej 4, bez znaku; zakres sprawdza
//   parser (OSD) — poza zakresem = błąd, nigdy „przycięcie”;
// - każde nieznane / niepełne / nadmiarowe słowo = błąd (cmdParse → false);
// - limit tempa (CmdRate): najwyżej CMD_RATE_MAX poleceń na CMD_RATE_WINDOW_MS.
//
// Polecenia (pełna lista z opisem: nagłówek rotary_encoder.ino i HELP):
//   HELP  VER?  VAL  VAL2  ADC  ADC2  CAL  CAL2  RESET  RESET2  LUX?  GAUGE?
//   OSD UP [n]  OSD DN [n]  OSD STOP  OSD?  OSD TEST  OSD T <press> <gap>
//   OSD PWR  OSD HOLD UP|DN <ms>
#pragma once
#include <stdint.h>
#include "osd_logic.h"

#define CMD_MAX_LEN 24           // najdłuższe poprawne: "OSD T 500 2000" (14)
#define CMD_RATE_MAX 10          // poleceń ...
#define CMD_RATE_WINDOW_MS 1000  // ... na sekundę

enum CmdType : uint8_t {
  CMD_INVALID = 0,
  CMD_HELP, CMD_VER, CMD_VAL, CMD_VAL2, CMD_ADC, CMD_ADC2,
  CMD_CAL, CMD_CAL2, CMD_RESET, CMD_RESET2, CMD_LUX, CMD_GAUGE,
  CMD_OSD_UP, CMD_OSD_DN, CMD_OSD_STOP, CMD_OSD_STATUS, CMD_OSD_TEST,
  CMD_OSD_TIMING, CMD_OSD_PWR, CMD_OSD_HOLD_UP, CMD_OSD_HOLD_DN,
};

enum CmdError : uint8_t {
  CMD_ERR_NONE = 0,
  CMD_ERR_UNKNOWN = 1,   // nie ma takiego polecenia
  CMD_ERR_ARG = 2,       // polecenie znane, argument zły / poza zakresem
};

struct Command {
  uint8_t  type;     // CmdType
  uint8_t  error;    // CmdError (gdy type == CMD_INVALID)
  uint16_t a;        // OSD UP/DN: liczba naciśnięć; OSD T: press ms;
                     // OSD HOLD: czas przytrzymania ms
  uint16_t b;        // OSD T: gap ms
};

// --- składanie linii -------------------------------------------------------

enum LineStatus : uint8_t {
  LINE_NONE = 0,     // linia jeszcze niegotowa (albo pusta — ignorowana)
  LINE_READY = 1,    // r.buf zawiera linię zakończoną '\0'
  LINE_TOO_LONG = 2, // linia przekroczyła CMD_MAX_LEN — odrzucona
  LINE_BAD = 3,      // znak spoza drukowalnego ASCII — odrzucona
};

struct LineReader {
  char    buf[CMD_MAX_LEN + 1];
  uint8_t len;
  bool    overflow;
  bool    bad;
};

inline void lineInit(LineReader &r) {
  r.len = 0;
  r.overflow = false;
  r.bad = false;
  r.buf[0] = '\0';
}

// Jeden bajt z portu. '\r' i '\n' kończą linię (CRLF z Serial Monitora daje
// po prostu pustą drugą linię, którą ignorujemy).
inline LineStatus lineFeed(LineReader &r, int c) {
  if (c == '\n' || c == '\r') {
    LineStatus st = LINE_NONE;
    if (r.overflow) st = LINE_TOO_LONG;
    else if (r.bad) st = LINE_BAD;
    else if (r.len > 0) st = LINE_READY;
    // r.buf jest zakończone '\0' po każdym znaku; pusta linia go nie rusza
    // (CRLF: „\n” po „\r” nie kasuje gotowej linii).
    r.len = 0;
    r.overflow = false;
    r.bad = false;
    return st;
  }
  if (c < 0x20 || c > 0x7E) {
    r.bad = true;
    return LINE_NONE;
  }
  if (r.len >= CMD_MAX_LEN) {
    r.overflow = true;
    return LINE_NONE;
  }
  r.buf[r.len++] = (char)c;
  r.buf[r.len] = '\0';
  return LINE_NONE;
}

// --- limit tempa ------------------------------------------------------------

struct CmdRate {
  uint32_t windowStart;
  uint8_t  count;
  bool     warned;   // "ERR:RATE" już wysłany w tym oknie
};

inline void rateInit(CmdRate &r, uint32_t now) {
  r.windowStart = now;
  r.count = 0;
  r.warned = false;
}

// true = polecenie można wykonać. Okno stałe (prostsze niż kubełek, a przy
// 10/s wystarcza: host wysyła pojedyncze polecenia).
inline bool rateAllow(CmdRate &r, uint32_t now) {
  if ((uint32_t)(now - r.windowStart) >= CMD_RATE_WINDOW_MS) {
    r.windowStart = now;
    r.count = 0;
    r.warned = false;
  }
  if (r.count >= CMD_RATE_MAX) return false;
  r.count++;
  return true;
}

// --- parser -------------------------------------------------------------------

inline char cmdUpper(char c) { return (c >= 'a' && c <= 'z') ? (char)(c - 32) : c; }

// Słowo [s, s+n) równe `kw` (kw wielkimi literami)?
inline bool cmdWordIs(const char *s, uint8_t n, const char *kw) {
  uint8_t i = 0;
  for (; i < n; i++) {
    if (kw[i] == '\0' || cmdUpper(s[i]) != kw[i]) return false;
  }
  return kw[i] == '\0';
}

// Liczba: 1..5 cyfr (do 65535), bez znaku i bez zer wiodących (poza samym „0”).
inline bool cmdNumber(const char *s, uint8_t n, uint16_t &out) {
  if (n < 1 || n > 5) return false;
  if (n > 1 && s[0] == '0') return false;
  uint32_t v = 0;
  for (uint8_t i = 0; i < n; i++) {
    if (s[i] < '0' || s[i] > '9') return false;
    v = v * 10 + (uint32_t)(s[i] - '0');
  }
  if (v > 65535UL) return false;
  out = (uint16_t)v;
  return true;
}

#define CMD_MAX_WORDS 5          // OSD T <p> <g> + jedno nadmiarowe (→ ERR:ARG)

// Linia → polecenie. false = odrzucone (c.error mówi dlaczego).
inline bool cmdParse(const char *line, Command &c) {
  c.type = CMD_INVALID;
  c.error = CMD_ERR_UNKNOWN;
  c.a = 0;
  c.b = 0;

  const char *w[CMD_MAX_WORDS];
  uint8_t wl[CMD_MAX_WORDS];
  uint8_t nw = 0;
  const char *p = line;
  uint8_t guard = 0;
  while (*p && guard++ <= CMD_MAX_LEN) {
    if (*p == ' ') { p++; continue; }
    if (nw >= CMD_MAX_WORDS) return false;        // za dużo słów
    w[nw] = p;
    uint8_t n = 0;
    while (p[n] && p[n] != ' ' && n < CMD_MAX_LEN) n++;
    wl[nw++] = n;
    p += n;
  }
  if (nw == 0) return false;

  if (nw == 1) {
    static const struct { const char *kw; uint8_t type; } ONE[] = {
      {"HELP", CMD_HELP}, {"?", CMD_HELP}, {"VER?", CMD_VER},
      {"VAL", CMD_VAL}, {"VAL2", CMD_VAL2}, {"ADC", CMD_ADC}, {"ADC2", CMD_ADC2},
      {"CAL", CMD_CAL}, {"CAL2", CMD_CAL2}, {"RESET", CMD_RESET},
      {"RESET2", CMD_RESET2}, {"LUX?", CMD_LUX}, {"GAUGE?", CMD_GAUGE},
      {"OSD?", CMD_OSD_STATUS},
    };
    for (uint8_t i = 0; i < sizeof(ONE) / sizeof(ONE[0]); i++) {
      if (cmdWordIs(w[0], wl[0], ONE[i].kw)) {
        c.type = ONE[i].type;
        c.error = CMD_ERR_NONE;
        return true;
      }
    }
    return false;
  }

  if (!cmdWordIs(w[0], wl[0], "OSD")) return false;
  c.error = CMD_ERR_ARG;                           // od tu polecenie OSD …

  if (cmdWordIs(w[1], wl[1], "UP") || cmdWordIs(w[1], wl[1], "DN")) {
    uint8_t type = cmdWordIs(w[1], wl[1], "UP") ? CMD_OSD_UP : CMD_OSD_DN;
    uint16_t n = 1;                                // „OSD UP” = jeden krok
    if (nw > 3) return false;
    if (nw == 3 && !cmdNumber(w[2], wl[2], n)) return false;
    if (n < 1 || n > OSD_MAX_COUNT) return false;
    c.type = type;
    c.a = n;
  } else if (cmdWordIs(w[1], wl[1], "STOP")) {
    if (nw != 2) return false;
    c.type = CMD_OSD_STOP;
  } else if (cmdWordIs(w[1], wl[1], "TEST")) {
    if (nw != 2) return false;
    c.type = CMD_OSD_TEST;
  } else if (cmdWordIs(w[1], wl[1], "PWR")) {
    if (nw != 2) return false;
    c.type = CMD_OSD_PWR;
  } else if (cmdWordIs(w[1], wl[1], "HOLD")) {
    uint16_t ms = 0;                               // czas zawsze jawnie
    if (nw != 4 || !cmdNumber(w[3], wl[3], ms)) return false;
    if (ms < OSD_HOLD_MS_MIN || ms > OSD_HOLD_MS_MAX) return false;
    if (cmdWordIs(w[2], wl[2], "UP")) c.type = CMD_OSD_HOLD_UP;
    else if (cmdWordIs(w[2], wl[2], "DN")) c.type = CMD_OSD_HOLD_DN;
    else return false;
    c.a = ms;
  } else if (cmdWordIs(w[1], wl[1], "T")) {
    uint16_t pr = 0, gp = 0;
    if (nw != 4) return false;
    if (!cmdNumber(w[2], wl[2], pr) || !cmdNumber(w[3], wl[3], gp)) return false;
    if (pr < OSD_PRESS_MS_MIN || pr > OSD_PRESS_MS_MAX
        || gp < OSD_GAP_MS_MIN || gp > OSD_GAP_MS_MAX) return false;
    c.type = CMD_OSD_TIMING;
    c.a = pr;
    c.b = gp;
  } else {
    c.error = CMD_ERR_UNKNOWN;
    return false;
  }
  c.error = CMD_ERR_NONE;
  return true;
}
