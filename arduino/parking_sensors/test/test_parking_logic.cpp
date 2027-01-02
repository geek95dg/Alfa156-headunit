// Testy hosta: make -C arduino parking_sensors-test
#include <cstdio>
#include <initializer_list>

#include "../parking_logic.h"

static int failures = 0;
#define CHECK(cond) do { if (!(cond)) { \
  std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); failures++; } } while (0)

static PdcTrace tr(bool low, std::initializer_list<uint16_t> at, bool over = false) {
  PdcTrace t = {};
  t.startLow = low;
  t.overflow = over;
  for (uint16_t v : at) t.at[t.n++] = v;
  return t;
}

int main() {
  CHECK(pdcUsToCm(5830) == 100);
  CHECK(pdcUsToCm(1749) == 30);

  // dzwonienie od razu, echo po 5830 µs
  PdcResult r = pdcEvaluate(tr(true, {900, 5830, 6100}), 1200);
  CHECK(r.kind == PDC_CM && r.cm == 100);
  // dzwonienie zaczyna się z opóźnieniem (start u góry)
  r = pdcEvaluate(tr(false, {200, 1000, 2915, 3200}), 1200);
  CHECK(r.kind == PDC_CM && r.cm == 50);
  // liczy się pierwsze, czyli najbliższe echo
  r = pdcEvaluate(tr(true, {900, 2915, 3200, 5830, 6100}), 1200);
  CHECK(r.kind == PDC_CM && r.cm == 50);
  // samo dzwonienie: czujnik żyje, echa nie ma
  CHECK(pdcEvaluate(tr(true, {900}), 1200).kind == PDC_CLEAR);
  // dzwonienie zlane z echem: bardzo blisko, nie „wolne”
  r = pdcEvaluate(tr(true, {1900}), 1200);
  CHECK(r.kind == PDC_CM && r.cm == pdcUsToCm(1200));
  r = pdcEvaluate(tr(false, {200, 1900}), 1200);
  CHECK(r.kind == PDC_CM && r.cm == pdcUsToCm(1200));
  // dalej niż zasięg = wolne
  CHECK(pdcEvaluate(tr(true, {900, 15000, 15300}), 1200).kind == PDC_CLEAR);
  // cisza to błąd, nigdy „wolne”
  CHECK(pdcEvaluate(tr(false, {}), 1200).kind == PDC_NOANS);
  CHECK(pdcEvaluate(tr(true, {}), 1200).kind == PDC_STUCK);
  CHECK(pdcEvaluate(tr(false, {300}), 1200).kind == PDC_STUCK);
  // zakłócenia zapełniły bufor jeszcze w oknie dzwonienia
  CHECK(pdcEvaluate(tr(false, {100, 200, 300, 400}, true), 1200).kind == PDC_NOANS);

  PdcConfig c = {0, 1, 0, 0};
  CHECK(pdcParseCfg("CFG:200,1,0,1200", &c) && c.widthUs == 200 && c.blankUs == 1200);
  CHECK(pdcParseCfg("CFG:100,2,300,1500", &c) && c.pulses == 2 && c.gapUs == 300);
  for (const char* bad : {"CFG:", "CFG:0,1,0,1200", "CFG:200,3,0,1200", "CFG:200,257,0,1200",
                          "CFG:200,2,0,1200", "CFG:200,1,0", "CFG:200,1,0,1200,5",
                          "CFG:200,1,0,1200 ", "CFG:-5,1,0,1200", "CFG:99999,1,0,1200",
                          "CFG:200,1,0,100", "cfg:200,1,0,1200"}) {
    PdcConfig keep = c;
    CHECK(!pdcParseCfg(bad, &c));
    CHECK(c.widthUs == keep.widthUs && c.blankUs == keep.blankUs);
  }
  CHECK(pdcParseScan("SCAN:1") == 0 && pdcParseScan("SCAN:4") == 3);
  CHECK(pdcParseScan("SCAN:0") == 255 && pdcParseScan("SCAN:5") == 255);
  CHECK(pdcParseScan("SCAN:") == 255 && pdcParseScan("SCAN:1x") == 255);

  if (failures) { std::printf("%d bledow\n", failures); return 1; }
  std::printf("parking_logic: OK\n");
  return 0;
}
