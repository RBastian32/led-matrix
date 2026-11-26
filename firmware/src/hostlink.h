// SDK-free logic of the host link on core0 (SPEC §4.4-4.6): the fallback
// timeout, local time from TIME_SYNC, the chip temperature conversion, FRAME
// decoding, the INFO payload, the USB session reset, the reply queue, the
// receive budget, the inter-byte timeout and the boot self-test timing. The caller passes the time and the USB state, so
// host gcc tests can use it.
#ifndef MATRIX_HOSTLINK_H
#define MATRIX_HOSTLINK_H

#include <stdbool.h>
#include <stddef.h>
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

// Queue of whole USB writes (replies and debug lines). An item goes to the
// USB FIFO only when all of it fits, and leaves the queue only once the
// transport has taken all of it, so a reply is never cut short or lost and
// debug text never lands inside one, and core0 never waits for the host.
// TXQ_ITEM_MAX and TXQ_ITEMS are in config.h.

typedef struct {
    uint8_t data[TXQ_ITEMS][TXQ_ITEM_MAX];
    uint8_t len[TXQ_ITEMS];
    uint8_t head;   // Oldest item.
    uint8_t count;  // Items queued.
    uint8_t sent;   // Bytes of the oldest item that the transport has taken.
} txq_t;

_Static_assert(PROTO_HEADER_LEN + PROTO_LEN_INFO + PROTO_CRC_LEN <=
                   TXQ_ITEM_MAX,
               "The longest reply must fit one queue item");

// Empty.
void txq_init(txq_t *q);

// Queues `n` bytes (1 to TXQ_ITEM_MAX) as one item. Returns false and queues
// nothing when the queue is full or `n` is out of range.
bool txq_push(txq_t *q, const uint8_t *data, size_t n);

// Writes the `n` bytes of a queued item and returns how many of them the
// transport took (0 to `n`); `ctx` is the pointer given to txq_drain.
typedef size_t (*txq_write_fn)(const uint8_t *data, size_t n, void *ctx);

// Writes the oldest items, in order, while the unsent bytes of each fit into
// what is left of `room` bytes, and drops each from the queue once all of it
// is taken. Stops at the first item that does not fit, or that the transport
// refuses or takes only in part; its unsent bytes stay queued, with
// everything behind it. Returns the bytes taken.
size_t txq_drain(txq_t *q, size_t room, txq_write_fn write, void *ctx);

// The receive and send state of one USB CDC session. A session starts when
// the host opens the port and ends when it closes it.
typedef struct {
    proto_parser_t parser;
    txq_t tx;
    uint32_t session;  // The USB session that the parser and queue belong to.
    bool connected;
    uint64_t last_rx_ms;  // When the last bytes were fed.
} hostlink_t;

// Session 0, not connected, parser and queue empty.
void hostlink_init(hostlink_t *l);

// The USB session count, moved on by the USB stack at each session boundary:
// a DTR edge, or a USB reset or unplug.
typedef struct {
    uint32_t count;  // Session boundaries so far.
    bool dtr;        // DTR as of the last line state change.
} usb_session_t;

// Called in the USB stack when the CDC control line state changes, with the
// new DTR. Only a DTR edge (the host opens or closes the port) ends a
// session: it calls `flush_rx` with `ctx` to drop the bytes the old session
// left in the USB RX FIFO, then counts a new session. A change with the same
// DTR (RTS only, or DTR reasserted while open) keeps everything. Running in
// the USB stack, before it takes the new session's data, it never drops a
// byte of the new session.
void hostlink_line_state(volatile usb_session_t *s, bool dtr,
                         void (*flush_rx)(void *), void *ctx);

// Called in the USB stack on a USB reset or unplug, which drops DTR without
// a line state change (TinyUSB clears its FIFOs itself): ends the session,
// so the host raising DTR again starts a new one.
void hostlink_usb_reset(volatile usb_session_t *s);

// Records the USB session from hostlink_line_state and whether the host has
// the port open, as sampled together with the bytes about to be fed. When the
// session changes (DTR edge, USB reset or unplug), it resets the parser and
// empties the queue. When only `connected` changes (USB suspend/resume while
// DTR remains), it updates the connected flag without resetting, so parser
// state and queued replies survive a suspend.
void hostlink_set_session(hostlink_t *l, uint32_t session, bool connected);

// Queues one reply packet. Returns false and queues nothing when the queue
// is full.
bool hostlink_send(hostlink_t *l, uint8_t type, const uint8_t *payload,
                   uint16_t len);

// The most bytes to read from USB now, so that every reply they ask for fits
// in the queue. A reply needs at least PROTO_HEADER_LEN bytes (a header with
// a bad len earns a NAK), so this is the free queue slots times
// PROTO_HEADER_LEN. Bytes beyond it wait in the USB FIFO.
size_t hostlink_rx_budget(const hostlink_t *l);

// Queues the reply that a valid packet asks for: INFO with `refresh_hz` for
// HELLO, PONG for PING. Other types get none.
void hostlink_reply(hostlink_t *l, const proto_parser_t *p,
                    uint16_t refresh_hz);

// Records that bytes wait in the USB FIFO at `now_ms` but the budget is 0.
// Like hostlink_feed, it first drops a partial packet when no byte has
// arrived for PROTO_INTERBYTE_TIMEOUT_MS before these bytes. From then on the
// wait is the device's, not a gap from the host, and does not count towards
// the timeout.
void hostlink_rx_held(hostlink_t *l, uint64_t now_ms);

// Called by hostlink_feed for each valid packet; `ctx` is the pointer given
// to hostlink_feed.
typedef void (*hostlink_packet_fn)(const proto_parser_t *p, void *ctx);

// Feeds `n` bytes read from USB at `now_ms` (at most hostlink_rx_budget) to
// the parser. If no byte has arrived for PROTO_INTERBYTE_TIMEOUT_MS, the
// parser first drops any partial packet and hunts for the magic. Queues a NAK
// for each parser error and calls `on_packet` for each valid packet.
void hostlink_feed(hostlink_t *l, const uint8_t *data, size_t n,
                   uint64_t now_ms, hostlink_packet_fn on_packet, void *ctx);

// The boot self-test (SPEC §4.6): solid red, green, blue, white, then the
// gradient, SELF_TEST_STEP_MS each.
#define SELF_TEST_STEPS 5
#define SELF_TEST_STEP_MS 200u
#define SELF_TEST_DONE (-1)

// The self-test step (0 to SELF_TEST_STEPS - 1) to show `elapsed_ms` after
// it started, or SELF_TEST_DONE once it is over.
int self_test_step_at(uint64_t elapsed_ms);

#endif
