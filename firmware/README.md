# matrix_fw

Firmware for the RP2350 HUB75 display (see `../SPEC.md`). Pico SDK 2.x,
`PICO_PLATFORM=rp2350`, `PICO_BOARD` defaults to `school_rp2350b`.

## Board

The target is a custom school board with an RP2350B (QFN80, 48 GPIO). The SDK
has no board file for it, so `boards/school_rp2350b.h` describes it: RP2350B,
12 MHz crystal, 2 MB flash (a conservative guess), and no default UART, LED,
I2C or SPI pins, because UART0 on GP0/GP1 would clash with the panel's R1/G1.
`CMakeLists.txt` adds `boards/` to `PICO_BOARD_HEADER_DIRS` and defaults
`PICO_BOARD` to `school_rp2350b`. The board is flashed over USB in BOOTSEL
mode, as below.

If `firmware/build` was configured earlier with `PICO_BOARD=pico2`, delete
`firmware/build` before you build again: CMake keeps the old board in its
cache.

## Toolchain

- Arm GNU Toolchain 14.3.rel1 in `~/.local/opt/arm-none-eabi/bin` (on `PATH`)
- Pico SDK 2.2.0 in `~/pico-sdk`, with submodules (`PICO_SDK_PATH`)
- CMake and Ninja

`~/.zshenv` exports `PATH` and `PICO_SDK_PATH`. In another shell, set them first:

```bash
export PATH="$HOME/.local/opt/arm-none-eabi/bin:$PATH"
export PICO_SDK_PATH="$HOME/pico-sdk"
```

## Build

From `led-matrix/`:

```bash
cmake -S firmware -B firmware/build -G Ninja
cmake --build firmware/build
```

The output is `firmware/build/matrix_fw.uf2`. For another board, add
`-DPICO_BOARD=<board>` to the first command. The first configure downloads and
builds picotool, unless an installed picotool 2.x is found.

## Flash (BOOTSEL drag and drop)

1. Unplug the board.
2. Hold the BOOTSEL button and plug the board into USB. Release the button.
3. The board mounts as a USB drive named `RP2350`.
4. Copy `firmware/build/matrix_fw.uf2` onto that drive. The board reboots
   into the new firmware.

The firmware prints a boot banner (`matrix_fw <major>.<minor>`) on its USB
serial port.

## M1: test patterns

Core1 refreshes the panel from PIO (`src/hub75.c`, `src/hub75.pio`, based on
the pico-examples `pio/hub75` example). Core0 loops the test patterns: solid
red, green, blue and white for 1 s each, a black-to-white gradient for 2 s,
eight colour bars (white, yellow, cyan, green, magenta, red, blue, black) for
3 s, a checkerboard and its inverse for 1 s each, a white letter F with a red
pixel at top-left for 4 s, then a white dot that steps along every pixel, row
by row from the top-left, at 10 ms per step. Every 5 s it prints
`refresh_hz=<n>` on the USB serial port.

## Host tests

SDK-free code is unit-tested with host gcc:

```bash
make -C led-matrix/firmware/test
```

It exits 0 when every test passes.
