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

void pattern_orientation(rgb_t fb[PANEL_H][PANEL_W]) {
    pattern_solid(fb, RGB(0, 0, 0));
    for (int x = 0; x < PANEL_W; x++) {
        fb[0][x] = PATTERN_BORDER;
        fb[PANEL_H - 1][x] = PATTERN_BORDER;
    }
    for (int y = 0; y < PANEL_H; y++) {
        fb[y][0] = PATTERN_BORDER;
        fb[y][PANEL_W - 1] = PATTERN_BORDER;
    }
    for (int i = 0; i < PANEL_H && i < PANEL_W; i++) {
        fb[i][i] = PATTERN_DIAGONAL;
    }
    fb[0][0] = PATTERN_RED;
    fb[0][PANEL_W - 1] = PATTERN_GREEN;
    fb[PANEL_H - 1][0] = PATTERN_BLUE;
}

// The looped sequence. A pattern with no draw function is a solid colour.
static const struct {
    void (*draw)(rgb_t fb[PANEL_H][PANEL_W]);
    rgb_t solid;
    uint32_t duration_ms;
} sequence[] = {
    {NULL, RGB(255, 0, 0), 1000},
    {NULL, RGB(0, 255, 0), 1000},
    {NULL, RGB(0, 0, 255), 1000},
    {NULL, RGB(255, 255, 255), 1000},
    {pattern_gradient, 0, 2000},
    {pattern_orientation, 0, 5000},
};

int pattern_count(void) {
    return (int)(sizeof sequence / sizeof sequence[0]);
}

uint32_t pattern_duration_ms(int index) {
    return sequence[index].duration_ms;
}

void pattern_draw(int index, rgb_t fb[PANEL_H][PANEL_W]) {
    if (sequence[index].draw) {
        sequence[index].draw(fb);
    } else {
        pattern_solid(fb, sequence[index].solid);
    }
}
