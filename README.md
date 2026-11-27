# led-matrix

An RP2350 driving a 64×32 HUB75 LED panel as a stats display, fed over USB by a
Python host daemon. `SPEC.md` is the full specification.

- `firmware/`: Pico SDK firmware (C) and its host-gcc tests
- `host/`: the `matrixd` host daemon (Python)
- `enclosure/`: the parametric OpenSCAD enclosure

## Seeing it without the board, and sending to it

From `led-matrix/host`:

- `uv run python -m matrixd sim`: a window with the showcase (every font,
  widget and icon). `--scale` (default 12), `--fps` (default 10) and
  `--seconds` (default: until you close it) change it. A `--scale` that makes
  an image of more than about 89 million pixels (above 418 for a 32x16 panel)
  is a usage error.
- `uv run python -m matrixd sim --out DIR`: writes the frames as numbered PNG
  files instead (default: one full cycle). Each file is marked as written by
  the simulator. Marked frames in `DIR` are replaced, and those left by an
  earlier run that the new one does not write are deleted. If a file with a
  frame name (`frame_00000.png`) has no mark, or is a symbolic or hard link,
  nothing is written or deleted. Other files are left alone.
- `uv run python -m matrixd send-test text "MESSAGE"`: shows the message on the
  panel, centred if it fits, otherwise scrolling. It runs for 10 s unless
  `--seconds` says otherwise.
- `uv run python -m matrixd send-test showcase`: streams the showcase to the
  panel, one full cycle by default.

Run every check with `./led-matrix/check.sh` from the sandbox root.
