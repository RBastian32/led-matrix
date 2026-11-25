#include <stdio.h>

#include "config.h"
#include "pico/stdlib.h"

int main(void) {
    stdio_init_all();
    while (true) {
        printf("matrix_fw %d.%d\n", FW_VERSION_MAJOR, FW_VERSION_MINOR);
        sleep_ms(1000);
    }
}
