"""Mapbox Directions client, with mocked HTTP only."""

import requests

from routing.services.errors import (
    ExternalServiceError,
    InvalidResponseError,
    NoRouteFoundError,
    RateLimitedError,
    ServiceAuthError,
    ServiceConfigurationError,
    UpstreamRequestRejectedError,
)
from routing.services.geo import Coordinate
from routing.services.mapbox import MapboxDirectionsClient

from .fakes import FakeResponse, FakeSession, NoNetworkTestCase, mapbox_route

TOKEN = 'test-mapbox-token-not-real'
ORIGIN = Coordinate(lat=41.88, lon=-87.63)
DEST = Coordinate(lat=39.10, lon=-84.51)


def ok_body(*routes):
    return {'code': 'Ok', 'routes': list(routes), 'waypoints': []}


ROUTE = mapbox_route([(-87.63, 41.88), (-86.0, 40.5), (-84.51, 39.10)], [100_000, 150_000], [3600, 5400])


class MapboxRequestTests(NoNetworkTestCase):
    def test_request_parameters(self):
        session = FakeSession(FakeResponse(200, ok_body(ROUTE)))
        MapboxDirectionsClient(TOKEN, session=session, timeout_s=7).fetch_routes(ORIGIN, DEST)
        call = session.calls[0]
        self.assertEqual(
            call['url'],
            'https://api.mapbox.com/directions/v5/mapbox/driving/-87.63,41.88;-84.51,39.1',
        )
        self.assertEqual(call['params']['alternatives'], 'true')
        self.assertEqual(call['params']['geometries'], 'geojson')
        self.assertEqual(call['params']['overview'], 'full')
        self.assertEqual(call['params']['annotations'], 'distance,duration')
        self.assertEqual(call['params']['access_token'], TOKEN)
        self.assertEqual(call['timeout'], 7)

    def test_missing_token_is_a_configuration_error(self):
        for token in ('', None):
            with self.subTest(token=token), self.assertRaises(ServiceConfigurationError):
                MapboxDirectionsClient(token, session=FakeSession())


class MapboxParsingTests(NoNetworkTestCase):
    def fetch(self, *responses):
        return MapboxDirectionsClient(TOKEN, session=FakeSession(*responses)).fetch_routes(ORIGIN, DEST)

    def test_parses_three_routes_in_mapbox_order(self):
        routes = self.fetch(FakeResponse(200, ok_body(ROUTE, ROUTE, ROUTE)))
        self.assertEqual([r.route_id for r in routes], ['route-1', 'route-2', 'route-3'])
        r = routes[0]
        self.assertEqual(r.distance_m, 250_000)
        self.assertEqual(r.duration_s, 9000)
        self.assertEqual(r.coordinates[0], (-87.63, 41.88))
        self.assertEqual(r.segment_distances_m, [100_000, 150_000])

    def test_fewer_than_three_routes_are_returned_as_is(self):
        self.assertEqual(len(self.fetch(FakeResponse(200, ok_body(ROUTE)))), 1)

    def test_no_route_codes(self):
        for code in ('NoRoute', 'NoSegment'):
            with self.subTest(code=code), self.assertRaises(NoRouteFoundError):
                self.fetch(FakeResponse(200, {'code': code, 'message': 'x'}))

    def test_zero_distance_route_is_passed_to_the_risk_engine(self):
        same_point = mapbox_route([(1, 1), (1, 1)], [0], [0])
        routes = self.fetch(FakeResponse(200, ok_body(same_point)))
        self.assertEqual(routes[0].distance_m, 0)

    def test_empty_routes_list(self):
        with self.assertRaises(NoRouteFoundError):
            self.fetch(FakeResponse(200, ok_body()))

    def test_invalid_responses(self):
        bad_annotation = mapbox_route([(0, 0), (1, 1)], [1, 2], [1, 2])  # 2 segments, 1 pair
        cases = {
            'not json': FakeResponse(200, raw_text='<html>'),
            'list body': FakeResponse(200, []),
            'unknown code': FakeResponse(200, {'code': 'Weird'}),
            'no routes key': FakeResponse(200, {'code': 'Ok'}),
            'missing legs': FakeResponse(200, ok_body({**ROUTE, 'legs': None})),
            'missing annotation': FakeResponse(200, ok_body({**ROUTE, 'legs': [{}]})),
            'annotation mismatch': FakeResponse(200, ok_body(bad_annotation)),
            'negative duration': FakeResponse(200, ok_body({**ROUTE, 'duration': -5})),
            'string distance': FakeResponse(200, ok_body({**ROUTE, 'distance': '100'})),
            'bad coordinate': FakeResponse(
                200, ok_body({**ROUTE, 'geometry': {'coordinates': [[0, 0], [0, 95], [1, 1]]}})
            ),
            'null segment': FakeResponse(
                200, ok_body(mapbox_route([(0, 0), (1, 1), (2, 2)], [1, None], [1, 1], 2, 2))
            ),
        }
        for name, response in cases.items():
            with self.subTest(case=name), self.assertRaises(InvalidResponseError):
                self.fetch(response)


class MapboxErrorTests(NoNetworkTestCase):
    def fetch(self, *responses):
        return MapboxDirectionsClient(TOKEN, session=FakeSession(*responses)).fetch_routes(ORIGIN, DEST)

    def test_rate_limit(self):
        with self.assertRaises(RateLimitedError) as ctx:
            self.fetch(FakeResponse(429, {'message': 'Too Many Requests'}, {'Retry-After': '30'}))
        self.assertEqual(ctx.exception.retry_after, '30')
        self.assertEqual(ctx.exception.status_code, 429)

    def test_auth_errors(self):
        for status in (401, 403):
            with self.subTest(status=status), self.assertRaises(ServiceAuthError):
                self.fetch(FakeResponse(status, {'message': 'Not Authorized - Invalid Token'}))

    def test_invalid_input(self):
        with self.assertRaises(UpstreamRequestRejectedError) as ctx:
            self.fetch(FakeResponse(422, {'code': 'InvalidInput', 'message': 'bad coords'}))
        self.assertIn('bad coords', str(ctx.exception))

    def test_server_error(self):
        with self.assertRaises(ExternalServiceError) as ctx:
            self.fetch(FakeResponse(503, raw_text='Service Unavailable'))
        self.assertEqual(ctx.exception.status_code, 503)

    def test_timeout_and_connection_errors(self):
        for exc in (requests.Timeout(), requests.ConnectionError()):
            with self.subTest(exc=type(exc).__name__), self.assertRaises(ExternalServiceError):
                self.fetch(exc)

    def test_errors_never_leak_the_token(self):
        leaky = requests.ConnectionError(f'failed: https://api.mapbox.com/...?access_token={TOKEN}')
        with self.assertRaises(ExternalServiceError) as ctx:
            self.fetch(leaky)
        self.assertNotIn(TOKEN, str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)
        self.assertTrue(ctx.exception.__suppress_context__)
