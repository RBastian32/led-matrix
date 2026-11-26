#include "gamma.h"

#include <math.h>

#include "config.h"

void gamma_build_lut(uint8_t lut[256]) {
    for (int i = 0; i < 256; i++) {
        lut[i] = (uint8_t)lroundf(255.0f * powf(i / 255.0f, (float)GAMMA));
    }
}
