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

void pattern_colour_bars(rgb_t fb[PANEL_H][PANEL_W]) {
    static const rgb_t bars[8] = {
        WHITE,           RGB(255, 255, 0), RGB(0, 255, 255), RGB(0, 255, 0),
        RGB(255, 0, 255), RGB(255, 0, 0),  RGB(0, 0, 255),   BLACK,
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
    fb[0][0] = RGB(255, 0, 0);
}

void pattern_moving_dot(rgb_t fb[PANEL_H][PANEL_W], int n) {
    pattern_solid(fb, BLACK);
    fb[n / PANEL_W][n % PANEL_W] = WHITE;
}

// Adapters to the sequence's draw signature, for the single-frame patterns.
static void draw_gradient(rgb_t fb[PANEL_H][PANEL_W], int step) {
    (void)step;
    pattern_gradient(fb);
}

static void draw_colour_bars(rgb_t fb[PANEL_H][PANEL_W], int step) {
    (void)step;
    pattern_colour_bars(fb);
}

static void draw_checkerboard(rgb_t fb[PANEL_H][PANEL_W], int step) {
    (void)step;
    pattern_checkerboard(fb, false);
}

static void draw_checkerboard_inverse(rgb_t fb[PANEL_H][PANEL_W], int step) {
    (void)step;
    pattern_checkerboard(fb, true);
}

static void draw_f(rgb_t fb[PANEL_H][PANEL_W], int step) {
    (void)step;
    pattern_f(fb);
}

// The looped sequence. A pattern with no draw function is a solid colour.
static const struct {
    void (*draw)(rgb_t fb[PANEL_H][PANEL_W], int step);
    rgb_t solid;
    int steps;
    uint32_t step_ms;
} sequence[] = {
    {NULL, RGB(255, 0, 0), 1, 1000},
    {NULL, RGB(0, 255, 0), 1, 1000},
    {NULL, RGB(0, 0, 255), 1, 1000},
    {NULL, WHITE, 1, 1000},
    {draw_gradient, 0, 1, 2000},
    {draw_colour_bars, 0, 1, 3000},
    {draw_checkerboard, 0, 1, 1000},
    {draw_checkerboard_inverse, 0, 1, 1000},
    {draw_f, 0, 1, 4000},
    {pattern_moving_dot, 0, PANEL_W * PANEL_H, 10},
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
        sequence[index].draw(fb, step);
    } else {
        pattern_solid(fb, sequence[index].solid);
    }
}
