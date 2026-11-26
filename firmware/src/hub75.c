/**
 * Copyright (c) 2020 Raspberry Pi (Trading) Ltd.
 *
 * SPDX-License-Identifier: BSD-3-Clause
 */

// Source: the refresh loop follows main() in Raspberry Pi pico-examples
// pio/hub75/hub75.c, tag sdk-2.2.0, moved to core1 and changed for
// double buffering, the dark period and brightness.

#include "hub75.h"

#include "brightness.h"
#include "gamma.h"
#include "hardware/pio.h"
#include "hardware/sync.h"
#include "hub75.pio.h"
#include "pico/multicore.h"
#include "pico/stdlib.h"

#define BCM_BITS 8

static PIO const pio = pio0;
static const uint sm_data = 0;
static const uint sm_row = 1;
static uint data_prog_offs;

static uint8_t gamma_lut[256];

// Drawn by core0; read by core1 only while core0 waits in hub75_swap().
static rgb_t back[PANEL_H][PANEL_W];
// Displayed buffer in PIO word format; core1 only.
static uint32_t front[PANEL_H][PANEL_W];

static volatile bool swap_pending;
static volatile int level;
static volatile uint32_t refresh_passes;

// Shifts one bit plane of rows `row` and `row + SCAN_ROWS`, then lights it
// for its BCM slot: `on` cycles lit, the rest dark.
static void refresh_bitplane(int row, unsigned bit, uint32_t on) {
    hub75_data_rgb888_set_shift(pio, sm_data, data_prog_offs, bit);
    for (int x = 0; x < PANEL_W; ++x) {
        pio_sm_put_blocking(pio, sm_data, on ? front[row][x] : 0);
        pio_sm_put_blocking(pio, sm_data,
                            on ? front[row + SCAN_ROWS][x] : 0);
    }
    // Dummy pixel per lane
    pio_sm_put_blocking(pio, sm_data, 0);
    pio_sm_put_blocking(pio, sm_data, 0);
    // SM is finished when it stalls on empty TX FIFO
    hub75_wait_tx_stall(pio, sm_data);
    // Also check that the previous slot is finished, else things can get
    // out of sequence
    hub75_wait_tx_stall(pio, sm_row);

    // Latch row data, pulse output enable for the lit part, then stay dark.
    const uint32_t lit = on ? on : 1;
    const uint32_t dark = bcm_slot_cycles(bit) - lit;
    pio_sm_put_blocking(pio, sm_row, (uint32_t)row | ((lit - 1) << 5));
    pio_sm_put_blocking(pio, sm_row, dark ? dark - 1 : 0);
}

static void core1_refresh(void) {
    while (true) {
        const int lvl = level;
        for (int row = 0; row < SCAN_ROWS; ++row) {
            for (unsigned bit = 0; bit < BCM_BITS; ++bit) {
                refresh_bitplane(row, bit, bcm_on_cycles(bit, lvl));
            }
        }
        refresh_passes = refresh_passes + 1;
        if (swap_pending) {
            __dmb();
            frame_build(front, (const rgb_t(*)[PANEL_W])back,
                        QUIRKS_FROM_CONFIG, gamma_lut);
            __dmb();
            swap_pending = false;
        }
    }
}

void hub75_init(void) {
    gamma_build_lut(gamma_lut);
    hub75_set_brightness(100);

    data_prog_offs = pio_add_program(pio, &hub75_data_rgb888_program);
    const uint row_prog_offs = pio_add_program(pio, &hub75_row_program);
    hub75_data_rgb888_program_init(pio, sm_data, data_prog_offs, PIN_R1,
                                   PIN_CLK, HUB75_CLK_DIV);
    // Only ROW_ADDR_PINS address pins from PIN_A: PIN_D and PIN_E stay
    // unconfigured.
    hub75_row_program_init(pio, sm_row, row_prog_offs, PIN_A, ROW_ADDR_PINS,
                           PIN_LAT, HUB75_CLK_DIV);

    multicore_launch_core1(core1_refresh);
}

rgb_t (*hub75_back_buffer(void))[PANEL_W] { return back; }

void hub75_swap(void) {
    __dmb();
    swap_pending = true;
    while (swap_pending) {
        tight_loop_contents();
    }
    __dmb();
}

void hub75_set_brightness(int pct) { level = brightness_effective(pct); }

uint32_t hub75_refresh_count(void) { return refresh_passes; }
