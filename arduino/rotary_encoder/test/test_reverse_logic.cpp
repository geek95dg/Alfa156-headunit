// Host test of reverse_logic.h — debounce and repetition of the REV: line.
#include <cstdint>
#include <cstdio>

#include "../reverse_logic.h"
#include "test_host.h"

static void run(uint32_t t0) {
  ReverseState s;
  reverseInit(s, t0);
  CHECK(reverseStep(s, false, t0) && !s.on);           // first state at once
  reverseSent(s, t0);
  CHECK(!reverseStep(s, false, t0 + 1));

  // a spike shorter than REV_ON_MS changes nothing
  CHECK(!reverseStep(s, true, t0 + 10));
  CHECK(!reverseStep(s, true, t0 + 10 + REV_ON_MS - 1));
  CHECK(!reverseStep(s, false, t0 + 10 + REV_ON_MS) && !s.on);

  // engaged
  CHECK(!reverseStep(s, true, t0 + 100));
  CHECK(reverseStep(s, true, t0 + 100 + REV_ON_MS) && s.on);
  CHECK(reverseStep(s, true, t0 + 101 + REV_ON_MS));    // not sent yet → again
  reverseSent(s, t0 + 200);
  CHECK(!reverseStep(s, true, t0 + 201));

  // contact bounce while engaged: stays on
  CHECK(!reverseStep(s, false, t0 + 300));
  CHECK(!reverseStep(s, false, t0 + 300 + REV_OFF_MS - 1) && s.on);
  CHECK(!reverseStep(s, true, t0 + 300 + REV_OFF_MS) && s.on);

  // repeated every REV_REPORT_MS
  CHECK(!reverseStep(s, true, t0 + 200 + REV_REPORT_MS - 1));
  CHECK(reverseStep(s, true, t0 + 200 + REV_REPORT_MS) && s.on);
  reverseSent(s, t0 + 200 + REV_REPORT_MS);

  // released
  uint32_t r = t0 + 3000;
  CHECK(!reverseStep(s, false, r));
  CHECK(reverseStep(s, false, r + REV_OFF_MS) && !s.on);
}

int main() {
  run(0);
  run(0xFFFFFFFFu - 150);      // across the millis() overflow
  return finish("reverse_logic");
}
