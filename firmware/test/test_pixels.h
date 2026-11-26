// Shared framebuffer and glyph helpers for the font and fallback tests.
#ifndef TEST_PIXELS_H
#define TEST_PIXELS_H

#include <stdlib.h>

#include "../src/config.h"
#include "../src/font5x7.h"
#include "../src/frame.h"

#define BLACK RGB(0, 0, 0)
#define WHITE RGB(255, 255, 255)

// Number of lit (non-black) pixels in buf.
static inline int lit_count(const rgb_t buf[PANEL_H][PANEL_W]) {
    int n = 0;
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            n += buf[y][x] != BLACK;
        }
    }
    return n;
}

// Bounding box of the lit pixels in rows y0..y1, and their count.
typedef struct {
    int left, right, top, bottom, n;
} box_t;

static inline box_t lit_box(const rgb_t buf[PANEL_H][PANEL_W], int y0,
                            int y1) {
    box_t b = {PANEL_W, -1, PANEL_H, -1, 0};
    for (int y = y0; y <= y1; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            if (buf[y][x] == BLACK) {
                continue;
            }
            b.n++;
            if (x < b.left) b.left = x;
            if (x > b.right) b.right = x;
            if (y < b.top) b.top = y;
            if (y > b.bottom) b.bottom = y;
        }
    }
    return b;
}

// Something is lit, with equal left and right margins within 1 px.
static inline int centred(box_t b) {
    return b.n > 0 && abs(b.left - (PANEL_W - 1 - b.right)) <= 1;
}

// Lit pixels in the glyphs of `str`, counted from the font data.
static inline int glyph_pixels(const font_t *font, const char *str) {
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

#endif
