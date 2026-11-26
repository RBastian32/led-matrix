#include "fallback.h"

#include <stdio.h>
#include <string.h>

#include "font5x7.h"

#define NO_HOST "NO HOST"

// Synced layout: the clock, then a dim 'NO HOST' below it.
#define SYNCED_CLOCK_Y 1
#define SYNCED_NO_HOST_Y 10
#define SYNCED_NO_HOST_GREY 64  // About 25 % of white.

// Never-synced layout: a breathing 'NO HOST', then the temperature.
#define UNSYNCED_NO_HOST_Y 2
#define UNSYNCED_TEMP_Y 8
#define UNSYNCED_TEMP_GREY 128  // Dim white, about 50 %.

// Breathing: a triangle wave from BREATH_MIN at 0 ms up to 255 halfway
// through the cycle and back down.
#define BREATH_PERIOD_MS 4000u
#define BREATH_MIN 51u  // About 20 % of white.

#define TEMP_MIN (-99)
#define TEMP_MAX 199

void fallback_format_time(char out[6], int32_t seconds_of_day, bool h24) {
    const int minutes = (int)(seconds_of_day / 60);
    int hour = minutes / 60;
    if (!h24) {
        hour %= 12;
        hour = hour ? hour : 12;
    }
    const int minute = minutes % 60;
    // Write the digits directly: snprintf cannot know that hour < 24, and
    // GCC's -Wformat-truncation rejects it into 6 bytes.
    char *p = out;
    if (h24 || hour >= 10) {
        *p++ = (char)('0' + hour / 10);
    }
    *p++ = (char)('0' + hour % 10);
    *p++ = ':';
    *p++ = (char)('0' + minute / 10);
    *p++ = (char)('0' + minute % 10);
    *p = '\0';
}

void fallback_format_temp(char out[6], int temp_c) {
    const int t = temp_c < TEMP_MIN ? TEMP_MIN
                  : temp_c > TEMP_MAX ? TEMP_MAX
                                      : temp_c;
    snprintf(out, 6, "%dC", t);
}

uint8_t fallback_breath_level(uint32_t now_ms) {
    const uint32_t half = BREATH_PERIOD_MS / 2;
    const uint32_t phase = now_ms % BREATH_PERIOD_MS;
    const uint32_t up = phase < half ? phase : BREATH_PERIOD_MS - phase;
    return (uint8_t)(BREATH_MIN + (255u - BREATH_MIN) * up / half);
}

static void draw_centred(rgb_t buf[PANEL_H][PANEL_W], int y,
                         const font_t *font, const char *str, uint8_t grey) {
    draw_text_centred(buf, y, font, str, RGB(grey, grey, grey));
}

void fallback_draw(rgb_t buf[PANEL_H][PANEL_W], const fallback_state *st) {
    memset(buf, 0, sizeof(rgb_t) * PANEL_H * PANEL_W);
    char text[6];
    if (st->synced) {
        fallback_format_time(text, st->local_seconds_of_day, CLOCK_24H);
        draw_centred(buf, SYNCED_CLOCK_Y, &font_5x7, text, 255);
        draw_centred(buf, SYNCED_NO_HOST_Y, &font_3x5, NO_HOST,
                     SYNCED_NO_HOST_GREY);
    } else {
        draw_centred(buf, UNSYNCED_NO_HOST_Y, &font_3x5, NO_HOST,
                     fallback_breath_level(st->now_ms));
        fallback_format_temp(text, st->temp_c);
        draw_centred(buf, UNSYNCED_TEMP_Y, &font_5x7, text,
                     UNSYNCED_TEMP_GREY);
    }
}
