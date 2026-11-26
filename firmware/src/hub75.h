// HUB75 display engine on core1 (SPEC §4.2): PIO refresh with 8-bit BCM,
// double buffering, gamma, the brightness cap and the panel quirk flags.
#ifndef MATRIX_HUB75_H
#define MATRIX_HUB75_H

#include <stdint.h>

#include "config.h"
#include "frame.h"

// Sets up the PIO programs and starts the refresh loop on core1.
void hub75_init(void);

// The back buffer, owned by core0: draw into it, then call hub75_swap().
rgb_t (*hub75_back_buffer(void))[PANEL_W];

// Builds the displayed buffer from the back buffer (gamma, quirk flags) and
// hands it to core1, which shows it from its next full refresh pass, so
// frames never tear. Blocks until core1 has switched; the back buffer keeps
// its content.
void hub75_swap(void);

// Requested brightness 0-100; the panel runs at pct * MAX_BRIGHTNESS / 100.
void hub75_set_brightness(int pct);

// Number of full refresh passes since hub75_init().
uint32_t hub75_refresh_count(void);

#endif
