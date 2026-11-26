// Checks the fonts, text_width and draw_text in ../src/font5x7.c.
#include <limits.h>
#include <stdlib.h>
#include <string.h>

#include "../src/config.h"
#include "../src/font5x7.h"
#include "../src/frame.h"
#include "test_pixels.h"
#include "test_runner.h"

static rgb_t buf[PANEL_H][PANEL_W];

static void clear(void) { memset(buf, 0, sizeof buf); }

static const char needed[] = "0123456789:- ABCDEFGHIJKLMNOPQRSTUVWXYZ";

static void check_font(const font_t *font, int height) {
    CHECK(font->height == height);
    for (const char *c = needed; *c; c++) {
        const glyph_t *g = font_glyph(font, *c);
        CHECK(g != NULL);
        if (!g) {
            fprintf(stderr, "missing glyph '%c'\n", *c);
            continue;
        }
        const int w = glyph_width(g);
        CHECK(w >= 1 && w <= FONT_MAX_W);
        for (int r = 0; r < FONT_MAX_H; r++) {
            const size_t len = strlen(g->rows[r]);
            // Every row of the glyph has its width; rows below the height are
            // empty.
            CHECK(len == (r < height ? (size_t)w : 0u));
            for (size_t i = 0; i < len; i++) {
                CHECK(g->rows[r][i] == '#' || g->rows[r][i] == '.');
            }
        }
    }
    // Each character appears once.
    for (int i = 0; i < font->count; i++) {
        for (int j = i + 1; j < font->count; j++) {
            CHECK(font->glyphs[i].ch != font->glyphs[j].ch);
        }
    }
    CHECK(font_glyph(font, 'a') == NULL);
}

static void test_font_5x7_glyphs(void) { check_font(&font_5x7, 7); }
static void test_font_3x5_glyphs(void) { check_font(&font_3x5, 5); }

static void test_text_width_adds_one_px_between_glyphs(void) {
    const glyph_t *zero = font_glyph(&font_5x7, '0');
    const glyph_t *colon = font_glyph(&font_5x7, ':');
    CHECK(text_width(&font_5x7, "") == 0);
    CHECK(text_width(&font_5x7, "0") == glyph_width(zero));
    CHECK(text_width(&font_5x7, "0:0") ==
          2 * glyph_width(zero) + glyph_width(colon) + 2);
    // A character the font lacks counts as a space.
    CHECK(text_width(&font_3x5, "N?O") == text_width(&font_3x5, "N O"));
}

static void test_draw_text_places_glyph_pixels(void) {
    clear();
    draw_text(buf, 3, 4, &font_5x7, "0", WHITE);
    const glyph_t *g = font_glyph(&font_5x7, '0');
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            const int gx = x - 3, gy = y - 4;
            const int on = gx >= 0 && gx < glyph_width(g) && gy >= 0 &&
                           gy < 7 && g->rows[gy][gx] == '#';
            CHECK(buf[y][x] == (on ? WHITE : BLACK));
        }
    }
}

static void test_draw_text_second_glyph_after_gap(void) {
    clear();
    draw_text(buf, 0, 0, &font_3x5, "HH", WHITE);
    // 'H' is 3 wide: the second one starts at x 4, after a 1-px gap.
    for (int y = 0; y < 5; y++) {
        CHECK(buf[y][3] == BLACK);
        CHECK(buf[y][4] == WHITE);  // Left stroke of the second H.
    }
}

// Long strings and every position around the edges: the pixels past the
// buffer are dropped and nothing outside it is written.
static struct {
    rgb_t before[64];
    rgb_t fb[PANEL_H][PANEL_W];
    rgb_t after[64];
} guarded;

static void test_draw_text_never_writes_out_of_bounds(void) {
    const char *long_str = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
    const rgb_t canary = RGB(1, 2, 3);
    for (int i = 0; i < 64; i++) {
        guarded.before[i] = canary;
        guarded.after[i] = canary;
    }
    for (int y = -10; y <= PANEL_H + 2; y++) {
        for (int x = -300; x <= PANEL_W + 2; x += 7) {
            draw_text(guarded.fb, x, y, &font_5x7, long_str, WHITE);
            draw_text(guarded.fb, x, y, &font_3x5, long_str, WHITE);
        }
    }
    // Origins far off the panel must not overflow the row or column offsets.
    const int far[] = {INT_MIN, INT_MIN + 1, -1000, 1000, INT_MAX - 1, INT_MAX};
    for (size_t i = 0; i < sizeof far / sizeof far[0]; i++) {
        draw_text(guarded.fb, 0, far[i], &font_5x7, long_str, WHITE);
        draw_text(guarded.fb, far[i], 0, &font_5x7, long_str, WHITE);
        draw_text(guarded.fb, far[i], far[i], &font_3x5, long_str, WHITE);
    }
    for (int i = 0; i < 64; i++) {
        CHECK(guarded.before[i] == canary);
        CHECK(guarded.after[i] == canary);
    }
    // A long string at x 0 fills the visible part and is clipped.
    clear();
    draw_text(buf, 0, 0, &font_5x7, long_str, WHITE);
    CHECK(lit_count(buf) > 0);
    CHECK(lit_count(buf) < glyph_pixels(&font_5x7, long_str));
}

static void test_draw_text_unknown_char_draws_nothing(void) {
    clear();
    draw_text(buf, 0, 0, &font_5x7, "?", WHITE);
    CHECK(lit_count(buf) == 0);
}

// Lit-pixel margins of the text drawn by draw_text_centred.
static void ink_margins(const font_t *font, const char *str, int *left,
                        int *right) {
    clear();
    draw_text_centred(buf, 0, font, str, WHITE);
    *left = PANEL_W;
    *right = PANEL_W;
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            if (buf[y][x] != BLACK) {
                if (x < *left) *left = x;
                if (PANEL_W - 1 - x < *right) *right = PANEL_W - 1 - x;
            }
        }
    }
}

static int ink_centred(const font_t *font, const char *str) {
    int left, right;
    ink_margins(font, str, &left, &right);
    const int ok = left < PANEL_W && abs(left - right) <= 1 &&
                   lit_count(buf) == glyph_pixels(font, str);
    if (!ok) {
        fprintf(stderr, "'%s' not centred: margins %d/%d\n", str, left, right);
    }
    return ok;
}

// Centring uses the lit pixels, not the glyph cells: glyphs such as '1' and
// '7' have blank columns at their edges.
static void test_draw_text_centred_on_lit_pixels(void) {
    const char *strs[] = {"9:41", "20:01", "01:11", "1:11", "11:11", "7:17",
                          "41C",  "-40C",  "199C",  "1C"};
    for (size_t i = 0; i < sizeof strs / sizeof strs[0]; i++) {
        CHECK(ink_centred(&font_5x7, strs[i]));
        CHECK(ink_centred(&font_3x5, strs[i]));
    }
    CHECK(ink_centred(&font_3x5, "NO HOST"));
    // Text without lit pixels draws nothing.
    clear();
    draw_text_centred(buf, 0, &font_5x7, " ", WHITE);
    draw_text_centred(buf, 0, &font_5x7, "", WHITE);
    CHECK(lit_count(buf) == 0);
}

int main(void) {
    RUN_TEST(test_font_5x7_glyphs);
    RUN_TEST(test_font_3x5_glyphs);
    RUN_TEST(test_text_width_adds_one_px_between_glyphs);
    RUN_TEST(test_draw_text_places_glyph_pixels);
    RUN_TEST(test_draw_text_second_glyph_after_gap);
    RUN_TEST(test_draw_text_never_writes_out_of_bounds);
    RUN_TEST(test_draw_text_unknown_char_draws_nothing);
    RUN_TEST(test_draw_text_centred_on_lit_pixels);
    return test_failures ? 1 : 0;
}
