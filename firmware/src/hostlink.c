#include "hostlink.h"

#define SECONDS_PER_DAY 86400

void frame_watch_init(frame_watch_t *w) {
    w->seen = false;
    w->last_ms = 0;
}

void frame_watch_frame(frame_watch_t *w, uint64_t now_ms) {
    w->seen = true;
    w->last_ms = now_ms;
}

bool frame_watch_fallback(const frame_watch_t *w, uint64_t now_ms) {
    return !w->seen || now_ms - w->last_ms >= FALLBACK_TIMEOUT_MS;
}

void time_sync_init(time_sync_t *t) {
    t->synced = false;
    t->unix_seconds = 0;
    t->offset_min = 0;
    t->at_ms = 0;
}

void time_sync_set(time_sync_t *t, const uint8_t payload[PROTO_LEN_TIME_SYNC],
                   uint64_t now_ms) {
    t->synced = true;
    t->unix_seconds = (uint32_t)payload[0] | (uint32_t)payload[1] << 8 |
                      (uint32_t)payload[2] << 16 | (uint32_t)payload[3] << 24;
    t->offset_min = (int16_t)(uint16_t)(payload[4] | payload[5] << 8);
    t->at_ms = now_ms;
}

int32_t time_sync_seconds_of_day(const time_sync_t *t, uint64_t now_ms) {
    const int64_t local = (int64_t)t->unix_seconds +
                          (int64_t)t->offset_min * 60 +
                          (int64_t)((now_ms - t->at_ms) / 1000u);
    const int64_t sod = local % SECONDS_PER_DAY;
    return (int32_t)(sod < 0 ? sod + SECONDS_PER_DAY : sod);
}

float adc_raw_to_volts(uint16_t raw) {
    return (float)raw * ADC_VREF / (float)(1u << ADC_BITS);
}

int chip_temp_c(float volts) {
    const float t = 27.0f - (volts - 0.706f) / 0.001721f;
    return (int)(t >= 0.0f ? t + 0.5f : t - 0.5f);
}

void frame_from_rgb565(rgb_t buf[PANEL_H][PANEL_W],
                       const uint8_t payload[PROTO_LEN_FRAME]) {
    const uint8_t *p = payload;
    for (int y = 0; y < PANEL_H; y++) {
        for (int x = 0; x < PANEL_W; x++, p += 2) {
            buf[y][x] = rgb565_to_rgb888((uint16_t)(p[0] | p[1] << 8));
        }
    }
}

void info_payload(uint8_t out[PROTO_LEN_INFO], uint16_t refresh_hz) {
    out[0] = PROTO_VERSION;
    out[1] = (uint8_t)PANEL_W;
    out[2] = (uint8_t)(PANEL_W >> 8);
    out[3] = (uint8_t)PANEL_H;
    out[4] = (uint8_t)(PANEL_H >> 8);
    out[5] = FW_VERSION_MAJOR;
    out[6] = FW_VERSION_MINOR;
    out[7] = (uint8_t)refresh_hz;
    out[8] = (uint8_t)(refresh_hz >> 8);
}
