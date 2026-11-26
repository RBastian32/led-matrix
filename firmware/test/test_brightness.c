// Checks the brightness scaling and BCM timing in ../src/brightness.c
// (SPEC §4.2).
#include "../src/brightness.h"
#include "../src/config.h"
#include "test_runner.h"

static void test_never_exceeds_cap(void) {
    for (int pct = 0; pct <= 100; pct++) {
        const int level = brightness_effective(pct);
        CHECK(level >= 0);
        CHECK(level <= MAX_BRIGHTNESS);
    }
}

static void test_scales_by_cap(void) {
    CHECK(brightness_effective(0) == 0);
    CHECK(brightness_effective(100) == MAX_BRIGHTNESS);
    CHECK(brightness_effective(50) == 50 * MAX_BRIGHTNESS / 100);
}

static void test_monotonic(void) {
    for (int pct = 1; pct <= 100; pct++) {
        CHECK(brightness_effective(pct) >= brightness_effective(pct - 1));
    }
}

static void test_clamps_out_of_range(void) {
    CHECK(brightness_effective(101) == MAX_BRIGHTNESS);
    CHECK(brightness_effective(255) == MAX_BRIGHTNESS);
    CHECK(brightness_effective(1000) == MAX_BRIGHTNESS);
    CHECK(brightness_effective(-1) == 0);
}

static void test_slot_doubles_per_bit(void) {
    CHECK(bcm_slot_cycles(0) == HUB75_BCM_BASE_CYCLES);
    for (unsigned bit = 1; bit < 8; bit++) {
        CHECK(bcm_slot_cycles(bit) == 2 * bcm_slot_cycles(bit - 1));
    }
}

static void test_on_time_fits_slot(void) {
    for (int pct = 0; pct <= 100; pct++) {
        const int level = brightness_effective(pct);
        for (unsigned bit = 0; bit < 8; bit++) {
            const uint32_t on = bcm_on_cycles(bit, level);
            // Lit for at most the capped share of the slot.
            CHECK(on * 100 <= bcm_slot_cycles(bit) * MAX_BRIGHTNESS);
            if (level > 0) {
                CHECK(on >= 1);
            }
        }
    }
    CHECK(bcm_on_cycles(0, 0) == 0);
    CHECK(bcm_on_cycles(7, 100) == bcm_slot_cycles(7));
}

int main(void) {
    RUN_TEST(test_never_exceeds_cap);
    RUN_TEST(test_scales_by_cap);
    RUN_TEST(test_monotonic);
    RUN_TEST(test_clamps_out_of_range);
    RUN_TEST(test_slot_doubles_per_bit);
    RUN_TEST(test_on_time_fits_slot);
    if (test_failures) {
        fprintf(stderr, "%d check(s) failed\n", test_failures);
        return 1;
    }
    return 0;
}
