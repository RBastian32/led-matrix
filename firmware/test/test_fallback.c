// Checks the fallback screen in ../src/fallback.c (SPEC §4.6, redesigned for
// 32x16): text fit, exact placement, breathing, and the rendered screens
// against the checked-in files in expected/.
//
// To regenerate the expected files after an intended layout change, run
// `UPDATE_EXPECTED=1 make -C led-matrix/firmware/test` and review the diff.
// The synced screen has one file per clock format; for the 24-hour one, run
// it after `make clean` with CFLAGS="-std=c11 -Wall -Wextra -Werror -O1
// -DCLOCK_24H=1".
#include <stdlib.h>
#include <string.h>

#include "../src/config.h"
#include "../src/fallback.h"
#include "../src/font5x7.h"
#include "../src/frame.h"
#include "test_pixels.h"
#include "test_runner.h"

#define SYNCED_CLOCK_TOP 1

#define HMS(h, m) ((int32_t)(h) * 3600 + (int32_t)(m) * 60)

static rgb_t buf[PANEL_H][PANEL_W];

// Bounding box of the lit pixels in rows y0..y1.
typedef struct {
    int left, right, top, bottom, n;
} box_t;

static box_t lit_box(int y0, int y1) {
    box_t b = {PANEL_W, -1, PANEL_H, -1, 0};
    for (int y = y0; y <= y1; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            if (buf[y][x] == BLACK) {
                continue;
            }
            b.n++;
            if (x < b.left) b.left = x;
            if (x > b.right) b.right = x;
            if (y < b.top) b.top = y;
            if (y > b.bottom) b.bottom = y;
        }
    }
    return b;
}

// Equal left and right margins within 1 px.
static int centred(box_t b) {
    return b.n > 0 && abs(b.left - (PANEL_W - 1 - b.right)) <= 1;
}

// Every lit pixel in rows y0..y1 has colour c.
static int all_colour(int y0, int y1, rgb_t c) {
    for (int y = y0; y <= y1; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            if (buf[y][x] != BLACK && buf[y][x] != c) {
                return 0;
            }
        }
    }
    return 1;
}

// The colour of the first lit pixel in rows y0..y1, or BLACK.
static rgb_t first_lit(int y0, int y1) {
    for (int y = y0; y <= y1; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            if (buf[y][x] != BLACK) {
                return buf[y][x];
            }
        }
    }
    return BLACK;
}

// Checks the text drawn in rows y0..y1: its top row at `top`, `font`'s full
// height, centred, every pixel `colour`, and no glyph pixel clipped. Returns
// its lit pixel count.
static int check_text(int y0, int y1, int top, const font_t *font,
                      const char *str, rgb_t colour) {
    const box_t b = lit_box(y0, y1);
    CHECK(b.top == top);
    CHECK(b.bottom == top + font->height - 1);
    CHECK(centred(b));
    CHECK(all_colour(y0, y1, colour));
    CHECK(b.n == glyph_pixels(font, str));
    return b.n;
}

static int is_grey(rgb_t c) {
    return RGB_R(c) == RGB_G(c) && RGB_G(c) == RGB_B(c);
}

static void test_format_time_12h(void) {
    char s[6];
    const struct {
        int32_t sod;
        const char *want;
    } cases[] = {
        {HMS(0, 0), "12:00"},  {HMS(0, 5), "12:05"},  {HMS(9, 47), "9:47"},
        {HMS(12, 5), "12:05"}, {HMS(12, 59), "12:59"}, {HMS(13, 0), "1:00"},
        {HMS(23, 59) + 59, "11:59"},
    };
    for (size_t i = 0; i < sizeof cases / sizeof cases[0]; i++) {
        fallback_format_time(s, cases[i].sod, false);
        CHECK(strcmp(s, cases[i].want) == 0);
    }
}

static void test_format_time_24h(void) {
    char s[6];
    fallback_format_time(s, HMS(0, 0), true);
    CHECK(strcmp(s, "00:00") == 0);
    fallback_format_time(s, HMS(9, 5), true);
    CHECK(strcmp(s, "09:05") == 0);
    fallback_format_time(s, HMS(23, 59) + 59, true);
    CHECK(strcmp(s, "23:59") == 0);
}

static void test_format_temp_clamps(void) {
    char s[6];
    const struct {
        int c;
        const char *want;
    } cases[] = {
        {41, "41C"},   {0, "0C"},     {-40, "-40C"}, {199, "199C"},
        {200, "199C"}, {-99, "-99C"}, {-100, "-99C"},
    };
    for (size_t i = 0; i < sizeof cases / sizeof cases[0]; i++) {
        fallback_format_temp(s, cases[i].c);
        CHECK(strcmp(s, cases[i].want) == 0);
    }
}

// SPEC §9 text-fit rule: drawn centred, the string keeps every glyph pixel.
static void check_fits(const font_t *font, const char *str) {
    const int w = text_width(font, str);
    CHECK(w <= PANEL_W);
    memset(buf, 0, sizeof buf);
    draw_text(buf, (PANEL_W - w) / 2, 0, font, str, WHITE);
    CHECK(lit_count(buf) == glyph_pixels(font, str));
}

static void test_widest_strings_fit(void) {
    check_fits(&font_5x7, "12:59");
    check_fits(&font_5x7, "23:59");
    check_fits(&font_5x7, "-40C");
    check_fits(&font_5x7, "199C");
    check_fits(&font_5x7, "-99C");
    check_fits(&font_3x5, "NO HOST");
}

// Every minute of the day, in both formats: the clock fits and its lit pixels
// are centred within 1 px, the way fallback_draw places it.
static void check_clock_centred(const char *clock) {
    CHECK(text_width(&font_5x7, clock) <= PANEL_W);
    memset(buf, 0, sizeof buf);
    draw_text_centred(buf, SYNCED_CLOCK_TOP, &font_5x7, clock, WHITE);
    const box_t b = lit_box(0, PANEL_H - 1);
    CHECK(b.n == glyph_pixels(&font_5x7, clock));
    if (!centred(b)) {
        fprintf(stderr, "'%s' not centred: margins %d/%d\n", clock, b.left,
                PANEL_W - 1 - b.right);
        CHECK(!"clock centred");
    }
}

static void test_every_minute_centred(void) {
    char s[6];
    for (int32_t m = 0; m < 24 * 60; m++) {
        fallback_format_time(s, m * 60, false);
        check_clock_centred(s);
        fallback_format_time(s, m * 60, true);
        check_clock_centred(s);
    }
}

static void draw_synced(int32_t sod) {
    const fallback_state st = {
        .synced = true, .local_seconds_of_day = sod, .temp_c = 41, .now_ms = 0};
    fallback_draw(buf, &st);
}

static void test_synced_layout(void) {
    const int32_t times[] = {HMS(9, 47), HMS(12, 5),  HMS(12, 59), HMS(1, 11),
                             HMS(10, 0), HMS(9, 41),  HMS(20, 1),  HMS(11, 11),
                             HMS(7, 17), HMS(21, 47)};
    for (size_t i = 0; i < sizeof times / sizeof times[0]; i++) {
        memset(buf, 0x55, sizeof buf);  // fallback_draw must clear it.
        draw_synced(times[i]);
        char clock[6];
        fallback_format_time(clock, times[i], CLOCK_24H);

        // The clock: white, centred, top row at y 1.
        const int c = check_text(0, 8, 1, &font_5x7, clock, WHITE);

        // 'NO HOST': dim grey (about 25 %), centred, top row at y 10.
        const rgb_t grey = first_lit(9, PANEL_H - 1);
        CHECK(is_grey(grey) && RGB_R(grey) >= 56 && RGB_R(grey) <= 72);
        const int n = check_text(9, PANEL_H - 1, 10, &font_3x5, "NO HOST", grey);

        // Nothing else is lit.
        CHECK(lit_count(buf) == c + n);
    }
}

static void draw_unsynced(uint32_t now_ms, int temp_c) {
    const fallback_state st = {.synced = false,
                               .local_seconds_of_day = HMS(9, 47),
                               .temp_c = temp_c,
                               .now_ms = now_ms};
    fallback_draw(buf, &st);
}

static void test_unsynced_layout(void) {
    const int temps[] = {41, -40, 199, 7, 500, 1, 11};
    for (size_t i = 0; i < sizeof temps / sizeof temps[0]; i++) {
        memset(buf, 0x55, sizeof buf);
        draw_unsynced(1234, temps[i]);
        char temp[6];
        fallback_format_temp(temp, temps[i]);

        // 'NO HOST': at the breathing level, centred, top row at y 2.
        const uint8_t level = fallback_breath_level(1234);
        const int n = check_text(0, 7, 2, &font_3x5, "NO HOST",
                                 RGB(level, level, level));

        // The temperature: dim white, centred, top row at y 8.
        const rgb_t dim = first_lit(8, PANEL_H - 1);
        CHECK(is_grey(dim) && dim != BLACK && dim != WHITE);
        const int t = check_text(8, PANEL_H - 1, 8, &font_5x7, temp, dim);

        CHECK(lit_count(buf) == n + t);
    }
}

static void test_breathing(void) {
    // About 20 % at the start of the cycle, full white halfway.
    CHECK(fallback_breath_level(0) >= 45 && fallback_breath_level(0) <= 56);
    CHECK(fallback_breath_level(2000) == 255);
    CHECK(fallback_breath_level(0) != fallback_breath_level(2000));
    // A 4 s cycle.
    for (uint32_t t = 0; t < 4000; t += 37) {
        CHECK(fallback_breath_level(t) == fallback_breath_level(t + 4000));
        CHECK(fallback_breath_level(t) >= fallback_breath_level(0));
    }
    // Rising for the first half, falling for the second.
    CHECK(fallback_breath_level(500) < fallback_breath_level(1000));
    CHECK(fallback_breath_level(3000) < fallback_breath_level(2500));
    // Survives the uint32_t wrap at about 49.7 days.
    (void)fallback_breath_level(UINT32_MAX);

    // The drawn 'NO HOST' follows it.
    draw_unsynced(0, 41);
    const rgb_t at0 = first_lit(0, 7);
    draw_unsynced(2000, 41);
    const rgb_t at2000 = first_lit(0, 7);
    draw_unsynced(4000, 41);
    const rgb_t at4000 = first_lit(0, 7);
    CHECK(at0 != at2000);
    CHECK(at0 == at4000);
}

// Renders buf as text: '#' white, '+' any other lit colour, '.' black.
static void render(char out[PANEL_H * (PANEL_W + 1) + 1]) {
    char *p = out;
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            *p++ = buf[y][x] == WHITE ? '#' : buf[y][x] == BLACK ? '.' : '+';
        }
        *p++ = '\n';
    }
    *p = '\0';
}

static void check_expected(const char *name) {
    char path[128];
    snprintf(path, sizeof path, "expected/%s.txt", name);
    char got[PANEL_H * (PANEL_W + 1) + 1];
    render(got);

    if (getenv("UPDATE_EXPECTED")) {
        FILE *f = fopen(path, "w");
        CHECK(f != NULL);
        if (f) {
            fputs(got, f);
            fclose(f);
        }
        return;
    }
    char want[sizeof got + 1] = {0};
    FILE *f = fopen(path, "r");
    CHECK(f != NULL);
    if (f) {
        fread(want, 1, sizeof want - 1, f);
        fclose(f);
    }
    if (strcmp(got, want) != 0) {
        fprintf(stderr, "%s differs from the drawn screen:\n%s", path, got);
        CHECK(!"rendered screen matches the expected file");
    }
}

// One synced expectation per clock format, picked by CLOCK_24H.
static void test_expected_screens(void) {
    draw_synced(HMS(21, 47));
    check_expected(CLOCK_24H ? "fallback_synced_24h" : "fallback_synced_12h");
    draw_unsynced(0, 41);
    check_expected("fallback_unsynced");
}

int main(void) {
    RUN_TEST(test_format_time_12h);
    RUN_TEST(test_format_time_24h);
    RUN_TEST(test_format_temp_clamps);
    RUN_TEST(test_widest_strings_fit);
    RUN_TEST(test_every_minute_centred);
    RUN_TEST(test_synced_layout);
    RUN_TEST(test_unsynced_layout);
    RUN_TEST(test_breathing);
    RUN_TEST(test_expected_screens);
    return test_failures ? 1 : 0;
}
