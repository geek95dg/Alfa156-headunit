// Testy hosta: make -C arduino rear_module-test
#include <cstdio>
#include "../rear_logic.h"

static int failures = 0;
#define CHECK(cond) do { if (!(cond)) { \
  std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); failures++; } } while (0)

static const TrunkRequest GOOD = {"OPEN", 4, true, true, true, false, true, false};

static void trunk() {
  CHECK(trunkDecide(GOOD, 10000, false, 0) == TRUNK_OPEN);
  TrunkRequest r = GOOD; r.encrypted = false;
  CHECK(trunkDecide(r, 10000, false, 0) == TRUNK_NOT_TRUSTED);
  r = GOOD; r.authenticated = false;
  CHECK(trunkDecide(r, 10000, false, 0) == TRUNK_NOT_TRUSTED);
  r = GOOD; r.bonded = false;
  CHECK(trunkDecide(r, 10000, false, 0) == TRUNK_NOT_TRUSTED);
  r = GOOD; r.ignitionOn = true;
  CHECK(trunkDecide(r, 10000, false, 0) == TRUNK_IGNITION);
  r = GOOD; r.ignitionSeen = false;
  CHECK(trunkDecide(r, 10000, false, 0) == TRUNK_NO_IGN_WIRE);
  r = GOOD; r.data = "OPEN!"; r.len = 5;
  CHECK(trunkDecide(r, 10000, false, 0) == TRUNK_BAD_COMMAND);
  r = GOOD; r.len = 0;
  CHECK(trunkDecide(r, 10000, false, 0) == TRUNK_BAD_COMMAND);
  // reset płytki nie otwiera, dwa zapisy pod rząd to jedno otwarcie
  CHECK(trunkDecide(GOOD, 100, false, 0) == TRUNK_TOO_SOON);
  CHECK(trunkDecide(GOOD, 12000, true, 10000) == TRUNK_TOO_SOON);
  CHECK(trunkDecide(GOOD, 13000, true, 10000) == TRUNK_OPEN);
  // przepełnienie millis()
  CHECK(trunkDecide(GOOD, 1000, true, 0xFFFFFF00UL) == TRUNK_TOO_SOON);
}

static void button() {
  // znaczek przechodzi te same warunki co telefon, poza treścią polecenia
  TrunkRequest r = GOOD; r.button = true; r.data = ""; r.len = 0;
  CHECK(trunkDecide(r, 10000, false, 0) == TRUNK_OPEN);
  r.ignitionOn = true;
  CHECK(trunkDecide(r, 10000, false, 0) == TRUNK_IGNITION);
  r.ignitionOn = false; r.bonded = false;
  CHECK(trunkDecide(r, 10000, false, 0) == TRUNK_NOT_TRUSTED);

  ButtonLogic b = {};
  buttonStep(b, 1000, true);
  buttonStep(b, 1010, false);                        // zakłócenie
  buttonStep(b, 1100, false);
  CHECK(!b.waiting);
  buttonStep(b, 2000, true);
  buttonStep(b, 2000 + BUTTON_DEBOUNCE_MS, true);
  CHECK(b.waiting && !buttonExpired(b, 2100));
  CHECK(buttonExpired(b, 2040 + BUTTON_WAIT_MS));
  b.waiting = false;
  buttonStep(b, 60000, true);                        // dalej trzymany
  CHECK(!b.waiting);
}

static void sleeping() {
  PowerLogic p = {};
  powerWake(p, 0);
  CHECK(powerStep(p, 1000, true, 14000) == POWER_AWAKE);
  CHECK(powerStep(p, POWER_FULL_MS, false, 12600) == POWER_AWAKE);
  CHECK(powerStep(p, 1000 + POWER_FULL_MS, false, 12600) == POWER_SAVER);
  powerWake(p, 0);                                   // drzemka: zegar od zera
  CHECK(powerStep(p, 10, false, 12600) == POWER_SAVER);
  CHECK(powerStep(p, 20, true, 12600) == POWER_AWAKE);
  CHECK(powerStep(p, 30, false, 12600) == POWER_AWAKE);

  // chwilowy spadek nie usypia, minuta tak; wraca dopiero powyżej 12,2 V
  CHECK(powerStep(p, 1000, false, 11000) == POWER_AWAKE);
  CHECK(powerStep(p, 2000, false, 12600) == POWER_AWAKE);
  CHECK(powerStep(p, 3000, false, 11000) == POWER_AWAKE);
  CHECK(powerStep(p, 3000 + POWER_LOW_HOLD_MS, false, 11000) == POWER_HOLD);
  powerWake(p, 0);
  CHECK(powerStep(p, 10, false, 12000) == POWER_HOLD);
  CHECK(powerStep(p, 20, false, 12300) == POWER_AWAKE);
  p.hold = true;
  CHECK(powerStep(p, 30, true, 11000) == POWER_AWAKE);   // zapłon budzi zawsze

  // w oszczędzaniu słaby akumulator usypia od razu
  p.saver = true;
  CHECK(powerStep(p, 40, false, 11000) == POWER_HOLD);
  // niepodłączony dzielnik nie usypia płytki
  PowerLogic q = {};
  powerWake(q, 0);
  CHECK(powerStep(q, POWER_LOW_HOLD_MS * 2, false, 0) == POWER_AWAKE);
}

int main() {
  trunk();
  button();
  sleeping();
  if (failures) { std::printf("%d bledow\n", failures); return 1; }
  std::printf("rear_logic: OK\n");
  return 0;
}
