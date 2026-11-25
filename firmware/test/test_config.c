// Checks the panel constants in ../src/config.h (SPEC §3.3, §4.2).
// The pin grouping rules are _Static_asserts in config.h, so a config that
// breaks them fails to compile this test.
#include "../src/config.h"
#include "test_runner.h"

static void test_panel_geometry(void) {
    // Relations only: the panel sizes themselves live in config.h, which
    // also static-asserts PANEL_H == 2 * SCAN_ROWS.
    CHECK(PANEL_W > 0);
    // ROW_ADDR_PINS address pins from PIN_A select one of SCAN_ROWS rows.
    CHECK(SCAN_ROWS == 1 << ROW_ADDR_PINS);
    CHECK(SCAN_ROWS * 2 == PANEL_H);
}

static void test_address_pins_consecutive(void) {
    const int addr[] = {PIN_A, PIN_B, PIN_C};
    const int n = (int)(sizeof addr / sizeof addr[0]);
    CHECK(n == ROW_ADDR_PINS);
    for (int i = 0; i < n; i++) {
        CHECK(addr[i] == PIN_A + i);
    }
}

static int in_range(int pin, int first, int count) {
    return pin >= first && pin < first + count;
}

static void test_reserved_pins_stay_clear(void) {
    // D and E are never driven, so they must not overlap any pin the PIO
    // programs drive: data, row address, CLK, LAT, OE.
    const int reserved[] = {PIN_D, PIN_E};
    for (int i = 0; i < 2; i++) {
        const int p = reserved[i];
        CHECK(!in_range(p, PIN_R1, 6));
        CHECK(!in_range(p, PIN_A, ROW_ADDR_PINS));
        CHECK(p != PIN_CLK && p != PIN_LAT && p != PIN_OE);
    }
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
        // 29 is the last GPIO on the RP2350A (SDK NUM_BANK0_GPIOS is 30).
        CHECK(pins[i] >= 0 && pins[i] <= 29);
        for (int j = i + 1; j < n; j++) {
            CHECK(pins[i] != pins[j]);
        }
    }
}

static void test_quirk_flags_are_boolean(void) {
    CHECK(SWAP_RG == 0 || SWAP_RG == 1);
    CHECK(SWAP_GB == 0 || SWAP_GB == 1);
    CHECK(FLIP_X == 0 || FLIP_X == 1);
    CHECK(FLIP_Y == 0 || FLIP_Y == 1);
}

int main(void) {
    RUN_TEST(test_panel_geometry);
    RUN_TEST(test_address_pins_consecutive);
    RUN_TEST(test_reserved_pins_stay_clear);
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
