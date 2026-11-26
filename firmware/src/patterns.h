// M1 test patterns: pure C drawing into a framebuffer, so skipbastian can
// check colours, rows, orientation and flicker. SDK-free, so host gcc tests
// can use it.
#ifndef MATRIX_PATTERNS_H
#define MATRIX_PATTERNS_H

#include <stdint.h>

#include "config.h"
#include "frame.h"

// Colours of the orientation pattern.
#define PATTERN_RED RGB(255, 0, 0)       // top-left (0, 0)
#define PATTERN_GREEN RGB(0, 255, 0)     // top-right (W-1, 0)
#define PATTERN_BLUE RGB(0, 0, 255)      // bottom-left (0, H-1)
#define PATTERN_BORDER RGB(64, 64, 64)   // 1-px dim white border
#define PATTERN_DIAGONAL RGB(255, 255, 255)

// Fills the whole framebuffer with one colour.
void pattern_solid(rgb_t fb[PANEL_H][PANEL_W], rgb_t colour);

// Grey ramp from black at x = 0 to white at x = PANEL_W - 1.
void pattern_gradient(rgb_t fb[PANEL_H][PANEL_W]);

// Dim border, red/green/blue corners as above, and a white diagonal from
// (0, 0) that moves one column right per row, so missing or duplicated rows
// show.
void pattern_orientation(rgb_t fb[PANEL_H][PANEL_W]);

// The looped sequence: solid red, green, blue and white for 1 s each, the
// gradient for 2 s, the orientation pattern for 5 s.
int pattern_count(void);
uint32_t pattern_duration_ms(int index);
void pattern_draw(int index, rgb_t fb[PANEL_H][PANEL_W]);

#endif
