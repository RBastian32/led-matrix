// Checks the SDK-free host-link logic in ../src/hostlink.c (SPEC §4.4-4.6):
// the fallback timeout, local time from TIME_SYNC, the chip temperature
// conversion, FRAME decoding, the INFO payload, the USB session reset, the
// reply queue, the receive budget, the inter-byte timeout and the boot
// self-test timing.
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

// Feeds `n` bytes to the link's parser; returns the last event.
static proto_event_t feed(hostlink_t *l, const uint8_t *b, size_t n) {
    proto_event_t ev = PROTO_EVENT_NONE;
    for (size_t i = 0; i < n; i++) {
        ev = proto_feed(&l->parser, b[i]);
    }
    return ev;
}

static hostlink_t link;  // static: the parser holds a whole FRAME payload

static void test_session_resets_interrupted_frame(void) {
    hostlink_init(&link);
    hostlink_set_session(&link, 1, true);
    // The session ends half-way through a FRAME.
    static uint8_t frame[PROTO_MAX_PACKET];
    static const uint8_t pixels[PROTO_LEN_FRAME];
    proto_encode(PROTO_TYPE_FRAME, pixels, PROTO_LEN_FRAME, frame);
    CHECK(feed(&link, frame, PROTO_HEADER_LEN + 100) == PROTO_EVENT_NONE);
    hostlink_set_session(&link, 2, false);
    hostlink_set_session(&link, 3, true);
    // The next session's HELLO is a packet, not FRAME payload.
    uint8_t hello[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_HELLO, NULL, 0, hello);
    CHECK(feed(&link, hello, sizeof hello) == PROTO_EVENT_PACKET);
    CHECK(link.parser.type == PROTO_TYPE_HELLO);
}

static void test_new_session_while_connected_resets(void) {
    hostlink_init(&link);
    hostlink_set_session(&link, 1, true);
    uint8_t ping[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_PING, NULL, 0, ping);
    feed(&link, ping, 3);
    // The host closed and reopened the port between two main-loop passes:
    // still connected, but a new session.
    hostlink_set_session(&link, 3, true);
    CHECK(feed(&link, ping + 3, sizeof ping - 3) == PROTO_EVENT_NONE);
}

static void test_session_unchanged_keeps_parser(void) {
    hostlink_init(&link);
    hostlink_set_session(&link, 1, true);
    uint8_t ping[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_PING, NULL, 0, ping);
    feed(&link, ping, 3);
    // Still the same session: the rest of the PING completes it.
    hostlink_set_session(&link, 1, true);
    CHECK(feed(&link, ping + 3, sizeof ping - 3) == PROTO_EVENT_PACKET);
    CHECK(link.parser.type == PROTO_TYPE_PING);
}

// A txq_write_fn that appends to the buffer at `*ctx`.
static size_t append(const uint8_t *data, size_t n, void *ctx) {
    uint8_t **out = ctx;
    memcpy(*out, data, n);
    *out += n;
    return n;
}

// Drains `q` with `room` bytes of USB FIFO space into `out`; returns the bytes
// written.
static size_t drain(txq_t *q, size_t room, uint8_t *out) {
    uint8_t *end = out;
    const size_t n = txq_drain(q, room, append, &end);
    CHECK((size_t)(end - out) == n);
    return n;
}

static void test_session_clears_tx_queue(void) {
    hostlink_init(&link);
    const uint8_t msg[] = "stale\n";
    CHECK(txq_push(&link.tx, msg, sizeof msg - 1));
    hostlink_set_session(&link, 1, true);
    uint8_t out[TXQ_ITEM_MAX];
    CHECK(drain(&link.tx, TXQ_ITEM_MAX, out) == 0);
}

static void test_txq_partial_space_waits_for_whole_reply(void) {
    txq_t q;
    txq_init(&q);
    const uint8_t info[PROTO_LEN_INFO] = {1, 2, 3, 4, 5, 6, 7, 8, 9};
    uint8_t pkt[PROTO_HEADER_LEN + PROTO_LEN_INFO + PROTO_CRC_LEN];
    const size_t n = proto_encode(PROTO_TYPE_INFO, info, sizeof info, pkt);
    CHECK(txq_push(&q, pkt, n));
    const uint8_t text[] = "refresh_hz=233\n";
    CHECK(txq_push(&q, text, sizeof text - 1));
    uint8_t out[2 * TXQ_ITEM_MAX];
    // Less FIFO space than the reply: nothing is written, nothing is lost.
    CHECK(drain(&q, n - 1, out) == 0);
    // Room for the reply only: the reply goes out whole, the text waits.
    CHECK(drain(&q, n, out) == n);
    CHECK(memcmp(out, pkt, n) == 0);
    // The text follows the complete reply, never inside it.
    CHECK(drain(&q, TXQ_ITEM_MAX, out) == sizeof text - 1);
    CHECK(memcmp(out, text, sizeof text - 1) == 0);
    CHECK(drain(&q, TXQ_ITEM_MAX, out) == 0);
}

static void test_txq_drains_in_order(void) {
    txq_t q;
    txq_init(&q);
    CHECK(txq_push(&q, (const uint8_t *)"ab", 2));
    CHECK(txq_push(&q, (const uint8_t *)"cde", 3));
    uint8_t out[8];
    CHECK(drain(&q, TXQ_ITEM_MAX, out) == 5);
    CHECK(memcmp(out, "abcde", 5) == 0);
}

static void test_txq_full_drops_whole_item(void) {
    txq_t q;
    txq_init(&q);
    for (int i = 0; i < TXQ_ITEMS; i++) {
        const uint8_t b = (uint8_t)('a' + i);
        CHECK(txq_push(&q, &b, 1));
    }
    // A full queue rejects a new item whole; the queued ones stay intact.
    CHECK(!txq_push(&q, (const uint8_t *)"z", 1));
    uint8_t out[TXQ_ITEMS];
    CHECK(drain(&q, TXQ_ITEM_MAX, out) == TXQ_ITEMS);
    for (int i = 0; i < TXQ_ITEMS; i++) {
        CHECK(out[i] == 'a' + i);
    }
    // Room again after draining, also across the end of the ring.
    CHECK(txq_push(&q, (const uint8_t *)"z", 1));
    CHECK(drain(&q, TXQ_ITEM_MAX, out) == 1 && out[0] == 'z');
}

static void test_txq_rejects_bad_sizes(void) {
    txq_t q;
    txq_init(&q);
    const uint8_t big[TXQ_ITEM_MAX + 1] = {0};
    CHECK(!txq_push(&q, big, sizeof big));
    CHECK(!txq_push(&q, big, 0));
    CHECK(txq_push(&q, big, TXQ_ITEM_MAX));
    uint8_t out[TXQ_ITEM_MAX];
    CHECK(drain(&q, TXQ_ITEM_MAX, out) == TXQ_ITEM_MAX);
}

// Records the packets that hostlink_feed hands over, and queues their
// replies the way main.c does.
typedef struct {
    hostlink_t *link;
    int packets;
    uint8_t last_type;
} packet_log_t;

static void on_packet(const proto_parser_t *p, void *ctx) {
    packet_log_t *log = ctx;
    log->packets++;
    log->last_type = p->type;
    hostlink_reply(log->link, p, 0);
}

// Starts a session on the shared link; returns a log for its packets.
static packet_log_t connected_link(void) {
    hostlink_init(&link);
    hostlink_set_session(&link, 1, true);
    return (packet_log_t){.link = &link};
}

// Runs main-loop passes over `in` as the bytes waiting in the USB RX FIFO:
// each pass reads at most the link's budget and one USB packet, then drains
// the queue into a one-packet TX FIFO. Returns the bytes sent to `out`.
static size_t run_passes(packet_log_t *log, const uint8_t *in, size_t n,
                         uint64_t now_ms, uint8_t *out) {
    size_t sent = 0;
    size_t read = 0;
    for (int pass = 0; pass < 1000 && (read < n || log->link->tx.count);
         pass++) {
        size_t chunk = hostlink_rx_budget(log->link);
        if (chunk > TXQ_ITEM_MAX) {
            chunk = TXQ_ITEM_MAX;
        }
        if (chunk > n - read) {
            chunk = n - read;
        }
        hostlink_feed(log->link, in + read, chunk, now_ms, on_packet, log);
        read += chunk;
        sent += drain(&log->link->tx, TXQ_ITEM_MAX, out + sent);
    }
    CHECK(read == n);
    return sent;
}

// Counts the packets of `type` in `n` bytes of whole packets.
static int count_packets(const uint8_t *b, size_t n, uint8_t type) {
    int count = 0;
    size_t i = 0;
    while (i + PROTO_HEADER_LEN + PROTO_CRC_LEN <= n) {
        const size_t len = (size_t)(b[i + 3] | b[i + 4] << 8);
        count += b[i + 2] == type;
        i += PROTO_HEADER_LEN + len + PROTO_CRC_LEN;
    }
    CHECK(i == n);
    return count;
}

#define BURST 12  // More PINGs than one 64-byte read and the queue together.

static void test_ping_burst_gets_every_pong(void) {
    packet_log_t log = connected_link();
    const size_t ping_len = PROTO_HEADER_LEN + PROTO_CRC_LEN;
    uint8_t in[BURST * (PROTO_HEADER_LEN + PROTO_CRC_LEN)];
    for (int i = 0; i < BURST; i++) {
        proto_encode(PROTO_TYPE_PING, NULL, 0, in + i * ping_len);
    }
    static uint8_t out[BURST * TXQ_ITEM_MAX];
    const size_t sent = run_passes(&log, in, sizeof in, 1000, out);
    CHECK(log.packets == BURST);
    CHECK(count_packets(out, sent, PROTO_TYPE_PONG) == BURST);
}

static void test_bad_header_burst_gets_every_nak(void) {
    packet_log_t log = connected_link();
    // The shortest input that earns a reply: a header with a bad length.
    const uint8_t bad[PROTO_HEADER_LEN] = {PROTO_MAGIC0, PROTO_MAGIC1,
                                           PROTO_TYPE_PING, 0xFF, 0xFF};
    uint8_t in[BURST * PROTO_HEADER_LEN];
    for (int i = 0; i < BURST; i++) {
        memcpy(in + i * PROTO_HEADER_LEN, bad, PROTO_HEADER_LEN);
    }
    static uint8_t out[BURST * TXQ_ITEM_MAX];
    const size_t sent = run_passes(&log, in, sizeof in, 1000, out);
    CHECK(count_packets(out, sent, PROTO_TYPE_NAK) == BURST);
}

// Fills the queue, so that the budget is 0 and USB bytes are held.
static void fill_queue(void) {
    while (link.tx.count < TXQ_ITEMS) {
        CHECK(txq_push(&link.tx, (const uint8_t *)"x", 1));
    }
    CHECK(hostlink_rx_budget(&link) == 0);
}

// Feeds the header of a FRAME at 1000 ms, so the parser waits for its
// payload; returns the whole encoded FRAME.
static const uint8_t *feed_stale_frame_header(packet_log_t *log) {
    static uint8_t frame[PROTO_MAX_PACKET];
    static const uint8_t pixels[PROTO_LEN_FRAME];
    proto_encode(PROTO_TYPE_FRAME, pixels, PROTO_LEN_FRAME, frame);
    hostlink_feed(&link, frame, PROTO_HEADER_LEN, 1000, on_packet, log);
    return frame;
}

static void test_rx_budget_follows_queue_room(void) {
    hostlink_init(&link);
    CHECK(hostlink_rx_budget(&link) == TXQ_ITEMS * PROTO_HEADER_LEN);
    CHECK(hostlink_send(&link, PROTO_TYPE_PONG, NULL, 0));
    CHECK(hostlink_rx_budget(&link) == (TXQ_ITEMS - 1) * PROTO_HEADER_LEN);
    // A full queue: nothing is read, the bytes wait in the USB FIFO.
    fill_queue();
    CHECK(!hostlink_send(&link, PROTO_TYPE_PONG, NULL, 0));
}

// Feeds a stale partial FRAME header at 1000 ms, then a HELLO `gap_ms` later;
// returns the packets the HELLO produced.
static int hello_after_stale_header(uint64_t gap_ms) {
    packet_log_t log = connected_link();
    feed_stale_frame_header(&log);
    uint8_t hello[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_HELLO, NULL, 0, hello);
    hostlink_feed(&link, hello, sizeof hello, 1000 + gap_ms, on_packet, &log);
    CHECK(log.packets == 0 || log.last_type == PROTO_TYPE_HELLO);
    return log.packets;
}

static void test_interbyte_timeout_resets_parser(void) {
    CHECK(hello_after_stale_header(PROTO_INTERBYTE_TIMEOUT_MS) == 1);
    CHECK(hello_after_stale_header(PROTO_INTERBYTE_TIMEOUT_MS + 500) == 1);
    // The HELLO answers with INFO.
    uint8_t out[TXQ_ITEM_MAX];
    const size_t sent = drain(&link.tx, TXQ_ITEM_MAX, out);
    CHECK(count_packets(out, sent, PROTO_TYPE_INFO) == 1);
}

static void test_interbyte_gap_under_timeout_keeps_parser(void) {
    // Under the timeout the HELLO is still FRAME payload.
    CHECK(hello_after_stale_header(PROTO_INTERBYTE_TIMEOUT_MS - 1) == 0);
    CHECK(link.tx.count == 0);
    // A PING split across two reads under the timeout completes.
    packet_log_t log = connected_link();
    uint8_t ping[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_PING, NULL, 0, ping);
    hostlink_feed(&link, ping, 3, 1000, on_packet, &log);
    hostlink_feed(&link, ping + 3, sizeof ping - 3,
                  1000 + PROTO_INTERBYTE_TIMEOUT_MS - 1, on_packet, &log);
    CHECK(log.packets == 1 && log.last_type == PROTO_TYPE_PING);
}

static void test_held_reads_do_not_time_out(void) {
    packet_log_t log = connected_link();
    uint8_t ping[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_PING, NULL, 0, ping);
    hostlink_feed(&link, ping, 3, 1000, on_packet, &log);
    // The queue was full: the rest of the PING waited in the USB FIFO.
    hostlink_rx_held(&link, 1000 + PROTO_INTERBYTE_TIMEOUT_MS - 1);
    hostlink_feed(&link, ping + 3, sizeof ping - 3,
                  1000 + 2 * PROTO_INTERBYTE_TIMEOUT_MS - 2, on_packet, &log);
    CHECK(log.packets == 1 && log.last_type == PROTO_TYPE_PING);
}

static void test_held_input_after_expiry_resets_parser(void) {
    packet_log_t log = connected_link();
    feed_stale_frame_header(&log);
    // The host went quiet past the timeout; then a HELLO arrives while the
    // queue is full, so the device holds it.
    fill_queue();
    hostlink_rx_held(&link, 1000 + PROTO_INTERBYTE_TIMEOUT_MS);
    uint8_t out[TXQ_ITEMS * TXQ_ITEM_MAX];
    drain(&link.tx, sizeof out, out);
    uint8_t hello[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_HELLO, NULL, 0, hello);
    hostlink_feed(&link, hello, sizeof hello,
                  1000 + PROTO_INTERBYTE_TIMEOUT_MS + 1, on_packet, &log);
    // The gap before the hold dropped the stale header: the HELLO gets INFO.
    CHECK(log.packets == 1 && log.last_type == PROTO_TYPE_HELLO);
    const size_t sent = drain(&link.tx, sizeof out, out);
    CHECK(count_packets(out, sent, PROTO_TYPE_INFO) == 1);
}

// A stand-in for the TinyUSB CDC RX FIFO.
typedef struct {
    uint8_t b[2 * PROTO_MAX_PACKET];
    size_t n;
} fake_fifo_t;

static void fifo_put(fake_fifo_t *f, const uint8_t *data, size_t n) {
    memcpy(f->b + f->n, data, n);
    f->n += n;
}

static void fifo_flush(void *ctx) {
    ((fake_fifo_t *)ctx)->n = 0;
}

static void test_reconnect_drops_stale_fifo_bytes(void) {
    static fake_fifo_t fifo;
    fifo.n = 0;
    usb_session_t session = {.count = 1, .dtr = true};
    packet_log_t log = connected_link();
    // The old session sent a FRAME header and part of its payload. The
    // device read the header; the rest is still in the FIFO when the host
    // closes and reopens the port.
    const uint8_t *frame = feed_stale_frame_header(&log);
    fifo_put(&fifo, frame + PROTO_HEADER_LEN, 20);
    hostlink_line_state(&session, false, fifo_flush, &fifo);  // close
    hostlink_line_state(&session, true, fifo_flush, &fifo);   // open
    // The new session's HELLO arrives at once, before the next read.
    uint8_t hello[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_HELLO, NULL, 0, hello);
    fifo_put(&fifo, hello, sizeof hello);
    // One read takes the whole FIFO with the session it belongs to.
    hostlink_set_session(&link, session.count, true);
    hostlink_feed(&link, fifo.b, fifo.n, 1000, on_packet, &log);
    CHECK(log.packets == 1 && log.last_type == PROTO_TYPE_HELLO);
    uint8_t out[TXQ_ITEM_MAX];
    const size_t sent = drain(&link.tx, sizeof out, out);
    CHECK(count_packets(out, sent, PROTO_TYPE_INFO) == 1);
}

static void test_same_dtr_keeps_session(void) {
    static fake_fifo_t fifo;
    fifo.n = 0;
    usb_session_t session = {.count = 1, .dtr = true};
    packet_log_t log = connected_link();
    // A reply waits in the queue, a PING is half read, and its rest waits in
    // the FIFO.
    CHECK(hostlink_send(&link, PROTO_TYPE_PONG, NULL, 0));
    uint8_t ping[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_PING, NULL, 0, ping);
    hostlink_feed(&link, ping, 3, 1000, on_packet, &log);
    fifo_put(&fifo, ping + 3, sizeof ping - 3);
    // An RTS-only change, then DTR reasserted while the port stays open.
    hostlink_line_state(&session, true, fifo_flush, &fifo);
    hostlink_line_state(&session, true, fifo_flush, &fifo);
    CHECK(session.count == 1 && session.dtr);
    CHECK(fifo.n == sizeof ping - 3);
    hostlink_set_session(&link, session.count, true);
    hostlink_feed(&link, fifo.b, fifo.n, 1001, on_packet, &log);
    // The PING completes, and both PONGs go out.
    CHECK(log.packets == 1 && log.last_type == PROTO_TYPE_PING);
    uint8_t out[2 * TXQ_ITEM_MAX];
    const size_t sent = drain(&link.tx, sizeof out, out);
    CHECK(count_packets(out, sent, PROTO_TYPE_PONG) == 2);
}

static void test_dtr_edges_count_sessions(void) {
    static fake_fifo_t fifo;
    usb_session_t session = {.count = 0, .dtr = false};
    const uint8_t stale[] = {1, 2, 3};
    // DTR low -> low (RTS only while closed) is no boundary.
    fifo.n = 0;
    fifo_put(&fifo, stale, sizeof stale);
    hostlink_line_state(&session, false, fifo_flush, &fifo);
    CHECK(session.count == 0 && fifo.n == sizeof stale);
    // Open: low -> high.
    hostlink_line_state(&session, true, fifo_flush, &fifo);
    CHECK(session.count == 1 && session.dtr && fifo.n == 0);
    // Close: high -> low.
    fifo_put(&fifo, stale, sizeof stale);
    hostlink_line_state(&session, false, fifo_flush, &fifo);
    CHECK(session.count == 2 && !session.dtr && fifo.n == 0);
}

static void test_usb_reset_ends_session(void) {
    static fake_fifo_t fifo;
    fifo.n = 0;
    usb_session_t session = {.count = 1, .dtr = true};
    packet_log_t log = connected_link();
    uint8_t ping[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_PING, NULL, 0, ping);
    hostlink_feed(&link, ping, 3, 1000, on_packet, &log);
    // A USB reset or unplug: TinyUSB drops DTR without a line state call.
    hostlink_usb_reset(&session);
    CHECK(session.count == 2 && !session.dtr);
    // After the new enumeration the host raises DTR again: a new session,
    // even when the main loop never saw the port closed.
    hostlink_line_state(&session, true, fifo_flush, &fifo);
    CHECK(session.count == 3 && session.dtr);
    hostlink_set_session(&link, session.count, true);
    hostlink_feed(&link, ping + 3, sizeof ping - 3, 1001, on_packet, &log);
    CHECK(log.packets == 0);
}

static void test_suspend_preserves_parser_and_queue(void) {
    // USB suspend makes tud_cdc_connected() return false even while DTR
    // remains asserted.  The session count does NOT change — only the
    // connected flag flips.  The fix in hostlink_set_session must not
    // reset the parser or clear the TX queue for that case.
    hostlink_init(&link);
    hostlink_set_session(&link, 1, true);
    packet_log_t log = {.link = &link};

    // Queue a PONG reply.
    CHECK(hostlink_send(&link, PROTO_TYPE_PONG, NULL, 0));
    CHECK(link.tx.count == 1);

    // Feed the first half of a PING so the parser is mid-packet.
    uint8_t ping[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_PING, NULL, 0, ping);
    hostlink_feed(&link, ping, 3, 1000, on_packet, &log);

    // Simulate USB suspend: same session, connected goes false.
    hostlink_set_session(&link, 1, false);
    // Parser must NOT have been reset — it still expects the remainder.
    CHECK(link.tx.count == 1);  // TX queue survived.

    // Simulate USB resume: same session, connected goes true again.
    hostlink_set_session(&link, 1, true);
    CHECK(link.tx.count == 1);

    // The rest of the PING completes — parser state survived.
    hostlink_feed(&link, ping + 3, sizeof ping - 3, 1001, on_packet, &log);
    CHECK(log.packets == 1);
    CHECK(link.parser.type == PROTO_TYPE_PING);

    // The original PONG is still queued, plus the new PONG from this PING.
    uint8_t out[2 * TXQ_ITEM_MAX];
    const size_t sent = drain(&link.tx, sizeof out, out);
    CHECK(count_packets(out, sent, PROTO_TYPE_PONG) == 2);
}

// A transport that takes at most `room` more bytes: 0 refuses the write.
typedef struct {
    size_t room;
    size_t len;
    uint8_t data[2 * TXQ_ITEM_MAX];
} transport_t;

static size_t transport_write(const uint8_t *data, size_t n, void *ctx) {
    transport_t *t = ctx;
    const size_t taken = n < t->room ? n : t->room;
    memcpy(t->data + t->len, data, taken);
    t->len += taken;
    t->room -= taken;
    return taken;
}

static void test_refused_write_sends_after_resume(void) {
    hostlink_init(&link);
    hostlink_set_session(&link, 1, true);
    CHECK(hostlink_send(&link, PROTO_TYPE_PONG, NULL, 0));
    uint8_t pong[PROTO_HEADER_LEN + PROTO_CRC_LEN];
    proto_encode(PROTO_TYPE_PONG, NULL, 0, pong);

    // USB suspends after the loop saw it connected: the write is refused.
    transport_t t = {0};
    CHECK(txq_drain(&link.tx, TXQ_ITEM_MAX, transport_write, &t) == 0);
    CHECK(link.tx.count == 1);

    // Suspend and resume in the same DTR session.
    hostlink_set_session(&link, 1, false);
    hostlink_set_session(&link, 1, true);
    t.room = sizeof t.data;
    CHECK(txq_drain(&link.tx, TXQ_ITEM_MAX, transport_write, &t) ==
          sizeof pong);
    CHECK(t.len == sizeof pong && memcmp(t.data, pong, sizeof pong) == 0);
    CHECK(link.tx.count == 0);
}

static void test_partial_write_keeps_unsent_bytes(void) {
    txq_t q;
    txq_init(&q);
    CHECK(txq_push(&q, (const uint8_t *)"abcde", 5));
    CHECK(txq_push(&q, (const uint8_t *)"fg", 2));
    transport_t t = {.room = 2};
    CHECK(txq_drain(&q, TXQ_ITEM_MAX, transport_write, &t) == 2);
    CHECK(q.count == 2);
    // Only the unsent rest needs room, and it goes before the next item.
    t.room = sizeof t.data - t.len;
    CHECK(txq_drain(&q, 3, transport_write, &t) == 3);
    CHECK(q.count == 1);
    CHECK(txq_drain(&q, TXQ_ITEM_MAX, transport_write, &t) == 2);
    CHECK(t.len == 7 && memcmp(t.data, "abcdefg", 7) == 0);
}

static void test_new_session_drops_partly_sent_item(void) {
    hostlink_init(&link);
    hostlink_set_session(&link, 1, true);
    CHECK(txq_push(&link.tx, (const uint8_t *)"abcde", 5));
    transport_t t = {.room = 2};
    CHECK(txq_drain(&link.tx, TXQ_ITEM_MAX, transport_write, &t) == 2);
    hostlink_set_session(&link, 2, true);
    CHECK(txq_push(&link.tx, (const uint8_t *)"xyz", 3));
    uint8_t out[TXQ_ITEM_MAX];
    CHECK(drain(&link.tx, TXQ_ITEM_MAX, out) == 3);
    CHECK(memcmp(out, "xyz", 3) == 0);
}

static void test_self_test_steps(void) {
    CHECK(self_test_step_at(0) == 0);
    CHECK(self_test_step_at(199) == 0);
    CHECK(self_test_step_at(200) == 1);
    CHECK(self_test_step_at(799) == 3);
    CHECK(self_test_step_at(800) == 4);
    CHECK(self_test_step_at(999) == 4);
    CHECK(self_test_step_at(1000) == SELF_TEST_DONE);
    CHECK(self_test_step_at(100000) == SELF_TEST_DONE);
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
    RUN_TEST(test_session_resets_interrupted_frame);
    RUN_TEST(test_new_session_while_connected_resets);
    RUN_TEST(test_session_unchanged_keeps_parser);
    RUN_TEST(test_session_clears_tx_queue);
    RUN_TEST(test_txq_partial_space_waits_for_whole_reply);
    RUN_TEST(test_txq_drains_in_order);
    RUN_TEST(test_txq_full_drops_whole_item);
    RUN_TEST(test_txq_rejects_bad_sizes);
    RUN_TEST(test_ping_burst_gets_every_pong);
    RUN_TEST(test_bad_header_burst_gets_every_nak);
    RUN_TEST(test_rx_budget_follows_queue_room);
    RUN_TEST(test_interbyte_timeout_resets_parser);
    RUN_TEST(test_interbyte_gap_under_timeout_keeps_parser);
    RUN_TEST(test_held_reads_do_not_time_out);
    RUN_TEST(test_held_input_after_expiry_resets_parser);
    RUN_TEST(test_reconnect_drops_stale_fifo_bytes);
    RUN_TEST(test_same_dtr_keeps_session);
    RUN_TEST(test_dtr_edges_count_sessions);
    RUN_TEST(test_usb_reset_ends_session);
    RUN_TEST(test_suspend_preserves_parser_and_queue);
    RUN_TEST(test_refused_write_sends_after_resume);
    RUN_TEST(test_partial_write_keeps_unsent_bytes);
    RUN_TEST(test_new_session_drops_partly_sent_item);
    RUN_TEST(test_self_test_steps);
    return test_failures ? 1 : 0;
}
