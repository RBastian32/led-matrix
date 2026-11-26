// M1: loops the test patterns on the panel and logs the refresh rate.
#include <stdio.h>

#include "config.h"
#include "hub75.h"
#include "patterns.h"
#include "pico/stdlib.h"

#define BANNER_MS 1000
#define REFRESH_LOG_MS 5000

// Prints the version banner once every BANNER_MS, as before M1: USB stdio
// drops writes while no host has the port open, so a single banner at boot
// would be lost.
static void print_banner(void) {
    static absolute_time_t next_banner;
    if (!time_reached(next_banner)) {
        return;
    }
    printf("matrix_fw %d.%d\n", FW_VERSION_MAJOR, FW_VERSION_MINOR);
    next_banner = make_timeout_time_ms(BANNER_MS);
}

// Prints refresh_hz=<n> once every REFRESH_LOG_MS.
static void log_refresh_rate(void) {
    static absolute_time_t next_log;
    static uint32_t last_count;
    if (is_nil_time(next_log)) {
        next_log = make_timeout_time_ms(REFRESH_LOG_MS);
        last_count = hub75_refresh_count();
    }
    if (!time_reached(next_log)) {
        return;
    }
    const uint32_t count = hub75_refresh_count();
    printf("refresh_hz=%lu\n",
           (unsigned long)((count - last_count) * 1000u / REFRESH_LOG_MS));
    last_count = count;
    next_log = delayed_by_ms(next_log, REFRESH_LOG_MS);
}

int main(void) {
    stdio_init_all();
    hub75_init();

    while (true) {
        for (int i = 0; i < pattern_count(); i++) {
            pattern_draw(i, hub75_back_buffer());
            hub75_swap();
            const absolute_time_t until =
                make_timeout_time_ms(pattern_duration_ms(i));
            while (!time_reached(until)) {
                print_banner();
                log_refresh_rate();
                sleep_ms(1);
            }
        }
    }
}
