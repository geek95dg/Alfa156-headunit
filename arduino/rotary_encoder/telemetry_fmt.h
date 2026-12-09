// telemetry_fmt.h — składanie linii telemetrii (LUX:, GAUGE:, LIGHT:) w buforze.
//
// Czysta logika (bez Arduino.h) — test: test/test_telemetry_fmt.cpp.
//
// Po co: w rdzeniu arduino:avr 1.8.x każde Serial.print przez USB CDC woła
// USB_Send, które czeka do 250 ms, gdy host ma port otwarty (DTR), ale nie
// odbiera (BCM zawieszony, wolny host, magistrala uśpiona w S3). Linia
// sklejana z 6 printów to 6 × 250 ms — więcej niż watchdog 2 s. Dlatego
// sketch składa CAŁĄ linię tutaj i wysyła ją jednym Serial.write — tylko
// wtedy, gdy Serial.availableForWrite() mówi, że zmieści się od razu.
// Telemetria jest „best-effort”: pominięta linia przyjdzie w następnym cyklu.
//
// Format identyczny z wcześniejszym Serial.print / println (host go parsuje):
//   LUX:<lx z jednym miejscem po przecinku>\r\n
//   GAUGE:F=<adc>,T=<adc>,V=<adc>\r\n
//   LIGHT:<adc>\r\n
#pragma once
#include <stdint.h>

#define TELEMETRY_LINE_MAX 32   // najdłuższa: "GAUGE:F=1023,T=1023,V=1023\r\n" (28)

// Dopisuje liczbę dziesiętną bez znaku. Zwraca nową długość (albo `len` bez
// zmian, gdy się nie mieści — wtedy cała linia i tak zostanie odrzucona).
inline uint8_t fmtAppendU32(char *buf, uint8_t size, uint8_t len, uint32_t v) {
  char tmp[10];
  uint8_t n = 0;
  do {
    tmp[n++] = (char)('0' + (v % 10));
    v /= 10;
  } while (v > 0 && n < sizeof(tmp));
  if ((uint16_t)len + n + 1 > size) return len;
  while (n > 0) buf[len++] = tmp[--n];
  buf[len] = '\0';
  return len;
}

inline uint8_t fmtAppendStr(char *buf, uint8_t size, uint8_t len, const char *s) {
  while (*s && (uint16_t)len + 1 < size) buf[len++] = *s++;
  buf[len] = '\0';
  return len;
}

// "LUX:1234.5\r\n". `lux` już przycięte do 0..LUX_MAX_REPORT (luxClamp).
// Zaokrąglenie do 0,1 jak Serial.print(x, 1). Zwraca długość, 0 = błąd.
inline uint8_t fmtLuxLine(char *buf, uint8_t size, float lux) {
  if (!(lux >= 0.0f)) lux = 0.0f;            // NaN / ujemne
  if (lux > 4.0e8f) lux = 4.0e8f;            // ×10 mieści się w uint32
  uint32_t tenths = (uint32_t)(lux * 10.0f + 0.5f);
  uint8_t len = fmtAppendStr(buf, size, 0, "LUX:");
  len = fmtAppendU32(buf, size, len, tenths / 10);
  len = fmtAppendStr(buf, size, len, ".");
  len = fmtAppendU32(buf, size, len, tenths % 10);
  len = fmtAppendStr(buf, size, len, "\r\n");
  return (len >= 2 && buf[len - 1] == '\n') ? len : 0;
}

inline uint8_t fmtGaugeLine(char *buf, uint8_t size, uint16_t f, uint16_t t, uint16_t v) {
  uint8_t len = fmtAppendStr(buf, size, 0, "GAUGE:F=");
  len = fmtAppendU32(buf, size, len, f);
  len = fmtAppendStr(buf, size, len, ",T=");
  len = fmtAppendU32(buf, size, len, t);
  len = fmtAppendStr(buf, size, len, ",V=");
  len = fmtAppendU32(buf, size, len, v);
  len = fmtAppendStr(buf, size, len, "\r\n");
  return (len >= 2 && buf[len - 1] == '\n') ? len : 0;
}

inline uint8_t fmtLightLine(char *buf, uint8_t size, uint16_t adc) {
  uint8_t len = fmtAppendStr(buf, size, 0, "LIGHT:");
  len = fmtAppendU32(buf, size, len, adc);
  len = fmtAppendStr(buf, size, len, "\r\n");
  return (len >= 2 && buf[len - 1] == '\n') ? len : 0;
}
