"""The drawing surface: a Pillow RGB image the size of the panel (SPEC §5.3)."""

from PIL import Image

from matrixd.patterns import Pixels


def new_canvas(width: int, height: int) -> Image.Image:
    """A black canvas; the caller passes the [panel] size from its config."""
    return Image.new("RGB", (width, height))


def pixels(canvas: Image.Image) -> Pixels:
    """Row-major (r, g, b) pixels, as protocol.pack_frame takes them."""
    return list(canvas.get_flattened_data())
