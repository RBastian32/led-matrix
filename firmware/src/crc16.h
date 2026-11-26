// CRC-16/CCITT-FALSE for the USB protocol (SPEC §4.4): poly 0x1021,
// init 0xFFFF, no reflection, xorout 0. SDK-free, so host gcc tests can use it.
#ifndef MATRIX_CRC16_H
#define MATRIX_CRC16_H

#include <stddef.h>
#include <stdint.h>

#define CRC16_INIT 0xFFFFu

// Returns the CRC after feeding one more byte into `crc`.
uint16_t crc16_update(uint16_t crc, uint8_t byte);

// Returns the CRC of `len` bytes at `data`, starting from CRC16_INIT.
uint16_t crc16(const uint8_t *data, size_t len);

#endif
