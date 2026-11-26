// SDK-free logic of the host link on core0 (SPEC §4.4-4.6): the fallback
// timeout, local time from TIME_SYNC, the chip temperature conversion, FRAME
// decoding and the INFO payload. The caller passes the time, so host gcc
// tests can use it.
#ifndef MATRIX_HOSTLINK_H
#define MATRIX_HOSTLINK_H

#include <stdbool.h>
#include <stdint.h>

#include "config.h"
#include "frame.h"
#include "protocol.h"

// When the last FRAME arrived.
typedef struct {
    bool seen;         // A FRAME has arrived since boot.
    uint64_t last_ms;  // When it arrived; read only when seen.
} frame_watch_t;

// No FRAME yet: the fallback screen shows from boot.
void frame_watch_init(frame_watch_t *w);

// Records a FRAME received at `now_ms`.
void frame_watch_frame(frame_watch_t *w, uint64_t now_ms);

// True when no FRAME has arrived yet, or none for FALLBACK_TIMEOUT_MS.
bool frame_watch_fallback(const frame_watch_t *w, uint64_t now_ms);

// The last TIME_SYNC and when it arrived: local time = stored + elapsed.
typedef struct {
    bool synced;            // A TIME_SYNC has arrived since boot.
    uint32_t unix_seconds;  // UTC seconds at receipt.
    int16_t offset_min;     // UTC offset in minutes, may be negative.
    uint64_t at_ms;         // Milliseconds since boot at receipt.
} time_sync_t;

// Not synced.
void time_sync_init(time_sync_t *t);

// Stores a TIME_SYNC payload (u32 unix_seconds, i16 utc_offset_minutes, LE)
// received at `now_ms`, replacing any earlier one.
void time_sync_set(time_sync_t *t, const uint8_t payload[PROTO_LEN_TIME_SYNC],
                   uint64_t now_ms);

// Local seconds of the day (0-86399) at `now_ms`; needs t->synced.
int32_t time_sync_seconds_of_day(const time_sync_t *t, uint64_t now_ms);

// Volts at the ADC pin for a raw ADC_BITS reading.
float adc_raw_to_volts(uint16_t raw);

// On-die sensor: T = 27 - (V - 0.706) / 0.001721, rounded to whole degrees C.
int chip_temp_c(float volts);

// Decodes a FRAME payload (RGB565 LE, row-major, top-left origin) into `buf`.
void frame_from_rgb565(rgb_t buf[PANEL_H][PANEL_W],
                       const uint8_t payload[PROTO_LEN_FRAME]);

// Writes the INFO payload: proto_ver, PANEL_W, PANEL_H, FW version and
// `refresh_hz`.
void info_payload(uint8_t out[PROTO_LEN_INFO], uint16_t refresh_hz);

#endif
