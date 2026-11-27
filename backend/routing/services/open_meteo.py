"""Open-Meteo hourly forecast client.

Docs: https://open-meteo.com/en/docs
- Multiple locations: comma-separated latitude/longitude; the response is
  then a JSON list. No documented maximum, so requests are batched.
- Default units are km/h (wind), mm (rain, showers), cm (snowfall). We keep
  the defaults and convert in code, because the docs do not state whether
  precipitation_unit=inch also changes snowfall. hourly_units is checked.
- wind_speed_10m is instantaneous; rain, showers and snowfall are sums over
  the preceding hour.
- Errors: HTTP 400 with {"error": true, "reason": ...}.
- Up to 16 forecast days.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import requests

from routing.risk import WeatherConditions
from routing.risk.numbers import to_non_negative_decimal

from .errors import ForecastUnavailableError, InvalidResponseError
from .geo import Coordinate
from .http import DEFAULT_TIMEOUT_S, get_json

SERVICE = 'Open-Meteo'
FORECAST_URL = 'https://api.open-meteo.com/v1/forecast'
FORECAST_DAYS_MAX = 16
MAX_LOCATIONS_PER_REQUEST = 50
COORDINATE_DECIMALS = 5  # ~1 m; Open-Meteo grid cells are km-sized.
# Open-Meteo answers with the coordinate of the model grid point it used. If that
# is further than this from the requested point, the response is treated as
# mis-ordered (multi-location responses are matched to requests by position).
LOCATION_ORDER_TOLERANCE_DEG = 1.0

HOURLY_VARIABLES = ('wind_speed_10m', 'rain', 'showers', 'snowfall')
EXPECTED_UNITS = {'wind_speed_10m': 'km/h', 'rain': 'mm', 'showers': 'mm', 'snowfall': 'cm'}

KM_PER_MILE = Decimal('1.609344')
MM_PER_INCH = Decimal('25.4')
CM_PER_INCH = Decimal('2.54')


def kmh_to_mph(value) -> Decimal:
    return to_non_negative_decimal(value, 'wind speed') / KM_PER_MILE


def mm_to_inches(value) -> Decimal:
    return to_non_negative_decimal(value, 'precipitation') / MM_PER_INCH


def cm_to_inches(value) -> Decimal:
    return to_non_negative_decimal(value, 'snowfall') / CM_PER_INCH


def forecast_hour_for(eta: datetime) -> datetime:
    """The hourly forecast step used for an arrival time (#18).

    Ceiling to the next full UTC hour; an ETA exactly on the hour uses that
    hour (10:20 -> 11:00, 11:00 -> 11:00). Valid times at hour H:
    - wind_speed_10m is the instantaneous value at H;
    - rain and showers are accumulated over the preceding hour (H-1h, H],
      which contains the ETA.
    """
    if eta.tzinfo is None:
        raise ValueError('eta must be timezone-aware')
    eta = eta.astimezone(UTC)
    floor = eta.replace(minute=0, second=0, microsecond=0)
    return floor if floor == eta else floor + timedelta(hours=1)


def last_forecast_hour(now: datetime) -> datetime:
    """Last hour covered by forecast_days=16, counted from 00:00 UTC today."""
    today = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return today + timedelta(days=FORECAST_DAYS_MAX) - timedelta(hours=1)


@dataclass(frozen=True)
class HourValues:
    """One forecast hour in official units. None = no forecast value (never filled in)."""

    wind_mph: Decimal | None
    rain_in_hr: Decimal | None
    snow_in_hr: Decimal | None


@dataclass(frozen=True)
class HourlyForecast:
    coordinate: Coordinate  # the coordinate we requested
    times: dict[int, int]  # unix seconds -> array index
    hourly: dict[str, list]
    # The coordinate Open-Meteo reports for the model grid point it used, if given.
    model_coordinate: Coordinate | None = None

    def values_at(self, hour: datetime) -> HourValues:
        """Each variable independently; a missing value stays None (#37).

        Same conversions as conditions_at. Rain needs both rain and showers
        (#19); if either is null, rain is None rather than a partial sum.
        """
        index = self.times.get(int(hour.timestamp()))
        if index is None:
            return HourValues(None, None, None)
        raw = {name: self.hourly[name][index] for name in HOURLY_VARIABLES}
        try:
            wind = None if raw['wind_speed_10m'] is None else kmh_to_mph(raw['wind_speed_10m'])
            if raw['rain'] is None or raw['showers'] is None:
                rain = None
            else:
                rain = mm_to_inches(
                    to_non_negative_decimal(raw['rain'], 'rain')
                    + to_non_negative_decimal(raw['showers'], 'showers')
                )
            snow = None if raw['snowfall'] is None else cm_to_inches(raw['snowfall'])
        except ValueError as exc:
            raise InvalidResponseError(SERVICE, f'invalid forecast value: {exc}') from None
        return HourValues(wind, rain, snow)

    def conditions_at(self, hour: datetime) -> WeatherConditions:
        """Weather at a forecast hour in official units (mph, in/hr).

        Rain is rain + showers (#19): large-scale plus convective liquid
        precipitation, summed in mm, then converted once to in/hr. Each is
        counted exactly once; `precipitation` (which also includes snow) is
        never requested. Raises ForecastUnavailableError if the
        hour is missing or any value is null; never substitutes other data.
        """
        index = self.times.get(int(hour.timestamp()))
        if index is None:
            raise ForecastUnavailableError(
                SERVICE, f'no forecast for {hour.isoformat()} at {self.coordinate}'
            )
        values = {name: self.hourly[name][index] for name in HOURLY_VARIABLES}
        missing = [name for name, value in values.items() if value is None]
        if missing:
            raise ForecastUnavailableError(
                SERVICE,
                f'forecast missing {", ".join(missing)} for {hour.isoformat()} at {self.coordinate}',
            )
        try:
            liquid_mm = (
                to_non_negative_decimal(values['rain'], 'rain')
                + to_non_negative_decimal(values['showers'], 'showers')
            )
            return WeatherConditions(
                wind_mph=kmh_to_mph(values['wind_speed_10m']),
                rain_in_hr=mm_to_inches(liquid_mm),
                snow_in_hr=cm_to_inches(values['snowfall']),
            )
        except ValueError as exc:
            raise InvalidResponseError(SERVICE, f'invalid forecast value: {exc}') from None


def _parse_location(raw, coordinate: Coordinate) -> HourlyForecast:
    if not isinstance(raw, dict):
        raise InvalidResponseError(SERVICE, 'location entry is not an object')
    units = raw.get('hourly_units')
    hourly = raw.get('hourly')
    if not isinstance(units, dict) or not isinstance(hourly, dict):
        raise InvalidResponseError(SERVICE, 'hourly data is missing')
    for name, unit in EXPECTED_UNITS.items():
        if units.get(name) != unit:
            raise InvalidResponseError(
                SERVICE, f'unexpected unit for {name}: {units.get(name)!r}, expected {unit!r}'
            )
    times = hourly.get('time')
    if not isinstance(times, list) or not all(
        isinstance(t, int) and not isinstance(t, bool) for t in times
    ):
        raise InvalidResponseError(SERVICE, 'hourly time must be a list of unix timestamps')
    for name in HOURLY_VARIABLES:
        series = hourly.get(name)
        if not isinstance(series, list) or len(series) != len(times):
            raise InvalidResponseError(SERVICE, f'hourly {name} does not match the time array')
    return HourlyForecast(
        coordinate=coordinate,
        times={t: i for i, t in enumerate(times)},
        hourly={name: hourly[name] for name in HOURLY_VARIABLES},
        model_coordinate=_model_coordinate(raw, coordinate),
    )


def _check_location_association(entries, forecasts, points) -> None:
    """Make sure each response entry belongs to the cell at the same position (#44).

    The docs say a multi-location request returns "a list of structures" but do
    not guarantee its order. Live responses carry a `location_id` (the request
    index; omitted for index 0), which is only documented for CSV/XLSX.

    1. If any entry has `location_id`, every entry's id must equal its position
       (missing or 0 allowed only at position 0). Any permutation is rejected.
    2. Otherwise each returned grid coordinate must be strictly nearer to its own
       requested point than to every other point in the batch, so swapped nearby
       locations are rejected. Without ids or coordinates the entries cannot be
       matched and the response is rejected.
    Rejection may be over-strict (e.g. a coarse model grid point nearer to a
    neighbouring cell when no ids are given); it never mis-assigns values.
    """
    ids = [raw.get('location_id') for raw in entries]
    if any(i is not None for i in ids):
        for position, location_id in enumerate(ids):
            allowed = (None, 0) if position == 0 else (position,)
            if isinstance(location_id, bool) or location_id not in allowed:
                raise InvalidResponseError(SERVICE, 'response locations do not match the requested order')
        return

    models = [f.model_coordinate for f in forecasts]
    if any(m is None for m in models):
        raise InvalidResponseError(
            SERVICE, 'multi-location response has neither location ids nor coordinates to match'
        )

    def dist_sq(a, b):
        return (a.lat - b.lat) ** 2 + (a.lon - b.lon) ** 2

    for i, model in enumerate(models):
        own = dist_sq(model, points[i])
        if any(dist_sq(model, other) < own for j, other in enumerate(points) if j != i):
            raise InvalidResponseError(SERVICE, 'response locations do not match the requested order')


def _model_coordinate(raw, requested: Coordinate) -> Coordinate | None:
    lat, lon = raw.get('latitude'), raw.get('longitude')
    if lat is None and lon is None:
        return None
    try:
        model = Coordinate(lat=lat, lon=lon)
    except ValueError:
        raise InvalidResponseError(SERVICE, 'location has an invalid coordinate') from None
    if (abs(model.lat - requested.lat) > LOCATION_ORDER_TOLERANCE_DEG
            or abs(model.lon - requested.lon) > LOCATION_ORDER_TOLERANCE_DEG):
        raise InvalidResponseError(
            SERVICE, 'response locations do not match the requested order'
        )
    return model


class OpenMeteoClient:
    def __init__(self, session=None, timeout_s: float = DEFAULT_TIMEOUT_S,
                 batch_size: int = MAX_LOCATIONS_PER_REQUEST,
                 forecast_url: str = FORECAST_URL, headers: dict | None = None):
        # forecast_url/headers: the optional Cloudflare Worker proxy
        # (cloudflare-worker/), which takes the same parameters and returns
        # Open-Meteo's response unchanged. Defaults: direct access.
        self._session = session or requests.Session()
        self._timeout_s = timeout_s
        self._batch_size = batch_size
        self._forecast_url = forecast_url
        self._headers = headers

    def fetch_hourly(self, points: list[Coordinate], start_hour: datetime,
                     end_hour: datetime) -> list[HourlyForecast]:
        """Hourly forecasts for each point (same order) between two UTC hours, inclusive."""
        if start_hour > end_hour:
            raise ValueError('start_hour must not be after end_hour')
        results = []
        for i in range(0, len(points), self._batch_size):
            results.extend(self._fetch_batch(points[i:i + self._batch_size], start_hour, end_hour))
        return results

    def _fetch_batch(self, points, start_hour, end_hour):
        fmt = '%Y-%m-%dT%H:%M'
        params = {
            'latitude': ','.join(f'{p.lat:.{COORDINATE_DECIMALS}f}' for p in points),
            'longitude': ','.join(f'{p.lon:.{COORDINATE_DECIMALS}f}' for p in points),
            'hourly': ','.join(HOURLY_VARIABLES),
            'timezone': 'GMT',
            'timeformat': 'unixtime',
            'start_hour': start_hour.astimezone(UTC).strftime(fmt),
            'end_hour': end_hour.astimezone(UTC).strftime(fmt),
        }
        body = get_json(self._session, self._forecast_url, params, self._timeout_s, SERVICE,
                        headers=self._headers)
        if isinstance(body, dict) and body.get('error'):
            raise InvalidResponseError(SERVICE, 'error object returned with success status')
        entries = [body] if isinstance(body, dict) else body
        if not isinstance(entries, list) or len(entries) != len(points):
            raise InvalidResponseError(
                SERVICE, f'expected {len(points)} locations in response'
            )
        forecasts = [_parse_location(raw, point) for raw, point in zip(entries, points)]
        if len(points) > 1:
            _check_location_association(entries, forecasts, points)
        return forecasts
