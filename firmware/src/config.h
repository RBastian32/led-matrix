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
// Row address pins: ROW_ADDR_PINS consecutive GPIOs starting at PIN_A.
#define ROW_ADDR_PINS 3  // A, B, C
#define PIN_A 6
#define PIN_B 7
#define PIN_C 8
// RESERVED: never configured or driven. The Adafruit #420 ties HUB75 D to
// GND inside the panel, so firmware must never drive GP9; E is unused at 1:8.
#define PIN_D 9
#define PIN_E 10
#define PIN_CLK 11
#define PIN_LAT 12  // LAT / STB
#define PIN_OE 13   // Must directly follow PIN_LAT.

// Panel geometry (SPEC §4.2).
// Adafruit #420: 32 columns x 16 rows in landscape.
#define PANEL_W 32
#define PANEL_H 16
#define SCAN_ROWS 8  // 1:8 scan: two rows lit per address.

// Brightness cap in percent; host brightness 0-100 is scaled by this.
#define MAX_BRIGHTNESS 40

// Fallback clock format (SPEC §4.6): 0 = 12-hour 'H:MM', 1 = 24-hour 'HH:MM'.
#ifndef CLOCK_24H
#define CLOCK_24H 0
#endif

// Show the fallback screen when no FRAME has arrived for this long (SPEC §4.6).
#define FALLBACK_TIMEOUT_MS 5000u

// A packet that gets no byte for this long is dropped, and the parser hunts
// for the next magic (SPEC §4.4).
#define PROTO_INTERBYTE_TIMEOUT_MS 100u

// USB buffers on core0 (SPEC §4.4).
// Bytes read from USB per main-loop pass: one full-speed USB packet.
#define USB_RX_CHUNK 64
// The largest queued USB write (a reply or a debug line); also at most the
// TinyUSB CDC TX FIFO (64 bytes at full speed), so any item fits into an
// empty FIFO.
#define TXQ_ITEM_MAX 64
// Queued USB writes; with PROTO_HEADER_LEN this also bounds each USB read.
#define TXQ_ITEMS 8

// ADC reference voltage and resolution, for the on-die temperature sensor.
#define ADC_VREF 3.3f
#define ADC_BITS 12

// Gamma exponent for the 256-entry correction LUT (SPEC §4.2).
#define GAMMA 2.2

// BCM slot length of bit plane 0, in PIO cycles; plane n lasts this << n.
// Each slot is lit for its brightness share and dark for the rest.
#define HUB75_BCM_BASE_CYCLES 100u

// PIO clock divider for the HUB75 programs. 3.0 removes the green ghost on
// the Adafruit #420 driven at 3.3 V without a level shifter (tested
// 2026-11-26, 233 Hz); 2.0 ghosts; 4.0 would drop below 200 Hz (SPEC §3.4).
#define HUB75_CLK_DIV 3.0f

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
_Static_assert(PIN_B == PIN_A + 1 && PIN_C == PIN_A + 2,
               "Row address pins A,B,C must be consecutive");
_Static_assert(SCAN_ROWS == 1 << ROW_ADDR_PINS,
               "SCAN_ROWS must equal 1 << ROW_ADDR_PINS");
_Static_assert(PIN_OE == PIN_LAT + 1, "OE must be LAT + 1");
_Static_assert(SCAN_ROWS * 2 == PANEL_H, "SCAN_ROWS * 2 must equal PANEL_H");

// The reserved pins D and E must stay clear of every driven pin.
#define PIN_IN_RANGE(p, first, count) ((p) >= (first) && (p) < (first) + (count))
#define PIN_IS_DRIVEN(p)                                               \
    (PIN_IN_RANGE(p, PIN_R1, 6) || PIN_IN_RANGE(p, PIN_A, ROW_ADDR_PINS) || \
     (p) == PIN_CLK || (p) == PIN_LAT || (p) == PIN_OE)
_Static_assert(!PIN_IS_DRIVEN(PIN_D), "Reserved PIN_D overlaps a driven pin");
_Static_assert(!PIN_IS_DRIVEN(PIN_E), "Reserved PIN_E overlaps a driven pin");

#endif
