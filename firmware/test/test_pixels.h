// Shared framebuffer and glyph helpers for the font and fallback tests.
#ifndef TEST_PIXELS_H
#define TEST_PIXELS_H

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
