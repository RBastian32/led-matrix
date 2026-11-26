#include "patterns.h"

#include <stddef.h>

void pattern_solid(rgb_t fb[PANEL_H][PANEL_W], rgb_t colour) {
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            fb[y][x] = colour;
        }
    }
}

void pattern_gradient(rgb_t fb[PANEL_H][PANEL_W]) {
    for (int x = 0; x < PANEL_W; x++) {
        const uint32_t v = (uint32_t)x * 255u / (PANEL_W - 1);
        for (int y = 0; y < PANEL_H; y++) {
            fb[y][x] = RGB(v, v, v);
        }
    }
}

_Static_assert(PANEL_W % 8 == 0, "Colour bars need PANEL_W divisible by 8");
_Static_assert(PANEL_H >= 14 && PANEL_W >= 12, "The F needs a 12x14 panel");

#define BLACK RGB(0, 0, 0)
#define WHITE RGB(255, 255, 255)
#define RED RGB(255, 0, 0)

void pattern_colour_bars(rgb_t fb[PANEL_H][PANEL_W]) {
    static const rgb_t bars[8] = {
        WHITE,           RGB(255, 255, 0), RGB(0, 255, 255), RGB(0, 255, 0),
        RGB(255, 0, 255), RED,            RGB(0, 0, 255),   BLACK,
    };
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            fb[y][x] = bars[x / (PANEL_W / 8)];
        }
    }
}

void pattern_checkerboard(rgb_t fb[PANEL_H][PANEL_W], bool inverse) {
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            fb[y][x] = ((x + y) % 2 == inverse) ? WHITE : BLACK;
        }
    }
}

void pattern_f(rgb_t fb[PANEL_H][PANEL_W]) {
    // Strokes as inclusive {x0, x1, y0, y1} rectangles.
    static const struct {
        int x0, x1, y0, y1;
    } strokes[] = {
        {2, 3, 2, 13},  // vertical
        {2, 11, 2, 3},  // top bar
        {2, 8, 7, 8},   // middle bar
    };
    pattern_solid(fb, BLACK);
    for (size_t i = 0; i < sizeof strokes / sizeof strokes[0]; i++) {
        for (int y = strokes[i].y0; y <= strokes[i].y1; y++) {
            for (int x = strokes[i].x0; x <= strokes[i].x1; x++) {
                fb[y][x] = WHITE;
            }
        }
    }
    fb[0][0] = RED;
}

void pattern_moving_dot(rgb_t fb[PANEL_H][PANEL_W], int n) {
    pattern_solid(fb, BLACK);
    fb[n / PANEL_W][n % PANEL_W] = WHITE;
}

// Step 0 is the checkerboard, step 1 its inverse.
static void draw_checkerboard(rgb_t fb[PANEL_H][PANEL_W], int step) {
    pattern_checkerboard(fb, step == 1);
}

// The looped sequence. A pattern draws with `draw` (one frame), `draw_step`
// (frame `step`), or, with neither, is a solid colour.
static const struct {
    void (*draw)(rgb_t fb[PANEL_H][PANEL_W]);
    void (*draw_step)(rgb_t fb[PANEL_H][PANEL_W], int step);
    rgb_t solid;
    int steps;
    uint32_t step_ms;
} sequence[] = {
    {NULL, NULL, RED, 1, 1000},
    {NULL, NULL, RGB(0, 255, 0), 1, 1000},
    {NULL, NULL, RGB(0, 0, 255), 1, 1000},
    {NULL, NULL, WHITE, 1, 1000},
    {pattern_gradient, NULL, 0, 1, 2000},
    {pattern_colour_bars, NULL, 0, 1, 3000},
    {NULL, draw_checkerboard, 0, 2, 1000},
    {pattern_f, NULL, 0, 1, 4000},
    {NULL, pattern_moving_dot, 0, PANEL_W * PANEL_H, 10},
};

int pattern_count(void) {
    return (int)(sizeof sequence / sizeof sequence[0]);
}

int pattern_steps(int index) {
    return sequence[index].steps;
}

uint32_t pattern_step_ms(int index) {
    return sequence[index].step_ms;
}

void pattern_draw(int index, int step, rgb_t fb[PANEL_H][PANEL_W]) {
    if (sequence[index].draw) {
        sequence[index].draw(fb);
    } else if (sequence[index].draw_step) {
        sequence[index].draw_step(fb, step);
    } else {
        pattern_solid(fb, sequence[index].solid);
    }
}
