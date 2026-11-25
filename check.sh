#!/usr/bin/env bash
# Runs every led-matrix check: firmware host tests, firmware UF2 build,
# host ruff + pytest, and the OpenSCAD syntax check. Fails on the first error.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

export PICO_SDK_PATH="${PICO_SDK_PATH:-$HOME/pico-sdk}"
if ! command -v arm-none-eabi-gcc >/dev/null 2>&1; then
    export PATH="$HOME/.local/opt/arm-none-eabi/bin:$PATH"
fi

echo "== [1/4] firmware host tests"
make -C firmware/test

echo "== [2/4] firmware UF2 build"
uf2=firmware/build/matrix_fw.uf2
rm -f "$uf2"
cmake -S firmware -B firmware/build -G Ninja -DPICO_NO_UF2=OFF -DPICO_NO_PICOTOOL=OFF
cmake --build firmware/build
if [[ ! -s "$uf2" ]]; then
    echo "firmware build produced no UF2 at $uf2" >&2
    exit 1
fi

echo "== [3/4] host: ruff + pytest"
(cd host && uv run ruff format --check . && uv run ruff check . && uv run pytest -q)

echo "== [4/4] openscad syntax check"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
openscad -o "$tmp/enclosure.csg" enclosure/enclosure.scad 2>&1 | tee "$tmp/openscad.log"
if grep -qE 'WARNING|ERROR' "$tmp/openscad.log"; then
    echo "openscad reported a WARNING or ERROR" >&2
    exit 1
fi

echo "check.sh: all passed"
