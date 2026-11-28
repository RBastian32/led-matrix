"""Current weather and 12-hour forecast from Open-Meteo (SPEC §5.4).

No API key is needed. Every field is parsed defensively: missing or malformed
fields become None, and an unusable reply marks the provider stale while
keeping the last good reading.
"""

import json
import math
import urllib.parse
from datetime import datetime, timedelta

from matrixd.providers.base import Provider
from matrixd.providers.web import get

POLL_INTERVAL_S = 15 * 60
RETRY_INTERVAL_S = 30.0
VALID_UNITS = ("imperial", "metric")

_CURRENT_FIELDS = (
    "temperature_2m,weather_code,cloud_cover,precipitation,rain,snowfall,is_day"
)
_SNOW_CODES = frozenset({71, 73, 75, 77, 85, 86})
_RAIN_CODES = frozenset(
    {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}
)
_CLOUD_CODES = frozenset({2, 3, 45, 48})
_CLEAR_CODES = frozenset({0, 1})


def has_location(lat, lon) -> bool:
    """True when lat/lon are valid coordinates and not the unset 0.0/0.0 default."""
    if type(lat) not in (int, float) or type(lon) not in (int, float):
        return False
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return False
    return not (lat == 0.0 and lon == 0.0)


def forecast_url(url: str, lat: float, lon: float, units: str = "imperial") -> str:
    """The forecast request to the endpoint `url` for `(lat, lon)` and `units`.

    A query already in `url` is kept, except for the parameters set here.
    """
    temp_unit = "fahrenheit" if units == "imperial" else "celsius"
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": _CURRENT_FIELDS,
        "hourly": "precipitation_probability",
        "daily": "temperature_2m_max,temperature_2m_min",
        "forecast_days": 2,
        "timezone": "auto",
        "temperature_unit": temp_unit,
    }
    base, _, query = url.partition("?")
    kept = [
        (key, value)
        for key, value in urllib.parse.parse_qsl(query, keep_blank_values=True)
        if key not in params
    ]
    return f"{base}?{urllib.parse.urlencode([*kept, *params.items()])}"


def wmo_condition(code: int | None) -> str | None:
    """Map a WMO weather interpretation code to clear, cloud, rain or snow."""
    if type(code) is not int:
        return None
    if code in _SNOW_CODES:
        return "snow"
    if code in _RAIN_CODES:
        return "rain"
    if code in _CLOUD_CODES:
        return "cloud"
    if code in _CLEAR_CODES:
        return "clear"
    return None


def _float(value, low: float | None = None, high: float | None = None) -> float | None:
    if type(value) not in (int, float) or not math.isfinite(value):
        return None
    number = float(value)
    if (low is not None and number < low) or (high is not None and number > high):
        return None
    return number


def _int(value, low: int | None = None, high: int | None = None) -> int | None:
    if type(value) is not int:
        return None
    if (low is not None and value < low) or (high is not None and value > high):
        return None
    return value


def _is_day(value) -> bool | None:
    if type(value) is bool:
        return value
    if type(value) is int and value in (0, 1):
        return bool(value)
    return None


def _first_float(values) -> float | None:
    if isinstance(values, list) and values:
        return _float(values[0])
    return None


def _local_time(value) -> datetime | None:
    """An Open-Meteo local timestamp, which has no offset."""
    try:
        when = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo is None else None


def _precip_prob_12h(hourly, current_time) -> list[int | None]:
    """The 12 hours from now, or nothing if the series cannot be aligned.

    Each value covers the hour before its timestamp, so the first one still to
    come is stamped after `current_time`, by an hour at most. The others are
    placed by their timestamps; an hour without a value is None.
    """
    now = _local_time(current_time)
    if now is None or not isinstance(hourly, dict):
        return []
    probs = hourly.get("precipitation_probability")
    times = hourly.get("time")
    if not isinstance(probs, list) or not isinstance(times, list):
        return []
    upcoming = {
        when: _int(value, 0, 100)
        for stamp, value in zip(times, probs)
        if (when := _local_time(stamp)) is not None and when > now
    }
    hour = timedelta(hours=1)
    first = min(upcoming, default=None)
    if first is None or first - now > hour:
        return []
    count = min(12, (max(upcoming) - first) // hour + 1)
    return [upcoming.get(first + index * hour) for index in range(count)]


def _derive_condition(
    code: int | None,
    cloud_cover: float | None,
    precipitation: float | None,
    rain: float | None,
    snowfall: float | None,
) -> str | None:
    if (condition := wmo_condition(code)) is not None:
        return condition
    if snowfall is not None and snowfall > 0:
        return "snow"
    if (rain is not None and rain > 0) or (
        precipitation is not None and precipitation > 0
    ):
        return "rain"
    if cloud_cover is not None:
        return "cloud" if cloud_cover >= 50.0 else "clear"
    return None


class WeatherProvider(Provider):
    """fetch() -> current weather, today's high/low and 12h precip probabilities."""

    poll_interval = POLL_INTERVAL_S
    retry_interval = RETRY_INTERVAL_S

    def __init__(
        self,
        url: str,
        lat: float,
        lon: float,
        units: str = "imperial",
        *,
        urlopen=get,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self._lat = lat
        self._lon = lon
        self._units = units if units in VALID_UNITS else "imperial"
        self.url = forecast_url(url, lat, lon, self._units)
        self._urlopen = urlopen

    def empty(self) -> dict:
        return {
            "temp": None,
            "high": None,
            "low": None,
            "weather_code": None,
            "condition": None,
            "cloud_cover": None,
            "precipitation": None,
            "rain": None,
            "snowfall": None,
            "is_day": None,
            "precip_prob_12h": [],
            "units": None,
        }

    def read(self) -> dict:
        if not has_location(self._lat, self._lon):
            return self.empty()
        with self._urlopen(self.url, timeout=self.timeout) as reply:
            data = json.load(reply)
        if not isinstance(data, dict) or not isinstance(data.get("current"), dict):
            raise TypeError("no current object in weather reply")
        current = data["current"]
        daily = data.get("daily") if isinstance(data.get("daily"), dict) else {}

        code = _int(current.get("weather_code"), 0, 99)
        cloud_cover = _float(current.get("cloud_cover"), 0.0, 100.0)
        precipitation = _float(current.get("precipitation"), 0.0)
        rain = _float(current.get("rain"), 0.0)
        snowfall = _float(current.get("snowfall"), 0.0)
        temp = _float(current.get("temperature_2m"))
        measurements = (temp, code, cloud_cover, precipitation, rain, snowfall)
        if all(value is None for value in measurements):
            raise ValueError("no measurements in weather reply")
        return {
            "temp": temp,
            "high": _first_float(daily.get("temperature_2m_max")),
            "low": _first_float(daily.get("temperature_2m_min")),
            "weather_code": code,
            "condition": _derive_condition(
                code, cloud_cover, precipitation, rain, snowfall
            ),
            "cloud_cover": cloud_cover,
            "precipitation": precipitation,
            "rain": rain,
            "snowfall": snowfall,
            "is_day": _is_day(current.get("is_day")),
            "precip_prob_12h": _precip_prob_12h(
                data.get("hourly"), current.get("time")
            ),
            "units": self._units,
        }
