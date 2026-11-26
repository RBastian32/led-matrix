// Brightness scaling and BCM timing (SPEC §4.2). SDK-free, so host gcc
// tests can use it.
#ifndef MATRIX_BRIGHTNESS_H
#define MATRIX_BRIGHTNESS_H

#include <stdint.h>

// Effective level in percent for a requested 0-100 brightness: pct is
// clamped to 0..100 and scaled by MAX_BRIGHTNESS, so it never exceeds it.
int brightness_effective(int pct);

// Length of the BCM slot for bit plane `bit` (0-7), in PIO cycles.
uint32_t bcm_slot_cycles(unsigned bit);

// Lit part of that slot at an effective level (0-100 %); 0 means dark.
uint32_t bcm_on_cycles(unsigned bit, int level);

#endif
