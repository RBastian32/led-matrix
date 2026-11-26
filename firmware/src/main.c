// M2: core0 runs the USB host link (SPEC §4.3-4.6). It answers HELLO and
// PING, shows FRAMEs, applies BRIGHTNESS and TIME_SYNC, shows the fallback
// screen when no FRAME has arrived for FALLBACK_TIMEOUT_MS, and feeds the
// watchdog. Core1 refreshes the panel (hub75.c).
#include <stdio.h>

#include "config.h"
#include "fallback.h"
#include "hardware/adc.h"
#include "hardware/watchdog.h"
#include "hostlink.h"
#include "hub75.h"
#include "patterns.h"
#include "pico/stdio/driver.h"
#include "pico/stdio_usb.h"
#include "pico/stdlib.h"
#include "protocol.h"

#define BANNER_MS 5000
#define REFRESH_LOG_MS 5000
#define SELF_TEST_STEP_MS 200
// Redraws the fallback screen this often, for the breathing 'NO HOST'.
#define FALLBACK_REDRAW_MS 100
// A hung core0 stops feeding the watchdog and reboots within this time,
// well inside the 2 s of SPEC §4.5.
#define WATCHDOG_TIMEOUT_MS 1000
// Bytes read from USB per main-loop pass: one full-speed USB packet.
#define RX_CHUNK 64
// The longest reply is INFO.
#define REPLY_MAX (PROTO_HEADER_LEN + PROTO_LEN_INFO + PROTO_CRC_LEN)

static proto_parser_t parser;
static frame_watch_t frames;
static time_sync_t clock_sync;
// The latest measured refresh rate, reported in INFO; 0 until measured.
static uint16_t refresh_hz;
static bool watchdog_rebooted;

static uint64_t now_ms(void) {
    return time_us_64() / 1000u;
}

// True once `*next` is reached, then moves `*next` on by `ms` (no drift).
static bool every_ms(absolute_time_t *next, uint32_t ms) {
    if (!time_reached(*next)) {
        return false;
    }
    *next = delayed_by_ms(*next, ms);
    return true;
}

// Prints the version banner once every BANNER_MS: USB stdio drops writes
// while no host has the port open, so a single banner at boot would be lost.
// For the same reason, a watchdog reboot is reported with every banner.
static void print_banner(void) {
    static absolute_time_t next_banner;  // nil: the first banner prints at once
    if (every_ms(&next_banner, BANNER_MS)) {
        printf("matrix_fw %d.%d\n", FW_VERSION_MAJOR, FW_VERSION_MINOR);
        if (watchdog_rebooted) {
            printf("watchdog reboot\n");
        }
    }
}

// Prints refresh_hz=<n> about every REFRESH_LOG_MS, from the time that really
// passed between two counter samples: a late sample must not skew the rate.
static void log_refresh_rate(void) {
    static absolute_time_t next_log;
    static absolute_time_t last_time;
    static uint32_t last_count;
    if (is_nil_time(next_log)) {
        next_log = make_timeout_time_ms(REFRESH_LOG_MS);
        last_time = get_absolute_time();
        last_count = hub75_refresh_count();
    }
    if (!every_ms(&next_log, REFRESH_LOG_MS)) {
        return;
    }
    const absolute_time_t now = get_absolute_time();
    const uint32_t count = hub75_refresh_count();
    const int64_t elapsed_us = absolute_time_diff_us(last_time, now);
    const uint64_t hz = (uint64_t)(count - last_count) * 1000000u /
                        (uint64_t)elapsed_us;
    refresh_hz = hz > UINT16_MAX ? UINT16_MAX : (uint16_t)hz;
    printf("refresh_hz=%lu\n", (unsigned long)hz);
    last_time = now;
    last_count = count;
}

// Writes one reply packet as raw bytes, without CRLF translation. Core0 is
// the only writer, so debug text never lands inside a reply.
static void send_packet(uint8_t type, const uint8_t *payload, uint16_t len) {
    uint8_t pkt[REPLY_MAX];
    const size_t n = proto_encode(type, payload, len, pkt);
    stdio_put_string((const char *)pkt, (int)n, false, false);
}

static void handle_packet(const proto_parser_t *p) {
    switch (p->type) {
        case PROTO_TYPE_HELLO: {
            uint8_t info[PROTO_LEN_INFO];
            info_payload(info, refresh_hz);
            send_packet(PROTO_TYPE_INFO, info, sizeof info);
            break;
        }
        case PROTO_TYPE_FRAME:
            frame_watch_frame(&frames, now_ms());
            frame_from_rgb565(hub75_back_buffer(), p->payload);
            hub75_swap();
            break;
        case PROTO_TYPE_BRIGHTNESS:
            // hub75_set_brightness applies the MAX_BRIGHTNESS cap.
            hub75_set_brightness(p->payload[0]);
            break;
        case PROTO_TYPE_TIME_SYNC:
            time_sync_set(&clock_sync, p->payload, now_ms());
            break;
        case PROTO_TYPE_PING:
            send_packet(PROTO_TYPE_PONG, NULL, 0);
            break;
        default:
            break;
    }
}

// Reads up to one chunk of USB bytes and feeds it to the parser.
static void poll_usb(void) {
    char chunk[RX_CHUNK];
    const int n = stdio_usb.in_chars(chunk, sizeof chunk);
    for (int i = 0; i < n; i++) {
        switch (proto_feed(&parser, (uint8_t)chunk[i])) {
            case PROTO_EVENT_PACKET:
                handle_packet(&parser);
                break;
            case PROTO_EVENT_ERROR:
                send_packet(PROTO_TYPE_NAK, &parser.nak_reason, PROTO_LEN_NAK);
                break;
            default:
                break;
        }
    }
}

static void draw_fallback(uint64_t now) {
    const bool synced = clock_sync.synced;
    // Only the never-synced screen shows the temperature.
    const fallback_state st = {
        .synced = synced,
        .local_seconds_of_day =
            synced ? time_sync_seconds_of_day(&clock_sync, now) : 0,
        .temp_c = synced ? 0 : chip_temp_c(adc_raw_to_volts(adc_read())),
        .now_ms = (uint32_t)now,
    };
    fallback_draw(hub75_back_buffer(), &st);
    hub75_swap();
}

// Shows the drawn back buffer for one self-test step, feeding the watchdog.
static void self_test_step(void) {
    hub75_swap();
    sleep_ms(SELF_TEST_STEP_MS);
    watchdog_update();
}

// Boot self-test (SPEC §4.6): solid red, green, blue, white, then the
// gradient, SELF_TEST_STEP_MS each.
static void self_test(void) {
    const rgb_t solids[] = {RGB(255, 0, 0), RGB(0, 255, 0), RGB(0, 0, 255),
                            RGB(255, 255, 255)};
    for (size_t i = 0; i < sizeof solids / sizeof solids[0]; i++) {
        pattern_solid(hub75_back_buffer(), solids[i]);
        self_test_step();
    }
    pattern_gradient(hub75_back_buffer());
    self_test_step();
}

int main(void) {
    // Only a timeout of the watchdog enabled below counts, not the
    // watchdog_reboot() that picotool uses to restart the board.
    watchdog_rebooted = watchdog_enable_caused_reboot();
    stdio_init_all();
    // Replies are binary: a 0x0A byte must not become 0x0D 0x0A.
    stdio_set_translate_crlf(&stdio_usb, false);

    adc_init();
    adc_set_temp_sensor_enabled(true);
    adc_select_input(ADC_TEMPERATURE_CHANNEL_NUM);

    proto_init(&parser);
    frame_watch_init(&frames);
    time_sync_init(&clock_sync);
    hub75_init();

    watchdog_enable(WATCHDOG_TIMEOUT_MS, true);
    self_test();

    // The fallback screen shows from boot until the first FRAME.
    absolute_time_t next_redraw = get_absolute_time();
    while (true) {
        watchdog_update();
        poll_usb();
        const uint64_t now = now_ms();
        if (frame_watch_fallback(&frames, now) && time_reached(next_redraw)) {
            draw_fallback(now);
            // Not every_ms: after a run of FRAMEs, a drift-free deadline
            // would be far in the past and redraw back to back to catch up.
            next_redraw = make_timeout_time_ms(FALLBACK_REDRAW_MS);
        }
        print_banner();
        log_refresh_rate();
    }
}
