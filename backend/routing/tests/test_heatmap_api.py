"""POST /api/heatmap/ with mocked Open-Meteo (no network)."""

import gzip
import json
from datetime import UTC, datetime
from unittest import mock

from django.test import SimpleTestCase
from django.urls import reverse

from routing.services.errors import ForecastUnavailableError, InvalidResponseError, RateLimitedError
from routing.services.heatmap_cache import get_heatmap_cache

from .fakes import NoNetworkMixin, RangeWeather

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
LINE = [[-87.65, 41.85], [-87.25, 41.55], [-86.85, 41.25]]


def calm(point, hour):
    return (16.09344, 1.27, 1.27, 0.0)  # 10 mph, 0.1 in/hr rain, no snow


def payload(**overrides):
    body = {
        'departure_time': '2026-12-01T10:20:00Z',
        'load_lb': 35000,
        'corridor': [LINE],
        'simplification_tolerance_deg': 0.001,
    }
    body.update(overrides)
    return body


class HeatmapApiTestCase(NoNetworkMixin, SimpleTestCase):
    url = reverse('corridor-heatmap')

    def setUp(self):
        super().setUp()
        get_heatmap_cache().clear()  # tests must not see each other's cached responses
        self.addCleanup(get_heatmap_cache().clear)
        for target, value in (('routing.views.timezone.now', NOW),):
            p = mock.patch(target, return_value=value)
            p.start()
            self.addCleanup(p.stop)
        self.weather = RangeWeather(calm)
        p = mock.patch('routing.services.clients.get_weather_client', side_effect=lambda: self.weather)
        p.start()
        self.addCleanup(p.stop)
        # The heatmap must never touch routing or ranking.
        p = mock.patch('routing.services.clients.get_directions_client',
                       side_effect=AssertionError('heatmap must not call Mapbox'))
        p.start()
        self.addCleanup(p.stop)

    def post(self, body=None, raw=None, **extra):
        data = raw if raw is not None else json.dumps(payload() if body is None else body)
        return self.client.post(self.url, data=data, content_type='application/json', **extra)

    def assertError(self, response, status, code):
        self.assertEqual(response.status_code, status, response.content[:300])
        error = response.json()['error']
        self.assertEqual(error['code'], code)
        return error


class HeatmapSuccessTests(HeatmapApiTestCase):
    def test_response_shape_and_time_alignment(self):
        body = self.post().json()
        self.assertEqual(body['start_hour'], '2026-12-01T11:00:00Z')  # 10:20 rounded up
        self.assertEqual(body['hours'], 49)
        self.assertEqual(body['hour_times'][0], '2026-12-01T11:00:00Z')
        self.assertEqual(body['hour_times'][48], '2026-12-03T11:00:00Z')
        self.assertEqual(body['beyond_forecast_range'], [False] * 49)
        self.assertEqual(set(body['available']), {'wind_mph', 'rain_in_hr', 'snow_in_hr'})
        self.assertEqual(body['cell_size_deg'], 0.1)
        self.assertEqual(body['simplification_tolerance_deg'], 0.001)
        self.assertEqual(body['cell_count'], len(body['cells']))

        cell = body['cells'][0]
        self.assertEqual(set(cell), {'id', 'lat', 'lon', 'bounds', 'forecast_lat', 'forecast_lon',
                                     'wind_mph', 'wind_level', 'rain_in_hr', 'rain_level',
                                     'snow_in_hr', 'snow_level'})
        for key in ('wind_mph', 'wind_level', 'rain_in_hr', 'rain_level', 'snow_in_hr', 'snow_level'):
            self.assertEqual(len(cell[key]), 49)
        self.assertEqual(cell['wind_mph'][0], 10.0)
        self.assertEqual(cell['rain_in_hr'][0], 0.1)
        self.assertEqual(cell['rain_level'][0], 1)  # Moderate at exactly 0.10
        w, s, e, n = cell['bounds']
        self.assertAlmostEqual(cell['lat'], (s + n) / 2)
        self.assertAlmostEqual(cell['lon'], (w + e) / 2)

    def test_legend_and_notes(self):
        body = self.post().json()
        self.assertEqual(body['legend']['wind_mph']['unit'], 'mph')
        self.assertEqual(body['legend']['rain_in_hr']['unit'], 'in/hr')
        self.assertEqual(len(body['legend']['levels']), 5)
        self.assertIn('35000 lb', body['legend']['wind_mph']['load_note'])
        self.assertIn('not an observation', body['notes']['forecast_location'])
        self.assertIn('own arrival hour', body['notes']['common_hour'])

    def test_null_values_survive_as_null(self):
        self.weather = RangeWeather(lambda p, h: (None, 1.27, 1.27, None))
        body = self.post().json()
        cell = body['cells'][0]
        self.assertEqual(cell['wind_mph'], [None] * 49)
        self.assertEqual(cell['wind_level'], [None] * 49)
        self.assertEqual(cell['rain_in_hr'][0], 0.1)
        self.assertEqual(body['available']['wind_mph'], [False] * 49)
        self.assertEqual(body['available']['rain_in_hr'], [True] * 49)

    def test_hours_past_16_days_are_null(self):
        body = self.post(payload(departure_time='2026-12-15T12:00:00Z')).json()
        self.assertEqual(body['beyond_forecast_range'].count(True), 13)
        self.assertEqual(body['cells'][0]['wind_mph'][-1], None)
        _, start, end = self.weather.requests[0]
        self.assertEqual(end.isoformat(), '2026-12-16T23:00:00+00:00')

    def test_one_weather_fetch_per_request(self):
        self.post()
        self.assertEqual(len(self.weather.requests), 1)


class HeatmapValidationTests(HeatmapApiTestCase):
    def assertField(self, body, field):
        error = self.assertError(self.post(body), 400, 'invalid_request')
        self.assertIn(field, error['fields'])
        self.assertEqual(self.weather.requests, [])

    def test_missing_fields(self):
        for field in ('departure_time', 'load_lb', 'corridor', 'simplification_tolerance_deg'):
            with self.subTest(field=field):
                body = payload()
                del body[field]
                self.assertField(body, field)

    def test_route_count(self):
        self.assertField(payload(corridor=[]), 'corridor')
        self.assertField(payload(corridor=[LINE] * 4), 'corridor')
        self.assertEqual(self.post(payload(corridor=[LINE] * 3)).status_code, 200)

    def test_points_per_route(self):
        self.assertField(payload(corridor=[[[-87.6, 41.8]]]), 'corridor')
        many = [[-87.0 + i * 0.001, 41.0] for i in range(501)]
        self.assertField(payload(corridor=[many]), 'corridor')
        self.assertEqual(self.post(payload(corridor=[many[:500]])).status_code, 200)

    def test_coordinate_ranges_and_types(self):
        for bad in ([-181, 41], [181, 41], [-87, 91], [-87, -91], ['-87', 41], [True, 41],
                    [-87], [-87, 41, 0], {'lon': -87, 'lat': 41}):
            with self.subTest(point=bad):
                self.assertField(payload(corridor=[[[-87.6, 41.8], bad]]), 'corridor')
        self.assertEqual(self.post(payload(corridor=[[[-180, -90], [-179.95, -89.95]]])).status_code, 200)

    def test_tolerance_range(self):
        for bad in (-0.001, 0.0501, '0.001', None):
            with self.subTest(tol=bad):
                self.assertField(payload(simplification_tolerance_deg=bad), 'simplification_tolerance_deg')

    def test_departure_and_load(self):
        self.assertField(payload(departure_time='2026-12-01T09:00:00Z'), 'departure_time')  # past
        self.assertField(payload(departure_time='2026-12-17T00:00:00Z'), 'departure_time')  # > 16 days
        self.assertField(payload(departure_time='2026-12-01T12:00:00'), 'departure_time')  # naive
        self.assertField(payload(load_lb=-1), 'load_lb')

    def test_request_body_size_limit(self):
        huge = json.dumps(payload(padding='x' * (130 * 1024)))
        self.assertError(self.post(raw=huge), 413, 'request_too_large')

    def test_corridor_too_large(self):
        error = self.assertError(
            self.post(payload(corridor=[[[-120, 30], [-70, 45]], [[-120, 45], [-70, 30]]])),
            422, 'corridor_too_large')
        self.assertGreater(error['cell_count'], error['cell_limit'])
        self.assertEqual(error['cell_limit'], 400)
        self.assertEqual(self.weather.requests, [])


class HeatmapErrorTests(HeatmapApiTestCase):
    def test_upstream_errors(self):
        for exc, status, code in (
            (RateLimitedError('Open-Meteo', '60'), 503, 'upstream_rate_limited'),
            (InvalidResponseError('Open-Meteo', 'response locations do not match the requested order'),
             502, 'upstream_invalid_response'),
            (ForecastUnavailableError('Open-Meteo', 'x'), 422, 'forecast_unavailable'),
        ):
            with self.subTest(code=code):
                self.weather = RangeWeather(calm, error=exc)
                self.assertError(self.post(), status, code)

    def test_method_and_media_type(self):
        self.assertError(self.client.get(self.url), 405, 'method_not_allowed')
        self.assertError(self.client.post(self.url, data='x=1', content_type='application/x-www-form-urlencoded'),
                         415, 'unsupported_media_type')


class HeatmapCompressionTests(HeatmapApiTestCase):
    """#41: GZipMiddleware compresses the real HTTP response."""

    def big_corridor(self):
        # ~400 cells at 0.1 degrees (131 columns x 3 rows).
        return payload(corridor=[[[0.05, 0.05], [13.05, 0.05]]], simplification_tolerance_deg=0)

    def test_gzip_when_client_accepts_it(self):
        response = self.post(self.big_corridor(), HTTP_ACCEPT_ENCODING='gzip')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Encoding'], 'gzip')
        self.assertIn('Accept-Encoding', response['Vary'])
        raw = gzip.decompress(response.content)
        body = json.loads(raw)
        self.assertEqual(body['cell_count'], 399)
        # Size budget: < 1 MB uncompressed, compressed to under a quarter.
        self.assertLess(len(raw), 1_000_000)
        self.assertLess(len(response.content), len(raw) / 4)

    def test_no_gzip_without_accept_encoding(self):
        response = self.post(self.big_corridor())
        self.assertFalse(response.has_header('Content-Encoding'))
        self.assertEqual(response.json()['cell_count'], 399)
