# Enclosure prototype

The printed enclosure for the Adafruit #420 panel, as it went into the final build.

- `mini-led-bezel-preview.scad` and `mini-led-rear-shell-preview.scad`: OpenSCAD
  sources. Keep them together, because the rear shell uses the bezel file.
- `stl/`: the three printed parts, exported from these sources.

| File | Part | Size (mm) |
|---|---|---|
| `stl/bezel.stl` | Front bezel that holds the panel | 215.4 × 101.4 × 6.4 |
| `stl/shell.stl` | Rear shell | 215.4 × 101.4 × 58 |
| `stl/cover.stl` | Back cover with the breadboard rails, USB-C cutout and barrel jack hole | 197.4 × 101.4 × 14.7 |

To export a part again: `openscad -D 'part="shell"' -o shell.stl mini-led-rear-shell-preview.scad`
(use `part="cover"` for the cover, and `mini-led-bezel-preview.scad` with `part="bezel"` for the bezel).
