#include "protocol.h"

#include <string.h>

#include "crc16.h"

enum {
    ST_MAGIC0,
    ST_MAGIC1,
    ST_TYPE,
    ST_LEN_LO,
    ST_LEN_HI,
    ST_PAYLOAD,
    ST_CRC_LO,
    ST_CRC_HI,
};

void proto_init(proto_parser_t *p) { p->state = ST_MAGIC0; }

// Returns the payload length a host -> device type must have, or -1 if the
// device does not accept the type.
static int expected_len(uint8_t type) {
    switch (type) {
        case PROTO_TYPE_HELLO:
            return PROTO_LEN_HELLO;
        case PROTO_TYPE_FRAME:
            return PROTO_LEN_FRAME;
        case PROTO_TYPE_BRIGHTNESS:
            return PROTO_LEN_BRIGHTNESS;
        case PROTO_TYPE_TIME_SYNC:
            return PROTO_LEN_TIME_SYNC;
        case PROTO_TYPE_PING:
            return PROTO_LEN_PING;
        default:
            return -1;
    }
}

static proto_event_t fail(proto_parser_t *p, uint8_t reason) {
    p->nak_reason = reason;
    p->state = ST_MAGIC0;
    return PROTO_EVENT_ERROR;
}

// Checks a complete packet: CRC first, then the type, then its length.
static proto_event_t finish(proto_parser_t *p) {
    p->state = ST_MAGIC0;
    if (p->rx_crc != p->crc) {
        return fail(p, PROTO_NAK_BAD_CRC);
    }
    int want = expected_len(p->type);
    if (want < 0) {
        return fail(p, PROTO_NAK_UNKNOWN_TYPE);
    }
    if (p->len != want) {
        return fail(p, PROTO_NAK_BAD_LEN);
    }
    return PROTO_EVENT_PACKET;
}

proto_event_t proto_feed(proto_parser_t *p, uint8_t byte) {
    switch (p->state) {
        case ST_MAGIC0:
            if (byte == PROTO_MAGIC0) {
                p->state = ST_MAGIC1;
            }
            return PROTO_EVENT_NONE;
        case ST_MAGIC1:
            // A repeated MAGIC0 may start the real header.
            if (byte == PROTO_MAGIC1) {
                p->state = ST_TYPE;
                p->crc = CRC16_INIT;
            } else if (byte != PROTO_MAGIC0) {
                p->state = ST_MAGIC0;
            }
            return PROTO_EVENT_NONE;
        case ST_TYPE:
            p->type = byte;
            p->crc = crc16_update(p->crc, byte);
            p->state = ST_LEN_LO;
            return PROTO_EVENT_NONE;
        case ST_LEN_LO:
            p->len = byte;
            p->crc = crc16_update(p->crc, byte);
            p->state = ST_LEN_HI;
            return PROTO_EVENT_NONE;
        case ST_LEN_HI:
            p->len |= (uint16_t)byte << 8;
            p->crc = crc16_update(p->crc, byte);
            if (p->len > PROTO_MAX_PAYLOAD) {
                return fail(p, PROTO_NAK_BAD_LEN);
            }
            p->pos = 0;
            p->state = p->len ? ST_PAYLOAD : ST_CRC_LO;
            return PROTO_EVENT_NONE;
        case ST_PAYLOAD:
            p->payload[p->pos++] = byte;
            p->crc = crc16_update(p->crc, byte);
            if (p->pos == p->len) {
                p->state = ST_CRC_LO;
            }
            return PROTO_EVENT_NONE;
        case ST_CRC_LO:
            p->rx_crc = byte;
            p->state = ST_CRC_HI;
            return PROTO_EVENT_NONE;
        case ST_CRC_HI:
            p->rx_crc |= (uint16_t)byte << 8;
            return finish(p);
        default:
            p->state = ST_MAGIC0;
            return PROTO_EVENT_NONE;
    }
}

size_t proto_encode(uint8_t type, const uint8_t *payload, uint16_t len,
                    uint8_t *out) {
    out[0] = PROTO_MAGIC0;
    out[1] = PROTO_MAGIC1;
    out[2] = type;
    out[3] = (uint8_t)(len & 0xffu);
    out[4] = (uint8_t)(len >> 8);
    if (len) {
        memcpy(out + PROTO_HEADER_LEN, payload, len);
    }
    uint16_t crc = crc16(out + 2, 3u + len);
    out[PROTO_HEADER_LEN + len] = (uint8_t)(crc & 0xffu);
    out[PROTO_HEADER_LEN + len + 1] = (uint8_t)(crc >> 8);
    return PROTO_HEADER_LEN + (size_t)len + PROTO_CRC_LEN;
}

rgb_t rgb565_to_rgb888(uint16_t c) {
    uint32_t r5 = (c >> 11) & 0x1fu;
    uint32_t g6 = (c >> 5) & 0x3fu;
    uint32_t b5 = c & 0x1fu;
    return RGB(r5 << 3 | r5 >> 2, g6 << 2 | g6 >> 4, b5 << 3 | b5 >> 2);
}
