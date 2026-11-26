// M1: loops the test patterns on the panel and logs the refresh rate.
#include <stdio.h>

#include "config.h"
#include "hub75.h"
#include "patterns.h"
#include "pico/stdlib.h"

#define BANNER_MS 1000
#define REFRESH_LOG_MS 5000

// True once `*next` is reached, then moves `*next` on by `ms` (no drift).
static bool every_ms(absolute_time_t *next, uint32_t ms) {
    if (!time_reached(*next)) {
        return false;
    }
    *next = delayed_by_ms(*next, ms);
    return true;
}

// Prints the version banner once every BANNER_MS, as before M1: USB stdio
// drops writes while no host has the port open, so a single banner at boot
// would be lost.
static void print_banner(void) {
    static absolute_time_t next_banner;  // nil: the first banner prints at once
    if (every_ms(&next_banner, BANNER_MS)) {
        printf("matrix_fw %d.%d\n", FW_VERSION_MAJOR, FW_VERSION_MINOR);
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
    printf("refresh_hz=%lu\n",
           (unsigned long)((uint64_t)(count - last_count) * 1000000u /
                           (uint64_t)elapsed_us));
    last_time = now;
    last_count = count;
}

int main(void) {
    stdio_init_all();
    hub75_init();

    // A running deadline, so the time a swap blocks does not add up over the
    // moving dot's steps.
    absolute_time_t until = get_absolute_time();
    while (true) {
        for (int i = 0; i < pattern_count(); i++) {
            for (int step = 0; step < pattern_steps(i); step++) {
                pattern_draw(i, step, hub75_back_buffer());
                hub75_swap();
                until = delayed_by_ms(until, pattern_step_ms(i));
                while (!time_reached(until)) {
                    print_banner();
                    log_refresh_rate();
                    sleep_ms(1);
                }
            }
        }
    }
}
