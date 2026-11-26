"""The drawing surface: a Pillow RGB image the size of the panel (SPEC §5.3)."""

import struct

from PIL import Image


def new_canvas(width: int, height: int) -> Image.Image:
    """A black canvas; the caller passes the [panel] size from its config."""
    return Image.new("RGB", (width, height))


def pixels(canvas: Image.Image) -> list[tuple[int, int, int]]:
    """Row-major (r, g, b) pixels, as protocol.pack_frame takes them."""
    return list(struct.iter_unpack("3B", canvas.tobytes()))
