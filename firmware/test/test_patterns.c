// Checks the M1 test patterns in ../src/patterns.c.
#include "../src/config.h"
#include "../src/frame.h"
#include "../src/patterns.h"
#include "test_runner.h"

static rgb_t fb[PANEL_H][PANEL_W];

static void test_solid(void) {
    pattern_solid(fb, RGB(255, 0, 0));
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            CHECK(fb[y][x] == RGB(255, 0, 0));
        }
    }
}

static void test_gradient(void) {
    pattern_gradient(fb);
    for (int y = 0; y < PANEL_H; y++) {
        CHECK(fb[y][0] == RGB(0, 0, 0));
        CHECK(fb[y][PANEL_W - 1] == RGB(255, 255, 255));
        for (int x = 1; x < PANEL_W; x++) {
            // Grey, and brighter to the right.
            const rgb_t c = fb[y][x];
            CHECK(RGB_R(c) == RGB_G(c) && RGB_G(c) == RGB_B(c));
            CHECK(RGB_R(c) > RGB_R(fb[y][x - 1]));
        }
    }
}

static void test_orientation_corners(void) {
    pattern_orientation(fb);
    CHECK(fb[0][0] == PATTERN_RED);
    CHECK(fb[0][PANEL_W - 1] == PATTERN_GREEN);
    CHECK(fb[PANEL_H - 1][0] == PATTERN_BLUE);
    // The fourth corner is plain border.
    CHECK(fb[PANEL_H - 1][PANEL_W - 1] == PATTERN_BORDER);
}

static void test_orientation_border(void) {
    pattern_orientation(fb);
    for (int x = 1; x < PANEL_W - 1; x++) {
        CHECK(fb[0][x] == PATTERN_BORDER);
        if (x != PANEL_H - 1) {  // the diagonal ends on the bottom row
            CHECK(fb[PANEL_H - 1][x] == PATTERN_BORDER);
        }
    }
    for (int y = 1; y < PANEL_H - 1; y++) {
        CHECK(fb[y][0] == PATTERN_BORDER);
        CHECK(fb[y][PANEL_W - 1] == PATTERN_BORDER);
    }
    // Dim, not black, and dimmer than full white.
    CHECK(PATTERN_BORDER != RGB(0, 0, 0));
    CHECK(RGB_R(PATTERN_BORDER) < 255);
}

static void test_orientation_diagonal(void) {
    pattern_orientation(fb);
    // One pixel per row, stepping right one column per row from (0,0).
    for (int y = 1; y < PANEL_H; y++) {
        CHECK(fb[y][y] == PATTERN_DIAGONAL);
    }
    // Everything else inside the border is black.
    for (int y = 1; y < PANEL_H - 1; y++) {
        for (int x = 1; x < PANEL_W - 1; x++) {
            if (x != y) {
                CHECK(fb[y][x] == RGB(0, 0, 0));
            }
        }
    }
}

static void test_sequence(void) {
    // red, green, blue, white 1 s each; gradient 2 s; orientation 5 s.
    const rgb_t solids[] = {RGB(255, 0, 0), RGB(0, 255, 0), RGB(0, 0, 255),
                            RGB(255, 255, 255)};
    CHECK(pattern_count() == 6);
    for (int i = 0; i < 4; i++) {
        CHECK(pattern_duration_ms(i) == 1000);
        pattern_draw(i, fb);
        CHECK(fb[0][0] == solids[i]);
        CHECK(fb[PANEL_H - 1][PANEL_W - 1] == solids[i]);
    }
    CHECK(pattern_duration_ms(4) == 2000);
    pattern_draw(4, fb);
    CHECK(fb[0][0] == RGB(0, 0, 0));
    CHECK(fb[0][PANEL_W - 1] == RGB(255, 255, 255));
    CHECK(pattern_duration_ms(5) == 5000);
    pattern_draw(5, fb);
    CHECK(fb[0][0] == PATTERN_RED);
    CHECK(fb[0][PANEL_W - 1] == PATTERN_GREEN);
}

int main(void) {
    RUN_TEST(test_solid);
    RUN_TEST(test_gradient);
    RUN_TEST(test_orientation_corners);
    RUN_TEST(test_orientation_border);
    RUN_TEST(test_orientation_diagonal);
    RUN_TEST(test_sequence);
    if (test_failures) {
        fprintf(stderr, "%d check(s) failed\n", test_failures);
        return 1;
    }
    return 0;
}
