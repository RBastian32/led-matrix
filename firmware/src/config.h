// All pins, panel geometry and display options for matrix_fw (SPEC §3.3, §4.2).
// No other file may hard-code a pin number or a panel size.
// This header has no SDK includes, so host gcc tests can include it.
#ifndef MATRIX_CONFIG_H
#define MATRIX_CONFIG_H

// Firmware version, reported in the boot banner and the INFO packet.
#define FW_VERSION_MAJOR 0
#define FW_VERSION_MINOR 1

// HUB75 pin map (SPEC §3.3, matches the Pico SDK pio/hub75 example).
// RGB data pins: six consecutive GPIOs starting at PIN_R1.
#define PIN_R1 0
#define PIN_G1 1
#define PIN_B1 2
#define PIN_R2 3
#define PIN_G2 4
#define PIN_B2 5
// Row address pins: consecutive GPIOs starting at PIN_A.
#define PIN_A 6
#define PIN_B 7
#define PIN_C 8
#define PIN_D 9
#define PIN_E 10  // Reserved; unused at 1/16 scan.
#define PIN_CLK 11
#define PIN_LAT 12  // LAT / STB
#define PIN_OE 13   // Must directly follow PIN_LAT.

// Panel geometry (SPEC §4.2).
#define PANEL_W 64
#define PANEL_H 32
#define SCAN_ROWS 16  // 1/16 scan: two rows lit per address.

// Brightness cap in percent; host brightness 0-100 is scaled by this.
#define MAX_BRIGHTNESS 40

// PIO clock divider for the HUB75 programs. 2.0 is a conservative start;
// raise it if the panel shows sparkles or shifted columns (SPEC §3.4).
#define HUB75_CLK_DIV 2.0f

// Panel quirk flags (0 or 1).
#define SWAP_RG 0
#define SWAP_GB 0
#define FLIP_X 0
#define FLIP_Y 0

// PIO grouping rules (SPEC §3.3).
_Static_assert(PIN_G1 == PIN_R1 + 1 && PIN_B1 == PIN_R1 + 2 &&
                   PIN_R2 == PIN_R1 + 3 && PIN_G2 == PIN_R1 + 4 &&
                   PIN_B2 == PIN_R1 + 5,
               "RGB data pins R1,G1,B1,R2,G2,B2 must be consecutive");
_Static_assert(PIN_B == PIN_A + 1 && PIN_C == PIN_A + 2 && PIN_D == PIN_A + 3,
               "Row address pins A,B,C,D must be consecutive");
_Static_assert(PIN_OE == PIN_LAT + 1, "OE must be LAT + 1");
_Static_assert(SCAN_ROWS * 2 == PANEL_H, "SCAN_ROWS * 2 must equal PANEL_H");

#endif
