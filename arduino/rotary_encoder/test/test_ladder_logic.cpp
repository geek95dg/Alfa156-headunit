// Host test of ladder_logic.h — two independent ladder pods (A0 steering
// wheel adapter, A6 knob panel) from measured resistance tables.
#include <cstdint>

#include "../ladder_logic.h"
#include "test_host.h"

static const int TOL = 40;
static const int IDLE = 1000;

// Pod 1 as measured (the sketch's SWC_R_OHM) and the ADC table it replaced.
static const uint32_t SWC_R[10] = {734, 181, 1863, 472, 1, 331, 1237, 14660, 4110, 82};
static const uint16_t SWC_OLD[10] = {433, 157, 666, 328, 1, 254, 566, 958, 823, 78};

static void test_ohms_reproduce_the_old_pod1_table() {
  uint16_t v[10];
  ladderFromOhms(SWC_R, v, 10, 1000);
  for (int i = 0; i < 10; i++) CHECK(v[i] == SWC_OLD[i]);
}

static void test_ohm_formula_edges() {
  CHECK(ladderOhmToAdc(0, 1000) == LADDER_ADC_UNSET);          // not measured
  CHECK(ladderOhmToAdc(1, 1000) == 1);
  CHECK(ladderOhmToAdc(1000, 1000) == 512);
  CHECK(ladderOhmToAdc(470, 1000) == 327);
  CHECK(ladderOhmToAdc(1000, 2200) == 320);
  CHECK(ladderOhmToAdc(LADDER_R_MAX_OHM, 1000) == 1022);
  CHECK(ladderOhmToAdc(LADDER_R_MAX_OHM + 1, 1000) == LADDER_ADC_UNSET);
  CHECK(ladderOhmToAdc(4000000000UL, 1000) == LADDER_ADC_UNSET);  // no overflow
  CHECK(ladderOhmToAdc(100, 0) == LADDER_ADC_UNSET);
}

// Knob panel (PANEL_R_OHM), measured with a 20 k range (steps of 10 Ω).
static void test_measured_panel() {
  const uint32_t ohm[9] = {740, 190, 1870, 1240, 480, 4130, 340, 14670, 1};
  uint16_t v[9];
  ladderFromOhms(ohm, v, 9, 1000);
  uint8_t i = 0, j = 0;
  CHECK(!ladderNextTooClose(v, 9, TOL, i, j));
  for (int8_t k = 0; k < 9; k++) {
    CHECK(!ladderNearIdle(v[k], TOL, IDLE));
    // the meter's rounding, 5 % resistors and the internal pull-up (20..50 k)
    // in parallel to the 1 k still give the same button
    const uint32_t pull[3] = {950, 1000, 1050};
    for (uint32_t pu : pull) {
      CHECK(ladderMatch(ladderOhmToAdc(ohm[k] + 5, pu), v, 9, TOL, IDLE) == k);
    }
  }
}

static void test_two_pods_are_independent() {
  uint16_t pod1[10], pod2[9];
  ladderFromOhms(SWC_R, pod1, 10, 1000);
  // Panel #2 partially measured: VOL+ 470 Ω, VOL- 3000 Ω, PLAY 1 Ω, rest 0.
  const uint32_t panelR[9] = {470, 3000, 1, 0, 0, 0, 0, 0, 0};
  ladderFromOhms(panelR, pod2, 9, 1000);
  CHECK(ladderUnsetCount(pod2, 9) == 6);
  CHECK(ladderUnsetCount(pod1, 10) == 0);

  // The same ADC value means different buttons on the two pods.
  CHECK(ladderMatch(330, pod1, 10, TOL, IDLE) == 3);   // pod 1: NEXT (328)
  CHECK(ladderMatch(330, pod2, 9, TOL, IDLE) == 0);    // pod 2: VOL+ (327)
  // Idle on both
  CHECK(ladderMatch(1015, pod1, 10, TOL, IDLE) == -1);
  CHECK(ladderMatch(1015, pod2, 9, TOL, IDLE) == -1);
  // Unmeasured buttons never match (pod 2 has nothing near 666)
  CHECK(ladderMatch(666, pod1, 10, TOL, IDLE) == 2);
  CHECK(ladderMatch(666, pod2, 9, TOL, IDLE) == -1);
}

static void test_all_zero_table_matches_nothing() {
  const uint32_t zeros[9] = {0, 0, 0, 0, 0, 0, 0, 0, 0};
  uint16_t v[9];
  ladderFromOhms(zeros, v, 9, 1000);
  CHECK(ladderUnsetCount(v, 9) == 9);
  for (int adc = 0; adc <= 1023; adc++) CHECK(ladderMatch(adc, v, 9, TOL, IDLE) == -1);
}

static void test_match_nearest_within_tolerance() {
  const uint16_t v[3] = {100, 180, LADDER_ADC_UNSET};
  CHECK(ladderMatch(100, v, 3, TOL, IDLE) == 0);
  CHECK(ladderMatch(139, v, 3, TOL, IDLE) == 0);
  CHECK(ladderMatch(141, v, 3, TOL, IDLE) == 1);
  CHECK(ladderMatch(221, v, 3, TOL, IDLE) == -1);      // beyond tolerance
  CHECK(ladderMatch(59, v, 3, TOL, IDLE) == -1);
  CHECK(ladderMatch(-5, v, 3, TOL, IDLE) == -1);
  CHECK(ladderMatch(1001, v, 3, TOL, IDLE) == -1);
}

static void test_too_close_and_near_idle_reports() {
  const uint16_t v[5] = {100, 130, 500, 520, LADDER_ADC_UNSET};
  uint8_t i = 0, j = 0;
  int pairs = 0;
  uint8_t pi[4], pj[4];
  while (ladderNextTooClose(v, 5, TOL, i, j) && pairs < 4) {
    pi[pairs] = i;
    pj[pairs] = j;
    pairs++;
    j++;
  }
  CHECK(pairs == 2);
  CHECK(pi[0] == 0 && pj[0] == 1);
  CHECK(pi[1] == 2 && pj[1] == 3);
  uint16_t pod1[10];
  ladderFromOhms(SWC_R, pod1, 10, 1000);
  i = 0;
  j = 0;
  CHECK(!ladderNextTooClose(pod1, 10, TOL, i, j));     // the real pod 1 is fine
  CHECK(ladderNearIdle(980, TOL, IDLE));
  CHECK(!ladderNearIdle(958, TOL, IDLE));
  CHECK(!ladderNearIdle(LADDER_ADC_UNSET, TOL, IDLE));
}

int main() {
  test_ohms_reproduce_the_old_pod1_table();
  test_ohm_formula_edges();
  test_measured_panel();
  test_two_pods_are_independent();
  test_all_zero_table_matches_nothing();
  test_match_nearest_within_tolerance();
  test_too_close_and_near_idle_reports();
  return finish("ladder_logic");
}
