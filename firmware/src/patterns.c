#include "patterns.h"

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

enum { PAT_RED, PAT_GREEN, PAT_BLUE, PAT_WHITE, PAT_GRADIENT, PAT_ORIENT,
       PAT_COUNT };

static const uint32_t durations_ms[PAT_COUNT] = {1000, 1000, 1000, 1000,
                                                 2000, 5000};

int pattern_count(void) { return PAT_COUNT; }

uint32_t pattern_duration_ms(int index) { return durations_ms[index]; }

void pattern_draw(int index, rgb_t fb[PANEL_H][PANEL_W]) {
    switch (index) {
        case PAT_RED:
            pattern_solid(fb, RGB(255, 0, 0));
            break;
        case PAT_GREEN:
            pattern_solid(fb, RGB(0, 255, 0));
            break;
        case PAT_BLUE:
            pattern_solid(fb, RGB(0, 0, 255));
            break;
        case PAT_WHITE:
            pattern_solid(fb, RGB(255, 255, 255));
            break;
        case PAT_GRADIENT:
            pattern_gradient(fb);
            break;
        default:
            pattern_orientation(fb);
            break;
    }
}
