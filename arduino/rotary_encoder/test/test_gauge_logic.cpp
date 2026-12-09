// Host test of gauge_logic.h — median of the gauge-tap samples and the
// car-side voltage used by the GAUGE? diagnostic.
#include <cstdint>

#include "../gauge_logic.h"
#include "test_host.h"

static void test_median() {
  uint16_t a[5] = {5, 1, 4, 2, 3};
  CHECK(medianU16(a, 5) == 3);
  CHECK(a[0] == 1 && a[4] == 5);                   // sorted in place
  uint16_t b[1] = {7};
  CHECK(medianU16(b, 1) == 7);
  CHECK(medianU16(b, 0) == 0);
  uint16_t c[7] = {500, 500, 1023, 0, 500, 501, 499};   // two spikes ignored
  CHECK(medianU16(c, 7) == 500);
  uint16_t d[4] = {10, 40, 20, 30};                // even n → upper middle
  CHECK(medianU16(d, 4) == 30);
}

static void test_ring_median() {
  GaugeRing g;
  gaugeInit(g);
  uint16_t m = 1;
  CHECK(!gaugeMedian(g, m));
  gaugePush(g, 300);
  CHECK(gaugeMedian(g, m) && m == 300);
  gaugePush(g, 1023);                              // a slosh spike
  gaugePush(g, 310);
  CHECK(gaugeMedian(g, m) && m == 310);
  for (int i = 0; i < 20; i++) gaugePush(g, (uint16_t)(400 + (i % 3)));
  CHECK(g.n == GAUGE_RING);
  CHECK(gaugeMedian(g, m) && m >= 400 && m <= 402);   // old samples left the ring
  gaugePush(g, 5000);                              // out of range → clamped
  CHECK(g.v[(g.head + GAUGE_RING - 1) % GAUGE_RING] == 1023);
  // the ring itself is not reordered by gaugeMedian
  GaugeRing h;
  gaugeInit(h);
  gaugePush(h, 9);
  gaugePush(h, 1);
  gaugePush(h, 5);
  CHECK(gaugeMedian(h, m) && m == 5);
  CHECK(h.v[0] == 9 && h.v[1] == 1 && h.v[2] == 5);
}

static void test_car_millivolts() {
  // 100k / 33k: 12.0 V on the wire → 2.977 V on the pin → ADC 609 at 5 V
  CHECK(gaugeCarMillivolts(0, 5000) == 0);
  uint16_t mv = gaugeCarMillivolts(609, 5000);
  CHECK(mv > 11950 && mv < 12050);
  // 14.4 V (charging) → 3.573 V → ADC 731
  mv = gaugeCarMillivolts(731, 5000);
  CHECK(mv > 14350 && mv < 14450);
  // full scale: 5 V · 133 / 33 = 20.15 V
  mv = gaugeCarMillivolts(1023, 5000);
  CHECK(mv > 20100 && mv < 20200);
  CHECK(gaugeCarMillivolts(2000, 5000) == gaugeCarMillivolts(1023, 5000));
  // VCC 5.25 V still fits uint16
  CHECK(gaugeCarMillivolts(1023, 5250) > 21000);
}

static void test_supply_headroom() {
  // The supply channel must stay clear of the ADC reference while charging,
  // even with USB sagging to 4.75 V: 14.8 V → pin 3.67 V → ADC 791 < 1020.
  const double ratio = (double)GAUGE_DIV_BOT_KOHM
      / (double)(GAUGE_DIV_TOP_KOHM + GAUGE_DIV_BOT_KOHM);
  CHECK(14.8 * ratio * 1023.0 / 4.75 < 800.0);
  CHECK(16.0 * ratio * 1023.0 / 4.75 < GAUGE_ADC_SATURATED);   // regulator fault
  CHECK(gaugeSaturated(1020) && gaugeSaturated(1023));
  CHECK(!gaugeSaturated(1019) && !gaugeSaturated(731));
}

int main() {
  test_median();
  test_ring_median();
  test_car_millivolts();
  test_supply_headroom();
  return finish("gauge_logic");
}
