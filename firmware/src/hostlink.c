#include "hostlink.h"

#include <string.h>

#define SECONDS_PER_DAY 86400

void frame_watch_init(frame_watch_t *w) {
    *w = (frame_watch_t){0};
}

void frame_watch_frame(frame_watch_t *w, uint64_t now_ms) {
    w->seen = true;
    w->last_ms = now_ms;
}

bool frame_watch_fallback(const frame_watch_t *w, uint64_t now_ms) {
    return !w->seen || now_ms - w->last_ms >= FALLBACK_TIMEOUT_MS;
}

void time_sync_init(time_sync_t *t) {
    *t = (time_sync_t){0};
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

void txq_init(txq_t *q) {
    q->head = 0;
    q->count = 0;
    q->sent = 0;
}

bool txq_push(txq_t *q, const uint8_t *data, size_t n) {
    if (n == 0 || n > TXQ_ITEM_MAX || q->count == TXQ_ITEMS) {
        return false;
    }
    const uint8_t slot = (uint8_t)((q->head + q->count) % TXQ_ITEMS);
    memcpy(q->data[slot], data, n);
    q->len[slot] = (uint8_t)n;
    q->count++;
    return true;
}

size_t txq_drain(txq_t *q, size_t room, txq_write_fn write, void *ctx) {
    size_t total = 0;
    while (q->count > 0) {
        const size_t rest = (size_t)(q->len[q->head] - q->sent);
        if (rest > room - total) {
            break;
        }
        const size_t taken = write(q->data[q->head] + q->sent, rest, ctx);
        total += taken;
        if (taken < rest) {
            q->sent = (uint8_t)(q->sent + taken);
            break;
        }
        q->sent = 0;
        q->head = (uint8_t)((q->head + 1) % TXQ_ITEMS);
        q->count--;
    }
    return total;
}

// Starts a session: no partial packet, nothing queued.
static void session_reset(hostlink_t *l, uint32_t session, bool connected) {
    proto_init(&l->parser);
    txq_init(&l->tx);
    l->session = session;
    l->connected = connected;
    l->last_rx_ms = 0;
}

void hostlink_init(hostlink_t *l) {
    session_reset(l, 0, false);
}

void hostlink_line_state(volatile usb_session_t *s, bool dtr,
                         void (*flush_rx)(void *), void *ctx) {
    if (dtr == s->dtr) {
        return;
    }
    flush_rx(ctx);
    s->dtr = dtr;
    s->count = s->count + 1;
}

void hostlink_usb_reset(volatile usb_session_t *s) {
    s->dtr = false;
    s->count = s->count + 1;
}

void hostlink_set_session(hostlink_t *l, uint32_t session, bool connected) {
    if (session != l->session) {
        session_reset(l, session, connected);
    } else {
        l->connected = connected;
    }
}

bool hostlink_send(hostlink_t *l, uint8_t type, const uint8_t *payload,
                   uint16_t len) {
    uint8_t pkt[TXQ_ITEM_MAX];
    const size_t n = proto_encode(type, payload, len, pkt);
    return txq_push(&l->tx, pkt, n);
}

size_t hostlink_rx_budget(const hostlink_t *l) {
    return (size_t)(TXQ_ITEMS - l->tx.count) * PROTO_HEADER_LEN;
}

void hostlink_reply(hostlink_t *l, const proto_parser_t *p,
                    uint16_t refresh_hz) {
    if (p->type == PROTO_TYPE_HELLO) {
        uint8_t info[PROTO_LEN_INFO];
        info_payload(info, refresh_hz);
        hostlink_send(l, PROTO_TYPE_INFO, info, sizeof info);
    } else if (p->type == PROTO_TYPE_PING) {
        hostlink_send(l, PROTO_TYPE_PONG, NULL, 0);
    }
}

void hostlink_rx_held(hostlink_t *l, uint64_t now_ms) {
    // Resetting a parser that is hunting for the magic changes nothing.
    if (now_ms - l->last_rx_ms >= PROTO_INTERBYTE_TIMEOUT_MS) {
        proto_init(&l->parser);
    }
    l->last_rx_ms = now_ms;
}

void hostlink_feed(hostlink_t *l, const uint8_t *data, size_t n,
                   uint64_t now_ms, hostlink_packet_fn on_packet, void *ctx) {
    if (n == 0) {
        return;
    }
    hostlink_rx_held(l, now_ms);  // Input seen: the same timeout rule.
    for (size_t i = 0; i < n; i++) {
        switch (proto_feed(&l->parser, data[i])) {
            case PROTO_EVENT_PACKET:
                on_packet(&l->parser, ctx);
                break;
            case PROTO_EVENT_ERROR:
                hostlink_send(l, PROTO_TYPE_NAK, &l->parser.nak_reason,
                              PROTO_LEN_NAK);
                break;
            default:
                break;
        }
    }
}

int self_test_step_at(uint64_t elapsed_ms) {
    const uint64_t step = elapsed_ms / SELF_TEST_STEP_MS;
    return step < SELF_TEST_STEPS ? (int)step : SELF_TEST_DONE;
}
