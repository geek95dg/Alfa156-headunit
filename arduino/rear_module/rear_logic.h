/*
 * Płytka z tyłu auta (ESP32-S3) — decyzje bez wejść i wyjść (czysty C++):
 * kiedy wolno otworzyć bagażnik i kiedy płytka ma spać.
 * Testy na PC: make -C arduino rear_module-test
 */
#ifndef REAR_LOGIC_H
#define REAR_LOGIC_H

#include <stddef.h>
#include <stdint.h>
#include <string.h>

// --- Bagażnik ------------------------------------------------------------------

#define TRUNK_GUARD_MS   3000UL    // najwyżej jedno otwarcie na tyle
#define TRUNK_BOOT_MS    500UL     // po starcie płytki przekaźnik nie rusza

enum TrunkVerdict : uint8_t {
  TRUNK_OPEN,
  TRUNK_BAD_COMMAND,   // zapisano coś innego niż OPEN
  TRUNK_NOT_TRUSTED,   // telefon niesparowany kodem
  TRUNK_IGNITION,      // zapłon włączony
  TRUNK_NO_IGN_WIRE,   // nigdy nie widziano zapłonu: przewód niepodłączony
  TRUNK_TOO_SOON,
  TRUNK_NO_PHONE       // przycisk w znaczku bez sparowanego telefonu w pobliżu
};

struct TrunkRequest {
  const char* data;    // bajty z Bluetooth, bez '\0' na końcu
  size_t      len;
  bool        encrypted, authenticated, bonded;   // stan połączenia
  bool        ignitionOn;
  bool        ignitionSeen;   // zapłon był kiedyś włączony (pamięć trwała)
  bool        button;         // przycisk w znaczku zamiast zapisu OPEN
};

// Wszystkie warunki naraz. Brak przewodu zapłonu wygląda jak postój, więc
// bez dowodu, że jest podłączony, klapa się nie otwiera.
inline TrunkVerdict trunkDecide(const TrunkRequest& r, uint32_t now, bool openedBefore,
                                uint32_t lastOpen) {
  if (!(r.encrypted && r.authenticated && r.bonded)) return TRUNK_NOT_TRUSTED;
  if (!r.button && (r.len != 4 || memcmp(r.data, "OPEN", 4) != 0)) return TRUNK_BAD_COMMAND;
  if (!r.ignitionSeen) return TRUNK_NO_IGN_WIRE;
  if (r.ignitionOn) return TRUNK_IGNITION;
  if (now < TRUNK_BOOT_MS) return TRUNK_TOO_SOON;
  if (openedBefore && now - lastOpen < TRUNK_GUARD_MS) return TRUNK_TOO_SOON;
  return TRUNK_OPEN;
}

inline const char* trunkName(TrunkVerdict v) {
  switch (v) {
    case TRUNK_OPEN:        return "OPEN";
    case TRUNK_BAD_COMMAND: return "BAD_COMMAND";
    case TRUNK_NOT_TRUSTED: return "NOT_TRUSTED";
    case TRUNK_IGNITION:    return "IGNITION";
    case TRUNK_NO_IGN_WIRE: return "NO_IGN_WIRE";
    case TRUNK_NO_PHONE:    return "NO_PHONE";
    default:                return "TOO_SOON";
  }
}

// Przycisk w znaczku jest dostępny dla każdego, więc sam niczego nie otwiera:
// naciśnięcie czeka chwilę na sparowany telefon w pobliżu. Zapas jest na
// telefon, który dopiero łączy się z wybudzoną płytką.
#define BUTTON_DEBOUNCE_MS 40UL
#define BUTTON_WAIT_MS     10000UL
#define PHONE_NEAR_DBM     (-80)    // ZAŁOŻONE: sprawdź w aucie poleceniem STATUS

struct ButtonLogic {
  bool     raw, down;
  uint32_t rawAt;
  bool     waiting;
  uint32_t pressedAt;
};

inline void buttonPress(ButtonLogic& b, uint32_t now) { b.waiting = true; b.pressedAt = now; }

// Liczy się tylko wciśnięcie; trzymany albo zwarty przycisk nie powtarza.
inline void buttonStep(ButtonLogic& b, uint32_t now, bool raw) {
  if (raw != b.raw) { b.raw = raw; b.rawAt = now; }
  if (b.raw != b.down && now - b.rawAt >= BUTTON_DEBOUNCE_MS) {
    b.down = b.raw;
    if (b.down) buttonPress(b, now);
  }
}

inline bool buttonExpired(const ButtonLogic& b, uint32_t now) {
  return b.waiting && now - b.pressedAt >= BUTTON_WAIT_MS;
}

// --- Zasilanie na postoju --------------------------------------------------------

#define POWER_FULL_MS     (24UL * 3600UL * 1000UL)  // tyle po zgaszeniu Bluetooth bez przerw
#define POWER_LOW_MV      11900    // akumulator rozruchowy: poniżej śpimy
#define POWER_OK_MV       12200    // powyżej znowu słuchamy (histereza)
#define POWER_NO_WIRE_MV  6000     // dzielnik niepodłączony: nie ma czego oceniać
#define POWER_LOW_HOLD_MS 60000UL

enum PowerMode : uint8_t {
  POWER_AWAKE,    // wszystko działa
  POWER_SAVER,    // krótkie okna Bluetooth między drzemkami
  POWER_HOLD      // słaby akumulator: śpij, obudzi zapłon
};

struct PowerLogic {
  bool     saver;       // przeżywa drzemkę
  bool     hold;        // jak wyżej
  bool     low;
  uint32_t lowSince;
  uint32_t offSince;
};

// Po zimnym starcie i po każdym wybudzeniu: millis() liczy od zera.
inline void powerWake(PowerLogic& p, uint32_t now) {
  p.low = false;
  p.lowSince = now;
  p.offSince = now;
}

inline PowerMode powerStep(PowerLogic& p, uint32_t now, bool ignitionOn, uint16_t battMv) {
  if (ignitionOn) {
    p.saver = p.hold = p.low = false;
    p.offSince = now;
    return POWER_AWAKE;
  }
  const bool wired = battMv >= POWER_NO_WIRE_MV;
  if (p.hold) {
    if (wired && battMv < POWER_OK_MV) return POWER_HOLD;
    p.hold = false;
  }
  if (wired && battMv < POWER_LOW_MV) {
    if (!p.low) { p.low = true; p.lowSince = now; }
    // W oszczędzaniu płytka nie czuwa minutę, więc decyduje od razu.
    if (p.saver || now - p.lowSince >= POWER_LOW_HOLD_MS) {
      p.hold = true;
      return POWER_HOLD;
    }
  } else {
    p.low = false;
  }
  if (!p.saver && now - p.offSince >= POWER_FULL_MS) p.saver = true;
  return p.saver ? POWER_SAVER : POWER_AWAKE;
}

#endif
