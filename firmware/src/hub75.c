/**
 * Copyright (c) 2020 Raspberry Pi (Trading) Ltd.
 *
 * SPDX-License-Identifier: BSD-3-Clause
 */

// Source: the refresh loop follows main() in Raspberry Pi pico-examples
// pio/hub75/hub75.c, tag sdk-2.2.0, moved to core1 and changed for
// double buffering, the dark period and brightness. The BSD-3-Clause terms
// are in LICENSE-pico-examples.TXT in this directory.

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

// The two framebuffers: core0 draws into `back`; core1 shows `front`, in
// PIO word format. Core1 rebuilds `front` from `back` between full passes
// when hub75_swap() asks it to through the inter-core FIFO.
static rgb_t back[PANEL_H][PANEL_W];
static uint32_t front[PANEL_H][PANEL_W];
static const uint32_t dark_row[PANEL_W];

static volatile int level;
static volatile uint32_t refresh_passes;

// Shifts one bit plane of rows `row` and `row + SCAN_ROWS`, then lights it
// for its BCM slot: `on` cycles lit, the rest dark.
static void refresh_bitplane(const uint32_t (*fb)[PANEL_W], int row,
                             unsigned bit, uint32_t on) {
    const uint32_t *top = on ? fb[row] : dark_row;
    const uint32_t *bottom = on ? fb[row + SCAN_ROWS] : dark_row;
    hub75_data_rgb888_set_shift(pio, sm_data, data_prog_offs, bit);
    for (int x = 0; x < PANEL_W; ++x) {
        pio_sm_put_blocking(pio, sm_data, top[x]);
        pio_sm_put_blocking(pio, sm_data, bottom[x]);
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
    // The PIO lights for at least 1 cycle, so a dark plane shifts zeros.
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
                refresh_bitplane((const uint32_t(*)[PANEL_W])front, row, bit,
                                 bcm_on_cycles(bit, lvl));
            }
        }
        refresh_passes = refresh_passes + 1;
        // Apply a swap only between full passes, so frames never tear. The
        // panel stays dark while the build runs (once per swap).
        if (multicore_fifo_rvalid()) {
            const uint32_t req = multicore_fifo_pop_blocking();
            frame_build(front, (const rgb_t(*)[PANEL_W])back,
                        QUIRKS_FROM_CONFIG, gamma_lut);
            multicore_fifo_push_blocking(req);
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
    __dmb();  // the drawn frame is visible before core1 reads it
    multicore_fifo_push_blocking(0);
    // Core1 reads `back` until it replies, so core0 must not draw before.
    multicore_fifo_pop_blocking();
}

void hub75_set_brightness(int pct) { level = brightness_effective(pct); }

uint32_t hub75_refresh_count(void) { return refresh_passes; }
