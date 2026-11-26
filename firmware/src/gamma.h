// Gamma correction LUT (SPEC §4.2). SDK-free, so host gcc tests can use it.
#ifndef MATRIX_GAMMA_H
#define MATRIX_GAMMA_H

#include <stdint.h>

// Fills lut[i] = round(255 * (i / 255) ^ GAMMA) for i in 0..255.
void gamma_build_lut(uint8_t lut[256]);

#endif
