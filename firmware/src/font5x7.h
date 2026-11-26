// Hand-defined pixel fonts for the fallback screen: a 5x7 font and a tiny 3x5
// font, with digits, ':', '-', ' ' and uppercase A-Z. No third-party font
// files. SDK-free, so host gcc tests can use it.
#ifndef MATRIX_FONT5X7_H
#define MATRIX_FONT5X7_H

#include "config.h"
#include "frame.h"

#define FONT_MAX_H 7
#define FONT_MAX_W 5

// One glyph: `height` rows of '#' (lit) and '.' (dark), all the same width.
typedef struct {
    char ch;
    char rows[FONT_MAX_H][FONT_MAX_W + 1];
} glyph_t;

typedef struct {
    int height;
    int count;
    const glyph_t *glyphs;
} font_t;

extern const font_t font_5x7;
extern const font_t font_3x5;

// The glyph for `ch`, or NULL when the font has none.
const glyph_t *font_glyph(const font_t *font, char ch);

// Width of one glyph in pixels.
int glyph_width(const glyph_t *g);

// Width of `str` in pixels: each glyph's width plus 1 px between glyphs, no
// gap after the last. Characters the font lacks count as a space.
int text_width(const font_t *font, const char *str);

// Draws `str` with its top-left corner at (x, y). Sets only the lit pixels to
// `rgb` and never writes outside the buffer; pixels off the panel are dropped.
// Characters the font lacks are drawn as a space.
void draw_text(rgb_t buf[PANEL_H][PANEL_W], int x, int y, const font_t *font,
               const char *str, rgb_t rgb);

// Draws `str` with its top row at `y`, centred on its lit pixels rather than
// its glyph cells, so blank edge columns (as in '1' or '7') do not shift it.
// Text without lit pixels draws nothing.
void draw_text_centred(rgb_t buf[PANEL_H][PANEL_W], int y, const font_t *font,
                       const char *str, rgb_t rgb);

#endif
