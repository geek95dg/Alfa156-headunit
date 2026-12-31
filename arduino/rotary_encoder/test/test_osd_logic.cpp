// Host test of osd_logic.h — the OSD brightness key queue.
#include <cstdint>
#include <vector>

#include "../osd_logic.h"
#include "test_host.h"

// Drive the queue every `stepMs` and record the output level per ms.
struct Sim {
  OsdQueue q;
  uint32_t t;
  std::vector<uint8_t> out;     // key driven at each tick
  int idleEvents = 0;
  explicit Sim(uint32_t start = 1000) : t(start) { osdInit(q); }
  void run(uint32_t ms, uint32_t stepMs = 1) {
    for (uint32_t e = 0; e < ms; e += stepMs, t += stepMs) {
      out.push_back(osdStep(q, t));
      if (q.finished) {
        q.finished = false;
        idleEvents++;
      }
    }
  }
  // Number of rising edges of `key` in the recorded output.
  int presses(uint8_t key) const {
    int n = 0;
    uint8_t prev = OSD_KEY_NONE;
    for (uint8_t k : out) {
      if (k == key && prev != key) n++;
      prev = k;
    }
    return n;
  }
  // Longest continuous run of `key`.
  uint32_t longest(uint8_t key) const {
    uint32_t best = 0, cur = 0;
    for (uint8_t k : out) {
      cur = (k == key) ? cur + 1 : 0;
      if (cur > best) best = cur;
    }
    return best;
  }
  // Shortest gap (run of NONE) between two presses.
  uint32_t shortestGap() const {
    uint32_t best = 0xFFFFFFFF, cur = 0;
    bool seenPress = false;
    for (uint8_t k : out) {
      if (k == OSD_KEY_NONE) {
        cur++;
      } else {
        if (seenPress && cur > 0 && cur < best) best = cur;
        seenPress = true;
        cur = 0;
      }
    }
    return best;
  }
};

static void test_idle_outputs_nothing() {
  Sim s;
  s.run(500);
  CHECK(s.presses(OSD_KEY_UP) == 0 && s.presses(OSD_KEY_DN) == 0);
  CHECK(!osdBusy(s.q));
  CHECK(osdRemaining(s.q) == 0);
}

static void test_n_presses_with_exact_timing() {
  Sim s;
  CHECK(osdStart(s.q, OSD_KEY_UP, 5, s.t) == OSD_OK);
  CHECK(osdBusy(s.q));
  CHECK(osdRemaining(s.q) == 5);
  s.run(5 * (OSD_PRESS_MS_DEFAULT + OSD_GAP_MS_DEFAULT) + 50);
  CHECK(s.presses(OSD_KEY_UP) == 5);
  CHECK(s.presses(OSD_KEY_DN) == 0);
  CHECK(s.longest(OSD_KEY_UP) == OSD_PRESS_MS_DEFAULT);
  CHECK(s.shortestGap() == OSD_GAP_MS_DEFAULT);
  CHECK(!osdBusy(s.q));
  CHECK(s.idleEvents == 1);
}

static void test_busy_refuses_new_command() {
  Sim s;
  CHECK(osdStart(s.q, OSD_KEY_DN, 3, s.t) == OSD_OK);
  s.run(100);
  CHECK(osdStart(s.q, OSD_KEY_UP, 1, s.t) == OSD_ERR_BUSY);
  CHECK(osdStart(s.q, OSD_KEY_DN, 1, s.t) == OSD_ERR_BUSY);
  CHECK(osdSetTiming(s.q, 100, 100) == OSD_ERR_BUSY);
  s.run(1000);
  CHECK(s.presses(OSD_KEY_DN) == 3);
  CHECK(s.presses(OSD_KEY_UP) == 0);
  // after the last gap a new command is accepted
  CHECK(osdStart(s.q, OSD_KEY_UP, 1, s.t) == OSD_OK);
}

static void test_range_checks() {
  OsdQueue q;
  osdInit(q);
  CHECK(osdStart(q, OSD_KEY_UP, 0, 0) == OSD_ERR_RANGE);
  CHECK(osdStart(q, OSD_KEY_UP, OSD_MAX_COUNT + 1, 0) == OSD_ERR_RANGE);
  CHECK(osdStart(q, OSD_KEY_UP, 1000, 0) == OSD_ERR_RANGE);
  CHECK(osdStart(q, OSD_KEY_NONE, 1, 0) == OSD_ERR_KEY);
  CHECK(osdStart(q, 7, 1, 0) == OSD_ERR_KEY);
  CHECK(osdStart(q, OSD_KEY_POWER, 2, 0) == OSD_ERR_RANGE);   // never a series
  CHECK(!osdBusy(q));
  CHECK(osdStart(q, OSD_KEY_DN, OSD_MAX_COUNT, 0) == OSD_OK);
  CHECK(osdRemaining(q) == OSD_MAX_COUNT);
}

static void test_stop_releases_immediately() {
  Sim s;
  CHECK(osdStart(s.q, OSD_KEY_UP, 10, s.t) == OSD_OK);
  s.run(30);
  CHECK(s.out.back() == OSD_KEY_UP);           // mid-press
  uint8_t dropped = osdStop(s.q);
  CHECK(dropped == 10);
  CHECK(osdStep(s.q, s.t) == OSD_KEY_NONE);
  CHECK(!osdBusy(s.q));
  CHECK(s.q.finished == false);
  s.run(2000);
  CHECK(s.presses(OSD_KEY_UP) == 1);           // the one cut short, no more
}

static void test_never_two_keys_at_once_and_test_sequence() {
  // Right/Down opens the panel's brightness menu, then darker, then brighter.
  for (uint8_t menu : {OSD_KEY_UP, OSD_KEY_DN}) {
    Sim s;
    CHECK(osdStartTest(s.q, menu, s.t) == OSD_OK);
    CHECK(osdRemaining(s.q) == 3);
    s.run(OSD_PRESS_MS_DEFAULT * 3 + OSD_TEST_PAUSE_MS * 2 + OSD_GAP_MS_DEFAULT + 100);
    std::vector<uint8_t> order;
    uint8_t prev = OSD_KEY_NONE;
    for (uint8_t k : s.out) {
      if (k != OSD_KEY_NONE && prev == OSD_KEY_NONE) order.push_back(k);
      prev = k;
    }
    CHECK((order == std::vector<uint8_t>{menu, OSD_KEY_DN, OSD_KEY_UP}));
    CHECK(s.shortestGap() >= OSD_TEST_PAUSE_MS);   // each step visible
    CHECK(!osdBusy(s.q));
    CHECK(s.idleEvents == 1);
  }
  OsdQueue q;
  osdInit(q);
  CHECK(osdStartTest(q, OSD_KEY_POWER, 0) == OSD_ERR_KEY);
  CHECK(osdStartTest(q, OSD_KEY_UP, 0) == OSD_OK);
  CHECK(osdStop(q) == 3);
  CHECK(osdStart(q, OSD_KEY_UP, 1, 0) == OSD_OK && osdRemaining(q) == 1);
}

static void test_timing_bounds_and_custom_timing() {
  OsdQueue q;
  osdInit(q);
  CHECK(osdSetTiming(q, OSD_PRESS_MS_MIN - 1, 100) == OSD_ERR_RANGE);
  CHECK(osdSetTiming(q, OSD_PRESS_MS_MAX + 1, 100) == OSD_ERR_RANGE);
  CHECK(osdSetTiming(q, 100, OSD_GAP_MS_MIN - 1) == OSD_ERR_RANGE);
  CHECK(osdSetTiming(q, 100, OSD_GAP_MS_MAX + 1) == OSD_ERR_RANGE);
  CHECK(q.pressMs == OSD_PRESS_MS_DEFAULT && q.gapMs == OSD_GAP_MS_DEFAULT);
  Sim s;
  CHECK(osdSetTiming(s.q, 200, 300) == OSD_OK);
  CHECK(osdStart(s.q, OSD_KEY_DN, 2, s.t) == OSD_OK);
  s.run(1200);
  CHECK(s.presses(OSD_KEY_DN) == 2);
  CHECK(s.longest(OSD_KEY_DN) == 200);
  CHECK(s.shortestGap() == 300);
}

static void test_coarse_loop_still_bounded() {
  // A slow loop (7 ms per pass) may stretch a press by < one pass, never more.
  Sim s;
  CHECK(osdStart(s.q, OSD_KEY_UP, 3, s.t) == OSD_OK);
  s.run(2000, 7);
  CHECK(s.presses(OSD_KEY_UP) == 3);
  CHECK(s.longest(OSD_KEY_UP) * 7 < OSD_PRESS_MS_DEFAULT + 7 + 1);
}

static void test_delayed_first_step_keeps_full_press() {
  // The command is accepted at t, but the loop only reaches osdStep() 100 ms
  // later (I2C timeout, slow print). The press must still last pressMs from
  // the moment the output really went HIGH — not be cut to nothing.
  Sim s;
  CHECK(osdStart(s.q, OSD_KEY_DN, 2, s.t) == OSD_OK);
  s.t += 100;                                   // loop stalled, pin still LOW
  s.run(2 * (OSD_PRESS_MS_DEFAULT + OSD_GAP_MS_DEFAULT) + 50);
  CHECK(s.out.front() == OSD_KEY_DN);           // first step drives the key
  CHECK(s.presses(OSD_KEY_DN) == 2);
  CHECK(s.longest(OSD_KEY_DN) == OSD_PRESS_MS_DEFAULT);
  // the first press alone is a full pressMs
  uint32_t first = 0;
  while (first < s.out.size() && s.out[first] == OSD_KEY_DN) first++;
  CHECK(first == OSD_PRESS_MS_DEFAULT);
  // same when the stall is longer than the whole press
  Sim l;
  CHECK(osdStart(l.q, OSD_KEY_UP, 1, l.t) == OSD_OK);
  l.t += 5000;
  l.run(OSD_PRESS_MS_DEFAULT + OSD_GAP_MS_DEFAULT + 10);
  CHECK(l.presses(OSD_KEY_UP) == 1);
  CHECK(l.longest(OSD_KEY_UP) == OSD_PRESS_MS_DEFAULT);
  CHECK(l.idleEvents == 1);
}

static void test_hold() {
  Sim s;
  CHECK(osdStartHold(s.q, OSD_KEY_POWER, 1000, s.t) == OSD_ERR_KEY);   // never Power
  CHECK(osdStartHold(s.q, OSD_KEY_UP, OSD_HOLD_MS_MIN - 1, s.t) == OSD_ERR_RANGE);
  CHECK(osdStartHold(s.q, OSD_KEY_UP, OSD_HOLD_MS_MAX + 1, s.t) == OSD_ERR_RANGE);
  CHECK(!osdBusy(s.q));
  CHECK(osdStartHold(s.q, OSD_KEY_UP, 3000, s.t) == OSD_OK);
  CHECK(osdRemaining(s.q) == 1);
  CHECK(!osdPressTimed(s.q));
  CHECK(osdStart(s.q, OSD_KEY_DN, 1, s.t) == OSD_ERR_BUSY);
  s.run(3000 + OSD_GAP_MS_DEFAULT + 50);
  CHECK(s.presses(OSD_KEY_UP) == 1);
  CHECK(s.longest(OSD_KEY_UP) == 3000);
  CHECK(s.idleEvents == 1);
  // the next ordinary press is short again
  s.out.clear();
  CHECK(osdStart(s.q, OSD_KEY_UP, 2, s.t) == OSD_OK);
  CHECK(osdPressTimed(s.q));
  s.run(600);
  CHECK(s.longest(OSD_KEY_UP) == OSD_PRESS_MS_DEFAULT);
  // STOP releases a hold at once and leaves nothing behind
  CHECK(osdStartHold(s.q, OSD_KEY_DN, 20000, s.t) == OSD_OK);
  s.run(1000);
  osdStop(s.q);
  CHECK(osdStep(s.q, s.t) == OSD_KEY_NONE);
  CHECK(s.q.holdMs == 0);
}

static void test_millis_rollover() {
  Sim s(0xFFFFFFFFUL - 100);
  CHECK(osdStart(s.q, OSD_KEY_UP, 4, s.t) == OSD_OK);
  s.run(1500);
  CHECK(s.presses(OSD_KEY_UP) == 4);
  CHECK(s.longest(OSD_KEY_UP) == OSD_PRESS_MS_DEFAULT);
  CHECK(!osdBusy(s.q));
}

int main() {
  test_idle_outputs_nothing();
  test_n_presses_with_exact_timing();
  test_busy_refuses_new_command();
  test_range_checks();
  test_stop_releases_immediately();
  test_never_two_keys_at_once_and_test_sequence();
  test_timing_bounds_and_custom_timing();
  test_coarse_loop_still_bounded();
  test_delayed_first_step_keeps_full_press();
  test_hold();
  test_millis_rollover();
  return finish("osd_logic");
}
