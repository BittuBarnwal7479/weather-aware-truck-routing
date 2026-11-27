"""Test doubles for HTTP. Tests never reach live APIs."""

from unittest import TestCase, mock

import requests


class FakeResponse:
    def __init__(self, status_code=200, body=None, headers=None, raw_text=None):
        self.status_code = status_code
        self._body = body
        self._raw_text = raw_text
        self.headers = headers or {}

    def json(self):
        if self._raw_text is not None:
            raise ValueError('not JSON')
        return self._body


class FakeSession:
    """Returns queued responses (or raises queued exceptions) and records calls."""

    def __init__(self, *responses):
        self._responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None, headers=None):
        self.calls.append({'url': url, 'params': dict(params or {}), 'timeout': timeout,
                           'headers': headers})
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class NoNetworkMixin:
    """Fails the test if any code tries to make a real HTTP request."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(
            requests.Session, 'request',
            side_effect=AssertionError('live HTTP request attempted in a test'),
        )
        patcher.start()
        self.addCleanup(patcher.stop)


class NoNetworkTestCase(NoNetworkMixin, TestCase):
    pass


def mapbox_route(coordinates, seg_distances, seg_durations, distance=None, duration=None):
    """A route object shaped like the Mapbox Directions response."""
    return {
        'distance': sum(seg_distances) if distance is None else distance,
        'duration': sum(seg_durations) if duration is None else duration,
        'geometry': {'type': 'LineString', 'coordinates': [list(c) for c in coordinates]},
        'legs': [{'annotation': {'distance': list(seg_distances), 'duration': list(seg_durations)}}],
    }


def open_meteo_location(times, wind_kmh, rain_mm, showers_mm, snow_cm, units=None, lat=None, lon=None):
    """One location entry shaped like the Open-Meteo forecast response.

    latitude/longitude (the model grid point Open-Meteo used) are only included
    when given, so tests that do not care about location order can omit them.
    """
    coords = {} if lat is None else {'latitude': lat, 'longitude': lon}
    return {
        **coords,
        'utc_offset_seconds': 0,
        'hourly_units': units or {
            'time': 'unixtime', 'wind_speed_10m': 'km/h', 'rain': 'mm',
            'showers': 'mm', 'snowfall': 'cm',
        },
        'hourly': {
            'time': list(times),
            'wind_speed_10m': list(wind_kmh),
            'rain': list(rain_mm),
            'showers': list(showers_mm),
            'snowfall': list(snow_cm),
        },
    }


class FakeDirections:
    """Returns fixed DirectionsRoute objects, or raises a queued exception."""

    def __init__(self, routes=None, error=None):
        self.routes = routes or []
        self.error = error
        self.calls = []

    def fetch_routes(self, origin, destination):
        self.calls.append((origin, destination))
        if self.error:
            raise self.error
        return self.routes


class RangeWeather:
    """Hourly forecasts covering exactly the requested window.

    weather_for(coordinate, hour) -> (wind_kmh, rain_mm, showers_mm, snow_cm)
    """

    def __init__(self, weather_for, error=None):
        self.weather_for = weather_for
        self.error = error
        self.requests = []

    def fetch_hourly(self, points, start_hour, end_hour):
        from datetime import timedelta

        from routing.services.open_meteo import HourlyForecast

        self.requests.append((list(points), start_hour, end_hour))
        if self.error:
            raise self.error
        hours = []
        h = start_hour
        while h <= end_hour:
            hours.append(h)
            h += timedelta(hours=1)
        result = []
        for p in points:
            values = [self.weather_for(p, h) for h in hours]
            result.append(HourlyForecast(
                coordinate=p,
                times={int(h.timestamp()): i for i, h in enumerate(hours)},
                hourly={
                    'wind_speed_10m': [v[0] for v in values],
                    'rain': [v[1] for v in values],
                    'showers': [v[2] for v in values],
                    'snowfall': [v[3] for v in values],
                },
            ))
        return result
