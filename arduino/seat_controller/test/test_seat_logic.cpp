// Testy hosta logiki foteli: make -C arduino seat_controller-test
#include <cstdio>

#include "../seat_logic.h"

static int failures = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); failures++; } } while (0)

// Stanowisko: czas, pomiary i kontroler; BCM odświeża SET co 1 s.
struct Rig {
  Controller c;
  uint32_t t;
  Request r{};
  bool ok[2] = {true, true};
  int16_t temp[2] = {100, 100};
  uint16_t mv = 13800;
  uint16_t rpm[2][ZONES] = {{0, 0}, {0, 0}};
  bool bcm = true;
  explicit Rig(uint32_t start = 0) : t(start) { c.reset(); run(10000); }
  void run(uint32_t ms) {
    for (uint32_t e = 0; e < ms; e += 100) {
      t += 100;
      if (bcm && e % 1000 == 0) c.command(t, r);
      c.update(t, ok, temp, mv, rpm);
    }
  }
};

static void test_parser() {
  Request r{};
  CHECK(parse_set("SET:3,0,0,0,100,40", &r));
  CHECK(r.heat[0] == 3 && r.vent[0][0] == 0 && r.vent[0][1] == 0);
  CHECK(r.heat[1] == 0 && r.vent[1][0] == 100 && r.vent[1][1] == 40);
  const char* bad[] = {"SET:", "SET:1,2,3,0,0", "SET:4,0,0,0,0,0", "SET:0,0,0,4,0,0", "SET:0,101,0,0,0,0",
                       "SET:0,0,0,0,0,101", "SET:1,2,3,1,2,", "SET:1,,0,0,0,0", "SET:-1,0,0,0,0,0",
                       "SET:1,0,0,0,0,0x", "SET:1,0,0,0,0,0,0", "SET:0001,0,0,0,0,0", "set:1,0,0,0,0,0",
                       "SET:1,0,0,0,0,0 ", ""};
  for (const char* s : bad) {
    Request q{{1, 2}, {{3, 4}, {5, 6}}};
    CHECK(!parse_set(s, &q));
    CHECK(q.heat[0] == 1 && q.heat[1] == 2 && q.vent[0][0] == 3 && q.vent[0][1] == 4 &&
          q.vent[1][0] == 5 && q.vent[1][1] == 6);
  }
}

static void test_levels_and_target() {
  Rig g;
  CHECK(!g.c.relay && g.c.seat[0].heat_duty == 0);
  g.r.heat[0] = 1; g.run(1000);
  CHECK(g.c.relay && g.c.seat[0].heat_duty == 100 && g.c.seat[1].heat_duty == 0);
  g.temp[0] = 305; g.run(100);
  CHECK(g.c.seat[0].heat_duty == 50);
  g.temp[0] = 320; g.run(100);
  CHECK(g.c.seat[0].heat_duty == 0 && g.c.seat[0].fault(false) == F_OK);
  g.r.heat[0] = 3; g.run(1000);
  CHECK(g.c.seat[0].heat_duty == 100);
  g.r.heat[0] = 0; g.run(1000);
  CHECK(!g.c.relay && g.c.seat[0].heat_duty == 0);
}

static void test_link_loss() {
  Rig g;
  g.r.heat[0] = 2; g.r.vent[1][1] = 60; g.run(3000);
  CHECK(g.c.relay && g.c.seat[1].fan[1].pct == 60);
  g.bcm = false; g.run(6000);
  CHECK(!g.c.relay && g.c.seat[0].heat_duty == 0 && g.c.seat[1].fan[1].pct == 0 && !g.c.linked);
}

static void test_no_command_no_heat() {
  Controller c; c.reset();
  bool ok[2] = {true, true}; int16_t t[2] = {0, 0}; uint16_t rpm[2][ZONES] = {};
  for (uint32_t now = 0; now < 60000; now += 100) c.update(now, ok, t, 14000, rpm);
  CHECK(!c.relay && c.seat[0].heat_duty == 0 && c.seat[0].fan[0].pct == 0);
}

static void test_sensor() {
  Rig g;
  g.r.heat[0] = 3; g.run(2000);
  g.ok[0] = false; g.run(100);
  CHECK(g.c.seat[0].heat_duty == 0);                 // od razu
  CHECK(g.c.seat[0].fault(false) == F_OK);           // jeden zły odczyt to nie awaria
  g.run(1000);
  CHECK(g.c.seat[0].fault(false) == F_SENSOR && !g.c.relay);
  g.ok[0] = true; g.run(5000);
  CHECK(g.c.seat[0].heat_duty == 0);                 // trzyma do wyłączenia
  g.r.heat[0] = 0; g.run(1000);
  g.r.heat[0] = 3; g.run(1000);
  CHECK(g.c.seat[0].heat_duty == 100);
}

static void test_hot() {
  Rig g;
  g.r.heat[0] = 3; g.r.heat[1] = 1; g.run(2000);
  g.temp[0] = 450; g.run(100);
  CHECK(g.c.seat[0].fault(false) == F_HOT);
  CHECK(!g.c.relay && g.c.seat[1].heat_duty == 0);   // przekaźnik odcina obie maty
  g.r.heat[0] = 0; g.temp[0] = 420; g.run(1000);
  CHECK(!g.c.relay);
  g.temp[0] = 390; g.run(1000);
  CHECK(g.c.relay && g.c.seat[1].heat_duty == 100 && g.c.seat[0].heat_duty == 0);
}

static void test_norise() {
  Rig g;
  g.r.heat[0] = 1; g.run(RISE_WINDOW_MS - 2000);
  CHECK(g.c.seat[0].heat_duty == 100);
  g.run(4000);
  CHECK(g.c.seat[0].fault(false) == F_NORISE && !g.c.relay);
  // Normalne grzanie 1 °C / min… 0,5 °C co minutę to za mało, 2 °C na okno wystarcza.
  Rig h;
  h.r.heat[0] = 3;
  for (int i = 0; i < 20; i++) { h.run(60000); h.temp[0] += 6; }
  CHECK(h.c.seat[0].fault(false) == F_OK && h.c.seat[0].heat_duty == 100);
}

static void test_time_limit() {
  Rig g;
  g.temp[0] = 350;
  g.r.heat[0] = 3; g.run(HEAT_MAX_MS - 5000);
  CHECK(g.c.relay);
  g.run(10000);
  CHECK(g.c.seat[0].fault(false) == F_TIME && !g.c.relay);
}

static void test_voltage() {
  Rig g;
  g.r.heat[0] = 2; g.run(2000);
  g.mv = 11000; g.run(3000);
  CHECK(g.c.relay);                                  // rozruch: krótki dołek
  g.run(4000);
  CHECK(!g.c.relay && g.c.seat[0].fault(g.c.volt.low) == F_LOWV);
  g.mv = 12300; g.run(20000);
  CHECK(!g.c.relay);                                 // histereza
  g.mv = 13800; g.run(7000);
  CHECK(g.c.relay && g.c.seat[0].heat_duty == 100);  // wraca samo
}

static void test_runaway() {
  Rig g;
  g.r.heat[1] = 1; g.temp[1] = 250; g.run(2000);
  for (int i = 0; i < 40; i++) { g.temp[0] += 10; g.run(5000); if (g.temp[1] < 310) g.temp[1] += 5; }
  CHECK(g.c.seat[0].fault(false) == F_RUNAWAY && !g.c.relay);
  g.r.heat[1] = 0; g.temp[0] = 200; g.run(5000);
  g.r.heat[1] = 1; g.run(5000);
  CHECK(!g.c.relay);                                 // tylko odłączenie zasilania
  // Auto stało w słońcu: gorący fotel, nikt nie grzeje — to nie awaria.
  Rig s;
  s.temp[0] = s.temp[1] = 300; s.run(1000);
  for (int i = 0; i < 40; i++) { s.temp[0] += 10; s.run(5000); }
  CHECK(s.c.seat[0].fault(false) == F_OK);
}

static void test_fan() {
  Rig g;
  Fan* f = g.c.seat[0].fan;
  g.r.vent[0][0] = 40; g.run(200);
  CHECK(f[0].pct == 100 && f[1].pct == 0);           // rozruch; siedzisko stoi
  g.rpm[0][0] = 5000; g.run(2000);
  CHECK(f[0].pct == 40 && g.c.seat[0].fault(false) == F_OK);
  g.r.vent[0][1] = 70; g.rpm[0][1] = 8000; g.run(2000);
  CHECK(f[0].pct == 40 && f[1].pct == 70);           // niezależne
  CHECK(g.c.seat[1].fan[0].pct == 0 && g.c.seat[1].fan[1].pct == 0);
  g.rpm[0][1] = 0; g.run(7000);
  CHECK(g.c.seat[0].fault(false) == F_FAN_CUSHION && f[1].pct == 70);
  g.rpm[0][0] = 0; g.run(7000);
  CHECK(g.c.seat[0].fault(false) == F_FAN_BOTH);
  g.r.vent[0][1] = 0; g.run(1000);
  CHECK(g.c.seat[0].fault(false) == F_FAN_BACK && f[1].pct == 0);
  g.r.vent[0][0] = 5; g.run(1000);
  CHECK(f[0].pct == FAN_MIN_PCT);
  // Nawiew choćby w jednej strefie wyklucza grzanie całego fotela.
  g.r.heat[0] = 3; g.run(2000);
  CHECK(g.c.seat[0].heat_duty == 0 && !g.c.relay);
  g.r.vent[0][0] = 0; g.r.vent[0][1] = 40; g.run(2000);
  CHECK(g.c.seat[0].heat_duty == 0 && !g.c.relay);
  g.r.vent[0][1] = 0; g.run(2000);
  CHECK(g.c.seat[0].heat_duty == 100 && g.c.relay);
}

static void test_millis_wrap() {
  Rig g(0xFFFFFFFFUL - 12000UL);
  g.r.heat[0] = 3; g.run(20000);                     // przechodzi przez zero
  CHECK(g.c.relay && g.c.seat[0].heat_duty == 100);
}

static void test_slow_pwm() {
  uint32_t on[2] = {0, 0}, both = 0;
  for (uint32_t t = 0; t < 2000; t++) {
    bool a = slow_pwm_on(t, 50, 0), b = slow_pwm_on(t, 50, 1);
    on[0] += a; on[1] += b; both += a && b;
  }
  CHECK(on[0] == 1000 && on[1] == 1000 && both == 0);
  CHECK(!slow_pwm_on(0, 0, 0) && slow_pwm_on(1999, 100, 0));
}

int main() {
  test_parser(); test_levels_and_target(); test_link_loss(); test_no_command_no_heat();
  test_sensor(); test_hot(); test_norise(); test_time_limit(); test_voltage();
  test_runaway(); test_fan(); test_millis_wrap(); test_slow_pwm();
  if (failures) { std::printf("%d failed\n", failures); return 1; }
  std::printf("seat_logic: ok\n");
  return 0;
}
