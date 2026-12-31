// Host test of cmd_parse.h — serial line assembly, the command whitelist
// and the rate limit.
#include <cstdint>
#include <cstring>
#include <string>

#include "../cmd_parse.h"
#include "test_host.h"

static bool parse(const char *s, Command &c) { return cmdParse(s, c); }

static uint8_t type_of(const char *s) {
  Command c;
  return parse(s, c) ? c.type : (uint8_t)CMD_INVALID;
}

static void test_simple_commands_case_insensitive() {
  CHECK(type_of("HELP") == CMD_HELP);
  CHECK(type_of("help") == CMD_HELP);
  CHECK(type_of("?") == CMD_HELP);
  CHECK(type_of("VER?") == CMD_VER);
  CHECK(type_of("val") == CMD_VAL);
  CHECK(type_of("VAL2") == CMD_VAL2);
  CHECK(type_of("Adc") == CMD_ADC);
  CHECK(type_of("ADC2") == CMD_ADC2);
  CHECK(type_of("CAL") == CMD_CAL);
  CHECK(type_of("cal2") == CMD_CAL2);
  CHECK(type_of("RESET") == CMD_RESET);
  CHECK(type_of("RESET2") == CMD_RESET2);
  CHECK(type_of("LUX?") == CMD_LUX);
  CHECK(type_of("gauge?") == CMD_GAUGE);
  CHECK(type_of("OSD?") == CMD_OSD_STATUS);
  CHECK(type_of("  HELP  ") == CMD_HELP);          // surrounding spaces ok
}

static void test_osd_commands() {
  Command c;
  CHECK(parse("OSD UP 5", c) && c.type == CMD_OSD_UP && c.a == 5);
  CHECK(parse("osd dn 64", c) && c.type == CMD_OSD_DN && c.a == 64);
  CHECK(parse("OSD UP", c) && c.type == CMD_OSD_UP && c.a == 1);
  CHECK(parse("OSD  DN   3", c) && c.type == CMD_OSD_DN && c.a == 3);
  CHECK(parse("OSD HOLD UP 500", c) && c.type == CMD_OSD_HOLD_UP && c.a == 500);
  CHECK(parse("osd hold dn 20000", c) && c.type == CMD_OSD_HOLD_DN && c.a == 20000);
  CHECK(parse("OSD STOP", c) && c.type == CMD_OSD_STOP);
  CHECK(parse("OSD TEST", c) && c.type == CMD_OSD_TEST);
  CHECK(parse("OSD PWR", c) && c.type == CMD_OSD_PWR);
  CHECK(parse("OSD T 80 120", c) && c.type == CMD_OSD_TIMING && c.a == 80 && c.b == 120);
  CHECK(parse("OSD T 30 50", c) && c.a == 30 && c.b == 50);
  CHECK(parse("OSD T 500 2000", c) && c.a == 500 && c.b == 2000);
}

static void test_rejects_garbage_and_out_of_range() {
  Command c;
  const char *unknown[] = {
    "", "   ", "HELLO", "CAL3", "RESET 2", "CALL", "OSD", "OSD JUMP 1",
    "VAL VAL", "LUX", "GAUGE", "VER", "HELP ME", "rm -rf /", "OSD?X",
  };
  for (const char *s : unknown) {
    CHECK(!parse(s, c));
    CHECK(c.type == CMD_INVALID);
  }
  const char *badArgs[] = {
    "OSD HOLD", "OSD HOLD UP", "OSD HOLD UP 499", "OSD HOLD DN 20001",
    "OSD HOLD PWR 1000", "OSD HOLD UP 65999", "OSD HOLD UP 900 1",
    "OSD UP 0", "OSD UP 65", "OSD DN 1000", "OSD UP -1", "OSD UP +1",
    "OSD UP 01", "OSD UP 1x", "OSD UP 99999", "OSD UP 1 2", "OSD STOP 1",
    "OSD TEST 2", "OSD PWR 1", "OSD T 80", "OSD T 29 120", "OSD T 501 120",
    "OSD T 80 49", "OSD T 80 2001", "OSD T 80 120 5", "OSD T a b",
  };
  for (const char *s : badArgs) {
    CHECK(!parse(s, c));
    CHECK(c.type == CMD_INVALID);
    CHECK(c.error == CMD_ERR_ARG);
  }
  CHECK(!parse("OSD UP 1 2 3 4 5", c));            // too many words
  CHECK(!parse("A B C D E", c));
}

static LineStatus feed(LineReader &r, const std::string &s) {
  LineStatus last = LINE_NONE;
  for (unsigned char ch : s) {
    LineStatus st = lineFeed(r, ch);
    if (st != LINE_NONE) last = st;
  }
  return last;
}

static void test_line_reader() {
  LineReader r;
  lineInit(r);
  CHECK(feed(r, "OSD UP 3\n") == LINE_READY);
  CHECK(std::strcmp(r.buf, "OSD UP 3") == 0);
  CHECK(feed(r, "HELP\r\n") == LINE_READY);       // CRLF: second empty line ignored
  CHECK(std::strcmp(r.buf, "HELP") == 0);
  CHECK(feed(r, "\n\n\r") == LINE_NONE);           // empty lines ignored
  // over-long line is dropped whole, then the next line works again
  CHECK(feed(r, std::string(CMD_MAX_LEN + 5, 'A') + "\n") == LINE_TOO_LONG);
  CHECK(feed(r, "VAL\n") == LINE_READY);
  CHECK(std::strcmp(r.buf, "VAL") == 0);
  // exactly CMD_MAX_LEN is fine
  CHECK(feed(r, std::string(CMD_MAX_LEN, 'B') + "\n") == LINE_READY);
  // a control / non-ASCII byte invalidates the whole line
  CHECK(feed(r, std::string("OSD UP\x01 3\n")) == LINE_BAD);
  CHECK(feed(r, std::string("OSD UP \xC3\xB3\n")) == LINE_BAD);
  CHECK(feed(r, "OSD\tUP\n") == LINE_BAD);
  CHECK(feed(r, "OSD DN 2\n") == LINE_READY);
  CHECK(std::strcmp(r.buf, "OSD DN 2") == 0);
  // no line end yet → nothing
  CHECK(feed(r, "OSD STOP") == LINE_NONE);
  CHECK(feed(r, "\n") == LINE_READY);
}

static void test_rate_limit() {
  CmdRate rate;
  rateInit(rate, 0);
  int allowed = 0;
  for (int i = 0; i < 50; i++) allowed += rateAllow(rate, 10 + i) ? 1 : 0;
  CHECK(allowed == CMD_RATE_MAX);
  CHECK(rateAllow(rate, CMD_RATE_WINDOW_MS + 5));   // next window
  // across the 32-bit wrap
  const uint32_t base = 0xFFFFFF00UL;
  rateInit(rate, base);
  for (uint32_t i = 0; i < CMD_RATE_MAX; i++) CHECK(rateAllow(rate, base + i));
  CHECK(!rateAllow(rate, base + 20u));
  CHECK(rateAllow(rate, base + (uint32_t)CMD_RATE_WINDOW_MS));
}

static void test_fuzz_never_crashes_and_only_whitelist_passes() {
  // Deterministic pseudo-random lines: anything accepted must be a known type
  // and OSD counts must stay in range.
  uint32_t x = 12345;
  for (int n = 0; n < 20000; n++) {
    char buf[CMD_MAX_LEN + 1];
    int len = (int)(x % (CMD_MAX_LEN + 1));
    for (int i = 0; i < len; i++) {
      x = x * 1103515245u + 12345u;
      static const char alpha[] = "OSDUPNTEST 0123456789?HLVACRGXlux";
      buf[i] = alpha[(x >> 16) % (sizeof(alpha) - 1)];
    }
    buf[len] = '\0';
    x = x * 1103515245u + 12345u;
    Command c;
    if (cmdParse(buf, c)) {
      CHECK(c.type > CMD_INVALID && c.type <= CMD_OSD_PWR);
      if (c.type == CMD_OSD_UP || c.type == CMD_OSD_DN) CHECK(c.a >= 1 && c.a <= OSD_MAX_COUNT);
      if (c.type == CMD_OSD_TIMING) {
        CHECK(c.a >= OSD_PRESS_MS_MIN && c.a <= OSD_PRESS_MS_MAX);
        CHECK(c.b >= OSD_GAP_MS_MIN && c.b <= OSD_GAP_MS_MAX);
      }
    } else {
      CHECK(c.type == CMD_INVALID);
    }
  }
}

int main() {
  test_simple_commands_case_insensitive();
  test_osd_commands();
  test_rejects_garbage_and_out_of_range();
  test_line_reader();
  test_rate_limit();
  test_fuzz_never_crashes_and_only_whitelist_passes();
  return finish("cmd_parse");
}
