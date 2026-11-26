#!/usr/bin/env bash
# Runs every led-matrix check: firmware host tests, firmware UF2 build,
# a strict ARM compile of the 24 h fallback clock, host ruff + pytest,
# and the OpenSCAD syntax check. Fails on the first error.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

export PICO_SDK_PATH="${PICO_SDK_PATH:-$HOME/pico-sdk}"
if ! command -v arm-none-eabi-gcc >/dev/null 2>&1; then
    export PATH="$HOME/.local/opt/arm-none-eabi/bin:$PATH"
fi

echo "== [1/5] firmware host tests"
make -C firmware/test

echo "== [2/5] firmware UF2 build"
uf2=firmware/build/matrix_fw.uf2
rm -f "$uf2"
expected_board="${PICO_BOARD:-school_rp2350b}"
configure_args=(-DPICO_NO_UF2=OFF -DPICO_NO_PICOTOOL=OFF)
# A build dir keeps the PICO_BOARD it was first configured with. Name the board
# for a new one only, so that a wrong cached board is not overwritten.
if [[ ! -f firmware/build/CMakeCache.txt ]]; then
    configure_args+=(-DPICO_BOARD="$expected_board")
fi
cmake -S firmware -B firmware/build -G Ninja "${configure_args[@]}"
board="$(sed -n 's/^PICO_BOARD:[A-Z]*=//p' firmware/build/CMakeCache.txt)"
if [[ "$board" != "$expected_board" ]]; then
    echo "firmware/build is configured for PICO_BOARD=$board, expected $expected_board: delete firmware/build and run again" >&2
    exit 1
fi
cmake --build firmware/build
if [[ ! -s "$uf2" ]]; then
    echo "firmware build produced no UF2 at $uf2" >&2
    exit 1
fi

echo "== [3/5] strict ARM compile of the 24 h fallback clock"
# The UF2 build in step 2 compiles fallback.c and font5x7.c with the strict
# warnings, in the default clock format only. Only fallback.c reads CLOCK_24H,
# so compile it here in the other format with the same warnings.
# Uses the ARM compiler that CMake selected for the UF2 build in step 2.
arm_gcc="$(sed -n 's/^CMAKE_C_COMPILER:[A-Z]*=//p' firmware/build/CMakeCache.txt)"
if [[ -z "$arm_gcc" ]]; then
    echo "no CMAKE_C_COMPILER in firmware/build/CMakeCache.txt" >&2
    exit 1
fi
"$arm_gcc" -mcpu=cortex-m33 -mthumb -std=c11 -Wall -Wextra -Werror -O2 \
    -Ifirmware/src -DCLOCK_24H=1 -c firmware/src/fallback.c -o /dev/null

echo "== [4/5] host: ruff + pytest"
(cd host && uv run ruff format --check . && uv run ruff check . && uv run pytest -q)

echo "== [5/5] openscad syntax check"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
# Exports one part and fails unless openscad wrote a non-empty .csg with a
# clean log: openscad can exit 0 without writing the file.
scad_export() {
    local part="$1"
    local csg="$tmp/$part.csg" log="$tmp/$part.log"
    if ! openscad -D "part=\"$part\"" -o "$csg" enclosure/enclosure.scad 2>&1 | tee "$log"; then
        echo "openscad failed for part \"$part\"" >&2
        exit 1
    fi
    if grep -qE 'WARNING|ERROR' "$log"; then
        echo "openscad reported a WARNING or ERROR for part \"$part\"" >&2
        exit 1
    fi
    if grep -qiE "can't open file|export failed|failed to export|not a directory for output" "$log"; then
        echo "openscad reported an export problem for part \"$part\"" >&2
        exit 1
    fi
    if [[ ! -s "$csg" ]]; then
        echo "openscad wrote no output for part \"$part\" at $csg" >&2
        exit 1
    fi
}
scad_export all
scad_export preview

echo "check.sh: all passed"
