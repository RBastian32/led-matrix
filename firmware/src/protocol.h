// The USB packet format (SPEC §4.4), little-endian:
//   MAGIC0 MAGIC1 type:u8 len:u16 payload[len] crc16:u16
// with the CRC (crc16.h) over type, len and payload. SDK-free, so host gcc
// tests can use it. host/matrixd/protocol.py mirrors every constant here, and
// a host test checks that they match (SPEC §9).
#ifndef MATRIX_PROTOCOL_H
#define MATRIX_PROTOCOL_H

#include <stddef.h>
#include <stdint.h>

#include "config.h"
#include "frame.h"

#define PROTO_VERSION 1

#define PROTO_MAGIC0 0xA5
#define PROTO_MAGIC1 0x5A

// Bytes before the payload (magic, type, len) and after it (crc).
#define PROTO_HEADER_LEN 5
#define PROTO_CRC_LEN 2

// Packet types: host -> device.
#define PROTO_TYPE_HELLO 0x01
#define PROTO_TYPE_FRAME 0x02
#define PROTO_TYPE_BRIGHTNESS 0x03
#define PROTO_TYPE_TIME_SYNC 0x04
#define PROTO_TYPE_PING 0x05
// Packet types: device -> host.
#define PROTO_TYPE_INFO 0x81
#define PROTO_TYPE_PONG 0x85
#define PROTO_TYPE_NAK 0x8E

// Payload length of each type.
#define PROTO_LEN_HELLO 0
#define PROTO_LEN_FRAME (PANEL_W * PANEL_H * 2)  // RGB565 LE, row-major
#define PROTO_LEN_BRIGHTNESS 1                   // u8 0-100
#define PROTO_LEN_TIME_SYNC 6  // u32 unix_seconds, i16 utc_offset_minutes
#define PROTO_LEN_PING 0
// u8 proto_ver, u16 w, u16 h, u8 fw_major, u8 fw_minor, u16 refresh_hz
#define PROTO_LEN_INFO 9
#define PROTO_LEN_PONG 0
#define PROTO_LEN_NAK 1  // u8 reason

#define PROTO_MAX_PAYLOAD PROTO_LEN_FRAME
#define PROTO_MAX_PACKET (PROTO_HEADER_LEN + PROTO_MAX_PAYLOAD + PROTO_CRC_LEN)

// NAK reasons.
#define PROTO_NAK_BAD_CRC 1
#define PROTO_NAK_BAD_LEN 2
#define PROTO_NAK_UNKNOWN_TYPE 3

typedef enum {
    PROTO_EVENT_NONE,    // byte consumed, no packet yet
    PROTO_EVENT_PACKET,  // type, len and payload hold a valid packet
    PROTO_EVENT_ERROR,   // nak_reason holds the PROTO_NAK_* reason
} proto_event_t;

// Byte-at-a-time parser for host -> device packets. After PROTO_EVENT_PACKET,
// type, len and payload stay valid until the next proto_feed.
typedef struct {
    uint8_t state;
    uint8_t type;
    uint16_t len;
    uint16_t pos;
    uint16_t crc;
    uint16_t rx_crc;
    uint8_t nak_reason;
    uint8_t payload[PROTO_MAX_PAYLOAD];
} proto_parser_t;

void proto_init(proto_parser_t *p);

// Feeds one byte. Bytes outside packets are skipped silently. A header with
// len > PROTO_MAX_PAYLOAD is bad len at once; after a full packet a CRC
// mismatch is bad crc, a type outside HELLO..PING is unknown type, and a
// length that does not fit the type is bad len. After any error the parser
// hunts for the next magic.
proto_event_t proto_feed(proto_parser_t *p, uint8_t byte);

// Writes one packet to `out`, which must hold PROTO_HEADER_LEN + len +
// PROTO_CRC_LEN bytes. Returns the number of bytes written.
size_t proto_encode(uint8_t type, const uint8_t *payload, uint16_t len,
                    uint8_t *out);

// Expands an RGB565 pixel to 8 bits per channel by bit replication, so
// 0xFFFF is white 255,255,255.
rgb_t rgb565_to_rgb888(uint16_t c);

#endif
