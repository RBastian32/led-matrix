/*
 * Copyright (c) 2020 Raspberry Pi (Trading) Ltd.
 *
 * SPDX-License-Identifier: BSD-3-Clause
 */

// -----------------------------------------------------
// NOTE: THIS HEADER IS ALSO INCLUDED BY ASSEMBLER SO
//       SHOULD ONLY CONSIST OF PREPROCESSOR DIRECTIVES
// -----------------------------------------------------

// Custom school board with an RP2350B (QFN80, chip marking RP2350B0A2).
// Based on the Pico SDK's boards/pico2.h. It defines no default UART, LED,
// I2C or SPI pins: UART0 on GP0/GP1 would clash with the HUB75 R1/G1 pins.

#ifndef _BOARDS_SCHOOL_RP2350B_H
#define _BOARDS_SCHOOL_RP2350B_H

pico_board_cmake_set(PICO_PLATFORM, rp2350)

// For board detection
#define SCHOOL_RP2350B

// --- RP2350 VARIANT ---
// RP2350B (QFN80, 48 GPIO).
#define PICO_RP2350A 0

// --- CRYSTAL ---
// 12 MHz: the BOOTSEL USB loader works on this board, which requires it.
#ifndef XOSC_MHZ
#define XOSC_MHZ 12
#endif

// --- UART ---
// no PICO_DEFAULT_UART

// --- LED ---
// no PICO_DEFAULT_LED_PIN
// no PICO_DEFAULT_WS2812_PIN

// --- I2C ---
// no PICO_DEFAULT_I2C

// --- SPI ---
// no PICO_DEFAULT_SPI

// --- FLASH ---

#define PICO_BOOT_STAGE2_CHOOSE_W25Q080 1

#ifndef PICO_FLASH_SPI_CLKDIV
#define PICO_FLASH_SPI_CLKDIV 2
#endif

// 2 MB is conservative: the real flash size is unknown.
pico_board_cmake_set_default(PICO_FLASH_SIZE_BYTES, (2 * 1024 * 1024))
#ifndef PICO_FLASH_SIZE_BYTES
#define PICO_FLASH_SIZE_BYTES (2 * 1024 * 1024)
#endif

pico_board_cmake_set_default(PICO_RP2350_A2_SUPPORTED, 1)
#ifndef PICO_RP2350_A2_SUPPORTED
#define PICO_RP2350_A2_SUPPORTED 1
#endif

#endif
