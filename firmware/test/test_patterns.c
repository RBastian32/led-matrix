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

#define BLACK RGB(0, 0, 0)
#define WHITE RGB(255, 255, 255)
#define RED RGB(255, 0, 0)

// Number of lit (non-black) pixels in fb.
static int lit_count(void) {
    int n = 0;
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            n += fb[y][x] != BLACK;
        }
    }
    return n;
}

static void test_colour_bars(void) {
    const rgb_t bars[8] = {
        WHITE,           RGB(255, 255, 0), RGB(0, 255, 255), RGB(0, 255, 0),
        RGB(255, 0, 255), RED,             RGB(0, 0, 255),   BLACK,
    };
    const int bar_w = PANEL_W / 8;
    pattern_colour_bars(fb);
    for (int i = 0; i < 8; i++) {
        const int first = i * bar_w;
        const int last = first + bar_w - 1;
        for (int y = 0; y < PANEL_H; y++) {
            CHECK(fb[y][first] == bars[i]);
            CHECK(fb[y][last] == bars[i]);
        }
    }
}

static void test_checkerboard(void) {
    pattern_checkerboard(fb, false);
    // (x + y) even is lit: (0,0) and (W-1,H-1) are even, the others odd.
    CHECK(fb[0][0] == WHITE);
    CHECK(fb[0][PANEL_W - 1] == BLACK);
    CHECK(fb[PANEL_H - 1][0] == BLACK);
    CHECK(fb[PANEL_H - 1][PANEL_W - 1] == WHITE);
    CHECK(fb[0][1] == BLACK);
    CHECK(fb[1][0] == BLACK);
    CHECK(fb[1][1] == WHITE);
}

static void test_checkerboard_inverse(void) {
    pattern_checkerboard(fb, true);
    CHECK(fb[0][0] == BLACK);
    CHECK(fb[0][PANEL_W - 1] == WHITE);
    CHECK(fb[PANEL_H - 1][0] == WHITE);
    CHECK(fb[PANEL_H - 1][PANEL_W - 1] == BLACK);
    CHECK(fb[0][1] == WHITE);
    CHECK(fb[1][1] == BLACK);
}

static void test_f(void) {
    pattern_f(fb);
    // Red marker in the top-left corner, clear of the F.
    CHECK(fb[0][0] == RED);
    CHECK(fb[1][1] == BLACK);
    // Vertical stroke x 2-3, y 2-13.
    CHECK(fb[2][2] == WHITE);
    CHECK(fb[13][2] == WHITE);
    CHECK(fb[13][3] == WHITE);
    CHECK(fb[14][2] == BLACK);
    CHECK(fb[10][1] == BLACK);
    CHECK(fb[10][4] == BLACK);
    // Top bar y 2-3, x 2-11.
    CHECK(fb[2][11] == WHITE);
    CHECK(fb[3][11] == WHITE);
    CHECK(fb[2][12] == BLACK);
    CHECK(fb[1][6] == BLACK);
    CHECK(fb[4][6] == BLACK);
    // Middle bar y 7-8, x 2-8.
    CHECK(fb[7][8] == WHITE);
    CHECK(fb[8][8] == WHITE);
    CHECK(fb[7][9] == BLACK);
    CHECK(fb[6][6] == BLACK);
    CHECK(fb[9][6] == BLACK);
    // Exactly the F (2*12 + 2*8 + 2*5 pixels) and the red marker are lit.
    CHECK(lit_count() == 24 + 16 + 10 + 1);
}

static void check_dot(int n, int x, int y) {
    pattern_moving_dot(fb, n);
    CHECK(fb[y][x] == WHITE);
    CHECK(lit_count() == 1);
}

static void test_moving_dot(void) {
    check_dot(0, 0, 0);
    check_dot(PANEL_W - 1, PANEL_W - 1, 0);
    check_dot(PANEL_W, 0, 1);
    check_dot(PANEL_W * PANEL_H - 1, PANEL_W - 1, PANEL_H - 1);
}

static void test_sequence(void) {
    // Solid red, green, blue, white 1 s each; gradient 2 s; colour bars 3 s;
    // checkerboard then its inverse 1 s each; F 4 s; moving dot 10 ms per
    // step over every pixel.
    const struct {
        int steps;
        uint32_t ms;
        rgb_t at_0_0;     // step 0
        rgb_t at_0_last;  // step 0
    } expected[] = {
        {1, 1000, RED, RED},
        {1, 1000, RGB(0, 255, 0), RGB(0, 255, 0)},
        {1, 1000, RGB(0, 0, 255), RGB(0, 0, 255)},
        {1, 1000, WHITE, WHITE},
        {1, 2000, BLACK, WHITE},                // gradient
        {1, 3000, WHITE, BLACK},                // colour bars
        {2, 1000, WHITE, BLACK},                // checkerboard
        {1, 4000, RED, BLACK},                  // F
        {PANEL_W * PANEL_H, 10, WHITE, BLACK},  // moving dot
    };
    const int n = (int)(sizeof expected / sizeof expected[0]);
    const int n_solids = 4;  // the first four entries
    CHECK(pattern_count() == n);
    for (int i = 0; i < n; i++) {
        CHECK(pattern_steps(i) == expected[i].steps);
        CHECK(pattern_step_ms(i) == expected[i].ms);
        pattern_draw(i, 0, fb);
        CHECK(fb[0][0] == expected[i].at_0_0);
        CHECK(fb[0][PANEL_W - 1] == expected[i].at_0_last);
        if (i < n_solids) {  // solids fill the panel
            CHECK(fb[PANEL_H - 1][PANEL_W - 1] == expected[i].at_0_0);
        }
    }
    // Step 1 of the checkerboard is the inverse.
    pattern_draw(6, 1, fb);
    CHECK(fb[0][0] == BLACK);
    CHECK(fb[0][1] == WHITE);
    // The F, not just a red corner.
    pattern_draw(7, 0, fb);
    CHECK(fb[2][2] == WHITE);
    // The dot follows the step.
    pattern_draw(8, PANEL_W + 1, fb);
    CHECK(fb[1][1] == WHITE);
    CHECK(lit_count() == 1);
}

int main(void) {
    RUN_TEST(test_solid);
    RUN_TEST(test_gradient);
    RUN_TEST(test_colour_bars);
    RUN_TEST(test_checkerboard);
    RUN_TEST(test_checkerboard_inverse);
    RUN_TEST(test_f);
    RUN_TEST(test_moving_dot);
    RUN_TEST(test_sequence);
    if (test_failures) {
        fprintf(stderr, "%d check(s) failed\n", test_failures);
        return 1;
    }
    return 0;
}
