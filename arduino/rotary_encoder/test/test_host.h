// Minimal CHECK harness shared by the rotary_encoder host tests
// (g++ -std=c++17 -Wall -Wextra -Werror; run by `make -C arduino
// rotary_encoder-test` and from pytest).
#pragma once
#include <cmath>
#include <cstdio>
#include <cstdlib>

static int failures = 0;
#define CHECK(cond)                                                          \
  do {                                                                       \
    if (!(cond)) {                                                           \
      std::fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);   \
      failures++;                                                            \
    }                                                                        \
  } while (0)

#define CHECK_NEAR(a, b, tol) CHECK(std::fabs((double)(a) - (double)(b)) <= (double)(tol))

static inline int finish(const char *name) {
  if (failures) {
    std::fprintf(stderr, "%s: %d failure(s)\n", name, failures);
    return 1;
  }
  std::printf("rotary_encoder %s: OK\n", name);
  return 0;
}
