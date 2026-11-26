// M1 test patterns: pure C drawing into a framebuffer, so skipbastian can
// check colours, rows, orientation and flicker. SDK-free, so host gcc tests
// can use it.
#ifndef MATRIX_PATTERNS_H
#define MATRIX_PATTERNS_H

#include <stdbool.h>
#include <stdint.h>

#include "config.h"
#include "frame.h"

// Fills the whole framebuffer with one colour.
void pattern_solid(rgb_t fb[PANEL_H][PANEL_W], rgb_t colour);

// Grey ramp from black at x = 0 to white at x = PANEL_W - 1.
void pattern_gradient(rgb_t fb[PANEL_H][PANEL_W]);

// 8 full-height vertical bars, each PANEL_W / 8 wide, left to right: white,
// yellow, cyan, green, magenta, red, blue, black.
void pattern_colour_bars(rgb_t fb[PANEL_H][PANEL_W]);

// White where (x + y) is even and black where it is odd; `inverse` lights the
// odd pixels instead.
void pattern_checkerboard(rgb_t fb[PANEL_H][PANEL_W], bool inverse);

// A white letter F with 2-px strokes (vertical x 2-3, y 2-13; top bar y 2-3,
// x 2-11; middle bar y 7-8, x 2-8) and one red pixel at (0, 0), on black.
void pattern_f(rgb_t fb[PANEL_H][PANEL_W]);

// One white pixel at (n % PANEL_W, n / PANEL_W) on black, for n in
// 0 .. PANEL_W * PANEL_H - 1.
void pattern_moving_dot(rgb_t fb[PANEL_H][PANEL_W], int n);

// The looped sequence: solid red, green, blue and white for 1 s each, the
// gradient for 2 s, the colour bars for 3 s, the checkerboard and its inverse
// for 1 s each, the F for 4 s, then the moving dot at 10 ms per step. Pattern
// `index` has pattern_steps(index) frames of pattern_step_ms(index) each;
// pattern_draw draws frame `step` of it.
int pattern_count(void);
int pattern_steps(int index);
uint32_t pattern_step_ms(int index);
void pattern_draw(int index, int step, rgb_t fb[PANEL_H][PANEL_W]);

#endif
