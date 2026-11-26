// Checks the gamma LUT in ../src/gamma.c (SPEC §4.2).
#include <math.h>

#include "../src/gamma.h"
#include "test_runner.h"

static uint8_t lut[256];

static void test_endpoints(void) {
    CHECK(lut[0] == 0);
    CHECK(lut[255] == 255);
}

static void test_monotonic(void) {
    for (int i = 1; i < 256; i++) {
        CHECK(lut[i] >= lut[i - 1]);
    }
}

static void test_midpoint_matches_gamma_2_2(void) {
    const int expected = (int)lround(255.0 * pow(128.0 / 255.0, 2.2));
    const int diff = lut[128] - expected;
    CHECK(diff >= -1 && diff <= 1);
}

static void test_darkens_midtones(void) {
    // Gamma > 1 maps every midtone below the identity line.
    for (int i = 1; i < 255; i++) {
        CHECK(lut[i] <= i);
    }
}

int main(void) {
    gamma_build_lut(lut);
    RUN_TEST(test_endpoints);
    RUN_TEST(test_monotonic);
    RUN_TEST(test_midpoint_matches_gamma_2_2);
    RUN_TEST(test_darkens_midtones);
    if (test_failures) {
        fprintf(stderr, "%d check(s) failed\n", test_failures);
        return 1;
    }
    return 0;
}
