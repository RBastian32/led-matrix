# matrix_fw

Firmware for the RP2350 HUB75 display (see `../SPEC.md`). Pico SDK 2.x,
`PICO_PLATFORM=rp2350`, `PICO_BOARD` defaults to `pico2`.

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

## Host tests

SDK-free code is unit-tested with host gcc:

```bash
make -C led-matrix/firmware/test
```

It exits 0 when every test passes.
