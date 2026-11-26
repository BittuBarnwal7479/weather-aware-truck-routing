"""POST /api/routes/ with mocked external services (no network)."""

import json
from datetime import UTC, datetime, timedelta
from unittest import mock

import requests
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from routing.services.errors import (
    ExternalServiceError,
    ForecastUnavailableError,
    InvalidResponseError,
    NoRouteFoundError,
    RateLimitedError,
    ServiceAuthError,
    UpstreamRequestRejectedError,
)
from routing.services.geo import METERS_PER_MILE
from routing.services.mapbox import DirectionsRoute, MapboxDirectionsClient

from .fakes import FakeDirections, FakeSession, NoNetworkMixin, RangeWeather

MILE = float(METERS_PER_MILE)
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
DEPART = '2026-12-01T12:00:00Z'
SECRET = 'test-mapbox-token-not-real-0123456789'


def straight_route(route_id, miles, seconds, lat=0.0):
    return DirectionsRoute(
        route_id=route_id,
        distance_m=miles * MILE,
        duration_s=seconds,
        coordinates=[(0.0, lat), (1.0, lat)],
        segment_distances_m=[miles * MILE],
        segment_durations_s=[seconds],
    )


def calm(point, hour):
    return (0.0, 0.0, 0.0, 0.0)


def payload(**overrides):
    body = {
        'origin': {'lat': 41.8781, 'lon': -87.6298},
        'destination': {'lat': 39.1031, 'lon': -84.5120},
        'departure_time': DEPART,
        'load_lb': 35000,
        'checkpoint_interval_miles': 50,
    }
    body.update(overrides)
    return body


class RoutesApiTestCase(NoNetworkMixin, SimpleTestCase):
    url = reverse('plan-routes')

    def setUp(self):
        super().setUp()
        clock = mock.patch('routing.views.timezone.now', return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)
        self.directions = FakeDirections([straight_route('route-1', 100, 7200)])
        self.weather = RangeWeather(calm)
        for name, fake in (('get_directions_client', lambda: self.directions),
                           ('get_weather_client', lambda: self.weather)):
            patcher = mock.patch(f'routing.services.clients.{name}', side_effect=fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def post(self, body=None, raw=None, content_type='application/json'):
        data = raw if raw is not None else json.dumps(payload() if body is None else body)
        return self.client.post(self.url, data=data, content_type=content_type)

    def assertError(self, response, status, code):
        self.assertEqual(response.status_code, status, response.content)
        body = response.json()
        self.assertEqual(body['error']['code'], code)
        self.assertTrue(body['error']['message'])
        return body['error']


class SuccessResponseTests(RoutesApiTestCase):
    def test_response_shape(self):
        response = self.post()
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body['departure_time'], DEPART)
        self.assertEqual(body['load_lb'], 35000)
        self.assertEqual(body['checkpoint_interval_miles'], 50)
        self.assertEqual(body['recommended_route_id'], 'route-1')
        self.assertFalse(body['no_safe_route_available'])
        self.assertIsNone(body['message'])
        self.assertEqual(body['routes_returned'], 1)

        route = body['routes'][0]
        self.assertEqual(route['rank'], 1)
        self.assertTrue(route['recommended'])
        self.assertFalse(route['has_no_travel'])
        self.assertEqual(route['summary'], {
            'distance_miles': 100.0,
            'travel_time_seconds': 7200,
            'arrival_time': '2026-12-01T14:00:00Z',
            'severe_miles': 0.0,
            'high_miles': 0.0,
            'no_travel_miles': 0.0,
            'average_risk': 0.0,
            'full_precision': {
                'distance_miles': '100',
                'travel_time_seconds': '7200',
                'severe_miles': '0',
                'high_miles': '0',
                'no_travel_miles': '0',
                'average_risk': '0',
            },
        })
        self.assertEqual(route['geometry'], {'type': 'LineString', 'coordinates': [[0.0, 0.0], [1.0, 0.0]]})

        cps = route['checkpoints']
        self.assertEqual([c['mile'] for c in cps], [0.0, 50.0, 100.0])
        self.assertEqual([c['eta'] for c in cps],
                         ['2026-12-01T12:00:00Z', '2026-12-01T13:00:00Z', '2026-12-01T14:00:00Z'])
        self.assertEqual(cps[1], {
            'mile': 50.0, 'lat': 0.0, 'lon': 0.5,
            'eta': '2026-12-01T13:00:00Z', 'forecast_hour': '2026-12-01T13:00:00Z',
            'weather': {'wind_mph': 0.0, 'rain_in_hr': 0.0, 'snow_in_hr': 0.0},
            'risk_level': 'low', 'risk_label': 'Low', 'risk_score': 0,
        })

    def test_eta_between_hours_uses_next_forecast_hour(self):
        self.directions.routes = [straight_route('route-1', 100, 6000)]  # mile 50 at 12:50
        cp = self.post().json()['routes'][0]['checkpoints'][1]
        self.assertEqual(cp['eta'], '2026-12-01T12:50:00Z')
        self.assertEqual(cp['forecast_hour'], '2026-12-01T13:00:00Z')

    def test_departure_with_offset_is_normalized_to_utc(self):
        body = self.post(payload(departure_time='2026-12-01T06:00:00-06:00')).json()
        self.assertEqual(body['departure_time'], '2026-12-01T12:00:00Z')

    def test_weather_values_and_levels(self):
        # 80 km/h = 49.71 mph (Severe; > 30,000 lb -> No Travel); 3.175+3.175 mm = 0.25 in (High).
        def weather(point, hour):
            return (80.0, 3.175, 3.175, 0.0) if hour.hour == 13 else (0.0, 3.175, 3.175, 0.0)

        self.weather = RangeWeather(weather)
        body = self.post(payload(load_lb=30000)).json()
        cps = body['routes'][0]['checkpoints']
        self.assertEqual(cps[1]['weather'], {'wind_mph': 49.7, 'rain_in_hr': 0.25, 'snow_in_hr': 0.0})
        self.assertEqual(cps[1]['risk_label'], 'Severe')
        self.assertEqual(cps[2]['risk_label'], 'High')
        summary = body['routes'][0]['summary']
        self.assertEqual((summary['severe_miles'], summary['high_miles']), (50.0, 50.0))
        self.assertEqual(summary['average_risk'], 2.5)

        heavy = self.post(payload(load_lb=30001)).json()
        self.assertEqual(heavy['routes'][0]['checkpoints'][1]['risk_label'], 'No Travel')
        self.assertEqual(heavy['routes'][0]['summary']['no_travel_miles'], 50.0)
        self.assertEqual(heavy['routes'][0]['summary']['severe_miles'], 0.0)


class RankingResponseTests(RoutesApiTestCase):
    def test_three_routes_ranked_with_one_recommended(self):
        # route-1 rainy (High), route-2 calm but slow, route-3 calm and fast.
        def rain_on_lat0(point, hour):
            return (0.0, 8.0 if point.lat == 0 else 0.0, 0.0, 0.0)

        self.weather = RangeWeather(rain_on_lat0)
        self.directions.routes = [
            straight_route('route-1', 100, 7200, lat=0),
            straight_route('route-2', 100, 9000, lat=1),
            straight_route('route-3', 100, 8000, lat=2),
        ]
        body = self.post().json()
        self.assertEqual([r['route_id'] for r in body['routes']], ['route-3', 'route-2', 'route-1'])
        self.assertEqual([r['rank'] for r in body['routes']], [1, 2, 3])
        self.assertEqual([r['recommended'] for r in body['routes']], [True, False, False])
        self.assertEqual(body['recommended_route_id'], 'route-3')
        self.assertEqual(body['routes_returned'], 3)

    def test_fewer_than_three_routes_are_not_padded(self):
        self.directions.routes = [straight_route('route-1', 100, 7200), straight_route('route-2', 100, 7300, lat=1)]
        body = self.post().json()
        self.assertEqual(body['routes_returned'], 2)
        self.assertEqual(len(body['routes']), 2)

    def test_viable_route_recommended_over_no_travel_route(self):
        def storm_on_lat0(point, hour):
            return (100.0 if point.lat == 0 else 0.0, 0.0, 0.0, 0.0)  # 62 mph -> No Travel

        self.weather = RangeWeather(storm_on_lat0)
        self.directions.routes = [straight_route('route-1', 100, 3600, lat=0),
                                  straight_route('route-2', 100, 9000, lat=1)]
        body = self.post().json()
        self.assertEqual(body['recommended_route_id'], 'route-2')
        self.assertEqual([r['has_no_travel'] for r in body['routes']], [False, True])

    def test_no_safe_route_available(self):
        self.weather = RangeWeather(lambda p, h: (100.0, 0.0, 0.0, 0.0))
        self.directions.routes = [straight_route('route-1', 100, 7200), straight_route('route-2', 100, 7300, lat=1)]
        body = self.post().json()
        self.assertTrue(body['no_safe_route_available'])
        self.assertEqual(body['message'], 'No safe route available')
        self.assertIsNone(body['recommended_route_id'])
        self.assertFalse(any(r['recommended'] for r in body['routes']))
        self.assertEqual(len(body['routes']), 2)

    def test_ranking_uses_full_precision_not_displayed_values(self):
        # Moderate wind (45 km/h = 27.96 mph) near the east end of each route.
        def moderate_east(point, hour):
            return (45.0 if point.lon > 0.9 else 0.0, 0.0, 0.0, 0.0)

        self.weather = RangeWeather(moderate_east)
        # route-a: avg 50/100 = 0.5. route-b: avg (50 + 0.0002)/100.0002 = 0.500001.
        # Both display 0.5; route-b is faster, so a rounded tie would wrongly pick it.
        self.directions.routes = [
            straight_route('route-b', 100.0002, 7000, lat=1),
            straight_route('route-a', 100, 7200, lat=0),
        ]
        body = self.post().json()
        self.assertEqual([r['summary']['average_risk'] for r in body['routes']], [0.5, 0.5])
        self.assertEqual(body['recommended_route_id'], 'route-a')
        # The unrounded values that decided the order are exposed as plain strings.
        exact = [r['summary']['full_precision']['average_risk'] for r in body['routes']]
        self.assertEqual(exact[0], '0.5')
        self.assertTrue(exact[1].startswith('0.50000099999'), exact[1])
        self.assertNotIn('E', ''.join(exact))
        # Not rounded: the distance came through float meters, so it keeps every digit.
        distance = body['routes'][1]['summary']['full_precision']['distance_miles']
        self.assertTrue(distance.startswith('100.0002'), distance)
        self.assertEqual(body['routes'][1]['summary']['distance_miles'], 100.0)

    def test_view_delegates_ranking_to_the_risk_engine(self):
        from routing.risk import rank_routes

        with mock.patch('routing.services.evaluation.rank_routes', wraps=rank_routes) as spy:
            self.assertEqual(self.post().status_code, 200)
        self.assertEqual(spy.call_count, 1)


class ValidationTests(RoutesApiTestCase):
    def assertFieldError(self, body, field):
        error = self.assertError(self.post(body), 400, 'invalid_request')
        self.assertIn(field, error['fields'], error)
        self.assertEqual(self.directions.calls, [], 'external services must not be called')
        return error

    def test_missing_fields(self):
        for field in ('origin', 'destination', 'departure_time', 'load_lb', 'checkpoint_interval_miles'):
            with self.subTest(field=field):
                body = payload()
                del body[field]
                self.assertFieldError(body, field)

    def test_invalid_coordinates(self):
        cases = ({'lat': 91, 'lon': 0}, {'lat': 0, 'lon': -181}, {'lat': '41.8', 'lon': 0},
                 {'lat': True, 'lon': 0}, {'lat': 1}, 'Chicago', None)
        for origin in cases:
            with self.subTest(origin=origin):
                self.assertFieldError(payload(origin=origin), 'origin')

    def test_same_origin_and_destination(self):
        same = {'lat': 41.8781, 'lon': -87.6298}
        self.assertFieldError(payload(destination=same), 'destination')
        # Equal at 5 decimal places (~1 m) counts as the same location.
        self.assertFieldError(payload(destination={'lat': 41.878101, 'lon': -87.629801}), 'destination')

    def test_invalid_departure_times(self):
        cases = (
            'tomorrow',
            '2026-13-01T12:00:00Z',
            '2026-12-01T12:00:00',          # no UTC offset
            '2026-12-01T09:54:59Z',         # more than 5 minutes in the past
            '2026-12-17T00:00:00Z',         # beyond the 16-day forecast range
            1764590400,                     # unix number, not ISO 8601
        )
        for value in cases:
            with self.subTest(departure=value):
                self.assertFieldError(payload(departure_time=value), 'departure_time')

    def test_departure_within_grace_and_at_range_end_is_accepted(self):
        for value in ('2026-12-01T09:55:00Z', '2026-12-01T10:00:00Z'):
            with self.subTest(departure=value):
                self.assertEqual(self.post(payload(departure_time=value)).status_code, 200)

    def test_invalid_load(self):
        for load in (-1, -0.01, '35000', True, None, [35000]):
            with self.subTest(load=load):
                self.assertFieldError(payload(load_lb=load), 'load_lb')

    def test_zero_load_is_valid(self):
        self.assertEqual(self.post(payload(load_lb=0)).status_code, 200)

    def test_invalid_interval(self):
        for interval in (0, 5, 20, 100, '25', 25.0, True, None):
            with self.subTest(interval=interval):
                self.assertFieldError(payload(checkpoint_interval_miles=interval), 'checkpoint_interval_miles')

    def test_valid_intervals(self):
        for interval in (10, 25, 50):
            with self.subTest(interval=interval):
                body = self.post(payload(checkpoint_interval_miles=interval)).json()
                self.assertEqual(body['checkpoint_interval_miles'], interval)

    def test_malformed_json_non_json_and_wrong_method(self):
        self.assertError(self.post(raw='{"origin": '), 400, 'parse_error')
        self.assertError(self.post(raw='origin=x', content_type='application/x-www-form-urlencoded'),
                         415, 'unsupported_media_type')
        self.assertError(self.client.get(self.url), 405, 'method_not_allowed')
        self.assertError(self.post(raw='[]'), 400, 'invalid_request')


class ServiceErrorTests(RoutesApiTestCase):
    def test_error_mapping(self):
        cases = (
            (FakeDirections(error=NoRouteFoundError('Mapbox Directions', 'no route found (NoRoute)')),
             422, 'no_route_found'),
            (FakeDirections([DirectionsRoute('route-1', 0.0, 0.0, [(0, 0), (0, 0)], [0.0], [0.0])]),
             422, 'invalid_route'),
            (FakeDirections(error=ServiceAuthError('Mapbox Directions', 'access denied: Invalid Token', 401)),
             502, 'upstream_auth_failed'),
            (FakeDirections(error=UpstreamRequestRejectedError(
                'Mapbox Directions', 'request rejected: Route exceeds maximum distance limitation', 422)),
             502, 'upstream_rejected'),
            (FakeDirections(error=InvalidResponseError('Mapbox Directions', 'routes is missing')),
             502, 'upstream_invalid_response'),
            (FakeDirections(error=ExternalServiceError('Mapbox Directions', 'request timed out')),
             502, 'upstream_unavailable'),
        )
        for directions, status, code in cases:
            with self.subTest(code=code):
                self.directions = directions
                self.assertError(self.post(), status, code)

    def test_auth_error_does_not_echo_upstream_detail(self):
        self.directions = FakeDirections(error=ServiceAuthError('Mapbox Directions', 'access denied: X-DETAIL', 401))
        error = self.assertError(self.post(), 502, 'upstream_auth_failed')
        self.assertNotIn('X-DETAIL', json.dumps(error))

    def test_rate_limit_returns_503_with_retry_after(self):
        self.weather = RangeWeather(calm, error=RateLimitedError('Open-Meteo', retry_after='60'))
        response = self.post()
        error = self.assertError(response, 503, 'upstream_rate_limited')
        self.assertEqual(response['Retry-After'], '60')
        self.assertEqual(error['service'], 'Open-Meteo')

    def test_forecast_unavailable_is_not_substituted(self):
        self.weather = RangeWeather(calm, error=ForecastUnavailableError('Open-Meteo', 'no forecast for 13:00'))
        self.assertError(self.post(), 422, 'forecast_unavailable')

    def test_arrival_beyond_forecast_range(self):
        # Departure on the last forecast day, 30-hour drive.
        self.directions.routes = [straight_route('route-1', 1500, 30 * 3600)]
        error = self.assertError(self.post(payload(departure_time='2026-12-16T12:00:00Z')),
                                 422, 'forecast_unavailable')
        self.assertIn('16-day', error['message'])
        self.assertEqual(self.weather.requests, [])


@override_settings(MAPBOX_TOKEN=SECRET)
class CredentialTests(RoutesApiTestCase):
    """Real Mapbox client with a fake HTTP session: the token must never leak."""

    def use_mapbox_session(self, *responses):
        session = FakeSession(*responses)
        self.directions = MapboxDirectionsClient(SECRET, session=session)
        return session

    def test_connection_error_containing_token_is_not_exposed(self):
        self.use_mapbox_session(requests.ConnectionError(f'GET https://api.mapbox.com/x?access_token={SECRET}'))
        response = self.post()
        self.assertError(response, 502, 'upstream_unavailable')
        self.assertNotIn(SECRET, response.content.decode())

    def test_token_not_in_any_error_response(self):
        from .fakes import FakeResponse

        for resp in (FakeResponse(401, {'message': 'Not Authorized - Invalid Token'}),
                     FakeResponse(429, {}, {'Retry-After': '1'}),
                     FakeResponse(500, raw_text='err'),
                     FakeResponse(200, raw_text='<html>')):
            with self.subTest(status=resp.status_code):
                self.use_mapbox_session(resp)
                response = self.post()
                self.assertGreaterEqual(response.status_code, 500)
                self.assertNotIn(SECRET, response.content.decode())
                self.assertNotIn('access_token', response.content.decode())

    def test_token_not_in_success_response(self):
        session = self.use_mapbox_session(FakeResponse_ok())
        response = self.post()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(session.calls[0]['params']['access_token'], SECRET)
        self.assertNotIn(SECRET, response.content.decode())


def FakeResponse_ok():
    from .fakes import FakeResponse, mapbox_route

    route = mapbox_route([(-87.6298, 41.8781), (-84.5120, 39.1031)], [100 * MILE], [7200])
    return FakeResponse(200, {'code': 'Ok', 'routes': [route], 'waypoints': []})


class MissingConfigurationTests(NoNetworkMixin, SimpleTestCase):
    """With no token, the real factory fails before any HTTP request."""

    @override_settings(MAPBOX_TOKEN='')
    def test_missing_token_returns_503(self):
        with mock.patch('routing.views.timezone.now', return_value=NOW):
            response = self.client.post(reverse('plan-routes'), data=json.dumps(payload()),
                                        content_type='application/json')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['error']['code'], 'service_not_configured')
