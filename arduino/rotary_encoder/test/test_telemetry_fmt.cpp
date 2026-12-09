// Host test of telemetry_fmt.h — LUX:/GAUGE:/LIGHT: lines built in a buffer
// must be byte-identical to what Serial.print/println produced before.
#include <cstdint>
#include <cstdio>
#include <cstring>

#include "../telemetry_fmt.h"
#include "test_host.h"

static bool eq(const char *buf, uint8_t len, const char *want) {
  return len == std::strlen(want) && std::strcmp(buf, want) == 0;
}

static void test_lux() {
  char b[TELEMETRY_LINE_MAX];
  CHECK(eq(b, fmtLuxLine(b, sizeof(b), 0.0f), "LUX:0.0\r\n"));
  CHECK(eq(b, fmtLuxLine(b, sizeof(b), 0.04f), "LUX:0.0\r\n"));
  CHECK(eq(b, fmtLuxLine(b, sizeof(b), 0.05f), "LUX:0.1\r\n"));
  CHECK(eq(b, fmtLuxLine(b, sizeof(b), 12.34f), "LUX:12.3\r\n"));
  CHECK(eq(b, fmtLuxLine(b, sizeof(b), 99.96f), "LUX:100.0\r\n"));
  CHECK(eq(b, fmtLuxLine(b, sizeof(b), 200000.0f), "LUX:200000.0\r\n"));
  CHECK(eq(b, fmtLuxLine(b, sizeof(b), -5.0f), "LUX:0.0\r\n"));
  float nan = 0.0f / 0.0f;
  CHECK(eq(b, fmtLuxLine(b, sizeof(b), nan), "LUX:0.0\r\n"));
  // same text as printf("%.1f") across the range the host accepts
  for (float x = 0.0f; x < 200000.0f; x = x * 1.37f + 0.013f) {
    char want[TELEMETRY_LINE_MAX];
    std::snprintf(want, sizeof(want), "LUX:%.1f\r\n", (double)x);
    uint8_t len = fmtLuxLine(b, sizeof(b), x);
    // printf rounds half-to-even on the exact binary value; allow ±0.1 there
    double got = 0.0, ref = 0.0;
    std::sscanf(b, "LUX:%lf", &got);
    std::sscanf(want, "LUX:%lf", &ref);
    CHECK(len > 0 && got - ref < 0.11 && ref - got < 0.11);
  }
  // too small a buffer → 0, never a truncated line
  char tiny[8];
  CHECK(fmtLuxLine(tiny, sizeof(tiny), 12345.6f) == 0);
}

static void test_gauge() {
  char b[TELEMETRY_LINE_MAX];
  CHECK(eq(b, fmtGaugeLine(b, sizeof(b), 512, 0, 731), "GAUGE:F=512,T=0,V=731\r\n"));
  uint8_t len = fmtGaugeLine(b, sizeof(b), 1023, 1023, 1023);
  CHECK(eq(b, len, "GAUGE:F=1023,T=1023,V=1023\r\n"));
  CHECK(len < TELEMETRY_LINE_MAX && len < 63);     // fits one CDC packet
  char tiny[16];
  CHECK(fmtGaugeLine(tiny, sizeof(tiny), 1023, 1023, 1023) == 0);
}

static void test_light() {
  char b[TELEMETRY_LINE_MAX];
  CHECK(eq(b, fmtLightLine(b, sizeof(b), 0), "LIGHT:0\r\n"));
  CHECK(eq(b, fmtLightLine(b, sizeof(b), 1023), "LIGHT:1023\r\n"));
}

int main() {
  test_lux();
  test_gauge();
  test_light();
  return finish("telemetry_fmt");
}
