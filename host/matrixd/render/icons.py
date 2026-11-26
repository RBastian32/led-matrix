"""8x8 one-colour icons (SPEC §5.3), drawn as the fonts are: "#" is lit."""

from PIL import Image, ImageDraw

_ART = {
    "sun": "...#.... .#...#.. ..###... #.###.#. ..###... .#...#.. ...#.... ........",
    "cloud": "........ ....##.. ...####. .##.#### ######## ######## .######. ........",
    "rain": "....##.. .##.###. ######## ######## .######. ........ .#..#..# #..#..#.",
    "snow": "...##... .#.##.#. ..#..#.. ##.##.## ##.##.## ..#..#.. .#.##.#. ...##...",
    "football": ".....### ...##### ..###.## .###.### .##.###. ##.###.. #####... ###.....",
    "gpu": "#....... ######## #..##..# #.#..#.# #.#..#.# #..##..# ######## #.####..",
    "cpu": ".#.##.#. ######## .#....#. ##.##.## ##.##.## .#....#. ######## .#.##.#.",
    "brain": ".##..##. #..##..# #.#..#.# #..##..# ##.##.## #..##..# .##..##. ........",
    "clock": "..####.. .#....#. #..#...# #..#...# #..###.# #......# .#....#. ..####..",
    "bell": "...##... ..####.. ..####.. ..####.. .######. ######## ........ ...##...",
}

ICONS = {name: tuple(rows.split()) for name, rows in _ART.items()}
# A checkerboard, which no real icon is: marks an unknown name.
PLACEHOLDER = tuple("#.#.#.#." if y % 2 == 0 else ".#.#.#.#" for y in range(8))


def icon(
    canvas: Image.Image, x: int, y: int, name: str, color: tuple[int, int, int]
) -> None:
    """Draws the icon with its top-left corner at (x, y), clipped at the edges."""
    draw = ImageDraw.Draw(canvas)
    for row, dots in enumerate(ICONS.get(name, PLACEHOLDER)):
        for column, dot in enumerate(dots):
            if dot == "#":
                draw.point((x + column, y + row), color)
