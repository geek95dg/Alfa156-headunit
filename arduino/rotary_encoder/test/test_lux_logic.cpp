// Host test of lux_logic.h — BH1750 / VEML7700 conversion, auto-range and
// the LUX: report decision.
#include <cmath>
#include <cstdint>

#include "../lux_logic.h"
#include "test_host.h"

static void test_bh1750_conversion() {
  CHECK_NEAR(bh1750Lux(0, 69), 0.0, 1e-6);
  CHECK_NEAR(bh1750Lux(1200, 69), 1000.0, 0.01);       // datasheet: count / 1.2
  CHECK_NEAR(bh1750Lux(65535, 69), 54612.5, 0.1);
  CHECK_NEAR(bh1750Lux(1200, 31), 1000.0 * 69 / 31, 0.1);
  CHECK_NEAR(bh1750Lux(1200, 254), 1000.0 * 69 / 254, 0.01);
  CHECK_NEAR(bh1750Lux(100, 0), bh1750Lux(100, 69), 1e-6);   // bad MT → default
  CHECK(bh1750MtHighCmd(69) == 0x42 && bh1750MtLowCmd(69) == 0x65);
  CHECK(bh1750MtHighCmd(31) == 0x40 && bh1750MtLowCmd(31) == 0x7F);
  CHECK(bh1750MtHighCmd(254) == 0x47 && bh1750MtLowCmd(254) == 0x7E);
}

static void test_bh1750_auto_range_no_oscillation() {
  CHECK(bh1750NextMt(30000, 69) == 69);
  CHECK(bh1750NextMt(60001, 69) == 31);
  CHECK(bh1750NextMt(99, 69) == 254);
  CHECK(bh1750NextMt(19999, 31) == 69);
  CHECK(bh1750NextMt(30000, 31) == 31);
  CHECK(bh1750NextMt(50001, 254) == 69);
  CHECK(bh1750NextMt(1000, 254) == 254);
  CHECK(bh1750NextMt(1000, 100) == 69);
  // For every light level, after switching the new raw must not switch back.
  for (double lux = 0.05; lux < 150000; lux *= 1.07) {
    uint8_t mt = 69;
    for (int k = 0; k < 6; k++) {
      double raw = lux * 1.2 * mt / 69.0;
      uint16_t r = raw > 65535 ? 65535 : (uint16_t)raw;
      mt = bh1750NextMt(r, mt);
    }
    double raw = lux * 1.2 * mt / 69.0;
    uint16_t r = raw > 65535 ? 65535 : (uint16_t)raw;
    CHECK(bh1750NextMt(r, mt) == mt);                   // settled
    if (raw <= 65535) CHECK_NEAR(bh1750Lux(r, mt), lux, lux * 0.02 + 1.0);
  }
  CHECK(bh1750Saturated(65535, 31));
  CHECK(!bh1750Saturated(65535, 69));
}

static void test_dark_to_sun_jumps_and_never_reports_clipped() {
  // Night (MT 254), then straight into ~80 klx sun: the clipped sample must
  // not be reported and the next range is MT 31 at once (not 254 → 69 → 31).
  CHECK(bh1750Clipped(65535, 254));
  CHECK(bh1750Clipped(65535, 69));
  CHECK(!bh1750Clipped(65535, 31));               // saturated, but the true max
  CHECK(!bh1750Clipped(65534, 254));
  CHECK(bh1750NextMt(65535, 254) == 31);
  CHECK(bh1750NextMt(65535, 69) == 31);
  const double sun = 80000.0;
  uint8_t mt = 254;
  int changes = 0;
  for (int k = 0; k < 4; k++) {
    double raw = sun * 1.2 * mt / 69.0;
    uint16_t r = raw > 65535 ? 65535 : (uint16_t)raw;
    if (!bh1750Clipped(r, mt)) {
      // only a trustworthy sample may be reported — and it is right
      CHECK_NEAR(bh1750Lux(r, mt), sun, sun * 0.02);
    }
    uint8_t next = bh1750NextMt(r, mt);
    if (next != mt) changes++;
    mt = next;
  }
  CHECK(mt == 31 && changes == 1);
  // VEML7700: clipped on any sensitive step → straight to step 0
  CHECK(vemlClipped(65535, VEML_STEP_COUNT - 1));
  CHECK(!vemlClipped(65535, 0));
  CHECK(vemlNextStep(65535, VEML_STEP_COUNT - 1) == 0);
  CHECK(vemlNextStep(65535, 1) == 0);
}

static void test_veml_table_and_config() {
  CHECK(VEML_STEP_COUNT == 8);
  // ×2, 100 ms → gain bits 01, IT 0000
  CHECK(vemlConfigWord(5) == (0x1 << 11));
  // ×1/8, 25 ms → 10 / 1100
  CHECK(vemlConfigWord(0) == ((0x2 << 11) | (0xC << 6)));
  // ×2, 400 ms → 01 / 0010
  CHECK(vemlConfigWord(7) == ((0x1 << 11) | (0x2 << 6)));
  CHECK(vemlConfigWord(200) == vemlConfigWord(VEML_STEP_START));
  CHECK((vemlConfigWord(3) & 0x1) == 0);                // SD = 0: powered on
  // resolution: ×2/800 ms would be 0.0042; ×2/100 ms = 0.0336; ×1/8/25 ms = 2.1504
  CHECK_NEAR(vemlResolution(5), 0.0336, 1e-6);
  CHECK_NEAR(vemlResolution(0), 2.1504, 1e-5);
  CHECK_NEAR(vemlResolution(7), 0.0084, 1e-7);
  CHECK_NEAR(vemlLux(1000, 4), 1000 * 0.0672, 1e-3);
  // sensitivity strictly increasing, neighbours at most 4×
  for (uint8_t s = 1; s < VEML_STEP_COUNT; s++) {
    double ratio = vemlResolution(s - 1) / vemlResolution(s);
    CHECK(ratio > 1.0 && ratio <= 4.0 + 1e-6);
  }
}

static void test_veml_auto_range_settles() {
  CHECK(vemlNextStep(20001, 3) == 2);
  CHECK(vemlNextStep(199, 3) == 4);
  CHECK(vemlNextStep(5000, 3) == 3);
  CHECK(vemlNextStep(65535, 0) == 0);                   // cannot go lower
  CHECK(vemlNextStep(0, VEML_STEP_COUNT - 1) == VEML_STEP_COUNT - 1);
  CHECK(vemlNextStep(10, 99) == VEML_STEP_START);
  for (double lux = 0.02; lux < 120000; lux *= 1.07) {
    uint8_t st = VEML_STEP_START;
    for (int k = 0; k < 12; k++) {
      double raw = lux / vemlResolution(st);
      uint16_t r = raw > 65535 ? 65535 : (uint16_t)raw;
      st = vemlNextStep(r, st);
    }
    double raw = lux / vemlResolution(st);
    uint16_t r = raw > 65535 ? 65535 : (uint16_t)raw;
    CHECK(vemlNextStep(r, st) == st);
    if (lux > 5) CHECK_NEAR(vemlLux(r, st), lux, lux * 0.02 + 0.05);
  }
  CHECK(vemlSaturated(65535, 0));
  CHECK(!vemlSaturated(65535, 1));
}

static void test_clamp() {
  CHECK(luxClamp(-1.0f) == 0.0f);
  CHECK(luxClamp(NAN) == 0.0f);
  CHECK(luxClamp(1e9f) == LUX_MAX_REPORT);
  CHECK(luxClamp(123.5f) == 123.5f);
}

static void test_report_decision() {
  LuxReporter r;
  luxReporterInit(r);
  CHECK(luxShouldReport(r, 10.0f, 0));                  // first value always
  luxMarkReported(r, 10.0f, 0);
  CHECK(!luxShouldReport(r, 10.5f, 600));               // small change
  CHECK(!luxShouldReport(r, 100.0f, 300));              // big, but < 500 ms
  CHECK(luxShouldReport(r, 100.0f, 600));               // big change
  CHECK(luxShouldReport(r, 10.0f, 2000));               // heartbeat
  luxMarkReported(r, 0.3f, 2000);
  CHECK(!luxShouldReport(r, 1.5f, 2600));               // night: < 2 lx is not big
  CHECK(luxShouldReport(r, 2.4f, 2600));
  luxMarkReported(r, 1000.0f, 3000);
  CHECK(!luxShouldReport(r, 1200.0f, 3600));            // 20 % < 25 %
  CHECK(luxShouldReport(r, 1300.0f, 3600));             // 30 %
  const uint32_t base = 0xFFFFFF00UL;                   // across the wrap
  luxMarkReported(r, 50.0f, base);
  CHECK(!luxShouldReport(r, 50.0f, base + 1000u));
  CHECK(luxShouldReport(r, 50.0f, base + 2000u));
}

int main() {
  test_bh1750_conversion();
  test_bh1750_auto_range_no_oscillation();
  test_dark_to_sun_jumps_and_never_reports_clipped();
  test_veml_table_and_config();
  test_veml_auto_range_settles();
  test_clamp();
  test_report_decision();
  return finish("lux_logic");
}
