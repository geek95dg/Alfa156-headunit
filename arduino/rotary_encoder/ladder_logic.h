// ladder_logic.h — drabinka rezystorowa: tabela zmierzonych rezystancji →
// progi ADC, rozpoznanie przycisku z odczytu, kontrola tabeli.
//
// Czysta logika (bez Arduino.h) — test: test/test_ladder_logic.cpp.
// Używana przez OBA pody (A0 — adapter SWC kierownicy, A6 — panel
// z pokrętłem); każdy ma własną tabelę, własne progi i własny stan
// (press_logic.h), więc nie wpływają na siebie.
//
// Dzielnik: pull-up R_PU z pinu do 5 V, przycisk zwiera pin do masy przez R:
//   ADC = 1023 · R / (R + R_PU)        (zaokrąglone do najbliższej)
// 0 Ω w tabeli = „nie zmierzono” → próg LADDER_ADC_UNSET (przycisk nigdy
// nie pasuje). Przycisk zwierający całkiem do masy wpisz jako 1 Ω.
#pragma once
#include <stdint.h>

// Większe niż każdy odczyt ADC (0..1023) — taki próg nigdy nie pasuje.
#define LADDER_ADC_UNSET 0xFFFF
// Powyżej ~1 MΩ przycisk i tak jest nie do odróżnienia od spoczynku,
// a 1023 · R mieści się wtedy z zapasem w uint32_t.
#define LADDER_R_MAX_OHM 1000000UL

inline uint16_t ladderOhmToAdc(uint32_t r, uint32_t pullup) {
  if (r == 0 || pullup == 0 || r > LADDER_R_MAX_OHM || pullup > LADDER_R_MAX_OHM) {
    return LADDER_ADC_UNSET;
  }
  return (uint16_t)((1023UL * r + (r + pullup) / 2) / (r + pullup));
}

// Cała tabela naraz.
inline void ladderFromOhms(const uint32_t *ohms, uint16_t *values, uint8_t count,
                           uint32_t pullup) {
  for (uint8_t i = 0; i < count; i++) values[i] = ladderOhmToAdc(ohms[i], pullup);
}

// Odczyt ADC → numer przycisku (-1 = spoczynek albo nic nie pasuje).
// Spoczynek: adc > idleThreshold. Pasuje najbliższy próg w odległości
// <= tolerance; progi LADDER_ADC_UNSET są pomijane.
inline int8_t ladderMatch(int adc, const uint16_t *values, uint8_t count,
                          int tolerance, int idleThreshold) {
  if (adc < 0 || adc > idleThreshold) return -1;
  int8_t best = -1;
  int bestDiff = tolerance + 1;
  for (uint8_t i = 0; i < count; i++) {
    if (values[i] == LADDER_ADC_UNSET) continue;
    int d = adc - (int)values[i];
    if (d < 0) d = -d;
    if (d < bestDiff) {
      bestDiff = d;
      best = (int8_t)i;
    }
  }
  return bestDiff <= tolerance ? best : -1;
}

// Ile przycisków nie ma progu (nie zmierzono i nie skalibrowano).
inline uint8_t ladderUnsetCount(const uint16_t *values, uint8_t count) {
  uint8_t n = 0;
  for (uint8_t i = 0; i < count; i++) if (values[i] == LADDER_ADC_UNSET) n++;
  return n;
}

// Pierwsza para progów bliżej niż `minGap` (myliłyby się). Szukanie od
// pary (i, j) podanej na wejściu — w pętli: i = 0, j = 0, potem kolejne
// wywołania zwracają następne pary. false = nie ma więcej.
inline bool ladderNextTooClose(const uint16_t *values, uint8_t count, int minGap,
                               uint8_t &i, uint8_t &j) {
  for (; i < count; i++, j = 0) {
    if (j <= i) j = (uint8_t)(i + 1);
    for (; j < count; j++) {
      if (values[i] == LADDER_ADC_UNSET || values[j] == LADDER_ADC_UNSET) continue;
      int d = (int)values[i] - (int)values[j];
      if (d < 0) d = -d;
      if (d < minGap) return true;
    }
  }
  return false;
}

// Próg za blisko spoczynku (pull-up za duży względem rezystancji przycisku)?
inline bool ladderNearIdle(uint16_t value, int tolerance, int idleThreshold) {
  return value != LADDER_ADC_UNSET && (int)value > idleThreshold - tolerance;
}
