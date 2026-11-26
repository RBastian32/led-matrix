// The fallback screen shown when no host frames arrive (SPEC §4.6, redesigned
// for 32x16). Pure drawing: the caller computes the state, so this file has no
// SDK calls and host gcc tests can use it.
#ifndef MATRIX_FALLBACK_H
#define MATRIX_FALLBACK_H

#include <stdbool.h>
#include <stdint.h>

#include "config.h"
#include "frame.h"

typedef struct {
    bool synced;                   // A TIME_SYNC has arrived since boot.
    int32_t local_seconds_of_day;  // 0-86399; read only when synced.
    int temp_c;                    // Chip temperature in degrees Celsius.
    uint32_t now_ms;               // Milliseconds since boot, for breathing.
} fallback_state;

// Writes the clock text for `seconds_of_day` into `out`: 'H:MM' or 'HH:MM'
// in 12-hour time without a leading zero (0:xx is 12:xx), or 'HH:MM' with
// `h24`.
void fallback_format_time(char out[6], int32_t seconds_of_day, bool h24);

// Writes the temperature text, e.g. '41C', clamped to -99..199.
void fallback_format_temp(char out[6], int temp_c);

// Grey level 0-255 of the breathing 'NO HOST' at `now_ms`: a 4 s cycle
// between about 20 % and 100 % of white.
uint8_t fallback_breath_level(uint32_t now_ms);

// Draws the whole fallback screen into `buf`; every other pixel is black.
// Synced: the clock (5x7, white, centred, top at y 1; CLOCK_24H picks the
// format) and a dim grey 'NO HOST' (3x5, centred, top at y 10).
// Never synced: a breathing 'NO HOST' (3x5, centred, top at y 2) and the
// temperature (5x7, dim white, centred, top at y 8).
void fallback_draw(rgb_t buf[PANEL_H][PANEL_W], const fallback_state *st);

#endif
