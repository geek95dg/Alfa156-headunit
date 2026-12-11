// lux_logic.h — czujnik światła I2C: przeliczenie surowego odczytu na luksy,
// automatyczny dobór zakresu i decyzja „wysłać LUX: teraz?”.
//
// Czysta logika (bez Arduino.h i bez Wire) — test: test/test_lux_logic.cpp.
// Same transakcje I2C są w rotary_encoder.ino (luxDetect / luxRead).
//
// BH1750 (moduł GY-302, adres 0x23 albo 0x5C): tryb ciągły High-Res (1 lx),
//   lux = raw / 1,2 · (69 / MTreg). Zakres przełączany czasem pomiaru MTreg:
//   69 (domyślny, do ~54 600 lx), 31 (słońce, do ~121 800 lx — wyżej odczyt
//   stoi na 65535 = nasycenie), 254 (noc, ~0,23 lx na jednostkę).
// VEML7700 (adres 0x10): wzmocnienie ×1/8..×2 i czas integracji 25..400 ms.
//   Rozdzielczość wg karty (rev. 2022): 0,0042 lx przy ×2 i 800 ms, skaluje
//   się odwrotnie do wzmocnienia i czasu. Wielomianu korekcji nieliniowości
//   z noty aplikacyjnej NIE stosujemy: rozbiega się powyżej ~20 klx, a krzywa
//   jasności BCM i tak jest logarytmiczna i w pełnym słońcu stoi na maksimum.
#pragma once
#include <stdint.h>

#define LUX_MAX_REPORT 200000.0f    // = LUX_MAX w src/power/brightness.py

// --- BH1750 -------------------------------------------------------------------
#define BH1750_ADDR_LOW   0x23      // ADDR do masy (GY-302: domyślnie)
#define BH1750_ADDR_HIGH  0x5C      // ADDR do VCC
#define BH1750_CMD_POWER_ON   0x01
#define BH1750_CMD_CONT_HRES  0x10  // ciągły pomiar, 1 lx, 120 ms (przy MT 69)
#define BH1750_MT_DEFAULT 69
#define BH1750_MT_BRIGHT  31        // minimum z karty
#define BH1750_MT_DARK    254       // maksimum z karty

inline float bh1750Lux(uint16_t raw, uint8_t mt) {
  if (mt == 0) mt = BH1750_MT_DEFAULT;
  return (float)raw / 1.2f * (69.0f / (float)mt);
}

// Dwa bajty zmiany MTreg: 01000_hhh i 011_lllll.
inline uint8_t bh1750MtHighCmd(uint8_t mt) { return (uint8_t)(0x40 | (mt >> 5)); }
inline uint8_t bh1750MtLowCmd(uint8_t mt) { return (uint8_t)(0x60 | (mt & 0x1F)); }

// Odczyt 65535 przy MTreg innym niż najmniej czuły: przycięty — prawdziwe
// natężenie jest NIEZNANE (może być dużo wyższe niż raw / 1,2 · 69 / MT).
// Takiej próbki nie wolno raportować: host obniżyłby jasność w pełnym słońcu.
inline bool bh1750Clipped(uint16_t raw, uint8_t mt) {
  return raw == 0xFFFF && mt != BH1750_MT_BRIGHT;
}

// Następne MTreg po odczycie `raw`. Progi z zapasem tak, żeby po zmianie
// nowy odczyt nie wywołał od razu zmiany z powrotem (raw skaluje się
// proporcjonalnie do MTreg: 69→31 ×0,45, 69→254 ×3,68). Przycięty odczyt
// (noc → słońce) skacze od razu na MT 31 — bez postoju na MT 69.
inline uint8_t bh1750NextMt(uint16_t raw, uint8_t mt) {
  if (bh1750Clipped(raw, mt)) return BH1750_MT_BRIGHT;
  switch (mt) {
    case BH1750_MT_DEFAULT:
      if (raw > 60000) return BH1750_MT_BRIGHT;   // → ~27 000 przy 31
      if (raw < 100) return BH1750_MT_DARK;       // → < 368 przy 254
      return mt;
    case BH1750_MT_BRIGHT:
      return raw < 20000 ? BH1750_MT_DEFAULT : mt;  // → < 44 500 przy 69
    case BH1750_MT_DARK:
      return raw > 50000 ? BH1750_MT_DEFAULT : mt;  // → > 13 500 przy 69
    default:
      return BH1750_MT_DEFAULT;
  }
}

inline bool bh1750Saturated(uint16_t raw, uint8_t mt) {
  return raw == 0xFFFF && mt == BH1750_MT_BRIGHT;
}

// --- VEML7700 -------------------------------------------------------------------
#define VEML7700_ADDR      0x10
#define VEML7700_REG_CONF  0x00
#define VEML7700_REG_ALS   0x04
#define VEML7700_REG_ID    0x07
#define VEML7700_ID_LOW    0x81     // młodszy bajt rejestru ID (karta: 0xC481)

struct VemlStep {
  uint8_t  gainBits;  // ALS_GAIN (bity 12:11): 00 ×1, 01 ×2, 10 ×1/8, 11 ×1/4
  uint8_t  itBits;    // ALS_IT (bity 9:6): 1100 25, 1000 50, 0000 100,
                      //                    0001 200, 0010 400 ms
  uint8_t  gainX8;    // wzmocnienie ×8: 1 = ×1/8, 2 = ×1/4, 8 = ×1, 16 = ×2
  uint16_t itMs;
};

// Od najmniej czułego (pełne słońce) do najczulszego (noc). Sąsiednie kroki
// różnią się czułością najwyżej 4× — progi 200 / 20000 nie oscylują.
// Najdłuższy czas 400 ms, żeby odczyt co 500 ms nadążał.
static const VemlStep VEML_STEPS[] = {
  {0x2, 0xC, 1, 25},     // ×1/8,  25 ms
  {0x2, 0x8, 1, 50},     // ×1/8,  50 ms
  {0x2, 0x0, 1, 100},    // ×1/8, 100 ms   ← start (zalecenie Vishay)
  {0x3, 0x0, 2, 100},    // ×1/4, 100 ms
  {0x0, 0x0, 8, 100},    // ×1,   100 ms
  {0x1, 0x0, 16, 100},   // ×2,   100 ms
  {0x1, 0x1, 16, 200},   // ×2,   200 ms
  {0x1, 0x2, 16, 400},   // ×2,   400 ms
};
#define VEML_STEP_COUNT ((uint8_t)(sizeof(VEML_STEPS) / sizeof(VEML_STEPS[0])))
#define VEML_STEP_START 2
#define VEML_RAW_HIGH 20000
#define VEML_RAW_LOW  200

// Słowo rejestru ALS_CONF: wzmocnienie, czas, PERS 0, INT_EN 0, SD 0 (pracuje).
inline uint16_t vemlConfigWord(uint8_t step) {
  if (step >= VEML_STEP_COUNT) step = VEML_STEP_START;
  return (uint16_t)(((uint16_t)VEML_STEPS[step].gainBits << 11)
                    | ((uint16_t)VEML_STEPS[step].itBits << 6));
}

// lx na jednostkę odczytu.
inline float vemlResolution(uint8_t step) {
  if (step >= VEML_STEP_COUNT) step = VEML_STEP_START;
  return 0.0042f * (16.0f / (float)VEML_STEPS[step].gainX8)
                 * (800.0f / (float)VEML_STEPS[step].itMs);
}

inline float vemlLux(uint16_t raw, uint8_t step) {
  return (float)raw * vemlResolution(step);
}

// Jak bh1750Clipped(): 65535 na czułym kroku = natężenie nieznane.
inline bool vemlClipped(uint16_t raw, uint8_t step) {
  return raw == 0xFFFF && step != 0;
}

inline uint8_t vemlNextStep(uint16_t raw, uint8_t step) {
  if (step >= VEML_STEP_COUNT) return VEML_STEP_START;
  if (vemlClipped(raw, step)) return 0;          // prosto na najmniej czuły
  if (raw > VEML_RAW_HIGH && step > 0) return (uint8_t)(step - 1);
  if (raw < VEML_RAW_LOW && step + 1 < VEML_STEP_COUNT) return (uint8_t)(step + 1);
  return step;
}

inline bool vemlSaturated(uint16_t raw, uint8_t step) {
  return raw == 0xFFFF && step == 0;
}

// --- kiedy wysłać "LUX:" ------------------------------------------------------
#define LUX_HEARTBEAT_MS   2000    // co najmniej tak często (host: „świeże” 10 s)
#define LUX_MIN_INTERVAL_MS 500    // i nie częściej niż to
#define LUX_CHANGE_RATIO   0.25f   // duża zmiana: ≥ 25 % ...
#define LUX_CHANGE_MIN     2.0f    // ... i ≥ 2 lx (noc: szum 0,2 → 0,4 to nie „duża”)

struct LuxReporter {
  float    last;
  uint32_t lastAt;
  bool     any;
};

inline void luxReporterInit(LuxReporter &r) {
  r.last = 0.0f;
  r.lastAt = 0;
  r.any = false;
}

// Ogranicza do [0, LUX_MAX_REPORT]; NaN → 0 (porównanie z NaN jest fałszem).
inline float luxClamp(float lux) {
  if (!(lux >= 0.0f)) return 0.0f;
  if (lux > LUX_MAX_REPORT) return LUX_MAX_REPORT;
  return lux;
}

inline bool luxShouldReport(const LuxReporter &r, float lux, uint32_t now) {
  if (!r.any) return true;
  uint32_t el = (uint32_t)(now - r.lastAt);
  if (el >= LUX_HEARTBEAT_MS) return true;
  if (el < LUX_MIN_INTERVAL_MS) return false;
  float d = lux - r.last;
  if (d < 0) d = -d;
  float thr = r.last * LUX_CHANGE_RATIO;
  if (thr < LUX_CHANGE_MIN) thr = LUX_CHANGE_MIN;
  return d >= thr;
}

inline void luxMarkReported(LuxReporter &r, float lux, uint32_t now) {
  r.last = lux;
  r.lastAt = now;
  r.any = true;
}
