"""The animated sky screen, astronomy, sim preview and config.toml default."""

import itertools
import tomllib
from datetime import UTC, datetime, timedelta, timezone

import pytest
from matrixd import __main__ as cli
from matrixd.__main__ import build_rotation, load_settings, main
from matrixd.protocol import rgb565
from matrixd.providers.weather import WeatherProvider
from matrixd.scheduler import DEFAULT_SCREENS
from matrixd.screens import sky as sky_module
from matrixd.screens.base import Context
from matrixd.screens.sky import (
    SKY_SCENES,
    Sky,
    SkyPreview,
    _body_xy,
    _star_field,
    moon_position,
    sun_position,
)
from PIL import Image

# Generic mid-latitude coordinates (45°N, Prime Meridian) so UTC == local solar time
# and no real person's location is committed.
LAT, LON = 45.0, 0.0

# 2026-03-20 is the vernal equinox: sunrise ~06:07 UTC, solar noon ~12:07 UTC,
# sunset ~18:07 UTC at (45°N, 0°E).
SUNRISE = datetime(2026, 3, 20, 6, 12, tzinfo=UTC)
DAY = datetime(2026, 3, 20, 12, 7, tzinfo=UTC)
SUNSET = datetime(2026, 3, 20, 18, 2, tzinfo=UTC)
# 2026-04-02 is full moon: at midnight UTC the sun is deep below the horizon and
# the full moon is high in the sky.
NIGHT_MOON = datetime(2026, 4, 2, 0, 0, tzinfo=UTC)
# 2026-03-19 is new moon: at midnight UTC both sun and moon are below the horizon.
NIGHT_NEW_MOON = datetime(2026, 3, 19, 0, 0, tzinfo=UTC)

CLEAR = {
    "weather_code": 0,
    "condition": "clear",
    "cloud_cover": 0.0,
    "precipitation": 0.0,
    "rain": 0.0,
    "snowfall": 0.0,
    "is_day": True,
}
CLOUDY = {
    "weather_code": 3,
    "condition": "cloud",
    "cloud_cover": 85.0,
    "precipitation": 0.0,
    "rain": 0.0,
    "snowfall": 0.0,
    "is_day": True,
}
RAINY = {
    "weather_code": 63,
    "condition": "rain",
    "cloud_cover": 95.0,
    "precipitation": 3.5,
    "rain": 3.5,
    "snowfall": 0.0,
    "is_day": True,
}
SNOWY = {
    "weather_code": 73,
    "condition": "snow",
    "cloud_cover": 90.0,
    "precipitation": 1.2,
    "rain": 0.0,
    "snowfall": 1.5,
    "is_day": True,
}


def ctx(now=DAY, weather=None, weather_stale=False, elapsed=0.0, width=32, height=16):
    return Context(
        width=width,
        height=height,
        now=now,
        elapsed=elapsed,
        weather=dict(CLEAR) if weather is None else weather,
        weather_stale=weather_stale,
    )


def avg_rgb(image: Image.Image, box: tuple[int, int, int, int]) -> tuple[float, ...]:
    crop = image.crop(box)
    pixels = list(crop.get_flattened_data())
    return tuple(sum(p[i] for p in pixels) / len(pixels) for i in range(3))


# -- astronomy ----------------------------------------------------------------


def test_sun_position_matches_sunrise_noon_sunset_and_night():
    rise = sun_position(SUNRISE, LAT, LON)
    noon = sun_position(DAY, LAT, LON)
    set_ = sun_position(SUNSET, LAT, LON)
    night = sun_position(NIGHT_MOON, LAT, LON)

    assert -2.0 <= rise.altitude <= 4.0
    assert rise.hour_angle < 0  # rising in the east

    assert 43.0 <= noon.altitude <= 47.0
    assert abs(noon.hour_angle) < 0.05  # near meridian

    assert -2.0 <= set_.altitude <= 4.0
    assert set_.hour_angle > 0  # setting in the west

    assert night.altitude < -35.0


def test_sun_position_respects_timezone_offset():
    utc_pos = sun_position(DAY, LAT, LON)
    shifted = DAY.astimezone(timezone(timedelta(hours=-6)))
    local_pos = sun_position(shifted, LAT, LON)
    assert local_pos.altitude == pytest.approx(utc_pos.altitude, abs=1e-6)
    assert local_pos.hour_angle == pytest.approx(utc_pos.hour_angle, abs=1e-6)


def test_moon_position_tracks_full_and_new_moon():
    full = moon_position(NIGHT_MOON, LAT, LON)
    new = moon_position(NIGHT_NEW_MOON, LAT, LON)
    assert full.altitude > 20.0
    assert full.illumination > 0.9
    assert new.altitude < -20.0
    assert new.illumination < 0.1


# -- relevance and unset location --------------------------------------------


@pytest.mark.parametrize(
    ("lat", "lon", "relevant"),
    [
        (0.0, 0.0, False),
        (45.0, 0.0, True),
        (0.0, -87.6, True),
        (41.88, -87.63, True),
    ],
)
def test_sky_relevance_requires_configured_location(lat, lon, relevant):
    screen = Sky(lat, lon)
    assert screen.is_relevant(ctx()) is relevant
    assert isinstance(screen.priority(ctx()), int)


# -- scenes, weather states, animation and goldens ----------------------------


@pytest.mark.parametrize(
    ("name", "now", "weather", "elapsed"),
    [
        ("sky_day", DAY, CLEAR, 0.0),
        ("sky_sunrise", SUNRISE, CLEAR, 0.0),
        ("sky_sunset", SUNSET, CLEAR, 0.0),
        ("sky_night", NIGHT_MOON, CLEAR, 0.0),
        ("sky_cloud", DAY, CLOUDY, 0.0),
        ("sky_rain", DAY, RAINY, 0.0),
        ("sky_snow", DAY, SNOWY, 0.0),
    ],
)
def test_sky_golden(golden, name, now, weather, elapsed):
    frame = Sky(LAT, LON).render(ctx(now=now, weather=weather, elapsed=elapsed))
    assert frame.size == (32, 16)
    golden(frame, name)


def test_day_sunrise_sunset_and_night_have_distinct_palettes():
    sky = Sky(LAT, LON)
    day = sky.render(ctx(now=DAY, weather=CLEAR))
    sunrise = sky.render(ctx(now=SUNRISE, weather=CLEAR))
    sunset = sky.render(ctx(now=SUNSET, weather=CLEAR))
    night = sky.render(ctx(now=NIGHT_MOON, weather=CLEAR))

    # Clear day sky is predominantly blue.
    dr, dg, db = avg_rgb(day, (0, 0, 32, 13))
    assert db > dr and db > dg

    # Night sky is dark.
    nr, ng, nb = avg_rgb(night, (0, 0, 32, 13))
    assert max(nr, ng, nb) < 90

    # Sunrise horizon glows warm on the left (east); sunset glows warm on the right (west).
    sr_left = avg_rgb(sunrise, (0, 8, 12, 14))
    sr_right = avg_rgb(sunrise, (20, 8, 32, 14))
    assert sr_left[0] > sr_left[2] and sr_left[0] > sr_right[0]

    ss_left = avg_rgb(sunset, (0, 8, 12, 14))
    ss_right = avg_rgb(sunset, (20, 8, 32, 14))
    assert ss_right[0] > ss_right[2] and ss_right[0] > ss_left[0]


def test_night_stars_twinkle_and_moon_appears_only_when_above_horizon():
    sky = Sky(LAT, LON)
    moonlit_0 = sky.render(ctx(now=NIGHT_MOON, weather=CLEAR, elapsed=0.0))
    moonlit_1 = sky.render(ctx(now=NIGHT_MOON, weather=CLEAR, elapsed=1.5))
    moonless = sky.render(ctx(now=NIGHT_NEW_MOON, weather=CLEAR, elapsed=0.0))

    assert moonlit_0.tobytes() != moonlit_1.tobytes()  # twinkling stars
    assert moonlit_0.tobytes() != moonless.tobytes()  # moon visible vs below horizon
    # Moonless night still has stars that twinkle.
    moonless_1 = sky.render(ctx(now=NIGHT_NEW_MOON, weather=CLEAR, elapsed=1.5))
    assert moonless.tobytes() != moonless_1.tobytes()


@pytest.mark.parametrize("weather", [CLOUDY, RAINY, SNOWY])
def test_weather_overlays_change_the_frame_and_animate(weather):
    sky = Sky(LAT, LON)
    clear = sky.render(ctx(now=DAY, weather=CLEAR, elapsed=0.0))
    t0 = sky.render(ctx(now=DAY, weather=weather, elapsed=0.0))
    t1 = sky.render(ctx(now=DAY, weather=weather, elapsed=1.0))

    assert t0.tobytes() != clear.tobytes()
    assert t0.tobytes() != t1.tobytes()


def test_rain_and_snow_look_different():
    sky = Sky(LAT, LON)
    rain = sky.render(ctx(now=DAY, weather=RAINY, elapsed=0.5))
    snow = sky.render(ctx(now=DAY, weather=SNOWY, elapsed=0.5))
    assert rain.tobytes() != snow.tobytes()


@pytest.mark.parametrize("weather", [CLOUDY, RAINY, SNOWY])
def test_stale_or_unavailable_weather_shows_clear_time_based_sky(weather):
    sky = Sky(LAT, LON)
    clear = sky.render(ctx(now=DAY, weather=CLEAR, elapsed=0.5))
    stale = sky.render(ctx(now=DAY, weather=weather, weather_stale=True, elapsed=0.5))
    missing = sky.render(ctx(now=DAY, weather={}, weather_stale=False, elapsed=0.5))

    assert stale.tobytes() == clear.tobytes()
    assert missing.tobytes() == clear.tobytes()


def test_small_panel_and_naive_datetime_and_moon_phases_render_cleanly():
    for now in (
        SUNRISE,
        DAY,
        SUNSET,
        NIGHT_MOON,
        datetime(2026, 3, 25, 20, 0, tzinfo=UTC),  # waxing crescent / quarter
        datetime(2026, 3, 20, 12, 0),  # naive local datetime
    ):
        for weather in (CLEAR, CLOUDY, RAINY, SNOWY):
            frame = Sky(LAT, LON).render(
                ctx(now=now, weather=weather, width=8, height=4)
            )
            assert frame.size == (8, 4)
    # Waxing quarter moon renders cleanly at full 32x16 size too.
    assert Sky(LAT, LON).render(
        ctx(now=datetime(2026, 3, 25, 20, 0, tzinfo=UTC), weather=CLEAR)
    ).size == (32, 16)


def bright_pixels(image: Image.Image) -> int:
    sky = image.crop((0, 0, image.width, image.height - 2))
    return sum(max(pixel) > 100 for pixel in sky.get_flattened_data())


@pytest.mark.parametrize("elapsed", [0.0, 0.7, 1.5, 2.9])
def test_full_cloud_cover_hides_stars_and_dims_the_moon(elapsed):
    sky = Sky(LAT, LON)
    overcast = CLOUDY | {"cloud_cover": 100.0}
    clear = sky.render(ctx(now=NIGHT_MOON, weather=CLEAR, elapsed=elapsed))
    cloudy = sky.render(ctx(now=NIGHT_MOON, weather=overcast, elapsed=elapsed))

    assert bright_pixels(clear) > 10
    assert bright_pixels(cloudy) == 0


# At (70N, 0E) on this date the sun stays up through solar midnight, between
# 00:01:56 and 00:01:57 UTC. At 65N it dips just below the horizon, still drawn.
@pytest.mark.parametrize("lat", [65.0, 70.0])
def test_sun_does_not_jump_across_the_panel_at_solar_midnight(lat):
    before = datetime(2026, 6, 22, 0, 1, 56, tzinfo=UTC)
    after = before + timedelta(seconds=1)
    assert sun_position(before, lat, 0.0).hour_angle > 3.14
    assert sun_position(after, lat, 0.0).hour_angle < -3.14

    def x_at(when):
        return _body_xy(sun_position(when, lat, 0.0), 32, 14.0)[0]

    assert x_at(after) == pytest.approx(x_at(before), abs=0.1)

    # And minute by minute through the two hours either side.
    xs = [x_at(before + timedelta(minutes=m)) for m in range(-120, 121)]
    assert max(abs(b - a) for a, b in itertools.pairwise(xs)) < 0.5


# -- visibility on the real panel --------------------------------------------

# Channel values under this look unlit on the panel.
VISIBLE = 24
# GAMMA in firmware/src/config.h. The host applies no gamma, and brightness only
# scales the LEDs' on-time, so it does not change any ratio between pixels.
GAMMA = 2.2
STILL_TIMES = [0.0, 0.7, 1.5, 2.9]


def on_board(pixel):
    """`pixel` as the firmware sees it: RGB565, expanded by bit replication."""
    packed = rgb565(*pixel)
    r, g, b = packed >> 11, packed >> 5 & 0x3F, packed & 0x1F
    return r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2


def light(pixel):
    """Relative luminance of the LEDs after the firmware's gamma table."""
    r, g, b = (round(255 * (v / 255) ** GAMMA) for v in on_board(pixel))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def assert_visible(frame, label):
    for y in range(frame.height):
        for x in range(frame.width):
            pixel = frame.getpixel((x, y))
            assert max(on_board(pixel)) >= VISIBLE, (label, x, y, pixel)


@pytest.mark.parametrize("scene", SKY_SCENES)
def test_every_preview_scene_is_visible_on_every_row(scene):
    preview = SkyPreview(32, 16, scene)
    for elapsed in STILL_TIMES:
        assert_visible(preview.draw(elapsed), scene)


@pytest.mark.parametrize("weather", [CLEAR, CLOUDY, RAINY, SNOWY])
def test_sky_stays_visible_on_every_row_all_day(weather):
    # Every sun altitude, including the blends between the preview scenes.
    sky = Sky(LAT, LON)
    midnight = DAY.replace(hour=0, minute=0)
    for minutes in range(0, 24 * 60, 5):
        now = midnight + timedelta(minutes=minutes)
        assert_visible(sky.render(ctx(now=now, weather=weather)), now)


def test_night_has_a_deep_blue_top_and_green_ground():
    frame = Sky(LAT, LON).render(ctx(now=NIGHT_NEW_MOON, weather=CLEAR))
    stars = {(x, y) for x, y, *_ in _star_field(32, 14)}

    for x in range(32):
        if (x, 0) not in stars:
            r, g, b = on_board(frame.getpixel((x, 0)))
            assert b >= 2 * VISIBLE and r < VISIBLE and g < VISIBLE
        r, g, b = on_board(frame.getpixel((x, 15)))
        assert g >= VISIBLE and r < VISIBLE and b < VISIBLE


@pytest.mark.parametrize("weather", [CLEAR, CLOUDY, RAINY, SNOWY])
@pytest.mark.parametrize("now", [NIGHT_NEW_MOON, SUNRISE, DAY, SUNSET])
def test_hills_are_distinguishable_from_the_ground(now, weather):
    frame = Sky(LAT, LON).render(ctx(now=now, weather=weather))
    # x = 3 is the crest of a hill and the ground is one colour across.
    assert light(frame.getpixel((3, 14))) >= 1.5 * light(frame.getpixel((3, 15)))


def test_night_hills_stand_out_from_the_sky_behind_them():
    frame = Sky(LAT, LON).render(ctx(now=NIGHT_NEW_MOON, weather=CLEAR))
    row = [on_board(frame.getpixel((x, 14))) for x in range(32)]
    hills = [(r, g, b) for r, g, b in row if g > b]
    gaps = [(r, g, b) for r, g, b in row if b > g]
    assert hills and gaps
    assert len(hills) + len(gaps) == 32


@pytest.mark.parametrize("elapsed", STILL_TIMES)
def test_night_stars_keep_contrast_with_the_sky(elapsed):
    frame = Sky(LAT, LON).render(
        ctx(now=NIGHT_NEW_MOON, weather=CLEAR, elapsed=elapsed)
    )
    stars = {(x, y) for x, y, *_ in _star_field(32, 14)}
    assert stars
    for x, y in stars:
        background = next(i for i in range(32) if (i, y) not in stars)
        assert light(frame.getpixel((x, y))) >= 5 * light(
            frame.getpixel((background, y))
        )


def test_night_moon_keeps_contrast_with_the_sky():
    moon = moon_position(NIGHT_MOON, LAT, LON)
    x, y = (round(v) for v in _body_xy(moon, 32, 14.0))
    lit = Sky(LAT, LON).render(ctx(now=NIGHT_MOON, weather=CLEAR))
    background = (x + 16) % 32
    assert light(lit.getpixel((x, y))) >= 5 * light(lit.getpixel((background, y)))


@pytest.mark.parametrize("weather", [CLOUDY, RAINY, SNOWY])
def test_night_clouds_keep_contrast_with_the_sky(weather, monkeypatch):
    sky = Sky(LAT, LON)
    night = ctx(now=NIGHT_NEW_MOON, weather=weather | {"cloud_cover": 100.0})
    monkeypatch.setattr(sky_module, "_draw_precipitation", lambda *args: None)
    cloudy = sky.render(night)
    monkeypatch.setattr(sky_module, "_draw_clouds", lambda *args: None)
    bare = sky.render(night)

    clouds = [
        (x, y)
        for y in range(16)
        for x in range(32)
        if cloudy.getpixel((x, y)) != bare.getpixel((x, y))
    ]
    assert clouds
    for xy in clouds:
        assert light(cloudy.getpixel(xy)) >= 3 * light(bare.getpixel(xy))


# -- rotation and config integration -----------------------------------------


class FakeProvider:
    def __init__(self, value, stale=False, error=None):
        self.value = value
        self.stale = stale
        self.error = error
        self.fetches = 0

    def fetch(self):
        self.fetches += 1
        if self.error:
            raise self.error
        return self.value


def test_sky_is_in_default_rotation():
    assert "sky" in DEFAULT_SCREENS


def test_rotation_skips_sky_when_location_is_unset(tmp_path):
    cfg = tmp_path / "c.toml"
    cfg.write_text(
        "[panel]\nwidth = 32\nheight = 16\n"
        "[location]\nlat = 0.0\nlon = 0.0\n"
        '[rotation]\nscreens = ["sky", "clock"]\n'
    )
    settings = load_settings(cfg)
    weather = FakeProvider(RAINY)
    rotation = build_rotation(
        settings, 32, 16, {"weather": weather}, lambda elapsed: DAY
    )
    assert "weather" not in rotation.providers
    frame = rotation.render(0.0)
    assert (
        frame.tobytes() != Sky(LAT, LON).render(ctx(now=DAY, weather=RAINY)).tobytes()
    )


def test_rotation_renders_sky_when_location_is_set_and_handles_stale_weather(tmp_path):
    cfg = tmp_path / "c.toml"
    cfg.write_text(
        "[panel]\nwidth = 32\nheight = 16\n"
        f'[location]\nlat = {LAT}\nlon = {LON}\nunits = "imperial"\n'
        '[rotation]\nscreens = ["sky"]\n'
    )
    settings = load_settings(cfg)
    weather = FakeProvider(RAINY)
    rotation = build_rotation(
        settings, 32, 16, {"weather": weather}, lambda elapsed: DAY
    )
    assert "weather" in rotation.providers
    assert (
        rotation.render(0.0).tobytes()
        == Sky(LAT, LON).render(ctx(now=DAY, weather=RAINY)).tobytes()
    )

    weather.stale = True
    assert (
        rotation.render(0.5).tobytes()
        == Sky(LAT, LON).render(ctx(now=DAY, weather=CLEAR, elapsed=0.5)).tobytes()
    )

    weather.error = OSError("network down")
    assert (
        rotation.render(1.0).tobytes()
        == Sky(LAT, LON).render(ctx(now=DAY, weather=CLEAR, elapsed=1.0)).tobytes()
    )


def test_build_rotation_creates_weather_provider_from_config(tmp_path):
    cfg = tmp_path / "c.toml"
    cfg.write_text(
        "[panel]\nwidth = 32\nheight = 16\n"
        f'[location]\nlat = {LAT}\nlon = {LON}\nunits = "metric"\n'
        '[rotation]\nscreens = ["sky"]\n'
    )
    settings = load_settings(cfg)
    rotation = build_rotation(settings, 32, 16, None, lambda elapsed: DAY)
    assert isinstance(rotation.providers["weather"], WeatherProvider)


@pytest.mark.parametrize(
    "location",
    [
        "location = 1",
        "[location]\nlat = 95.0\nlon = 0.0",
        "[location]\nlat = 0.0\nlon = 181.0",
        "[location]\nlat = true\nlon = 0.0",
        '[location]\nlat = "north"\nlon = 0.0',
        '[location]\nlat = 45.0\nlon = 0.0\nunits = "kelvin"',
        "[location]\nlat = 95.0",
    ],
)
def test_bad_location_config_is_rejected(tmp_path, location):
    with pytest.raises(ValueError, match="location"):
        load_settings(write_config(tmp_path, location))


def write_config(tmp_path, tables):
    cfg = tmp_path / "c.toml"
    # `tables` goes first, so that it can hold a top-level key.
    cfg.write_text(f"{tables}\n[panel]\nwidth = 32\nheight = 16\n")
    return cfg


@pytest.mark.parametrize("tables", ["[weather]\nurl = 5", "weather = 1"])
def test_bad_weather_config_is_rejected(tmp_path, tables):
    with pytest.raises(ValueError, match="bad config"):
        load_settings(write_config(tmp_path, tables))


@pytest.mark.parametrize("location", ["lat = 45.0", "lon = -75.0", ""])
def test_one_coordinate_alone_is_not_a_location(tmp_path, location):
    settings = load_settings(write_config(tmp_path, f"[location]\n{location}"))
    assert (settings["lat"], settings["lon"]) == (0.0, 0.0)


@pytest.mark.parametrize(("lat", "lon"), [(45.0, 0.0), (0.0, -75.0)])
def test_explicit_zero_on_one_axis_is_kept(tmp_path, lat, lon):
    cfg = write_config(tmp_path, f"[location]\nlat = {lat}\nlon = {lon}")
    settings = load_settings(cfg)
    assert (settings["lat"], settings["lon"]) == (lat, lon)


# A local config.toml written before [weather] existed still gets the endpoint.
def test_weather_url_defaults_to_the_example_config(tmp_path):
    with cli.DEFAULT_CONFIG.open("rb") as f:
        expected = tomllib.load(f)["weather"]["url"]
    for tables in ("", "[weather]"):
        settings = load_settings(write_config(tmp_path, tables))
        assert settings["weather_url"] == expected


def test_weather_url_in_the_config_reaches_the_provider(tmp_path):
    url = "http://weather.test/forecast"
    settings = load_settings(write_config(tmp_path, f'[weather]\nurl = "{url}"'))
    rotation = build_rotation(
        settings | {"screens": ["sky"], "lat": LAT},
        32,
        16,
        None,
        lambda elapsed: DAY,
    )
    assert settings["weather_url"] == url
    assert rotation.providers["weather"].url.startswith(f"{url}?")


# -- sim --sky preview -------------------------------------------------------


def test_sim_sky_cycle_preview_writes_all_scenes_without_providers(tmp_path, clock):
    out = tmp_path / "frames"
    providers = {"weather": FakeProvider(RAINY)}
    assert (
        main(
            ["sim", "--sky", "--out", str(out), "--scale", "1", "--fps", "2"],
            clock=clock,
            sleep=clock.sleep,
            providers=providers,
        )
        == 0
    )
    assert providers["weather"].fetches == 0
    preview = SkyPreview(32, 16, "cycle")
    frames = sorted(out.glob("frame_*.png"))
    assert len(frames) == int(preview.cycle_seconds * 2)
    # Different scenes in the cycle produce distinct frames.
    distinct = set()
    for path in frames:
        with Image.open(path) as img:
            distinct.add(img.convert("RGB").tobytes())
    assert len(distinct) >= len(SKY_SCENES)


@pytest.mark.parametrize("scene", SKY_SCENES)
def test_sim_sky_single_scene_preview(tmp_path, scene):
    out = tmp_path / f"frames_{scene}"
    assert (
        main(
            [
                "sim",
                "--sky",
                scene,
                "--out",
                str(out),
                "--scale",
                "1",
                "--fps",
                "2",
                "--seconds",
                "1",
            ]
        )
        == 0
    )
    assert len(list(out.glob("frame_*.png"))) == 2


def test_sim_sky_window_preview(fake_tk, clock):
    fake_tk.frames = 2
    assert main(["sim", "--sky", "sunset", "--scale", "2"], clock=clock) == 0
    [root] = fake_tk.roots
    assert root.destroyed
    assert [img.size for img in root.shown] == [(64, 32)] * 2


# -- frame rate ---------------------------------------------------------------


class TimedProvider(FakeProvider):
    """Records when it was polled, which happens once a frame."""

    def __init__(self, clock):
        super().__init__(CLEAR)
        self.clock = clock
        self.times = []

    def fetch(self):
        self.times.append(self.clock())
        return super().fetch()


SKY_THEN_CLOCK = (
    f"[location]\nlat = {LAT}\nlon = {LON}\n"
    '[rotation]\nscreens = ["sky", "clock"]\n'
    "[rotation.durations]\nsky = 1\nclock = 1\n"
)


def frame_gaps(times, start, end):
    """The gaps between the frames `start` to `end` seconds after the first."""
    inside = [t for t in times if start - 1e-6 <= t - times[0] <= end + 1e-6]
    return [b - a for a, b in itertools.pairwise(inside)]


def test_run_sends_a_sky_turn_at_the_animation_rate(tmp_path, run, clock):
    weather = TimedProvider(clock)

    def sleep(duration):
        clock.sleep(duration)
        if weather.times[-1] - weather.times[0] >= 2.5:
            raise KeyboardInterrupt

    assert (
        run(
            "run",
            "--config",
            str(write_config(tmp_path, SKY_THEN_CLOCK)),
            sleep=sleep,
            providers={"weather": weather},
            now=lambda: DAY,
        )
        == 0
    )
    sky = frame_gaps(weather.times, 0.0, 0.9)
    assert sky and sky == pytest.approx([1 / 30] * len(sky))
    other = frame_gaps(weather.times, 1.1, 1.9)  # the clock's turn: 10 FPS again
    assert other and other == pytest.approx([0.1] * len(other))


def test_sim_window_shows_a_sky_turn_at_the_animation_rate(tmp_path, fake_tk, clock):
    weather = TimedProvider(clock)
    fake_tk.frames = 10
    assert (
        main(
            ["sim", "--config", str(write_config(tmp_path, SKY_THEN_CLOCK))],
            clock=clock,
            sleep=clock.sleep,
            providers={"weather": weather},
            now=lambda: DAY,
        )
        == 0
    )
    shown = weather.times[-fake_tk.frames :]  # after the priming reads
    assert shown[-1] - shown[0] == pytest.approx(9 / 30, abs=0.01)


# -- host/config.toml default and fallback -----------------------------------


def test_default_config_prefers_local_config_toml_and_falls_back(tmp_path, monkeypatch):
    local = tmp_path / "config.toml"
    example = tmp_path / "config.example.toml"
    example.write_text("[panel]\nwidth = 32\nheight = 16\n")
    monkeypatch.setattr(cli, "LOCAL_CONFIG", local)
    monkeypatch.setattr(cli, "DEFAULT_CONFIG", example)

    # Absent local config.toml -> falls back to config.example.toml.
    assert cli.default_config() == example

    # Present local config.toml -> used automatically when --config is not given.
    local.write_text("[panel]\nwidth = 16\nheight = 8\n")
    assert cli.default_config() == local

    out = tmp_path / "local_frames"
    assert (
        main(
            [
                "sim",
                "--sky",
                "day",
                "--out",
                str(out),
                "--scale",
                "1",
                "--seconds",
                "0.1",
            ]
        )
        == 0
    )
    [path] = out.iterdir()
    with Image.open(path) as img:
        assert img.size == (16, 8)

    # Explicit --config overrides local config.toml.
    out_explicit = tmp_path / "explicit_frames"
    assert (
        main(
            [
                "sim",
                "--sky",
                "day",
                "--config",
                str(example),
                "--out",
                str(out_explicit),
                "--scale",
                "1",
                "--seconds",
                "0.1",
            ]
        )
        == 0
    )
    [path] = out_explicit.iterdir()
    with Image.open(path) as img:
        assert img.size == (32, 16)
