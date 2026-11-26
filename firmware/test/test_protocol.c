// Checks the CRC, the packet parser and the encoder in ../src/crc16.c and
// ../src/protocol.c (SPEC §4.4).
#include <string.h>

#include "../src/crc16.h"
#include "../src/protocol.h"
#include "test_runner.h"

static proto_parser_t parser;
static uint8_t buf[2 * PROTO_MAX_PACKET + 64];
static uint8_t payload[PROTO_MAX_PAYLOAD + 1];

// What feeding a byte stream produced: every packet and every error, in order.
#define MAX_EVENTS 8
typedef struct {
    int packets;
    int errors;
    uint8_t types[MAX_EVENTS];
    uint16_t lens[MAX_EVENTS];
    uint8_t reasons[MAX_EVENTS];
    // Payload of the last packet, copied before the next feed.
    uint8_t last[PROTO_MAX_PAYLOAD];
} feed_result_t;
static feed_result_t res;

// Feeds data[0..n) and adds what it produced to `res`. Calling it on pieces
// of a stream mimics split USB reads.
static void feed(const uint8_t *data, size_t n) {
    for (size_t i = 0; i < n; i++) {
        proto_event_t ev = proto_feed(&parser, data[i]);
        if (ev == PROTO_EVENT_PACKET && res.packets < MAX_EVENTS) {
            res.types[res.packets] = parser.type;
            res.lens[res.packets] = parser.len;
            memcpy(res.last, parser.payload, parser.len);
            res.packets++;
        } else if (ev == PROTO_EVENT_ERROR && res.errors < MAX_EVENTS) {
            res.reasons[res.errors++] = parser.nak_reason;
        }
    }
}

static void reset(void) {
    proto_init(&parser);
    memset(&res, 0, sizeof res);
}

// Builds a packet with any type and declared length by hand, so tests can
// make packets the encoder would never make (wrong len, bad crc).
static size_t raw_packet(uint8_t *out, uint8_t type, uint16_t len,
                         const uint8_t *data, uint16_t data_len) {
    out[0] = PROTO_MAGIC0;
    out[1] = PROTO_MAGIC1;
    out[2] = type;
    out[3] = (uint8_t)(len & 0xff);
    out[4] = (uint8_t)(len >> 8);
    memcpy(out + PROTO_HEADER_LEN, data, data_len);
    uint16_t crc = crc16(out + 2, 3u + data_len);
    out[PROTO_HEADER_LEN + data_len] = (uint8_t)(crc & 0xff);
    out[PROTO_HEADER_LEN + data_len + 1] = (uint8_t)(crc >> 8);
    return PROTO_HEADER_LEN + data_len + PROTO_CRC_LEN;
}

// Decodes one encoded packet at the start of `pkt` without the parser (which
// only accepts host -> device types). Returns 1 if magic, length and CRC hold.
static int decode(const uint8_t *pkt, size_t n, uint8_t *type,
                  const uint8_t **data, uint16_t *len) {
    if (n < PROTO_HEADER_LEN + PROTO_CRC_LEN || pkt[0] != PROTO_MAGIC0 ||
        pkt[1] != PROTO_MAGIC1) {
        return 0;
    }
    *type = pkt[2];
    *len = (uint16_t)(pkt[3] | pkt[4] << 8);
    if (n != (size_t)PROTO_HEADER_LEN + *len + PROTO_CRC_LEN) {
        return 0;
    }
    *data = pkt + PROTO_HEADER_LEN;
    uint16_t crc = crc16(pkt + 2, 3u + *len);
    return pkt[n - 2] == (crc & 0xff) && pkt[n - 1] == (crc >> 8);
}

static void test_crc_check_value(void) {
    const char *s = "123456789";
    CHECK(crc16((const uint8_t *)s, strlen(s)) == 0x29B1);
    CHECK(crc16(NULL, 0) == CRC16_INIT);
}

static void test_encode_layout(void) {
    const uint8_t b = 42;
    size_t n = proto_encode(PROTO_TYPE_BRIGHTNESS, &b, 1, buf);
    CHECK(n == PROTO_HEADER_LEN + 1 + PROTO_CRC_LEN);
    CHECK(buf[0] == 0xA5 && buf[1] == 0x5A);
    CHECK(buf[2] == 0x03 && buf[3] == 1 && buf[4] == 0);
    CHECK(buf[5] == 42);
    uint16_t crc = crc16(buf + 2, 4);
    CHECK(buf[6] == (crc & 0xff) && buf[7] == (crc >> 8));
}

// One valid packet of each host -> device type parses with its payload.
static void test_each_host_type_parses(void) {
    static const struct {
        uint8_t type;
        uint16_t len;
    } cases[] = {
        {PROTO_TYPE_HELLO, PROTO_LEN_HELLO},
        {PROTO_TYPE_FRAME, PROTO_LEN_FRAME},
        {PROTO_TYPE_BRIGHTNESS, PROTO_LEN_BRIGHTNESS},
        {PROTO_TYPE_TIME_SYNC, PROTO_LEN_TIME_SYNC},
        {PROTO_TYPE_PING, PROTO_LEN_PING},
    };
    for (size_t c = 0; c < sizeof cases / sizeof cases[0]; c++) {
        for (uint16_t i = 0; i < cases[c].len; i++) {
            payload[i] = (uint8_t)(i * 7 + c);
        }
        reset();
        size_t n = proto_encode(cases[c].type, payload, cases[c].len, buf);
        feed(buf, n);
        CHECK(res.errors == 0);
        CHECK(res.packets == 1);
        CHECK(res.types[0] == cases[c].type);
        CHECK(res.lens[0] == cases[c].len);
        CHECK(memcmp(res.last, payload, cases[c].len) == 0);
    }
}

static void test_max_length_frame(void) {
    for (int i = 0; i < PROTO_LEN_FRAME; i++) {
        payload[i] = (uint8_t)(i ^ (i >> 8));
    }
    reset();
    size_t n = proto_encode(PROTO_TYPE_FRAME, payload, PROTO_MAX_PAYLOAD, buf);
    CHECK(n == PROTO_MAX_PACKET);
    feed(buf, n);
    CHECK(res.packets == 1 && res.errors == 0);
    CHECK(res.lens[0] == PROTO_MAX_PAYLOAD);
    CHECK(memcmp(res.last, payload, PROTO_MAX_PAYLOAD) == 0);
}

static void test_device_types_round_trip(void) {
    static const uint8_t info[PROTO_LEN_INFO] = {
        PROTO_VERSION, PANEL_W & 0xff, PANEL_W >> 8, PANEL_H & 0xff,
        PANEL_H >> 8, FW_VERSION_MAJOR, FW_VERSION_MINOR, 233 & 0xff, 233 >> 8};
    static const uint8_t nak[PROTO_LEN_NAK] = {PROTO_NAK_UNKNOWN_TYPE};
    static const struct {
        uint8_t type;
        const uint8_t *data;
        uint16_t len;
    } cases[] = {
        {PROTO_TYPE_INFO, info, PROTO_LEN_INFO},
        {PROTO_TYPE_PONG, NULL, PROTO_LEN_PONG},
        {PROTO_TYPE_NAK, nak, PROTO_LEN_NAK},
    };
    for (size_t c = 0; c < sizeof cases / sizeof cases[0]; c++) {
        size_t n = proto_encode(cases[c].type, cases[c].data, cases[c].len, buf);
        uint8_t type = 0;
        const uint8_t *data = NULL;
        uint16_t len = 0xffff;
        CHECK(decode(buf, n, &type, &data, &len));
        CHECK(type == cases[c].type);
        CHECK(len == cases[c].len);
        CHECK(len == 0 || memcmp(data, cases[c].data, len) == 0);
    }
}

static void test_bad_crc_then_next_packet(void) {
    const uint8_t b = 50;
    size_t n = proto_encode(PROTO_TYPE_BRIGHTNESS, &b, 1, buf);
    buf[n - 1] ^= 0x01;
    size_t m = proto_encode(PROTO_TYPE_PING, NULL, 0, buf + n);
    reset();
    feed(buf, n + m);
    CHECK(res.errors == 1 && res.reasons[0] == PROTO_NAK_BAD_CRC);
    CHECK(res.packets == 1 && res.types[0] == PROTO_TYPE_PING);
}

// The same packet fed one byte at a time and in uneven splits.
static void test_split_reads(void) {
    for (int i = 0; i < PROTO_LEN_TIME_SYNC; i++) {
        payload[i] = (uint8_t)(0x10 + i);
    }
    size_t n = proto_encode(PROTO_TYPE_TIME_SYNC, payload, PROTO_LEN_TIME_SYNC,
                            buf);
    static const size_t chunks[] = {1, 2, 3, 5, 7};
    for (size_t c = 0; c < sizeof chunks / sizeof chunks[0]; c++) {
        reset();
        for (size_t i = 0; i < n; i += chunks[c]) {
            size_t k = n - i < chunks[c] ? n - i : chunks[c];
            feed(buf + i, k);
        }
        CHECK(res.packets == 1 && res.errors == 0);
        CHECK(res.types[0] == PROTO_TYPE_TIME_SYNC);
        CHECK(memcmp(res.last, payload, PROTO_LEN_TIME_SYNC) == 0);
    }
}

// Debug text and a stray magic byte between packets are skipped silently.
static void test_garbage_between_packets(void) {
    const char *text = "matrix_fw 0.1\n";
    size_t n = 0;
    memcpy(buf, text, strlen(text));
    n += strlen(text);
    n += proto_encode(PROTO_TYPE_HELLO, NULL, 0, buf + n);
    buf[n++] = PROTO_MAGIC0;
    buf[n++] = 'x';
    memcpy(buf + n, text, strlen(text));
    n += strlen(text);
    n += proto_encode(PROTO_TYPE_PING, NULL, 0, buf + n);
    reset();
    feed(buf, n);
    CHECK(res.errors == 0);
    CHECK(res.packets == 2);
    CHECK(res.types[0] == PROTO_TYPE_HELLO && res.types[1] == PROTO_TYPE_PING);
}

// A lone MAGIC0 followed by MAGIC0 MAGIC1 still syncs on the second one.
static void test_double_magic0_syncs(void) {
    buf[0] = PROTO_MAGIC0;
    size_t n = 1 + proto_encode(PROTO_TYPE_PING, NULL, 0, buf + 1);
    reset();
    feed(buf, n);
    CHECK(res.errors == 0);
    CHECK(res.packets == 1 && res.types[0] == PROTO_TYPE_PING);
}

// len > PROTO_MAX_PAYLOAD is bad len as soon as the header is in, and the
// parser then finds the next packet.
static void test_len_too_big(void) {
    const uint8_t hdr[] = {PROTO_MAGIC0, PROTO_MAGIC1, PROTO_TYPE_FRAME,
                           (PROTO_MAX_PAYLOAD + 1) & 0xff,
                           (PROTO_MAX_PAYLOAD + 1) >> 8};
    reset();
    feed(hdr, sizeof hdr);
    CHECK(res.errors == 1 && res.reasons[0] == PROTO_NAK_BAD_LEN);
    size_t n = proto_encode(PROTO_TYPE_PING, NULL, 0, buf);
    feed(buf, n);
    CHECK(res.errors == 1);
    CHECK(res.packets == 1 && res.types[0] == PROTO_TYPE_PING);
}

static void test_unknown_type(void) {
    const uint8_t types[] = {0x00, 0x06, PROTO_TYPE_INFO, PROTO_TYPE_PONG,
                             PROTO_TYPE_NAK, 0xff};
    for (size_t t = 0; t < sizeof types; t++) {
        reset();
        size_t n = raw_packet(buf, types[t], 0, NULL, 0);
        n += proto_encode(PROTO_TYPE_PING, NULL, 0, buf + n);
        feed(buf, n);
        CHECK(res.errors == 1 && res.reasons[0] == PROTO_NAK_UNKNOWN_TYPE);
        CHECK(res.packets == 1 && res.types[0] == PROTO_TYPE_PING);
    }
}

// A known type with a valid CRC but the wrong length for that type.
static void test_wrong_len_for_type(void) {
    static const struct {
        uint8_t type;
        uint16_t len;
    } cases[] = {
        {PROTO_TYPE_HELLO, 1},
        {PROTO_TYPE_PING, 1},
        {PROTO_TYPE_BRIGHTNESS, 0},
        {PROTO_TYPE_BRIGHTNESS, 2},
        {PROTO_TYPE_TIME_SYNC, 5},
        {PROTO_TYPE_FRAME, PROTO_LEN_FRAME - 1},
    };
    memset(payload, 0x33, sizeof payload);
    for (size_t c = 0; c < sizeof cases / sizeof cases[0]; c++) {
        reset();
        size_t n = raw_packet(buf, cases[c].type, cases[c].len, payload,
                              cases[c].len);
        n += proto_encode(PROTO_TYPE_PING, NULL, 0, buf + n);
        feed(buf, n);
        CHECK(res.errors == 1 && res.reasons[0] == PROTO_NAK_BAD_LEN);
        CHECK(res.packets == 1 && res.types[0] == PROTO_TYPE_PING);
    }
}

static void test_rgb565_to_rgb888(void) {
    CHECK(rgb565_to_rgb888(0x0000) == RGB(0, 0, 0));
    CHECK(rgb565_to_rgb888(0xFFFF) == RGB(255, 255, 255));
    CHECK(rgb565_to_rgb888(0xF800) == RGB(255, 0, 0));
    CHECK(rgb565_to_rgb888(0x07E0) == RGB(0, 255, 0));
    CHECK(rgb565_to_rgb888(0x001F) == RGB(0, 0, 255));
    // Bit replication: r5 = 0b10000 -> 0b10000100.
    CHECK(rgb565_to_rgb888(0x8000) == RGB(0x84, 0, 0));
}

int main(void) {
    RUN_TEST(test_crc_check_value);
    RUN_TEST(test_encode_layout);
    RUN_TEST(test_each_host_type_parses);
    RUN_TEST(test_max_length_frame);
    RUN_TEST(test_device_types_round_trip);
    RUN_TEST(test_bad_crc_then_next_packet);
    RUN_TEST(test_split_reads);
    RUN_TEST(test_garbage_between_packets);
    RUN_TEST(test_double_magic0_syncs);
    RUN_TEST(test_len_too_big);
    RUN_TEST(test_unknown_type);
    RUN_TEST(test_wrong_len_for_type);
    RUN_TEST(test_rgb565_to_rgb888);
    if (test_failures) {
        fprintf(stderr, "%d check(s) failed\n", test_failures);
        return 1;
    }
    return 0;
}
