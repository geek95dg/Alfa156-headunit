/*
 * BCM v8.7 — logika Nano #1 (output_controller): szyby, HM-10, walidacja
 *
 * Czysty C++ bez Arduino: same decyzje, zero I/O. Sketch podaje czas, kody
 * z pilota i znaki z HM-10, a potem ustawia przekaźniki według wyniku.
 * Testy na PC (g++), bez płytki:
 *
 *   make -C arduino output_controller-test
 *
 * CZAS: uint32_t i porównania WYŁĄCZNIE przez różnicę (uint32_t)(now - start).
 * Nano jest zasilane stale, więc millis() przepełnia się co ~49,7 dnia.
 * Uwaga: `now` musi być jednym odczytem millis() na obieg loop(). Start
 * wzięty z późniejszego millis() dałby różnicę „ujemną”, czyli ogromną,
 * i każdy limit czasu mijałby od razu.
 */
#pragma once

#include <stdint.h>
#include <string.h>

#define WINDOW_RELEASE_MS     250UL    // brak kodu przez tyle = przycisk puszczony
#define WINDOW_MAX_HOLD_MS    8000UL   // najdłuższa ciągła praca silnika szyby
#define WINDOW_REVERSE_MS     300UL    // przerwa przed zmianą kierunku silnika
#define TAG_FRESH_MS          10000UL  // tak długo tag BLE liczy się jako „obecny”

#define BLE_RSSI_NONE         (-127)   // brak odczytu (HM-10 też tak zgłasza błąd)
#define BLE_RSSI_MIN          (-120)   // zakres progu przyjmowany z set_ble_rssi
#define BLE_RSSI_MAX          (-20)

static inline bool timeElapsed(uint32_t now, uint32_t start, uint32_t duration) {
  return (uint32_t)(now - start) >= duration;
}

// ── szyby ────────────────────────────────────────────────────────────────
//
// Maska bitowa: bit = numer z WindowSlot w sketchu. Parzysty bit = GÓRA,
// następny (nieparzysty) = DÓŁ tej samej szyby.

#define WINDOW_COUNT      4
#define WINDOW_UP_MASK    0x55
#define WINDOW_DOWN_MASK  0xAA

// Jeden przycisk pilota może być nauczony dla kilku szyb, ale nigdy dla obu
// kierunków tej samej — taka szyba wypada z maski (oba przekaźniki naraz).
static inline uint8_t windowSafeMask(uint8_t mask) {
  uint8_t both = (uint8_t)((mask & WINDOW_UP_MASK) & ((mask & WINDOW_DOWN_MASK) >> 1));
  return (uint8_t)(mask & (uint8_t)~(both | (uint8_t)(both << 1)));
}

struct WindowCtl {
  uint8_t  active;                  // przekaźniki, które mają być załączone
  bool     pressed;                 // trwa naciśnięcie (kod wciąż przychodzi)
  bool     cut;                     // limit 8 s minął: czekamy na puszczenie
  bool     deniedReported;          // odmowa zgłoszona raz na naciśnięcie
  uint32_t code;                    // kod trwającego naciśnięcia
  uint32_t lastSeen;
  uint32_t startedAt;               // od kiedy pracuje pierwszy silnik
  uint8_t  restMask;                // kierunki wyłączone przed chwilą...
  uint32_t restSince[WINDOW_COUNT]; // ...i kiedy (przerwa przed nawrotem)
};

static inline void windowInit(WindowCtl& w) { memset(&w, 0, sizeof(w)); }

static inline void windowOff(WindowCtl& w, uint32_t now) {
  for (uint8_t i = 0; i < WINDOW_COUNT; i++) {
    uint8_t pair = (uint8_t)(0x03 << (2 * i));
    if (w.active & pair) {
      w.restMask = (uint8_t)((w.restMask & (uint8_t)~pair) | (w.active & pair));
      w.restSince[i] = now;
    }
  }
  w.active = 0;
}

// Wołane raz na obieg loop(), PRZED windowCode(): puszczenie i limit czasu.
static inline void windowTick(WindowCtl& w, uint32_t now) {
  for (uint8_t i = 0; i < WINDOW_COUNT; i++) {
    uint8_t pair = (uint8_t)(0x03 << (2 * i));
    if ((w.restMask & pair) && timeElapsed(now, w.restSince[i], WINDOW_REVERSE_MS)) {
      w.restMask &= (uint8_t)~pair;
    }
  }
  if (!w.pressed) return;
  if (timeElapsed(now, w.lastSeen, WINDOW_RELEASE_MS)) {
    windowOff(w, now);
    w.pressed = false;
    w.cut = false;
    w.deniedReported = false;
  } else if (w.active && timeElapsed(now, w.startedAt, WINDOW_MAX_HOLD_MS)) {
    // Bez `cut` następna powtórka kodu załączyłaby silnik od nowa i limit
    // 8 s niczego by nie ograniczał (zacięty przycisk pilota).
    windowOff(w, now);
    w.cut = true;
  }
}

// Kod zużyty na naukę przycisku: to samo naciśnięcie nie może od razu ruszyć
// szybą, silnik zareaguje dopiero po puszczeniu i ponownym naciśnięciu.
static inline void windowConsume(WindowCtl& w, uint32_t now, uint32_t code) {
  windowOff(w, now);
  w.pressed = true;
  w.cut = true;
  w.code = code;
  w.lastSeen = now;
}

// Odebrany znany kod. `slots` — wszystkie sloty z tym kodem, `downAllowed` —
// czy wolno opuszczać (tag BLE obecny albo polityka wyłączona).
// Zwraca true raz na naciśnięcie, gdy opuszczanie zostało odrzucone.
static inline bool windowCode(WindowCtl& w, uint32_t now, uint32_t code,
                              uint8_t slots, bool downAllowed) {
  if (w.pressed && w.code != code) {
    windowOff(w, now);
    w.pressed = false;
  }
  if (!w.pressed) {
    w.pressed = true;
    w.cut = false;
    w.deniedReported = false;
    w.code = code;
  }
  w.lastSeen = now;
  if (w.cut) return false;

  uint8_t want = windowSafeMask(slots);
  bool denied = false;
  // Szyba, która już jedzie w dół, dokończy ruch, nawet gdy tag przestał być
  // „świeży” w jego trakcie — sprawdzamy tylko nowe załączenia.
  if (!downAllowed && (want & WINDOW_DOWN_MASK & (uint8_t)~w.active)) {
    want &= (uint8_t)(WINDOW_UP_MASK | w.active);
    denied = !w.deniedReported;
    w.deniedReported = true;
  }
  // Przerwa przed nawrotem: kierunek przeciwny do właśnie wyłączonego czeka.
  // Pilot powtarza kod, więc silnik ruszy przy pierwszej powtórce po przerwie.
  uint8_t blocked = (uint8_t)(((w.restMask & WINDOW_UP_MASK) << 1) |
                              ((w.restMask & WINDOW_DOWN_MASK) >> 1));
  want &= (uint8_t)~blocked;
  if (want && !w.active) w.startedAt = now;
  w.active |= want;
  return denied;
}

// ── obecność tagu BLE ────────────────────────────────────────────────────

struct TagPresence {
  bool     seen;
  uint32_t at;
};

static inline void tagSeen(TagPresence& t, uint32_t now) { t.seen = true; t.at = now; }

// Wołane co obieg: kasuje przeterminowany odczyt, żeby po przepełnieniu
// millis() stary znacznik nie wyglądał znów na świeży.
static inline void tagTick(TagPresence& t, uint32_t now) {
  if (t.seen && timeElapsed(now, t.at, TAG_FRESH_MS)) t.seen = false;
}

// ── walidacja ────────────────────────────────────────────────────────────

static inline int8_t hexNibble(char c) {
  if (c >= '0' && c <= '9') return (int8_t)(c - '0');
  if (c >= 'A' && c <= 'F') return (int8_t)(c - 'A' + 10);
  if (c >= 'a' && c <= 'f') return (int8_t)(c - 'a' + 10);
  return -1;
}

// Same 00 (brak) albo same FF (skasowany EEPROM) to nie jest adres tagu.
static inline bool macUsable(const uint8_t* mac) {
  bool zeros = true, ones = true;
  for (uint8_t i = 0; i < 6; i++) {
    if (mac[i] != 0x00) zeros = false;
    if (mac[i] != 0xFF) ones = false;
  }
  return !zeros && !ones;
}

// Dokładnie 12 cyfr szesnastkowych. `out` zmienia się tylko przy sukcesie.
static inline bool parseMac(const char* text, uint8_t* out) {
  uint8_t mac[6];
  for (uint8_t i = 0; i < 12; i++) {
    int8_t n = hexNibble(text[i]);      // '\0' też daje -1, więc nie wyjdziemy za napis
    if (n < 0) return false;
    if (i & 1) mac[i / 2] = (uint8_t)(mac[i / 2] | n);
    else       mac[i / 2] = (uint8_t)(n << 4);
  }
  if (text[12] != '\0') return false;
  memcpy(out, mac, 6);
  return true;
}

static inline bool rssiThresholdValid(long value) {
  return value >= BLE_RSSI_MIN && value <= BLE_RSSI_MAX;
}

// "-67" / "-067" → -67; cokolwiek innego → BLE_RSSI_NONE.
static inline int8_t parseRssi(const char* text) {
  if (text[0] != '-') return BLE_RSSI_NONE;
  int value = 0;
  uint8_t digits = 0;
  for (const char* p = text + 1; *p; p++) {
    if (*p < '0' || *p > '9' || ++digits > 3) return BLE_RSSI_NONE;
    value = value * 10 + (*p - '0');
  }
  if (digits == 0 || value == 0 || value >= 127) return BLE_RSSI_NONE;
  return (int8_t)-value;
}

// ── strumieniowy parser odpowiedzi HM-10 na AT+DISC? ─────────────────────
//
// Zależnie od wersji firmware ten sam skan wygląda tak:
//   OK+DISCSOK+DIS0:001122334455OK+RSSI:-067OK+DISCE        (bez końców linii)
//   OK+DISC:001122334455\r\nOK+RSSI:-67\r\n
//   OK+DIS0:001122334455:RSSI:-67\r\n
// Dlatego tokeny kończy ':', koniec linii ALBO początek następnego „OK+”.
// RSSI należy do ostatniego adresu; nowy rekord DIS* bez RSSI kasuje
// poprzedni adres, więc urządzenie nie dostanie cudzego poziomu sygnału.

enum Hm10Key { HM10_OTHER = 0, HM10_DIS, HM10_RSSI };

struct Hm10Parser {
  char    token[16];       // najdłuższy potrzebny: 12 znaków MAC + „OK+”
  uint8_t len;
  bool    overflow;        // token za długi (nazwa urządzenia) — pominięty
  uint8_t okMatched;       // ile znaków „OK+” właśnie przyszło
  uint8_t key;             // Hm10Key
  bool    macPending;
  uint8_t mac[6];          // para gotowa, gdy funkcja zwróci true
  int8_t  rssi;
};

static inline void hm10Reset(Hm10Parser& p) { memset(&p, 0, sizeof(p)); }

// Zamyka bieżący token. true = p.mac i p.rssi to kompletny rekord.
static inline bool hm10EndToken(Hm10Parser& p) {
  bool ready = false;
  p.token[p.len] = '\0';
  if (!p.overflow && p.len > 0) {
    uint8_t mac[6];
    if (p.key == HM10_RSSI) {
      int8_t rssi = parseRssi(p.token);
      if (p.macPending && rssi != BLE_RSSI_NONE) {
        p.rssi = rssi;
        ready = true;
      }
      p.macPending = false;
      p.key = HM10_OTHER;
    } else if (!strcmp(p.token, "RSSI")) {
      p.key = HM10_RSSI;
    } else if (!strncmp(p.token, "DIS", 3)) {
      p.key = HM10_DIS;
      p.macPending = false;
    } else if (p.key == HM10_DIS && parseMac(p.token, mac)) {
      memcpy(p.mac, mac, 6);
      p.macPending = true;
    } else if (!strcmp(p.token, "NAME")) {
      p.key = HM10_OTHER;
    }
  }
  p.len = 0;
  p.overflow = false;
  return ready;
}

static inline bool hm10Feed(Hm10Parser& p, char c) {
  if (c == '\r' || c == '\n' || c == ':') {
    p.okMatched = 0;
    return hm10EndToken(p);
  }
  if (p.len < sizeof(p.token) - 1) p.token[p.len++] = c;
  else p.overflow = true;

  if (c == 'O') p.okMatched = 1;
  else if (c == 'K' && p.okMatched == 1) p.okMatched = 2;
  else if (c == '+' && p.okMatched == 2) {
    p.okMatched = 0;
    if (!p.overflow) p.len = (uint8_t)(p.len - 3);     // bez „OK+”
    return hm10EndToken(p);
  } else p.okMatched = 0;
  return false;
}

// Koniec skanu: ostatni rekord mógł przyjść bez żadnego znaku na końcu.
static inline bool hm10Finish(Hm10Parser& p) {
  p.okMatched = 0;
  return hm10EndToken(p);
}
