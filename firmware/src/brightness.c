#include "brightness.h"

#include "config.h"

int brightness_effective(int pct) {
    if (pct < 0) {
        pct = 0;
    } else if (pct > 100) {
        pct = 100;
    }
    return pct * MAX_BRIGHTNESS / 100;
}

uint32_t bcm_slot_cycles(unsigned bit) {
    return HUB75_BCM_BASE_CYCLES << bit;
}

uint32_t bcm_on_cycles(unsigned bit, int level) {
    return bcm_slot_cycles(bit) * (uint32_t)level / 100u;
}
