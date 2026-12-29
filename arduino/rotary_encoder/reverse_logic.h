// reverse_logic.h — bieg wsteczny (PC817 → D5): odczyt pinu → linia REV:.
//
// Czysta logika (bez Arduino.h) — test: test/test_reverse_logic.cpp.
//
// Włączenie jest szybkie (obraz ma być od razu), puszczenie wolniejsze:
// styk na skrzyni drga przy wrzucaniu biegu i obraz nie może migać.
// Stan idzie przy każdej zmianie i powtórnie co REV_REPORT_MS, więc BCM
// uruchomiony już na wstecznym też go pozna. Porównania czasu jako różnice
// (unsigned) — odporne na przepełnienie millis().
#pragma once
#include <stdint.h>

#define REV_ON_MS      60    // tyle musi trwać „włączony”
#define REV_OFF_MS     300   // tyle musi trwać „wyłączony”
#define REV_REPORT_MS  2000  // powtórzenie stanu

struct ReverseState {
  bool     on;          // stan przyjęty
  bool     raw;         // ostatni odczyt
  uint32_t rawAt;       // od kiedy odczyt jest niezmienny
  uint32_t sentAt;      // ostatnia wysłana linia
  bool     pending;     // zmiana czeka na wysłanie
};

inline void reverseInit(ReverseState &s, uint32_t now) {
  s.on = false;
  s.raw = false;
  s.rawAt = now;
  s.sentAt = now;
  s.pending = true;     // pierwszy stan od razu po starcie
}

// Jeden krok. true = trzeba wysłać linię REV:<s.on>; po udanym wysłaniu
// wywołaj reverseSent(). Nieudane (bufor USB pełny) ponowi następny krok.
inline bool reverseStep(ReverseState &s, bool active, uint32_t now) {
  if (active != s.raw) {
    s.raw = active;
    s.rawAt = now;
  }
  if (s.raw != s.on && (uint32_t)(now - s.rawAt) >= (uint32_t)(s.raw ? REV_ON_MS : REV_OFF_MS)) {
    s.on = s.raw;
    s.pending = true;
  }
  return s.pending || (uint32_t)(now - s.sentAt) >= (uint32_t)REV_REPORT_MS;
}

inline void reverseSent(ReverseState &s, uint32_t now) {
  s.pending = false;
  s.sentAt = now;
}
