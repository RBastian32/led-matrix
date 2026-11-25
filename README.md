# led-matrix

An RP2350 driving a 64×32 HUB75 LED panel as a stats display, fed over USB by a
Python host daemon. `SPEC.md` is the full specification.

- `firmware/`: Pico SDK firmware (C) and its host-gcc tests
- `host/`: the `matrixd` host daemon (Python)
- `enclosure/`: the parametric OpenSCAD enclosure

Run every check with `./led-matrix/check.sh` from the sandbox root.
