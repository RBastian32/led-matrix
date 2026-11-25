// Checks the panel constants in ../src/config.h (SPEC §3.3, §4.2).
#include "../src/config.h"
#include "test_runner.h"

static void test_panel_geometry(void) {
    CHECK(PANEL_W == 64);
    CHECK(PANEL_H == 32);
    CHECK(SCAN_ROWS == 16);
    CHECK(SCAN_ROWS * 2 == PANEL_H);
}

static void test_brightness_cap(void) {
    CHECK(MAX_BRIGHTNESS > 0);
    CHECK(MAX_BRIGHTNESS <= 100);
}

static void test_clock_divider(void) {
    CHECK(HUB75_CLK_DIV >= 1.0f);
}

static void test_pin_map(void) {
    const int pins[] = {PIN_R1, PIN_G1, PIN_B1, PIN_R2, PIN_G2, PIN_B2,
                        PIN_A,  PIN_B,  PIN_C,  PIN_D,  PIN_E,  PIN_CLK,
                        PIN_LAT, PIN_OE};
    const int n = (int)(sizeof pins / sizeof pins[0]);
    for (int i = 0; i < n; i++) {
        CHECK(pins[i] >= 0 && pins[i] <= 29);
        for (int j = i + 1; j < n; j++) {
            CHECK(pins[i] != pins[j]);
        }
    }
    CHECK(PIN_OE == PIN_LAT + 1);
    CHECK(PIN_B2 == PIN_R1 + 5);
    CHECK(PIN_D == PIN_A + 3);
}

static void test_quirk_flags_are_boolean(void) {
    CHECK(SWAP_RG == 0 || SWAP_RG == 1);
    CHECK(SWAP_GB == 0 || SWAP_GB == 1);
    CHECK(FLIP_X == 0 || FLIP_X == 1);
    CHECK(FLIP_Y == 0 || FLIP_Y == 1);
}

int main(void) {
    RUN_TEST(test_panel_geometry);
    RUN_TEST(test_brightness_cap);
    RUN_TEST(test_clock_divider);
    RUN_TEST(test_pin_map);
    RUN_TEST(test_quirk_flags_are_boolean);
    if (test_failures) {
        fprintf(stderr, "%d check(s) failed\n", test_failures);
        return 1;
    }
    return 0;
}
