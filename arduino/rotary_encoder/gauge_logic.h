// gauge_logic.h — podgląd wskaźników paliwa i temperatury (zegary na konsoli
// środkowej zostają): mediana próbek i przeliczenie na napięcie w aucie.
//
// Czysta logika (bez Arduino.h) — test: test/test_gauge_logic.cpp.
//
// Każde wejście (A3 paliwo, A10 temperatura, A9 zasilanie wskaźników) ma
// dzielnik 100 kΩ / 33 kΩ + Zener 5V1 + 100 nF (×0,248: 14,4 V → 3,57 V,
// 20 V → 4,96 V). NIE 47 kΩ: przy ładowaniu 14,4–14,8 V kanał zasilania
// stałby na 4,6–4,7 V — tuż przy napięciu odniesienia ADC (5 V z USB,
// 4,75..5,25 V) i w kolanie Zenera; stosunek F/V i T/V byłby błędny
// akurat przy pracującym silniku. Jedna próbka to już mediana
// z 5 konwersji (adcStable() w sketchu); tu trzymamy GAUGE_RING ostatnich
// próbek i raportujemy ich medianę — wskazówka paliwa „chlupie” na
// zakrętach, a mediana zostawia pojedyncze skoki w spokoju („oversampled
// median” = mediana median).
//
// Wartość w linii GAUGE: to surowe ADC (0..1023) — przeliczenie na % paliwa
// i °C robi host (stosunek do zasilania wskaźników, kalibracja). Sketch
// pokazuje napięcie w aucie tylko w diagnostyce (GAUGE?).
#pragma once
#include <stdint.h>

#define GAUGE_RING 7               // nieparzyście — mediana ma środek
#define GAUGE_DIV_TOP_KOHM 100     // rezystor od przewodu wskaźnika
#define GAUGE_DIV_BOT_KOHM 33      // rezystor do masy (przy pinie)
// Od tej wartości kanał uznajemy za NASYCONY (napięcie ≥ odniesienia ADC) —
// stosunek do niego nie ma sensu. GAUGE? to pokazuje.
#define GAUGE_ADC_SATURATED 1020

// Mediana n wartości; sortuje TABLICĘ w miejscu (przez wstawianie — przy
// kilku elementach najtańsze). n == 0 → 0.
inline uint16_t medianU16(uint16_t *a, uint8_t n) {
  if (n == 0) return 0;
  for (uint8_t i = 1; i < n; i++) {
    uint16_t v = a[i];
    int8_t j = (int8_t)(i - 1);
    while (j >= 0 && a[j] > v) {
      a[j + 1] = a[j];
      j--;
    }
    a[j + 1] = v;
  }
  return a[n / 2];
}

struct GaugeRing {
  uint16_t v[GAUGE_RING];
  uint8_t  n;      // ile próbek jest (do GAUGE_RING)
  uint8_t  head;   // gdzie wpisać następną
};

inline void gaugeInit(GaugeRing &g) {
  g.n = 0;
  g.head = 0;
}

inline void gaugePush(GaugeRing &g, uint16_t adc) {
  if (adc > 1023) adc = 1023;
  g.v[g.head] = adc;
  g.head = (uint8_t)((g.head + 1) % GAUGE_RING);
  if (g.n < GAUGE_RING) g.n++;
}

// Mediana zebranych próbek (kopia — pierścień zostaje nietknięty).
// false = jeszcze nic nie zebrano.
inline bool gaugeMedian(const GaugeRing &g, uint16_t &out) {
  if (g.n == 0) return false;
  uint16_t tmp[GAUGE_RING];
  for (uint8_t i = 0; i < g.n; i++) tmp[i] = g.v[i];
  out = medianU16(tmp, g.n);
  return true;
}

// ADC → mV na przewodzie w aucie (przed dzielnikiem), przy napięciu
// odniesienia ADC `vccMv` (USB: ~4,75..5,25 V — dlatego host liczy
// stosunki do kanału zasilania, a nie wolty).
inline uint16_t gaugeCarMillivolts(uint16_t adc, uint16_t vccMv) {
  if (adc > 1023) adc = 1023;
  uint32_t pinMv = ((uint32_t)adc * vccMv + 511) / 1023;
  return (uint16_t)((pinMv * (GAUGE_DIV_TOP_KOHM + GAUGE_DIV_BOT_KOHM)
                     + GAUGE_DIV_BOT_KOHM / 2) / GAUGE_DIV_BOT_KOHM);
}

inline bool gaugeSaturated(uint16_t adc) { return adc >= GAUGE_ADC_SATURATED; }
