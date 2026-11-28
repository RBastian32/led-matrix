"""Animated sky screen matching real time and live weather.

Sun and moon positions follow the configured [location] lat/lon and local time.
Clouds, rain and snow come from fresh Open-Meteo weather; stale or unavailable
weather falls back to the clear time-based sky.
"""

import functools
import itertools
import math
import random
from dataclasses import dataclass
from datetime import UTC, datetime

from PIL import Image

from matrixd.providers.weather import has_location, wmo_condition
from matrixd.screens.base import Context, Screen

Color = tuple[int, int, int]

SKY_SCENES = ("sunrise", "day", "sunset", "night", "cloud", "rain", "snow")

_J2000 = datetime(2000, 1, 1, 12, 0, tzinfo=UTC)

# (sun altitude deg, zenith RGB, mid RGB, horizon RGB)
# The panel shows channel values under about 24 as unlit, so every row needs at
# least one channel well above that, even at night.
_SKY_STOPS: tuple[tuple[float, Color, Color, Color], ...] = (
    (-14.0, (4, 10, 56), (6, 16, 64), (10, 28, 80)),
    (-6.0, (18, 20, 72), (68, 28, 76), (195, 72, 32)),
    (0.0, (28, 50, 126), (205, 82, 56), (255, 165, 36)),
    (6.0, (38, 108, 210), (125, 165, 225), (250, 195, 105)),
    (18.0, (22, 92, 225), (62, 152, 245), (135, 205, 255)),
)

# (width, speed_px_per_s, base_x_frac, y_frac)
_CLOUD_SPECS: tuple[tuple[int, float, float, float], ...] = (
    (7, 0.9, 0.12, 0.12),
    (6, 0.65, 0.56, 0.28),
    (8, 1.15, 0.84, 0.18),
    (5, 0.8, 0.34, 0.38),
)


@dataclass(frozen=True)
class BodyPosition:
    altitude: float  # degrees above horizon
    azimuth: float  # degrees clockwise from north
    hour_angle: float  # radians, negative rising (east), positive setting (west)
    decl: float  # radians
    max_altitude: float  # degrees at meridian transit
    half_arc: float  # radians from rise to transit


@dataclass(frozen=True)
class MoonPosition(BodyPosition):
    illumination: float  # 0.0 (new) .. 1.0 (full)
    elongation: float  # degrees 0..360 (0=new, 90=first qtr, 180=full, 270=last qtr)


def _days_since_j2000(when: datetime) -> float:
    return (when.astimezone(UTC) - _J2000).total_seconds() / 86400.0


def _wrap_rad(angle: float) -> float:
    return (angle + math.pi) % math.tau - math.pi


def _half_arc(lat_rad: float, dec_rad: float) -> float:
    cos_h0 = -math.tan(lat_rad) * math.tan(dec_rad)
    if cos_h0 <= -1.0 or cos_h0 >= 1.0:
        return math.pi
    return max(math.acos(cos_h0), math.pi / 4)


def _horizontal(
    ra: float, dec: float, lst: float, lat_rad: float
) -> tuple[float, float, float, float, float]:
    ha = _wrap_rad(lst - ra)
    sin_alt = math.sin(lat_rad) * math.sin(dec) + math.cos(lat_rad) * math.cos(
        dec
    ) * math.cos(ha)
    alt_rad = math.asin(max(-1.0, min(1.0, sin_alt)))
    az_rad = math.atan2(
        -math.cos(dec) * math.sin(ha),
        math.sin(dec) * math.cos(lat_rad)
        - math.cos(dec) * math.sin(lat_rad) * math.cos(ha),
    )
    max_alt = max(15.0, 90.0 - abs(math.degrees(lat_rad) - math.degrees(dec)))
    return (
        math.degrees(alt_rad),
        math.degrees(az_rad) % 360.0,
        ha,
        max_alt,
        _half_arc(lat_rad, dec),
    )


def _sun_ecliptic_and_lst(
    when: datetime, lon: float
) -> tuple[float, float, float, float]:
    n = _days_since_j2000(when)
    mean_lon = (280.460 + 0.9856474 * n) % 360.0
    mean_anom = math.radians((357.528 + 0.9856003 * n) % 360.0)
    lam_deg = (
        mean_lon + 1.915 * math.sin(mean_anom) + 0.020 * math.sin(2.0 * mean_anom)
    ) % 360.0
    eps = math.radians(23.439 - 0.0000004 * n)
    gmst = (280.46061837 + 360.98564736629 * n) % 360.0
    lst = math.radians((gmst + lon) % 360.0)
    return n, lam_deg, eps, lst


def sun_position(when: datetime, lat: float, lon: float) -> BodyPosition:
    """Apparent horizontal position of the sun for `(when, lat, lon)`."""
    _, lam_deg, eps, lst = _sun_ecliptic_and_lst(when, lon)
    lam = math.radians(lam_deg)
    ra = math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))
    dec = math.asin(max(-1.0, min(1.0, math.sin(eps) * math.sin(lam))))
    alt, az, ha, max_alt, half_arc = _horizontal(ra, dec, lst, math.radians(lat))
    return BodyPosition(alt, az, ha, dec, max_alt, half_arc)


def moon_position(when: datetime, lat: float, lon: float) -> MoonPosition:
    """Low-precision horizontal position and phase of the moon for `(when, lat, lon)`."""
    n, sun_lam_deg, eps, lst = _sun_ecliptic_and_lst(when, lon)
    mean_lon = (218.316 + 13.176396 * n) % 360.0
    mean_anom = math.radians((134.963 + 13.064993 * n) % 360.0)
    arg_lat = math.radians((93.272 + 13.229350 * n) % 360.0)
    lon_m_deg = (mean_lon + 6.289 * math.sin(mean_anom)) % 360.0
    lat_m = math.radians(5.128 * math.sin(arg_lat))
    lon_m = math.radians(lon_m_deg)

    ra = math.atan2(
        math.sin(lon_m) * math.cos(eps) - math.tan(lat_m) * math.sin(eps),
        math.cos(lon_m),
    )
    dec = math.asin(
        max(
            -1.0,
            min(
                1.0,
                math.sin(lat_m) * math.cos(eps)
                + math.cos(lat_m) * math.sin(eps) * math.sin(lon_m),
            ),
        )
    )
    alt, az, ha, max_alt, half_arc = _horizontal(ra, dec, lst, math.radians(lat))
    elong = (lon_m_deg - sun_lam_deg) % 360.0
    illum = 0.5 * (1.0 - math.cos(math.radians(elong)))
    return MoonPosition(alt, az, ha, dec, max_alt, half_arc, illum, elong)


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _lerp(a: Color, b: Color, t: float) -> Color:
    t = _clamp(t)
    return tuple(round(ca + (cb - ca) * t) for ca, cb in zip(a, b, strict=True))


def _add_color(base: Color, add: Color, strength: float) -> Color:
    strength = _clamp(strength)
    return tuple(
        min(255, round(c + a * strength)) for c, a in zip(base, add, strict=True)
    )


def _sky_palette(sun_alt: float) -> tuple[Color, Color, Color]:
    if sun_alt <= _SKY_STOPS[0][0]:
        return _SKY_STOPS[0][1:]
    for low, high in itertools.pairwise(_SKY_STOPS):
        if sun_alt <= high[0]:
            t = (sun_alt - low[0]) / (high[0] - low[0])
            return (
                _lerp(low[1], high[1], t),
                _lerp(low[2], high[2], t),
                _lerp(low[3], high[3], t),
            )
    return _SKY_STOPS[-1][1:]


def _body_xy(pos: BodyPosition, width: int, horizon_y: float) -> tuple[float, float]:
    # The hour angle wraps from +pi to -pi at lower culmination, where a body can
    # still be visible. So x heads back to the centre as it nears the wrap.
    limit = min(1.15, (math.pi - abs(pos.hour_angle)) * 3.0)
    arc = _clamp(pos.hour_angle / pos.half_arc, -limit, limit)
    x = (width - 1) * (0.5 + 0.42 * arc)
    top_y = min(2.5, horizon_y * 0.25)
    y = horizon_y - (pos.altitude / pos.max_altitude) * (horizon_y - top_y)
    return x, y


def _weather_state(weather: dict) -> tuple[float, str | None]:
    """Return `(cloud_fraction 0..1, precip 'rain'|'snow'|None)` from fresh weather."""
    if not weather:
        return 0.0, None
    condition = weather.get("condition")
    if condition is None:
        condition = wmo_condition(weather.get("weather_code"))

    precip: str | None = None
    snowfall = weather.get("snowfall")
    rain = weather.get("rain")
    total_precip = weather.get("precipitation")
    if condition == "snow" or (type(snowfall) in (int, float) and snowfall > 0):
        precip = "snow"
    elif (
        condition == "rain"
        or (type(rain) in (int, float) and rain > 0)
        or (type(total_precip) in (int, float) and total_precip > 0)
    ):
        precip = "rain"

    cover = weather.get("cloud_cover")
    if type(cover) in (int, float) and math.isfinite(cover):
        cloud_frac = _clamp(cover / 100.0)
    elif precip is not None:
        cloud_frac = 0.85
    elif condition == "cloud":
        cloud_frac = 0.75
    else:
        cloud_frac = 0.0

    if precip is not None:
        cloud_frac = max(cloud_frac, 0.75)
    elif condition == "cloud":
        cloud_frac = max(cloud_frac, 0.35)
    return cloud_frac, precip


@functools.lru_cache(maxsize=8)
def _star_field(
    width: int, sky_rows: int
) -> tuple[tuple[int, int, float, float, Color], ...]:
    rng = random.Random(42)
    count = max(3, min(20, (width * sky_rows) // 22))
    tints: tuple[Color, ...] = (
        (220, 230, 255),
        (255, 248, 225),
        (190, 215, 255),
        (240, 240, 245),
    )
    stars = []
    used: set[tuple[int, int]] = set()
    for _ in range(count * 4):
        if len(stars) >= count:
            break
        x = rng.randrange(width)
        y = rng.randrange(max(1, sky_rows - 1))
        if (x, y) in used:
            continue
        used.add((x, y))
        stars.append(
            (
                x,
                y,
                rng.uniform(0.0, math.tau),
                rng.uniform(1.4, 3.4),
                rng.choice(tints),
            )
        )
    return tuple(stars)


def _paint(grid: list[list[Color]], x: int, y: int, color: Color) -> None:
    if 0 <= y < len(grid) and 0 <= x < len(grid[0]):
        grid[y][x] = color


def _blend(grid: list[list[Color]], x: int, y: int, color: Color, alpha: float) -> None:
    if 0 <= y < len(grid) and 0 <= x < len(grid[0]) and alpha > 0:
        grid[y][x] = _lerp(grid[y][x], color, alpha)


def _draw_sky_background(
    grid: list[list[Color]],
    sun: BodyPosition,
    sun_x: float,
    horizon_y: int,
    cloud_frac: float,
    precip: str | None,
) -> None:
    width = len(grid[0])
    zenith, mid, horizon = _sky_palette(sun.altitude)
    day_factor = _clamp((sun.altitude + 6.0) / 18.0)
    sunset_glow = _clamp(1.0 - abs(sun.altitude) / 10.0)
    overcast_tint = _lerp((14, 18, 30), (112, 124, 138), day_factor)
    if sunset_glow > 0.2:
        overcast_tint = _lerp(overcast_tint, (148, 92, 86), sunset_glow * 0.45)
    dim_amount = cloud_frac * (0.62 if precip == "rain" else 0.48)

    span = max(1, horizon_y)
    for y in range(len(grid)):
        t = _clamp(y / span)
        if t < 0.5:
            row_color = _lerp(zenith, mid, t * 2.0)
        else:
            row_color = _lerp(mid, horizon, (t - 0.5) * 2.0)
        if dim_amount > 0:
            row_color = _lerp(row_color, overcast_tint, dim_amount)
        for x in range(width):
            color = row_color
            if sunset_glow > 0 and y <= horizon_y:
                dx = (x - sun_x) / max(1.0, width * 0.42)
                dy = (horizon_y - y) / max(1.0, span * 0.75)
                falloff = math.exp(-(dx * dx + dy * dy))
                glow_alpha = sunset_glow * falloff * (1.0 - dim_amount * 0.55) * 0.72
                color = _lerp(color, (255, 128, 32), glow_alpha)
            grid[y][x] = color


def _draw_stars(
    grid: list[list[Color]],
    sun_alt: float,
    elapsed: float,
    horizon_y: int,
    cloud_frac: float,
) -> None:
    visibility = _clamp((-2.0 - sun_alt) / 8.0) * (1.0 - cloud_frac)
    if visibility <= 0 or horizon_y <= 0:
        return
    width = len(grid[0])
    for x, y, phase, speed, tint in _star_field(width, horizon_y):
        twinkle = 0.4 + 0.6 * (0.5 + 0.5 * math.sin(elapsed * speed + phase))
        grid[y][x] = _add_color(grid[y][x], tint, visibility * twinkle)


def _draw_moon(
    grid: list[list[Color]],
    moon: MoonPosition,
    sun_alt: float,
    horizon_y: int,
    cloud_frac: float,
) -> None:
    if moon.altitude <= -2.0 or sun_alt >= 8.0 or moon.illumination < 0.06:
        return
    width = len(grid[0])
    vis = _clamp((8.0 - sun_alt) / 10.0) * _clamp((moon.altitude + 2.0) / 5.0)
    vis *= 1.0 - cloud_frac * 0.85  # a faint glow through full overcast
    mx, my = _body_xy(moon, width, float(horizon_y))
    cx, cy = round(mx), round(my)
    moon_color = (232, 238, 250)
    halo_color = (120, 138, 175)

    # Lit side: waxing (elong < 180) lights the right edge; waning lights the left.
    lit_side = 1 if moon.elongation < 180.0 else -1
    if len(grid) < 8:
        if 0 <= cy <= horizon_y:
            _blend(grid, cx, cy, moon_color, vis)
        return

    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            px, py = cx + dx, cy + dy
            if py > horizon_y:
                continue
            dist = math.hypot(dx, dy)
            if moon.illumination >= 0.72:
                alpha = vis if dist <= 1.0 else vis * 0.25
                _blend(grid, px, py, moon_color if dist <= 1.0 else halo_color, alpha)
            elif moon.illumination >= 0.35:
                if dx == 0 or dx == lit_side:
                    alpha = vis if dist <= 1.0 else vis * 0.35
                    _blend(grid, px, py, moon_color, alpha)
            elif (dx == lit_side and dy == 0) or (dx == 0 and abs(dy) == 1):
                _blend(grid, px, py, moon_color, vis * 0.9)


def _draw_sun(
    grid: list[list[Color]],
    sun: BodyPosition,
    sun_x: float,
    sun_y: float,
    horizon_y: int,
    cloud_frac: float,
) -> None:
    if sun.altitude <= -5.0:
        return
    height_t = _clamp((sun.altitude + 2.0) / 14.0)
    core = _lerp((255, 195, 85), (255, 252, 195), height_t)
    halo = _lerp((255, 125, 36), (255, 215, 105), height_t)
    vis = _clamp((sun.altitude + 5.0) / 5.0) * (1.0 - cloud_frac * 0.45)

    cx, cy = round(sun_x), round(sun_y)
    radius = 1 if len(grid) < 8 else 2
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            px, py = cx + dx, cy + dy
            if py > horizon_y:
                continue
            dist = math.hypot(px - sun_x, py - sun_y)
            if dist <= 1.05:
                _blend(grid, px, py, core, vis)
            elif dist <= 2.3:
                _blend(grid, px, py, halo, vis * (1.0 - (dist - 1.0) / 1.5) * 0.65)


def _draw_clouds(
    grid: list[list[Color]],
    sun_alt: float,
    elapsed: float,
    horizon_y: int,
    cloud_frac: float,
    precip: str | None,
) -> None:
    if cloud_frac < 0.15 or horizon_y <= 1:
        return
    width = len(grid[0])
    day_t = _clamp((sun_alt + 6.0) / 16.0)
    sunset_t = _clamp(1.0 - abs(sun_alt) / 9.0)

    if precip == "rain":
        top_c = _lerp((60, 68, 92), (118, 128, 144), day_t)
        base_c = _lerp((44, 52, 76), (82, 92, 108), day_t)
    elif precip == "snow":
        top_c = _lerp((92, 102, 126), (185, 195, 210), day_t)
        base_c = _lerp((70, 80, 106), (140, 152, 170), day_t)
    else:
        top_c = _lerp((72, 80, 100), (228, 234, 244), day_t)
        base_c = _lerp((52, 60, 84), (172, 184, 200), day_t)
        if sunset_t > 0:
            top_c = _lerp(top_c, (248, 168, 132), sunset_t * 0.7)
            base_c = _lerp(base_c, (190, 96, 92), sunset_t * 0.7)

    count = max(1, min(len(_CLOUD_SPECS), round(cloud_frac * len(_CLOUD_SPECS))))
    opacity = _clamp(0.55 + cloud_frac * 0.4)
    for puff_w, speed, x_frac, y_frac in _CLOUD_SPECS[:count]:
        cw = min(puff_w, max(3, width // 3))
        span = width + cw
        left = math.floor((x_frac * span + elapsed * speed) % span) - cw
        top_y = max(0, min(horizon_y - 2, round(y_frac * horizon_y)))
        for dx in range(cw):
            px = left + dx
            # Rounded top row (inset by 1 px on each side) + wider base row.
            if 1 <= dx <= cw - 2:
                _blend(grid, px, top_y, top_c, opacity)
            _blend(grid, px, top_y + 1, base_c, opacity)


def _draw_precipitation(
    grid: list[list[Color]],
    sun_alt: float,
    elapsed: float,
    horizon_y: int,
    precip: str | None,
) -> None:
    if precip is None or horizon_y <= 1:
        return
    width = len(grid[0])
    day_t = _clamp((sun_alt + 6.0) / 16.0)

    top = min(3, max(1, horizon_y // 4))
    span = max(1, horizon_y - top + 2)
    if precip == "rain":
        tip = _lerp((95, 145, 215), (155, 210, 255), day_t)
        tail = _lerp((48, 82, 140), (88, 142, 220), day_t)
        rng = random.Random(101)
        drops = max(4, width // 2)
        for _ in range(drops):
            start_x = rng.randrange(width)
            phase = rng.uniform(0.0, span)
            speed = rng.uniform(10.0, 14.0)
            y = top + int((phase + elapsed * speed) % span)
            x = (start_x - (y - top) // 3) % width
            if top <= y <= horizon_y:
                _blend(grid, x, y, tip, 0.9)
            if top <= y - 1 <= horizon_y:
                _blend(grid, (x + 1) % width, y - 1, tail, 0.55)
    elif precip == "snow":
        flake = _lerp((180, 200, 228), (242, 248, 255), day_t)
        rng = random.Random(202)
        flakes = max(4, width // 2)
        for _ in range(flakes):
            base_x = rng.uniform(0.0, width)
            phase = rng.uniform(0.0, span)
            sway_phase = rng.uniform(0.0, math.tau)
            speed = rng.uniform(2.5, 4.2)
            y = top + int((phase + elapsed * speed) % span)
            x = round(base_x + math.sin(elapsed * 1.6 + sway_phase) * 1.4) % width
            if top <= y <= horizon_y:
                _blend(grid, x, y, flake, 0.92)


def _draw_horizon(
    grid: list[list[Color]],
    sun_alt: float,
    precip: str | None,
) -> None:
    height = len(grid)
    width = len(grid[0])
    day_t = _clamp((sun_alt + 6.0) / 16.0)
    sunset_t = _clamp(1.0 - abs(sun_alt) / 9.0)

    if precip == "snow":
        ground = _lerp((52, 66, 92), (165, 182, 204), day_t)
        ridge = _lerp((70, 86, 114), (205, 220, 238), day_t)
    else:
        ground = _lerp((6, 32, 12), (16, 36, 22), day_t)
        ridge = _lerp((10, 48, 18), (22, 48, 28), day_t)
        if sunset_t > 0:
            ground = _lerp(ground, (56, 16, 44), sunset_t * 0.7)
            ridge = _lerp(ridge, (80, 28, 64), sunset_t * 0.7)

    bottom = height - 1
    for x in range(width):
        _paint(grid, x, bottom, ground)
        if height >= 8:
            # Gentle rolling hills on the row above the bottom edge.
            hill = math.sin(x * 0.28 + 0.6) + 0.5 * math.sin(x * 0.62)
            if hill > 0.35:
                _paint(grid, x, bottom - 1, ridge)


class Sky(Screen):
    """Real-time animated sky for `(lat, lon)` with live weather overlays."""

    animated = True

    def __init__(self, lat: float = 0.0, lon: float = 0.0):
        self.lat = lat
        self.lon = lon

    def is_relevant(self, ctx: Context) -> bool:
        return has_location(self.lat, self.lon)

    def render(self, ctx: Context) -> Image.Image:
        sun = sun_position(ctx.now, self.lat, self.lon)
        moon = moon_position(ctx.now, self.lat, self.lon)
        cloud_frac, precip = _weather_state(ctx.fresh_weather)

        horizon_y = max(1, ctx.height - 2)
        sun_x, sun_y = _body_xy(sun, ctx.width, float(horizon_y))
        grid: list[list[Color]] = [[(0, 0, 0)] * ctx.width for _ in range(ctx.height)]

        _draw_sky_background(grid, sun, sun_x, horizon_y, cloud_frac, precip)
        _draw_stars(grid, sun.altitude, ctx.elapsed, horizon_y, cloud_frac)
        _draw_moon(grid, moon, sun.altitude, horizon_y, cloud_frac)
        _draw_sun(grid, sun, sun_x, sun_y, horizon_y, cloud_frac)
        _draw_clouds(grid, sun.altitude, ctx.elapsed, horizon_y, cloud_frac, precip)
        _draw_precipitation(grid, sun.altitude, ctx.elapsed, horizon_y, precip)
        _draw_horizon(grid, sun.altitude, precip)

        canvas = ctx.canvas()
        canvas.putdata([pixel for row in grid for pixel in row])
        return canvas


_PREVIEW_PRESETS: dict[str, tuple[datetime, dict]] = {
    "sunrise": (
        datetime(2026, 3, 20, 6, 12, tzinfo=UTC),
        {"condition": "clear", "cloud_cover": 0.0},
    ),
    "day": (
        datetime(2026, 3, 20, 12, 7, tzinfo=UTC),
        {"condition": "clear", "cloud_cover": 0.0},
    ),
    "sunset": (
        datetime(2026, 3, 20, 18, 2, tzinfo=UTC),
        {"condition": "clear", "cloud_cover": 0.0},
    ),
    "night": (
        datetime(2026, 4, 2, 0, 0, tzinfo=UTC),
        {"condition": "clear", "cloud_cover": 0.0},
    ),
    "cloud": (
        datetime(2026, 3, 20, 12, 7, tzinfo=UTC),
        {"condition": "cloud", "cloud_cover": 85.0},
    ),
    "rain": (
        datetime(2026, 3, 20, 12, 7, tzinfo=UTC),
        {"condition": "rain", "cloud_cover": 95.0, "rain": 3.5},
    ),
    "snow": (
        datetime(2026, 3, 20, 12, 7, tzinfo=UTC),
        {"condition": "snow", "cloud_cover": 90.0, "snowfall": 1.5},
    ),
}


class SkyPreview:
    """Offline preview of the sky scenes for `matrixd sim --sky`."""

    SCENE_SECONDS = 3.0
    SINGLE_SECONDS = 5.0
    _LAT = 45.0
    _LON = 0.0

    def __init__(self, width: int, height: int, scene: str = "cycle"):
        self.width = width
        self.height = height
        self.scene = scene
        self._screen = Sky(self._LAT, self._LON)
        self.cycle_seconds = (
            len(SKY_SCENES) * self.SCENE_SECONDS
            if scene == "cycle"
            else self.SINGLE_SECONDS
        )

    def draw(self, elapsed: float) -> Image.Image:
        if self.scene == "cycle":
            shifted = elapsed + 1e-6
            index = int(shifted // self.SCENE_SECONDS) % len(SKY_SCENES)
            name = SKY_SCENES[index]
            local_elapsed = shifted % self.SCENE_SECONDS
        else:
            name = self.scene
            local_elapsed = elapsed
        when, weather = _PREVIEW_PRESETS[name]
        ctx = Context(
            self.width,
            self.height,
            when,
            elapsed=local_elapsed,
            weather=weather,
        )
        return self._screen.render(ctx)
