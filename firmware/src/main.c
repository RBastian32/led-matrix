// M1: loops the test patterns on the panel and logs the refresh rate.
#include <stdio.h>

#include "config.h"
#include "hub75.h"
#include "patterns.h"
#include "pico/stdlib.h"

#define REFRESH_LOG_MS 5000

int main(void) {
    stdio_init_all();
    printf("matrix_fw %d.%d\n", FW_VERSION_MAJOR, FW_VERSION_MINOR);
    hub75_init();

    absolute_time_t next_log = make_timeout_time_ms(REFRESH_LOG_MS);
    uint32_t last_count = hub75_refresh_count();
    while (true) {
        for (int i = 0; i < pattern_count(); i++) {
            pattern_draw(i, hub75_back_buffer());
            hub75_swap();
            const absolute_time_t until =
                make_timeout_time_ms(pattern_duration_ms(i));
            while (absolute_time_diff_us(get_absolute_time(), until) > 0) {
                if (absolute_time_diff_us(get_absolute_time(), next_log) <=
                    0) {
                    const uint32_t count = hub75_refresh_count();
                    printf("refresh_hz=%lu\n",
                           (unsigned long)((count - last_count) * 1000u /
                                           REFRESH_LOG_MS));
                    last_count = count;
                    next_log = delayed_by_ms(next_log, REFRESH_LOG_MS);
                }
                sleep_ms(1);
            }
        }
    }
}
