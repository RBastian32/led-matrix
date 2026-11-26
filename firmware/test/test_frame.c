// Checks how ../src/frame.c builds the displayed buffer: gamma, the panel
// quirk flags (SPEC §4.2) and the PIO pixel word.
#include "../src/config.h"
#include "../src/frame.h"
#include "../src/gamma.h"
#include "test_runner.h"

static rgb_t in[PANEL_H][PANEL_W];
static uint32_t out[PANEL_H][PANEL_W];
static uint8_t identity[256];
static uint8_t gamma_lut[256];

#define W (PANEL_W - 1)
#define H (PANEL_H - 1)
// Full-intensity channels in the PIO word: R in bits 0-7, G 8-15, B 16-23.
#define WORD_RED HUB75_WORD(255, 0, 0)
#define WORD_GREEN HUB75_WORD(0, 255, 0)
#define WORD_BLUE HUB75_WORD(0, 0, 255)

// Red at top-left, green at top-right, blue at bottom-left, black elsewhere.
static void build(unsigned quirks) {
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            in[y][x] = RGB(0, 0, 0);
        }
    }
    in[0][0] = RGB(255, 0, 0);
    in[0][W] = RGB(0, 255, 0);
    in[H][0] = RGB(0, 0, 255);
    frame_build(out, in, quirks, identity);
}

static void test_word_layout(void) {
    CHECK(HUB75_WORD(0x12, 0x34, 0x56) == 0x563412u);
}

static void test_no_quirks(void) {
    build(0);
    CHECK(out[0][0] == WORD_RED);
    CHECK(out[0][W] == WORD_GREEN);
    CHECK(out[H][0] == WORD_BLUE);
}

static void test_flip_x(void) {
    build(QUIRK_FLIP_X);
    CHECK(out[0][W] == WORD_RED);
    CHECK(out[0][0] == WORD_GREEN);
    CHECK(out[H][W] == WORD_BLUE);
}

static void test_flip_y(void) {
    build(QUIRK_FLIP_Y);
    CHECK(out[H][0] == WORD_RED);
    CHECK(out[H][W] == WORD_GREEN);
    CHECK(out[0][0] == WORD_BLUE);
}

static void test_flip_both(void) {
    build(QUIRK_FLIP_X | QUIRK_FLIP_Y);
    CHECK(out[H][W] == WORD_RED);
    CHECK(out[H][0] == WORD_GREEN);
    CHECK(out[0][W] == WORD_BLUE);
}

static void test_swap_rg(void) {
    build(QUIRK_SWAP_RG);
    CHECK(out[0][0] == WORD_GREEN);
    CHECK(out[0][W] == WORD_RED);
    CHECK(out[H][0] == WORD_BLUE);
}

static void test_swap_gb(void) {
    build(QUIRK_SWAP_GB);
    CHECK(out[0][0] == WORD_RED);
    CHECK(out[0][W] == WORD_BLUE);
    CHECK(out[H][0] == WORD_GREEN);
}

static void test_swap_rg_then_gb(void) {
    // RG is applied first: red -> green -> blue, green -> red,
    // blue -> green.
    build(QUIRK_SWAP_RG | QUIRK_SWAP_GB);
    CHECK(out[0][0] == WORD_BLUE);
    CHECK(out[0][W] == WORD_RED);
    CHECK(out[H][0] == WORD_GREEN);
}

static void test_applies_gamma(void) {
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            in[y][x] = RGB(128, 64, 255);
        }
    }
    frame_build(out, in, 0, gamma_lut);
    CHECK(out[3][5] ==
          HUB75_WORD(gamma_lut[128], gamma_lut[64], gamma_lut[255]));
    CHECK(gamma_lut[128] < 128);
}

static void test_config_quirks_match_flags(void) {
    CHECK(((QUIRKS_FROM_CONFIG & QUIRK_SWAP_RG) != 0) == SWAP_RG);
    CHECK(((QUIRKS_FROM_CONFIG & QUIRK_SWAP_GB) != 0) == SWAP_GB);
    CHECK(((QUIRKS_FROM_CONFIG & QUIRK_FLIP_X) != 0) == FLIP_X);
    CHECK(((QUIRKS_FROM_CONFIG & QUIRK_FLIP_Y) != 0) == FLIP_Y);
}

int main(void) {
    for (int i = 0; i < 256; i++) {
        identity[i] = (uint8_t)i;
    }
    gamma_build_lut(gamma_lut);
    RUN_TEST(test_word_layout);
    RUN_TEST(test_no_quirks);
    RUN_TEST(test_flip_x);
    RUN_TEST(test_flip_y);
    RUN_TEST(test_flip_both);
    RUN_TEST(test_swap_rg);
    RUN_TEST(test_swap_gb);
    RUN_TEST(test_swap_rg_then_gb);
    RUN_TEST(test_applies_gamma);
    RUN_TEST(test_config_quirks_match_flags);
    if (test_failures) {
        fprintf(stderr, "%d check(s) failed\n", test_failures);
        return 1;
    }
    return 0;
}
