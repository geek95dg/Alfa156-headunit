/*
 * Czujniki parkowania — logika bez wejść i wyjść (czysty C++).
 * Testy na PC: make -C arduino parking_sensors-test
 *
 * Model przewodu sygnałowego: w spoczynku stan wysoki, sterownik ściąga go na
 * chwilę do masy („strzel”), a czujnik odpowiada, ściągając go sam: najpierw
 * na czas własnego dzwonienia, potem przy każdym echu. Tak działa wiele
 * czujników 3-stykowych. Dla 602 376 to ZAŁOŻENIE: najpierw SCAN na stole
 * (docs/CZUJNIKI_PARKOWANIA.md). Dopóki nie ma nastaw, nie ma odległości.
 */
#ifndef PARKING_LOGIC_H
#define PARKING_LOGIC_H

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define PDC_CHANNELS    4
#define PDC_MAX_EDGES   24
#define PDC_WINDOW_US   20000U   // okno nasłuchu; 20 ms to ok. 3,4 m
#define PDC_MAX_CM      200      // dalej = „wolne”, zderzakowi więcej nie trzeba
#define PDC_RUN_KEEP_MS 3000UL   // cisza z BCM dłuższa niż to = koniec pomiaru

// Nastawy impulsu. widthUs == 0: nieskalibrowane, pomiar zabroniony.
struct PdcConfig {
  uint16_t widthUs;    // długość impulsu do masy
  uint8_t  pulses;     // 1 albo 2 (część czujników chce pary impulsów)
  uint16_t gapUs;      // przerwa w parze
  uint16_t blankUs;    // tyle po impulsie trwa własne dzwonienie czujnika
};

// Zapis przewodu po impulsie: stan na początku i chwile kolejnych zmian.
struct PdcTrace {
  bool     startLow;
  uint8_t  n;
  bool     overflow;              // zmian było więcej niż PDC_MAX_EDGES
  uint16_t at[PDC_MAX_EDGES];     // µs od końca impulsu, rosnąco
};

enum PdcKind : uint8_t {
  PDC_CM,       // przeszkoda, odległość w cm
  PDC_CLEAR,    // czujnik żyje, echa nie ma
  PDC_NOANS,    // żadnej zmiany na przewodzie: brak czujnika albo złe nastawy
  PDC_STUCK     // przewód cały czas w masie: zwarcie
};

struct PdcResult {
  PdcKind  kind;
  uint16_t cm;
};

// Dźwięk tam i z powrotem przy 20 °C: 58,3 µs na cm.
inline uint16_t pdcUsToCm(uint16_t us) {
  return (uint16_t)(((uint32_t)us * 10UL + 291UL) / 583UL);
}

// Zmiana nr i jest zboczem w dół (początek ściągnięcia do masy)?
inline bool pdcEdgeFalls(const PdcTrace& t, uint8_t i) {
  return ((i & 1) != 0) == t.startLow;
}

inline PdcResult pdcEvaluate(const PdcTrace& t, uint16_t blankUs) {
  PdcResult r = {PDC_CLEAR, 0};
  if (t.n == 0) {
    // Nigdy „wolne”: cisza nie dowodzi, że czujnik w ogóle działa.
    r.kind = t.startLow ? PDC_STUCK : PDC_NOANS;
    return r;
  }
  bool low = t.startLow;
  uint16_t echo = 0;
  bool found = false;
  for (uint8_t i = 0; i < t.n; i++) {
    if (t.at[i] >= blankUs) {
      if (low) {                       // dzwonienie zlane z echem: bardzo blisko
        echo = blankUs;
        found = true;
      } else {                         // pierwsza zmiana po oknie = w dół = echo
        echo = t.at[i];
        found = true;
      }
      break;
    }
    low = pdcEdgeFalls(t, i);
  }
  if (!found) {
    if (low) { r.kind = PDC_STUCK; return r; }   // został w masie do końca okna
    if (t.overflow) r.kind = PDC_NOANS;          // same zakłócenia
    return r;
  }
  uint16_t cm = pdcUsToCm(echo);
  if (cm > PDC_MAX_CM) return r;
  r.kind = PDC_CM;
  r.cm = cm;
  return r;
}

// --- Polecenia ---------------------------------------------------------------

// Liczby dziesiętne rozdzielone przecinkami, dokładnie `want` sztuk.
inline bool pdcParseNumbers(const char* s, uint16_t* out, uint8_t want) {
  for (uint8_t i = 0; i < want; i++) {
    uint32_t v = 0;
    uint8_t digits = 0;
    while (*s >= '0' && *s <= '9') {
      if (++digits > 5) return false;
      v = v * 10 + (uint32_t)(*s++ - '0');
    }
    if (digits == 0 || v > 65535UL) return false;
    out[i] = (uint16_t)v;
    if (i + 1 < want) {
      if (*s++ != ',') return false;
    }
  }
  return *s == '\0';
}

inline bool pdcConfigValid(const PdcConfig& c) {
  return c.widthUs >= 20 && c.widthUs <= 5000 &&
         (c.pulses == 1 || (c.pulses == 2 && c.gapUs >= 20 && c.gapUs <= 5000)) &&
         c.blankUs >= 300 && c.blankUs <= 5000;
}

// "CFG:200,1,0,1200" → nastawy; false = odrzucone, stare zostają.
inline bool pdcParseCfg(const char* line, PdcConfig* out) {
  uint16_t v[4];
  if (strncmp(line, "CFG:", 4) != 0 || !pdcParseNumbers(line + 4, v, 4)) return false;
  if (v[1] > 2) return false;
  PdcConfig c = {v[0], (uint8_t)v[1], v[2], v[3]};
  if (!pdcConfigValid(c)) return false;
  *out = c;
  return true;
}

// "SCAN:1" → kanał 0..3; 255 = nie to polecenie.
inline uint8_t pdcParseScan(const char* line) {
  uint16_t v;
  if (strncmp(line, "SCAN:", 5) != 0 || !pdcParseNumbers(line + 5, &v, 1)) return 255;
  return (v >= 1 && v <= PDC_CHANNELS) ? (uint8_t)(v - 1) : 255;
}

#endif
