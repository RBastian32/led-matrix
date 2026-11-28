"""The Open-Meteo weather provider (SPEC §5.4). No network."""

import io
import itertools
import json
import urllib.parse
from pathlib import Path

import pytest
from matrixd.providers.base import MAX_TIMEOUT_S
from matrixd.providers.weather import (
    POLL_INTERVAL_S,
    RETRY_INTERVAL_S,
    WeatherProvider,
    forecast_url,
    has_location,
    wmo_condition,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
URL = "https://weather.test/v1/forecast"


def weather_fixture() -> dict:
    return json.loads((FIXTURES / "weather.json").read_text())


def inline(job):
    job()


class FakeHttp:
    def __init__(self, data):
        self.data = data
        self.error = None
        self.requests = []

    def __call__(self, url, timeout):
        self.requests.append((url, timeout))
        if self.error:
            raise self.error
        body = (
            self.data
            if isinstance(self.data, bytes)
            else json.dumps(self.data).encode()
        )
        return io.BytesIO(body)


def make_provider(clock, lat=45.0, lon=0.0, units="imperial", data=None, submit=inline):
    fake = FakeHttp(weather_fixture() if data is None else data)
    provider = WeatherProvider(
        URL, lat, lon, units, urlopen=fake, clock=clock, submit=submit
    )
    return provider, fake


def test_weather_success_parses_current_daily_and_12h_precip(clock):
    provider, fake = make_provider(clock)
    assert provider.stale
    assert provider.poll_interval == POLL_INTERVAL_S == 15 * 60
    assert provider.retry_interval == RETRY_INTERVAL_S == 30.0
    assert provider.timeout <= MAX_TIMEOUT_S

    value = provider.fetch()
    assert not provider.stale
    assert value == {
        "temp": 54.6,
        "high": 61.2,
        "low": 41.8,
        "weather_code": 2,
        "condition": "cloud",
        "cloud_cover": 45.0,
        "precipitation": 0.0,
        "rain": 0.0,
        "snowfall": 0.0,
        "is_day": True,
        "precip_prob_12h": [15, 20, 35, 50, 60, 45, 30, 20, 10, 5, 0, 0],
        "units": "imperial",
    }
    assert len(fake.requests) == 1
    url, timeout = fake.requests[0]
    assert timeout == provider.timeout
    assert url.startswith(f"{URL}?")
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert params["latitude"] == ["45.0"]
    assert params["longitude"] == ["0.0"]
    assert params["temperature_unit"] == ["fahrenheit"]
    assert params["timezone"] == ["auto"]


def test_metric_units_request_celsius(clock):
    provider, fake = make_provider(clock, units="metric")
    value = provider.fetch()
    assert value["units"] == "metric"
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(fake.requests[0][0]).query)
    assert params["temperature_unit"] == ["celsius"]


def test_every_key_is_present_and_falsy_before_first_read(clock):
    empty = make_provider(clock, submit=lambda job: None)[0].fetch()
    full = make_provider(clock)[0].fetch()
    assert empty.keys() == full.keys()
    assert not any(empty.values())


def test_unset_location_makes_no_http_request(clock):
    provider, fake = make_provider(clock, lat=0.0, lon=0.0)
    value = provider.fetch()
    assert fake.requests == []
    assert value == provider.empty()


@pytest.mark.parametrize(
    ("lat", "lon", "expected"),
    [
        (0.0, 0.0, False),
        (0, 0, False),
        (45.0, 0.0, True),
        (0.0, -75.0, True),
        (41.88, -87.63, True),
        (-33.87, 151.21, True),
        (91.0, 0.0, False),
        (0.0, -181.0, False),
        (float("nan"), 10.0, False),
        (True, 10.0, False),
    ],
)
def test_has_location(lat, lon, expected):
    assert has_location(lat, lon) is expected


def test_failure_marks_stale_keeps_cache_and_backs_off(clock):
    jobs = []

    def submit(job):
        jobs.append(clock.now)
        job()

    provider, fake = make_provider(clock, submit=submit)
    good = provider.fetch()
    assert not provider.stale

    fake.error = OSError("offline")
    clock.now += provider.poll_interval
    assert provider.fetch() == good
    assert provider.stale

    for _ in range(2500):
        clock.now += 1
        provider.fetch()
    gaps = [b - a for a, b in itertools.pairwise(jobs[1:])]
    assert gaps[:5] == [60, 120, 240, 480, 900]

    fake.error = None
    clock.now += provider.poll_interval
    assert provider.fetch() == good
    assert not provider.stale


def test_waits_15_minutes_between_successful_reads(clock):
    provider, fake = make_provider(clock)
    provider.fetch()
    assert len(fake.requests) == 1
    clock.now += POLL_INTERVAL_S - 1
    provider.fetch()
    assert len(fake.requests) == 1
    clock.now += 1
    provider.fetch()
    assert len(fake.requests) == 2


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b"{}",
        b'{"current": []}',
        b'{"current": null}',
        b'{"current": {}}',
        b'{"current": {"time": "2026-03-20T12:15", "is_day": 1}}',
        (
            b'{"current": {"temperature_2m": "warm", "weather_code": true,'
            b' "cloud_cover": 150, "precipitation": -2.0, "rain": null}}'
        ),
    ],
)
def test_bad_reply_marks_stale(clock, body):
    provider, _ = make_provider(clock, data=body)
    provider.fetch()
    assert provider.stale


def test_reply_without_measurements_keeps_cache_and_retries_soon(clock):
    provider, fake = make_provider(clock)
    good = provider.fetch()

    fake.data = {"current": {}}
    clock.now += POLL_INTERVAL_S
    assert provider.fetch() == good
    assert provider.stale
    assert len(fake.requests) == 2

    # The retry comes after the backoff, not after another 15 minutes.
    fake.data = weather_fixture()
    clock.now += 2 * RETRY_INTERVAL_S
    provider.fetch()
    assert len(fake.requests) == 3
    assert not provider.stale


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (0, "clear"),
        (1, "clear"),
        (2, "cloud"),
        (3, "cloud"),
        (45, "cloud"),
        (48, "cloud"),
        (51, "rain"),
        (55, "rain"),
        (61, "rain"),
        (65, "rain"),
        (66, "rain"),
        (71, "snow"),
        (75, "snow"),
        (77, "snow"),
        (80, "rain"),
        (82, "rain"),
        (85, "snow"),
        (86, "snow"),
        (95, "rain"),
        (99, "rain"),
        (None, None),
        (120, None),
    ],
)
def test_wmo_condition_mapping(code, expected):
    assert wmo_condition(code) == expected


def test_missing_and_malformed_fields_become_none(clock):
    data = {
        "current": {
            "time": "2026-03-20T12:15",
            # One good measurement, so that the reply is usable.
            "temperature_2m": 50,
            "weather_code": True,
            "cloud_cover": 150,
            "precipitation": -2.0,
            "rain": float("nan"),
            "snowfall": None,
            "is_day": 5,
        },
        "hourly": {
            "time": [f"2026-03-20T{hour}:00" for hour in range(13, 17)],
            "precipitation_probability": [10, "bad", 200, True],
        },
        "daily": {"temperature_2m_max": [], "temperature_2m_min": ["cold"]},
    }
    provider, _ = make_provider(clock, data=data)
    value = provider.fetch()
    assert not provider.stale
    assert value["temp"] == 50.0
    assert value["high"] is None
    assert value["low"] is None
    assert value["weather_code"] is None
    assert value["condition"] is None
    assert value["cloud_cover"] is None
    assert value["precipitation"] is None
    assert value["rain"] is None
    assert value["snowfall"] is None
    assert value["is_day"] is None
    assert value["precip_prob_12h"] == [10, None, None, None]


def test_condition_fallback_when_weather_code_missing(clock):
    for current, expected in [
        ({"snowfall": 0.4}, "snow"),
        ({"rain": 1.2}, "rain"),
        ({"precipitation": 0.5}, "rain"),
        ({"cloud_cover": 80}, "cloud"),
        ({"cloud_cover": 10}, "clear"),
    ]:
        provider, _ = make_provider(clock, data={"current": current})
        assert provider.fetch()["condition"] == expected


def test_forecast_url_builds_on_the_configured_endpoint():
    url = forecast_url(URL, 41.88, -87.63, "imperial")
    assert url.startswith(f"{URL}?")
    assert "41.88" in url and "-87.63" in url


# The value stamped 12:00 covers 11:00-12:00, so it has elapsed by 12:00.
@pytest.mark.parametrize("now", ["12:00", "12:15", "12:45"])
def test_precip_forecast_starts_at_the_next_hour(clock, now):
    data = weather_fixture()
    data["current"]["time"] = f"2026-03-20T{now}"
    provider, _ = make_provider(clock, data=data)
    assert provider.fetch()["precip_prob_12h"][:2] == [15, 20]


def hourly(*stamps):
    return {"time": list(stamps), "precipitation_probability": [40] * len(stamps)}


@pytest.mark.parametrize(
    ("current_time", "series"),
    [
        (None, hourly("2026-03-20T13:00")),
        ("soon", hourly("2026-03-20T13:00")),
        ("2026-03-20T12:15", {"precipitation_probability": [40]}),
        ("2026-03-20T12:15", {"time": "bad", "precipitation_probability": [40]}),
        ("2026-03-20T12:15", hourly("bad", None)),
        ("2026-03-20T12:15", hourly("2026-03-20T11:00", "2026-03-20T12:00")),
        ("2026-03-20T12:15", hourly("2026-03-20T14:00")),  # the next hour is gone
        ("2026-03-20T12:15", hourly("2026-03-20T13:00+00:00")),
    ],
)
def test_unaligned_precip_forecast_is_not_reported(clock, current_time, series):
    data = {"current": {"time": current_time, "temperature_2m": 50}, "hourly": series}
    provider, _ = make_provider(clock, data=data)
    assert provider.fetch()["precip_prob_12h"] == []
    assert not provider.stale


@pytest.mark.parametrize(
    "endpoint",
    [f"{URL}?models=best_match", f"{URL}?models=best_match&latitude=1&"],
)
def test_forecast_url_merges_with_a_query_in_the_endpoint(endpoint):
    url = forecast_url(endpoint, 41.88, -87.63)
    assert url.startswith(f"{URL}?")
    assert url.count("?") == 1
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert params["models"] == ["best_match"]
    assert params["latitude"] == ["41.88"]  # ours replaces the endpoint's
    assert params["longitude"] == ["-87.63"]


@pytest.mark.parametrize(
    ("times", "probs", "expected"),
    [
        # 14:00 is missing, so 15:00 stays in its own slot.
        (["13:00", "15:00"], [10, 30], [10, None, 30]),
        (["15:00", "13:00"], [30, 10], [10, None, 30]),
        # A stamp with no value, and a value with no stamp.
        (["13:00", "14:00", "15:00"], [10, 20], [10, 20]),
        (["13:00", "14:00"], [10, 20, 30], [10, 20]),
        (["13:00", "bad", "15:00"], [10, 20, 30], [10, None, 30]),
        # A long gap, and a stamp off the hourly grid, which has no slot.
        (["13:00", "23:00", "23:30"], [10, 20, 30], [10, *[None] * 9, 20]),
    ],
)
def test_precip_forecast_is_aligned_by_timestamp(clock, times, probs, expected):
    data = {
        "current": {"time": "2026-03-20T12:15", "temperature_2m": 50},
        "hourly": {
            "time": [
                stamp if stamp == "bad" else f"2026-03-20T{stamp}" for stamp in times
            ],
            "precipitation_probability": probs,
        },
    }
    provider, _ = make_provider(clock, data=data)
    assert provider.fetch()["precip_prob_12h"] == expected
