// M2: core0 runs the USB host link (SPEC §4.3-4.6). It answers HELLO and
// PING, shows FRAMEs, applies BRIGHTNESS and TIME_SYNC, shows the fallback
// screen when no FRAME has arrived for FALLBACK_TIMEOUT_MS, and feeds the
// watchdog. Core1 refreshes the panel (hub75.c).
#include <stdarg.h>
#include <stdio.h>

#include "config.h"
#include "fallback.h"
#include "hardware/adc.h"
#include "hardware/sync.h"
#include "hardware/watchdog.h"
#include "hostlink.h"
#include "hub75.h"
#include "patterns.h"
#include "pico/stdio_usb.h"
#include "pico/stdlib.h"
#include "protocol.h"
#include "tusb.h"

#define BANNER_MS 5000
#define REFRESH_LOG_MS 5000
// Redraws the fallback screen this often, for the breathing 'NO HOST'.
#define FALLBACK_REDRAW_MS 100
// A hung core0 stops feeding the watchdog and reboots within this time,
// well inside the 2 s of SPEC §4.5. One timeout covers startup too: from
// arming to the first update in the loop there is only hub75_init (a 256-entry
// gamma table, PIO setup and the core1 launch handshake), milliseconds unless
// the launch hangs.
#define WATCHDOG_TIMEOUT_MS 1000

static hostlink_t link;
// Counts the USB sessions; the USB stack moves it on in tud_cdc_line_state_cb
// on a DTR edge, and in tud_mount_cb and tud_umount_cb.
static volatile usb_session_t usb_session;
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

// Queues one line of debug text, cut to TXQ_ITEM_MAX bytes. Core0 sends it
// through the same queue as the replies, so it never splits one.
__attribute__((format(printf, 1, 2))) static void debug_text(const char *fmt,
                                                             ...) {
    char line[TXQ_ITEM_MAX + 1];
    va_list ap;
    va_start(ap, fmt);
    const int n = vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    if (n <= 0) {
        return;
    }
    if (n > TXQ_ITEM_MAX) {
        line[TXQ_ITEM_MAX - 1] = '\n';  // A cut line still ends its line.
    }
    txq_push(&link.tx, (const uint8_t *)line,
             n > TXQ_ITEM_MAX ? TXQ_ITEM_MAX : (size_t)n);
}

// Queues the version banner once every BANNER_MS: a new USB session empties
// the queue, so a single banner at boot would not reach a host that opens the
// port later. For the same reason, a watchdog reboot is reported with every
// banner.
static void print_banner(void) {
    static absolute_time_t next_banner;  // nil: the first banner prints at once
    if (every_ms(&next_banner, BANNER_MS)) {
        debug_text("matrix_fw %d.%d\n", FW_VERSION_MAJOR, FW_VERSION_MINOR);
        if (watchdog_rebooted) {
            debug_text("watchdog reboot\n");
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
    debug_text("refresh_hz=%lu\n", (unsigned long)hz);
    last_time = now;
    last_count = count;
}

// Puts raw bytes into the USB TX FIFO and returns how many it took.
static size_t usb_write(const uint8_t *data, size_t n, void *ctx) {
    (void)ctx;
    return tud_cdc_write(data, (uint32_t)n);
}

// Writes every queued item that fits whole into the USB FIFO, as raw bytes
// without CRLF translation; the rest waits for the next pass, so core0 never
// blocks on a slow host. Then starts sending what the FIFO holds, including
// bytes that a suspend left there. Nothing is written while the port is closed
// or USB is suspended; the USB IRQ is held off, as in usb_read, so that
// cannot change during the writes.
static void flush_tx(void) {
    if (!link.connected) {
        return;
    }
    const uint32_t irq = save_and_disable_interrupts();
    if (tud_cdc_connected()) {
        txq_drain(&link.tx, tud_cdc_write_available(), usb_write, NULL);
        tud_cdc_write_flush();
    }
    restore_interrupts(irq);
}

// Queues the HELLO and PING replies as whole items, which flush_tx writes as
// raw bytes, and applies the other packets.
static void handle_packet(const proto_parser_t *p, void *ctx) {
    (void)ctx;
    hostlink_reply(&link, p, refresh_hz);
    switch (p->type) {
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
        default:
            break;
    }
}

static void flush_rx(void *ctx) {
    (void)ctx;
    tud_cdc_read_flush();
}

// TinyUSB calls this from tud_task when the control line state changes,
// before it takes any data that the host sends after that. On a DTR edge
// (the host opens or closes the port), dropping the old session's unread
// bytes here, under the SDK's USB lock, keeps them from reaching the next
// session's parser. An RTS-only change keeps the session.
//
// Known limitation: a reply from the old session can reach a new connection
// if it reopens between a read and the reply write; the host discards
// everything it receives before INFO (SPEC §4.4).
void tud_cdc_line_state_cb(uint8_t itf, bool dtr, bool rts) {
    (void)itf;
    (void)rts;
    hostlink_line_state(&usb_session, dtr, flush_rx, NULL);
}

// A USB reset or unplug drops DTR without a line state change. TinyUSB runs
// tud_mount_cb after a reset and tud_umount_cb after an unplug.
void tud_mount_cb(void) {
    hostlink_usb_reset(&usb_session);
}

void tud_umount_cb(void) {
    hostlink_usb_reset(&usb_session);
}

// Records the USB session and whether the host has the port open. tud_task,
// which runs tud_cdc_line_state_cb, runs only in an IRQ on core0 (core1 never
// touches USB), so with interrupts off the session cannot change between this
// sample and a read in the same critical section.
static void sample_session(void) {
    hostlink_set_session(&link, usb_session.count, tud_cdc_connected());
}

static void follow_session(void) {
    const uint32_t irq = save_and_disable_interrupts();
    sample_session();
    restore_interrupts(irq);
}

// Reads up to `max` bytes from the USB RX FIFO into `buf`, after the link
// follows the session they belong to. Returns the bytes read.
static size_t usb_read(uint8_t *buf, size_t max) {
    const uint32_t irq = save_and_disable_interrupts();
    sample_session();
    const size_t n = tud_cdc_read(buf, (uint32_t)max);
    restore_interrupts(irq);
    return n;
}

// Reads up to one chunk of USB bytes, but no more than the reply queue has
// room to answer, and feeds it to the parser. The rest waits in the USB FIFO.
static void poll_usb(void) {
    uint8_t chunk[USB_RX_CHUNK];
    const size_t budget = hostlink_rx_budget(&link);
    if (budget == 0) {
        follow_session();
        if (tud_cdc_available() > 0) {
            hostlink_rx_held(&link, now_ms());
        }
        return;
    }
    const size_t n =
        usb_read(chunk, budget < sizeof chunk ? budget : sizeof chunk);
    if (n > 0) {
        hostlink_feed(&link, chunk, n, now_ms(), handle_packet, NULL);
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

// Shows boot self-test step `step` (SPEC §4.6): solid red, green, blue,
// white, then the gradient.
static void draw_self_test(int step) {
    static const rgb_t solids[SELF_TEST_STEPS - 1] = {
        RGB(255, 0, 0), RGB(0, 255, 0), RGB(0, 0, 255), RGB(255, 255, 255)};
    if (step < SELF_TEST_STEPS - 1) {
        pattern_solid(hub75_back_buffer(), solids[step]);
    } else {
        pattern_gradient(hub75_back_buffer());
    }
    hub75_swap();
}

// Shows the self-test step that is due now, for a self-test that started at
// `start_ms`. Returns false once the self-test is over, and from then on does
// nothing.
static bool run_self_test(uint64_t start_ms) {
    static bool over;
    static int shown = SELF_TEST_DONE;
    if (over) {
        return false;
    }
    const int step = self_test_step_at(now_ms() - start_ms);
    if (step == SELF_TEST_DONE) {
        over = true;
        return false;
    }
    if (step != shown) {
        draw_self_test(step);
        shown = step;
    }
    return true;
}

// Reads USB, and redraws the fallback screen when no FRAME has arrived for
// FALLBACK_TIMEOUT_MS.
static void run_host(void) {
    // The fallback screen shows from the self-test until the first FRAME.
    static absolute_time_t next_redraw;  // nil: the first redraw is at once
    poll_usb();
    // Read after poll_usb, so it is never older than a FRAME's time.
    const uint64_t now = now_ms();
    if (frame_watch_fallback(&frames, now) && time_reached(next_redraw)) {
        draw_fallback(now);
        // Not every_ms: after a run of FRAMEs, a drift-free deadline would be
        // far in the past and redraw back to back to catch up.
        next_redraw = make_timeout_time_ms(FALLBACK_REDRAW_MS);
    }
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

    hostlink_init(&link);
    frame_watch_init(&frames);
    time_sync_init(&clock_sync);
    // Armed before hub75_init: its core1 launch waits without a time limit for
    // core1 to answer, and only the watchdog gets core0 out of that.
    watchdog_enable(WATCHDOG_TIMEOUT_MS, true);
    hub75_init();

    // The self-test runs first, inside this loop so that only the loop feeds
    // the watchdog. USB input waits in the USB FIFO until it is over.
    const uint64_t boot_ms = now_ms();
    while (true) {
        watchdog_update();
        if (run_self_test(boot_ms)) {
            follow_session();  // poll_usb follows it once the self-test is over.
        } else {
            run_host();
        }
        print_banner();
        log_refresh_rate();
        flush_tx();
    }
}
