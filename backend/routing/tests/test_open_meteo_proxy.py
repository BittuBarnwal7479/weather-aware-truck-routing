"""Open-Meteo through the optional Cloudflare Worker proxy (mocked HTTP, no network).

The Worker itself is tested in cloudflare-worker/worker.test.mjs. These tests
cover the Django side: configuration, the request sent to the proxy, and that
proxy/upstream errors map to the same service errors as direct access.
"""

import json
from datetime import UTC, datetime
from unittest import mock

import requests
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from routing.services import clients
from routing.services.errors import (
    ExternalServiceError,
    RateLimitedError,
    ServiceAuthError,
    ServiceConfigurationError,
    UpstreamRequestRejectedError,
)
from routing.services.geo import Coordinate
from routing.services.heatmap_cache import get_heatmap_cache
from routing.services.open_meteo import FORECAST_URL

from .fakes import FakeResponse, FakeSession, NoNetworkMixin
from .test_open_meteo import H0, P1, location

PROXY_URL = 'https://om-proxy.example.workers.dev'
PROXY_KEY = 'test-proxy-key-not-a-real-secret'


class NoNetworkSimpleTestCase(NoNetworkMixin, SimpleTestCase):
    pass


def fetch_via_factory(*responses):
    """Build the client with the real factory and fetch one point; returns (forecast, session)."""
    session = FakeSession(*responses)
    with mock.patch('routing.services.open_meteo.requests.Session', return_value=session):
        client = clients.get_weather_client()
    return client.fetch_hourly([P1], H0, H0), session


class DirectAccessTests(NoNetworkSimpleTestCase):
    @override_settings(OPEN_METEO_PROXY_URL='', OPEN_METEO_PROXY_KEY='')
    def test_without_proxy_settings_calls_open_meteo_directly_without_headers(self):
        _, session = fetch_via_factory(FakeResponse(200, location()))
        self.assertEqual(session.calls[0]['url'], FORECAST_URL)
        self.assertIsNone(session.calls[0]['headers'])


@override_settings(OPEN_METEO_PROXY_URL=PROXY_URL, OPEN_METEO_PROXY_KEY=PROXY_KEY)
class ProxyRequestTests(NoNetworkSimpleTestCase):
    def test_sends_the_same_parameters_to_the_proxy_with_the_key_header(self):
        proxied, proxy_session = fetch_via_factory(FakeResponse(200, location()))
        with override_settings(OPEN_METEO_PROXY_URL='', OPEN_METEO_PROXY_KEY=''):
            direct, direct_session = fetch_via_factory(FakeResponse(200, location()))
        sent = proxy_session.calls[0]
        self.assertEqual(sent['url'], PROXY_URL + '/v1/forecast')
        self.assertEqual(sent['headers'], {'X-Proxy-Key': PROXY_KEY})
        self.assertEqual(sent['params'], direct_session.calls[0]['params'])
        self.assertEqual(sent['timeout'], direct_session.calls[0]['timeout'])
        self.assertNotIn(PROXY_KEY, json.dumps(sent['params']))  # never in the URL
        # Same response -> identical parsed forecast.
        self.assertEqual(proxied[0].hourly, direct[0].hourly)
        self.assertEqual(proxied[0].times, direct[0].times)
        self.assertEqual(proxied[0].conditions_at(H0), direct[0].conditions_at(H0))

    @override_settings(OPEN_METEO_PROXY_URL=PROXY_URL + '/')
    def test_trailing_slash_in_proxy_url(self):
        _, session = fetch_via_factory(FakeResponse(200, location()))
        self.assertEqual(session.calls[0]['url'], PROXY_URL + '/v1/forecast')

    def test_batches_all_go_through_the_proxy(self):
        session = FakeSession(FakeResponse(200, location()), FakeResponse(200, location()))
        with mock.patch('routing.services.open_meteo.requests.Session', return_value=session):
            client = clients.get_weather_client()
        client._batch_size = 1
        client.fetch_hourly([P1, Coordinate(lat=39.1, lon=-84.51)], H0, H0)
        self.assertEqual([c['url'] for c in session.calls], [PROXY_URL + '/v1/forecast'] * 2)
        self.assertTrue(all(c['headers'] == {'X-Proxy-Key': PROXY_KEY} for c in session.calls))


@override_settings(OPEN_METEO_PROXY_URL=PROXY_URL, OPEN_METEO_PROXY_KEY=PROXY_KEY)
class ProxyErrorTests(NoNetworkSimpleTestCase):
    def assertRaisesFromProxy(self, exc_class, response):
        with self.assertRaises(exc_class) as ctx:
            fetch_via_factory(response)
        self.assertNotIn(PROXY_KEY, str(ctx.exception))
        return ctx.exception

    def test_worker_auth_failure_is_an_auth_error_naming_the_proxy(self):
        exc = self.assertRaisesFromProxy(ServiceAuthError, FakeResponse(
            401, {'error': True, 'reason': 'proxy: invalid or missing key'}))
        self.assertEqual(exc.status_code, 401)
        self.assertIn('proxy: invalid or missing key', exc.message)

    def test_worker_validation_failure_is_a_rejected_request(self):
        exc = self.assertRaisesFromProxy(UpstreamRequestRejectedError, FakeResponse(
            400, {'error': True, 'reason': 'proxy: unsupported parameter x'}))
        self.assertIn('proxy: unsupported parameter x', exc.message)

    def test_open_meteo_429_passed_through_is_rate_limited_with_retry_after(self):
        exc = self.assertRaisesFromProxy(RateLimitedError, FakeResponse(
            429, {'error': True, 'reason': 'Minutely API request limit exceeded.'}, {'Retry-After': '60'}))
        self.assertEqual(exc.retry_after, '60')

    def test_open_meteo_500_passed_through_is_a_service_error(self):
        exc = self.assertRaisesFromProxy(ExternalServiceError, FakeResponse(500, {'error': True}))
        self.assertEqual(exc.status_code, 500)

    def test_worker_upstream_timeout_504_is_a_service_error(self):
        exc = self.assertRaisesFromProxy(ExternalServiceError, FakeResponse(
            504, {'error': True, 'reason': 'proxy: Open-Meteo timed out'}))
        self.assertEqual(exc.status_code, 504)

    def test_timeout_reaching_the_proxy(self):
        exc = self.assertRaisesFromProxy(ExternalServiceError, requests.Timeout('read timed out'))
        self.assertEqual(exc.message, 'request timed out')

    def test_connection_error_reports_only_the_exception_type(self):
        exc = self.assertRaisesFromProxy(ExternalServiceError, requests.ConnectionError(
            f'{PROXY_URL}/v1/forecast X-Proxy-Key={PROXY_KEY}'))
        self.assertEqual(exc.message, 'request failed (ConnectionError)')


class ProxyConfigurationTests(NoNetworkSimpleTestCase):
    def test_incomplete_or_insecure_configuration_is_refused(self):
        cases = [
            (PROXY_URL, ''),
            ('', PROXY_KEY),
            ('http://om-proxy.example.workers.dev', PROXY_KEY),
            ('om-proxy.example.workers.dev', PROXY_KEY),
        ]
        for url, key in cases:
            with self.subTest(url=url, key=bool(key)), \
                    override_settings(OPEN_METEO_PROXY_URL=url, OPEN_METEO_PROXY_KEY=key), \
                    self.assertRaises(ServiceConfigurationError) as ctx:
                clients.get_weather_client()
            self.assertNotIn(PROXY_KEY, str(ctx.exception))


@override_settings(OPEN_METEO_PROXY_URL=PROXY_URL, OPEN_METEO_PROXY_KEY='')
class ProxyMisconfigurationApiTests(NoNetworkMixin, SimpleTestCase):
    """Half a proxy configuration fails clearly; it never silently falls back to direct access."""

    def setUp(self):
        super().setUp()
        get_heatmap_cache().clear()
        self.addCleanup(get_heatmap_cache().clear)
        p = mock.patch('routing.views.timezone.now', return_value=datetime(2026, 12, 1, 10, tzinfo=UTC))
        p.start()
        self.addCleanup(p.stop)

    def test_heatmap_returns_503_service_not_configured(self):
        body = {
            'departure_time': '2026-12-01T10:20:00Z',
            'load_lb': 35000,
            'corridor': [[[-87.65, 41.85], [-87.25, 41.55]]],
            'simplification_tolerance_deg': 0.001,
        }
        response = self.client.post(reverse('corridor-heatmap'), data=json.dumps(body),
                                    content_type='application/json')
        self.assertEqual(response.status_code, 503)
        error = response.json()['error']
        self.assertEqual(error['code'], 'service_not_configured')
        self.assertEqual(error['service'], 'Open-Meteo')
