// Framebuffer pixels and the swap-time build of the displayed buffer: gamma
// and the panel quirk flags (SPEC §4.2). SDK-free, so host gcc tests can
// use it.
#ifndef MATRIX_FRAME_H
#define MATRIX_FRAME_H

#include <stdint.h>

#include "config.h"

// A framebuffer pixel: 0x00RRGGBB.
typedef uint32_t rgb_t;
#define RGB(r, g, b) \
    ((rgb_t)(((uint32_t)(r) << 16) | ((uint32_t)(g) << 8) | (uint32_t)(b)))
#define RGB_R(c) (((c) >> 16) & 0xffu)
#define RGB_G(c) (((c) >> 8) & 0xffu)
#define RGB_B(c) ((c) & 0xffu)

// A displayed pixel as the hub75_data_rgb888 PIO program reads it:
// R in bits 0-7, G in 8-15, B in 16-23.
#define HUB75_WORD(r, g, b) \
    ((uint32_t)(r) | ((uint32_t)(g) << 8) | ((uint32_t)(b) << 16))

// Panel quirk flags for frame_build.
#define QUIRK_SWAP_RG (1u << 0)
#define QUIRK_SWAP_GB (1u << 1)
#define QUIRK_FLIP_X (1u << 2)
#define QUIRK_FLIP_Y (1u << 3)
#define QUIRKS_FROM_CONFIG                                       \
    ((SWAP_RG ? QUIRK_SWAP_RG : 0u) | (SWAP_GB ? QUIRK_SWAP_GB : 0u) | \
     (FLIP_X ? QUIRK_FLIP_X : 0u) | (FLIP_Y ? QUIRK_FLIP_Y : 0u))

// Builds the displayed buffer from a drawn framebuffer. Each pixel at (x, y)
// lands at the flipped position (FLIP_X: x -> W-1-x, FLIP_Y: y -> H-1-y),
// with its channels swapped (SWAP_RG first, then SWAP_GB) and each channel
// passed through `gamma`.
void frame_build(uint32_t out[PANEL_H][PANEL_W],
                 const rgb_t in[PANEL_H][PANEL_W], unsigned quirks,
                 const uint8_t gamma[256]);

#endif
