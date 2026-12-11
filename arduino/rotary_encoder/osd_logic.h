// osd_logic.h — kolejka „naciśnięć” przycisków OSD płytki ekranu przez PC817.
//
// Czysta logika (bez Arduino.h) — test na hoście: test/test_osd_logic.cpp.
//
// Płytka głównego ekranu („10.1" LCD Display-G”) ma przyciski OSD; Left/Up
// i Right/Down zmieniają jasność podświetlenia BEZ wchodzenia w menu.
// Pro Micro „naciska” je transoptorem PC817 (tranzystor równolegle do
// switcha). Ta kolejka pilnuje, żeby:
// - każde naciśnięcie trwało dokładnie pressMs, a przerwa po nim gapMs
//   (płytka liczy krótkie naciśnięcia; za krótkie gubi, za długie może
//   włączyć auto-repeat);
// - nigdy nie były „wciśnięte” dwa przyciski naraz;
// - nowe polecenie w trakcie pracy było ODRZUCANE (BUSY), a nie doklejane —
//   host wie dokładnie, ile kroków poszło;
// - liczba naciśnięć w jednym poleceniu była ograniczona (OSD_MAX_COUNT);
// - kolejka była nieblokująca: osdStep() woła się z loop() z millis()
//   i zwraca, który przycisk ma być teraz „wciśnięty”;
// - czas naciśnięcia liczył się od chwili, gdy wyjście NAPRAWDĘ poszło HIGH
//   (pierwsze osdStep() po osdStart()), a nie od przyjęcia polecenia —
//   inaczej opóźniona pętla (I2C, wydruk) skróciłaby pierwsze naciśnięcie
//   poniżej debounce'u płytki, host policzyłby krok, którego nie było,
//   i licznik jasności by się rozjechał.
//
// Czas jako uint32_t i różnice `now - t` — odporne na przepełnienie millis().
#pragma once
#include <stdint.h>

// Domyślne czasy (ms). 80/120 — pewnie łapane przez typowy mikrokontroler
// płytki OSD (debounce ~20–50 ms), a 64 kroki trwają 12,8 s.
#ifndef OSD_PRESS_MS_DEFAULT
#define OSD_PRESS_MS_DEFAULT 80
#endif
#ifndef OSD_GAP_MS_DEFAULT
#define OSD_GAP_MS_DEFAULT 120
#endif
// Przerwa między dwoma odcinkami OSD TEST (ciemniej → jaśniej): dość długa,
// żeby było widać zmianę na ekranie.
#ifndef OSD_TEST_PAUSE_MS
#define OSD_TEST_PAUSE_MS 1000
#endif

// Granice (polecenia spoza nich są odrzucane — także `OSD T`).
#define OSD_MAX_COUNT     64     // naciśnięć w jednym poleceniu
#define OSD_PRESS_MS_MIN  30
#define OSD_PRESS_MS_MAX  500
#define OSD_GAP_MS_MIN    50
#define OSD_GAP_MS_MAX    2000

enum OsdKey : uint8_t {
  OSD_KEY_NONE   = 0,
  OSD_KEY_UP     = 1,   // jaśniej
  OSD_KEY_DN     = 2,   // ciemniej
  OSD_KEY_POWER  = 3,   // przycisk Power płytki (opcja FEATURE_OSD_POWER)
};

enum OsdResult : uint8_t {
  OSD_OK        = 0,
  OSD_ERR_BUSY  = 1,   // kolejka pracuje — najpierw OSD STOP albo czekaj
  OSD_ERR_RANGE = 2,   // liczba / czas poza granicami
  OSD_ERR_KEY   = 3,   // nieznany przycisk
};

enum OsdPhase : uint8_t { OSD_IDLE = 0, OSD_PRESS = 1, OSD_GAP = 2 };

struct OsdQueue {
  uint8_t  key;         // przycisk bieżącego odcinka
  uint8_t  remaining;   // naciśnięć do zrobienia w bieżącym odcinku (z bieżącym)
  uint8_t  nextKey;     // drugi odcinek (tylko OSD TEST), 0 = brak
  uint8_t  nextCount;
  uint8_t  phase;       // OsdPhase
  bool     finished;    // właśnie skończyła — sketch wypisze "OSD:IDLE 0"
  bool     driven;      // PRESS: wyjście już HIGH, q.t = początek naciśnięcia
  uint32_t t;           // początek bieżącej fazy
  uint32_t gapNow;      // długość bieżącej przerwy (gapMs albo pauza TEST)
  uint16_t pressMs;
  uint16_t gapMs;
};

inline void osdInit(OsdQueue &q) {
  q.key = OSD_KEY_NONE;
  q.remaining = 0;
  q.nextKey = OSD_KEY_NONE;
  q.nextCount = 0;
  q.phase = OSD_IDLE;
  q.finished = false;
  q.driven = false;
  q.t = 0;
  q.gapNow = OSD_GAP_MS_DEFAULT;
  q.pressMs = OSD_PRESS_MS_DEFAULT;
  q.gapMs = OSD_GAP_MS_DEFAULT;
}

inline bool osdBusy(const OsdQueue &q) { return q.phase != OSD_IDLE; }

// Ile naciśnięć jeszcze zostało (z bieżącym i z drugim odcinkiem).
inline uint8_t osdRemaining(const OsdQueue &q) {
  if (q.phase == OSD_IDLE) return 0;
  // W przerwie bieżące naciśnięcie jest już odliczone.
  return (uint8_t)(q.remaining + q.nextCount);
}

inline bool osdValidKey(uint8_t k) {
  return k == OSD_KEY_UP || k == OSD_KEY_DN || k == OSD_KEY_POWER;
}

// `n` naciśnięć `key`. Odrzuca, gdy kolejka pracuje albo n poza 1..64.
// Power ma limit 1 (dwa naciśnięcia = włącz/wyłącz — nigdy seria).
inline OsdResult osdStart(OsdQueue &q, uint8_t key, uint16_t n, uint32_t now) {
  if (!osdValidKey(key)) return OSD_ERR_KEY;
  if (n < 1 || n > OSD_MAX_COUNT) return OSD_ERR_RANGE;
  if (key == OSD_KEY_POWER && n != 1) return OSD_ERR_RANGE;
  if (osdBusy(q)) return OSD_ERR_BUSY;
  q.key = key;
  q.remaining = (uint8_t)n;
  q.nextKey = OSD_KEY_NONE;
  q.nextCount = 0;
  q.phase = OSD_PRESS;
  q.finished = false;
  q.driven = false;    // zegar naciśnięcia rusza przy pierwszym osdStep()
  q.t = now;
  return OSD_OK;
}

// OSD TEST: jedno „ciemniej”, pauza, jedno „jaśniej” — jasność wraca tam,
// gdzie była (o ile nie stała na minimum: wtedy pierwszy krok nic nie zmieni).
inline OsdResult osdStartTest(OsdQueue &q, uint32_t now) {
  OsdResult r = osdStart(q, OSD_KEY_DN, 1, now);
  if (r != OSD_OK) return r;
  q.nextKey = OSD_KEY_UP;
  q.nextCount = 1;
  return OSD_OK;
}

// Natychmiastowe zatrzymanie: wyjście puszczone, kolejka pusta. Zwraca, ile
// naciśnięć przepadło. Nie ustawia `finished` (sketch odpowiada sam).
inline uint8_t osdStop(OsdQueue &q) {
  uint8_t dropped = osdRemaining(q);
  q.key = OSD_KEY_NONE;
  q.remaining = 0;
  q.nextKey = OSD_KEY_NONE;
  q.nextCount = 0;
  q.phase = OSD_IDLE;
  q.finished = false;
  q.driven = false;
  return dropped;
}

// Nowe czasy — tylko na postoju kolejki i w granicach.
inline OsdResult osdSetTiming(OsdQueue &q, uint16_t pressMs, uint16_t gapMs) {
  if (pressMs < OSD_PRESS_MS_MIN || pressMs > OSD_PRESS_MS_MAX
      || gapMs < OSD_GAP_MS_MIN || gapMs > OSD_GAP_MS_MAX) return OSD_ERR_RANGE;
  if (osdBusy(q)) return OSD_ERR_BUSY;
  q.pressMs = pressMs;
  q.gapMs = gapMs;
  return OSD_OK;
}

// Jeden krok maszyny stanów. Zwraca przycisk, który ma być TERAZ wciśnięty
// (OSD_KEY_NONE = wszystkie wyjścia LOW). Wynik trzeba od razu przyłożyć
// do pinów (osdApply) — pierwsze wywołanie po osdStart() startuje zegar
// naciśnięcia. Po ostatniej przerwie ustawia q.finished (jednorazowo —
// sketch go kasuje po wypisaniu statusu).
inline uint8_t osdStep(OsdQueue &q, uint32_t now) {
  if (q.phase == OSD_PRESS) {
    if (!q.driven) {               // wyjście idzie HIGH dopiero teraz
      q.driven = true;
      q.t = now;
      return q.key;
    }
    if ((uint32_t)(now - q.t) < q.pressMs) return q.key;
    // koniec naciśnięcia → przerwa (wyjście puszczone od tej chwili)
    q.remaining--;
    q.phase = OSD_GAP;
    q.t = now;
    q.gapNow = (q.remaining == 0 && q.nextCount > 0)
        ? (uint32_t)OSD_TEST_PAUSE_MS : (uint32_t)q.gapMs;
    return OSD_KEY_NONE;
  }
  if (q.phase == OSD_GAP) {
    if ((uint32_t)(now - q.t) < q.gapNow) return OSD_KEY_NONE;
    if (q.remaining == 0 && q.nextCount > 0) {     // drugi odcinek (TEST)
      q.key = q.nextKey;
      q.remaining = q.nextCount;
      q.nextKey = OSD_KEY_NONE;
      q.nextCount = 0;
    }
    if (q.remaining > 0) {
      q.phase = OSD_PRESS;
      q.driven = true;             // zwracamy key — sketch przykłada go teraz
      q.t = now;
      return q.key;
    }
    q.phase = OSD_IDLE;
    q.key = OSD_KEY_NONE;
    q.finished = true;
  }
  return OSD_KEY_NONE;
}
