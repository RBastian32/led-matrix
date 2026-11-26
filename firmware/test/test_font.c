// Checks the fonts, text_width and draw_text in ../src/font5x7.c.
#include <string.h>

#include "../src/config.h"
#include "../src/font5x7.h"
#include "../src/frame.h"
#include "test_runner.h"

#define BLACK RGB(0, 0, 0)
#define WHITE RGB(255, 255, 255)

static rgb_t buf[PANEL_H][PANEL_W];

static void clear(void) { memset(buf, 0, sizeof buf); }

static int lit_count(void) {
    int n = 0;
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            n += buf[y][x] != BLACK;
        }
    }
    return n;
}

// Lit pixels in the glyphs of `str`, counted from the font data.
static int glyph_pixels(const font_t *font, const char *str) {
    int n = 0;
    for (; *str; str++) {
        const glyph_t *g = font_glyph(font, *str);
        for (int r = 0; g && r < font->height; r++) {
            for (const char *p = g->rows[r]; *p; p++) {
                n += *p == '#';
            }
        }
    }
    return n;
}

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
    for (int i = 0; i < 64; i++) {
        CHECK(guarded.before[i] == canary);
        CHECK(guarded.after[i] == canary);
    }
    // A long string at x 0 fills the visible part and is clipped.
    clear();
    draw_text(buf, 0, 0, &font_5x7, long_str, WHITE);
    CHECK(lit_count() > 0);
    CHECK(lit_count() < glyph_pixels(&font_5x7, long_str));
}

static void test_draw_text_unknown_char_draws_nothing(void) {
    clear();
    draw_text(buf, 0, 0, &font_5x7, "?", WHITE);
    CHECK(lit_count() == 0);
}

int main(void) {
    RUN_TEST(test_font_5x7_glyphs);
    RUN_TEST(test_font_3x5_glyphs);
    RUN_TEST(test_text_width_adds_one_px_between_glyphs);
    RUN_TEST(test_draw_text_places_glyph_pixels);
    RUN_TEST(test_draw_text_second_glyph_after_gap);
    RUN_TEST(test_draw_text_never_writes_out_of_bounds);
    RUN_TEST(test_draw_text_unknown_char_draws_nothing);
    return test_failures ? 1 : 0;
}
