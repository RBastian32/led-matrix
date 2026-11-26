#include "frame.h"

void frame_build(uint32_t out[PANEL_H][PANEL_W],
                 const rgb_t in[PANEL_H][PANEL_W], unsigned quirks,
                 const uint8_t gamma[256]) {
    for (int y = 0; y < PANEL_H; y++) {
        const int py = (quirks & QUIRK_FLIP_Y) ? PANEL_H - 1 - y : y;
        for (int x = 0; x < PANEL_W; x++) {
            const int px = (quirks & QUIRK_FLIP_X) ? PANEL_W - 1 - x : x;
            const rgb_t c = in[y][x];
            uint8_t r = gamma[RGB_R(c)];
            uint8_t g = gamma[RGB_G(c)];
            uint8_t b = gamma[RGB_B(c)];
            uint8_t t;
            if (quirks & QUIRK_SWAP_RG) {
                t = r;
                r = g;
                g = t;
            }
            if (quirks & QUIRK_SWAP_GB) {
                t = g;
                g = b;
                b = t;
            }
            out[py][px] = HUB75_WORD(r, g, b);
        }
    }
}
