// Checks the SDK-free host-link logic in ../src/hostlink.c (SPEC §4.4-4.6):
// the fallback timeout, local time from TIME_SYNC, the chip temperature
// conversion, FRAME decoding and the INFO payload.
#include <string.h>

#include "../src/config.h"
#include "../src/hostlink.h"
#include "../src/protocol.h"
#include "test_runner.h"

#define HMS(h, m, s) ((int32_t)(h) * 3600 + (int32_t)(m) * 60 + (int32_t)(s))
#define DAY 86400u

// A TIME_SYNC payload: u32 unix_seconds, i16 utc_offset_minutes, LE.
static void sync_payload(uint8_t out[PROTO_LEN_TIME_SYNC], uint32_t unix_s,
                         int16_t offset_min) {
    const uint16_t off = (uint16_t)offset_min;
    out[0] = (uint8_t)unix_s;
    out[1] = (uint8_t)(unix_s >> 8);
    out[2] = (uint8_t)(unix_s >> 16);
    out[3] = (uint8_t)(unix_s >> 24);
    out[4] = (uint8_t)off;
    out[5] = (uint8_t)(off >> 8);
}

static void test_fallback_after_boot(void) {
    frame_watch_t w;
    frame_watch_init(&w);
    CHECK(frame_watch_fallback(&w, 0));
    CHECK(frame_watch_fallback(&w, 1000));
    CHECK(frame_watch_fallback(&w, 100000));
}

static void test_fallback_timeout_edges(void) {
    frame_watch_t w;
    frame_watch_init(&w);
    frame_watch_frame(&w, 20000);
    CHECK(!frame_watch_fallback(&w, 20000));
    CHECK(!frame_watch_fallback(&w, 20000 + 4999));
    CHECK(frame_watch_fallback(&w, 20000 + 5000));
    CHECK(FALLBACK_TIMEOUT_MS == 5000);
}

static void test_fallback_reset_by_frame(void) {
    frame_watch_t w;
    frame_watch_init(&w);
    frame_watch_frame(&w, 1000);
    CHECK(frame_watch_fallback(&w, 6000));
    // The first frame after the timeout switches straight back.
    frame_watch_frame(&w, 6000);
    CHECK(!frame_watch_fallback(&w, 6000));
    CHECK(!frame_watch_fallback(&w, 10999));
    CHECK(frame_watch_fallback(&w, 11000));
}

static void test_time_not_synced_at_boot(void) {
    time_sync_t t;
    time_sync_init(&t);
    CHECK(!t.synced);
}

static void test_time_utc(void) {
    uint8_t p[PROTO_LEN_TIME_SYNC];
    time_sync_t t;
    time_sync_init(&t);
    // 09:47:12 UTC on day 20000 after the epoch.
    const uint32_t unix_s = 20000u * DAY + HMS(9, 47, 12);
    sync_payload(p, unix_s, 0);
    time_sync_set(&t, p, 5000);
    CHECK(t.synced);
    CHECK(time_sync_seconds_of_day(&t, 5000) == HMS(9, 47, 12));
    CHECK(time_sync_seconds_of_day(&t, 5999) == HMS(9, 47, 12));
    CHECK(time_sync_seconds_of_day(&t, 6000) == HMS(9, 47, 13));
    CHECK(time_sync_seconds_of_day(&t, 5000 + 3600u * 1000u) ==
          HMS(10, 47, 12));
}

static void test_time_across_midnight(void) {
    uint8_t p[PROTO_LEN_TIME_SYNC];
    time_sync_t t;
    time_sync_init(&t);
    sync_payload(p, 10 * DAY + HMS(23, 59, 58), 0);
    time_sync_set(&t, p, 0);
    CHECK(time_sync_seconds_of_day(&t, 1000) == HMS(23, 59, 59));
    CHECK(time_sync_seconds_of_day(&t, 2000) == 0);
    CHECK(time_sync_seconds_of_day(&t, 3000) == 1);
    // Days later, the time of day keeps counting.
    CHECK(time_sync_seconds_of_day(&t, 3ull * DAY * 1000u + 2000u) == 0);
}

static void test_time_negative_offset(void) {
    uint8_t p[PROTO_LEN_TIME_SYNC];
    time_sync_t t;
    time_sync_init(&t);
    // 03:00 UTC at UTC-05:00 is 22:00 the day before.
    sync_payload(p, 10 * DAY + HMS(3, 0, 0), -300);
    time_sync_set(&t, p, 0);
    CHECK(time_sync_seconds_of_day(&t, 0) == HMS(22, 0, 0));
    // Two hours later, local time crosses midnight.
    CHECK(time_sync_seconds_of_day(&t, 2u * 3600u * 1000u) == 0);
    // Unix time 0 at UTC-08:00 is 16:00.
    sync_payload(p, 0, -480);
    time_sync_set(&t, p, 0);
    CHECK(time_sync_seconds_of_day(&t, 0) == HMS(16, 0, 0));
}

static void test_time_positive_offset(void) {
    uint8_t p[PROTO_LEN_TIME_SYNC];
    time_sync_t t;
    time_sync_init(&t);
    // 23:30 UTC at UTC+05:30 is 05:00 the next day.
    sync_payload(p, 10 * DAY + HMS(23, 30, 0), 330);
    time_sync_set(&t, p, 0);
    CHECK(time_sync_seconds_of_day(&t, 0) == HMS(5, 0, 0));
}

static void test_time_resync_replaces(void) {
    uint8_t p[PROTO_LEN_TIME_SYNC];
    time_sync_t t;
    time_sync_init(&t);
    sync_payload(p, 10 * DAY + HMS(8, 0, 0), 0);
    time_sync_set(&t, p, 0);
    sync_payload(p, 10 * DAY + HMS(12, 0, 0), 60);
    time_sync_set(&t, p, 50000);
    CHECK(time_sync_seconds_of_day(&t, 50000) == HMS(13, 0, 0));
    CHECK(time_sync_seconds_of_day(&t, 51000) == HMS(13, 0, 1));
}

static void test_chip_temp(void) {
    CHECK(chip_temp_c(0.706f) == 27);
    // Each 1.721 mV below 0.706 V is one degree warmer.
    CHECK(chip_temp_c(0.706f - 10 * 0.001721f) == 37);
    CHECK(chip_temp_c(0.706f + 27 * 0.001721f) == 0);
    CHECK(chip_temp_c(0.706f + 37 * 0.001721f) == -10);
    // Rounds to the nearest degree.
    CHECK(chip_temp_c(0.706f - 0.4f * 0.001721f) == 27);
    CHECK(chip_temp_c(0.706f - 0.6f * 0.001721f) == 28);
}

static void test_adc_volts(void) {
    CHECK(adc_raw_to_volts(0) == 0.0f);
    const float full = adc_raw_to_volts(4095);
    CHECK(full > ADC_VREF - 0.001f && full < ADC_VREF);
    const float half = adc_raw_to_volts(2048);
    CHECK(half > ADC_VREF / 2 - 0.0001f && half < ADC_VREF / 2 + 0.0001f);
}

static void test_frame_decode(void) {
    static uint8_t p[PROTO_LEN_FRAME];
    static rgb_t buf[PANEL_H][PANEL_W];
    memset(p, 0, sizeof p);
    memset(buf, 0x55, sizeof buf);
    // Row-major, RGB565 little-endian: white top-left, red top-right, blue
    // bottom-left, green bottom-right.
    const struct {
        int x, y;
        uint16_t c;
        rgb_t want;
    } px[] = {
        {0, 0, 0xFFFF, RGB(255, 255, 255)},
        {PANEL_W - 1, 0, 0xF800, RGB(255, 0, 0)},
        {0, PANEL_H - 1, 0x001F, RGB(0, 0, 255)},
        {PANEL_W - 1, PANEL_H - 1, 0x07E0, RGB(0, 255, 0)},
    };
    for (size_t i = 0; i < sizeof px / sizeof px[0]; i++) {
        const size_t at = ((size_t)px[i].y * PANEL_W + (size_t)px[i].x) * 2;
        p[at] = (uint8_t)px[i].c;
        p[at + 1] = (uint8_t)(px[i].c >> 8);
    }
    frame_from_rgb565(buf, p);
    int lit = 0;
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++) {
            lit += buf[y][x] != 0;
        }
    }
    CHECK(lit == 4);
    for (size_t i = 0; i < sizeof px / sizeof px[0]; i++) {
        CHECK(buf[px[i].y][px[i].x] == px[i].want);
    }
}

static void test_info_payload(void) {
    uint8_t p[PROTO_LEN_INFO];
    memset(p, 0xEE, sizeof p);
    info_payload(p, 0x1234);
    CHECK(p[0] == PROTO_VERSION);
    CHECK(p[1] == (PANEL_W & 0xFF) && p[2] == (PANEL_W >> 8));
    CHECK(p[3] == (PANEL_H & 0xFF) && p[4] == (PANEL_H >> 8));
    CHECK(p[5] == FW_VERSION_MAJOR && p[6] == FW_VERSION_MINOR);
    CHECK(p[7] == 0x34 && p[8] == 0x12);
}

int main(void) {
    RUN_TEST(test_fallback_after_boot);
    RUN_TEST(test_fallback_timeout_edges);
    RUN_TEST(test_fallback_reset_by_frame);
    RUN_TEST(test_time_not_synced_at_boot);
    RUN_TEST(test_time_utc);
    RUN_TEST(test_time_across_midnight);
    RUN_TEST(test_time_negative_offset);
    RUN_TEST(test_time_positive_offset);
    RUN_TEST(test_time_resync_replaces);
    RUN_TEST(test_chip_temp);
    RUN_TEST(test_adc_volts);
    RUN_TEST(test_frame_decode);
    RUN_TEST(test_info_payload);
    return test_failures ? 1 : 0;
}
