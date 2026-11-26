"""Heatmap response cache: keys, expiry, bounds, single-flight, and API behaviour."""

import gzip
import json
import threading
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from unittest import TestCase, mock

from routing.services.errors import ExternalServiceError, InvalidResponseError, RateLimitedError
from routing.services.heatmap_cache import BoundedTTLCache, get_heatmap_cache, heatmap_cache_key

from .fakes import RangeWeather
from .test_heatmap_api import HeatmapApiTestCase, payload


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def key(**overrides):
    args = dict(
        start_hour=datetime(2026, 12, 1, 11, tzinfo=UTC),
        load_lb=D(35000),
        lines=[[(-87.65, 41.85), (-87.25, 41.55)]],
        tolerance_deg=0.001,
        forecast_horizon=datetime(2026, 12, 16, 23, tzinfo=UTC),
    )
    args.update(overrides)
    return heatmap_cache_key(**args)


class CacheKeyTests(TestCase):
    def test_deterministic(self):
        self.assertEqual(key(), key())
        self.assertRegex(key(), r'^heatmap:v1:[0-9a-f]{64}$')  # hash only, no request data

    def test_equivalent_requests_share_a_key(self):
        from datetime import timezone
        same_instant = datetime(2026, 12, 1, 5, tzinfo=timezone(timedelta(hours=-6)))
        self.assertEqual(key(), key(start_hour=same_instant))
        self.assertEqual(key(), key(load_lb=D('35000.0')))
        self.assertEqual(key(), key(load_lb=D('3.5E+4')))
        self.assertEqual(key(lines=[[(0.0, 1.0), (2.0, 3.0)]]), key(lines=[[(-0.0, 1), (2, 3.0)]]))
        self.assertEqual(key(tolerance_deg=0), key(tolerance_deg=0.0))

    def test_every_input_changes_the_key(self):
        base = key()
        changed = [
            key(start_hour=datetime(2026, 12, 1, 12, tzinfo=UTC)),
            key(load_lb=D(35001)),
            key(lines=[[(-87.65, 41.85), (-87.25, 41.5500001)]]),
            key(lines=[[(-87.25, 41.55), (-87.65, 41.85)]]),  # reversed line
            key(lines=[[(-87.65, 41.85), (-87.25, 41.55)], [(-87.65, 41.85), (-87.25, 41.55)]]),
            key(tolerance_deg=0.002),
            key(forecast_horizon=datetime(2026, 12, 17, 23, tzinfo=UTC)),
        ]
        self.assertNotIn(base, changed)
        self.assertEqual(len(set(changed)), len(changed))


class BoundedTTLCacheTests(TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.cache = BoundedTTLCache(ttl_s=900, max_entries=3, wait_s=5, clock=self.clock)
        self.calls = 0

    def compute(self, value=b'v', cacheable=True):
        def fn():
            self.calls += 1
            return value, cacheable
        return fn

    def test_miss_then_hit(self):
        self.assertEqual(self.cache.get_or_compute('k', self.compute(b'a')), (b'a', 'miss'))
        self.assertEqual(self.cache.get_or_compute('k', self.compute(b'b')), (b'a', 'hit'))
        self.assertEqual(self.calls, 1)

    def test_expired_entries_are_recomputed(self):
        self.cache.get_or_compute('k', self.compute(b'a'))
        self.clock.t += 899.9
        self.assertEqual(self.cache.get_or_compute('k', self.compute(b'b'))[1], 'hit')
        self.clock.t += 0.1  # exactly 900 s after storing
        self.assertEqual(self.cache.get_or_compute('k', self.compute(b'b')), (b'b', 'miss'))
        self.assertEqual(self.calls, 2)

    def test_capacity_is_bounded_and_least_recently_used_is_evicted(self):
        for k in ('a', 'b', 'c'):
            self.cache.get_or_compute(k, self.compute(k.encode()))
        self.cache.get_or_compute('a', self.compute())  # touch a: b is now the oldest
        self.cache.get_or_compute('d', self.compute(b'd'))
        self.assertEqual(len(self.cache), 3)
        self.assertEqual(self.cache.get_or_compute('b', self.compute(b'b2'))[1], 'miss')
        self.assertEqual(self.cache.get_or_compute('a', self.compute())[1], 'hit')
        for i in range(100):
            self.cache.get_or_compute(f'x{i}', self.compute())
        self.assertEqual(len(self.cache), 3)

    def test_expired_entries_are_dropped_on_store(self):
        self.cache.get_or_compute('a', self.compute())
        self.clock.t += 1000
        self.cache.get_or_compute('b', self.compute())
        self.assertEqual(len(self.cache), 1)

    def test_uncacheable_results_are_returned_but_not_stored(self):
        self.assertEqual(self.cache.get_or_compute('k', self.compute(b'a', cacheable=False)), (b'a', 'miss'))
        self.assertEqual(self.cache.get_or_compute('k', self.compute(b'b')), (b'b', 'miss'))
        self.assertEqual(self.calls, 2)

    def test_exceptions_are_not_cached(self):
        def boom():
            self.calls += 1
            raise RuntimeError('upstream down')
        with self.assertRaises(RuntimeError):
            self.cache.get_or_compute('k', boom)
        self.assertEqual(len(self.cache), 0)
        self.assertEqual(self.cache.get_or_compute('k', self.compute(b'ok')), (b'ok', 'miss'))

    def test_rejects_unbounded_configuration(self):
        with self.assertRaises(ValueError):
            BoundedTTLCache(ttl_s=900, max_entries=0)


class SingleFlightTests(TestCase):
    def run_in_thread(self, fn):
        result = {}
        thread = threading.Thread(target=lambda: result.setdefault('value', fn()))
        thread.start()
        return thread, result

    def test_concurrent_identical_requests_compute_once(self):
        cache = BoundedTTLCache(ttl_s=900, max_entries=4, wait_s=5)
        started, release = threading.Event(), threading.Event()
        calls = []

        def slow():
            calls.append(1)
            started.set()
            release.wait(5)
            return b'result', True

        leader, leader_result = self.run_in_thread(lambda: cache.get_or_compute('k', slow))
        started.wait(5)
        followers = [self.run_in_thread(lambda: cache.get_or_compute('k', slow)) for _ in range(3)]
        release.set()
        leader.join(5)
        for thread, _ in followers:
            thread.join(5)
        self.assertEqual(len(calls), 1)
        self.assertEqual(leader_result['value'], (b'result', 'miss'))
        self.assertEqual([r['value'] for _, r in followers], [(b'result', 'shared')] * 3)

    def test_followers_share_the_leaders_error_without_calling_upstream(self):
        cache = BoundedTTLCache(ttl_s=900, max_entries=4, wait_s=5)
        started, release = threading.Event(), threading.Event()
        calls = []

        def leader_fn():
            calls.append('leader')
            started.set()
            release.wait(5)
            raise RateLimitedError('Open-Meteo', '60')

        def follower_fn():
            calls.append('follower')
            return b'never', True

        def capture(fn):
            try:
                return cache.get_or_compute('k', fn)
            except RateLimitedError as exc:
                return exc

        leader, leader_result = self.run_in_thread(lambda: capture(leader_fn))
        started.wait(5)
        followers = [self.run_in_thread(lambda: capture(follower_fn)) for _ in range(3)]
        release.set()
        for thread, _ in [(leader, leader_result), *followers]:
            thread.join(5)
        self.assertEqual(calls, ['leader'])  # no duplicate upstream work during a failure
        self.assertIsInstance(leader_result['value'], RateLimitedError)
        self.assertTrue(all(isinstance(r['value'], RateLimitedError) for _, r in followers))
        self.assertEqual(len(cache), 0)  # the error is not cached
        self.assertEqual(cache.inflight_count(), 0)
        self.assertEqual(cache.get_or_compute('k', lambda: (b'ok', True)), (b'ok', 'miss'))  # next request retries

    def test_followers_share_an_uncacheable_result_which_is_not_stored(self):
        cache = BoundedTTLCache(ttl_s=900, max_entries=4, wait_s=5)
        started, release = threading.Event(), threading.Event()
        calls = []

        def incomplete():
            calls.append(1)
            started.set()
            release.wait(5)
            return b'partial', False

        leader, leader_result = self.run_in_thread(lambda: cache.get_or_compute('k', incomplete))
        started.wait(5)
        follower, follower_result = self.run_in_thread(lambda: cache.get_or_compute('k', incomplete))
        release.set()
        leader.join(5)
        follower.join(5)
        self.assertEqual(len(calls), 1)
        self.assertEqual(follower_result['value'], (b'partial', 'shared'))
        self.assertEqual(len(cache), 0)
        self.assertEqual(cache.inflight_count(), 0)


class InflightCleanupTests(TestCase):
    """The in-flight slot is released on every path."""

    def test_after_success(self):
        cache = BoundedTTLCache(ttl_s=900, max_entries=4)
        cache.get_or_compute('k', lambda: (b'v', True))
        self.assertEqual(cache.inflight_count(), 0)

    def test_after_uncacheable_success(self):
        cache = BoundedTTLCache(ttl_s=900, max_entries=4)
        cache.get_or_compute('k', lambda: (b'v', False))
        self.assertEqual(cache.inflight_count(), 0)

    def test_after_exceptions_including_upstream_timeouts(self):
        cache = BoundedTTLCache(ttl_s=900, max_entries=4)
        for exc in (ExternalServiceError('Open-Meteo', 'request timed out'), RuntimeError('bug'), KeyboardInterrupt()):
            with self.subTest(exc=type(exc).__name__):
                def boom(exc=exc):
                    raise exc
                with self.assertRaises(type(exc)):
                    cache.get_or_compute('k', boom)
                self.assertEqual(cache.inflight_count(), 0)
                self.assertEqual(len(cache), 0)

    def test_after_a_waiting_request_times_out(self):
        cache = BoundedTTLCache(ttl_s=900, max_entries=4, wait_s=0.05)
        started, release = threading.Event(), threading.Event()

        def slow_leader():
            started.set()
            release.wait(5)
            return b'leader', True

        leader = threading.Thread(target=lambda: cache.get_or_compute('k', slow_leader))
        leader.start()
        started.wait(5)
        # The follower gives up waiting and computes independently.
        self.assertEqual(cache.get_or_compute('k', lambda: (b'follower', True)), (b'follower', 'miss'))
        self.assertEqual(cache.inflight_count(), 1)  # the leader still runs and still owns its slot
        release.set()
        leader.join(5)
        self.assertEqual(cache.inflight_count(), 0)
        self.assertEqual(cache.get_or_compute('k', lambda: (b'x', True))[1], 'hit')

    def test_a_later_request_starts_a_new_flight(self):
        cache = BoundedTTLCache(ttl_s=900, max_entries=4)

        def fail():
            raise RuntimeError('x')

        with self.assertRaises(RuntimeError):
            cache.get_or_compute('k', fail)
        self.assertEqual(cache.get_or_compute('k', lambda: (b'v', True)), (b'v', 'miss'))
        self.assertEqual(cache.inflight_count(), 0)


class ForecastHorizonTests(TestCase):
    """#45: entries never outlive the UTC-midnight horizon change."""

    def horizon_key(self, now):
        from routing.services.open_meteo import last_forecast_hour
        return key(forecast_horizon=last_forecast_hour(now)), last_forecast_hour(now)

    def test_horizon_changes_exactly_at_utc_midnight(self):
        before, h1 = self.horizon_key(datetime(2026, 12, 1, 23, 59, 59, 999999, tzinfo=UTC))
        after, h2 = self.horizon_key(datetime(2026, 12, 2, 0, 0, tzinfo=UTC))
        self.assertEqual(h1, datetime(2026, 12, 16, 23, tzinfo=UTC))
        self.assertEqual(h2, datetime(2026, 12, 17, 23, tzinfo=UTC))
        self.assertNotEqual(before, after)

    def test_same_utc_day_shares_the_horizon(self):
        a, _ = self.horizon_key(datetime(2026, 12, 1, 0, 0, tzinfo=UTC))
        b, _ = self.horizon_key(datetime(2026, 12, 1, 23, 59, tzinfo=UTC))
        self.assertEqual(a, b)

    def test_non_utc_clocks_use_the_utc_date(self):
        from datetime import timezone
        # 18:30 at UTC-6 on Dec 1 is 00:30 UTC on Dec 2.
        local, h_local = self.horizon_key(datetime(2026, 12, 1, 18, 30, tzinfo=timezone(timedelta(hours=-6))))
        utc, h_utc = self.horizon_key(datetime(2026, 12, 2, 0, 30, tzinfo=UTC))
        self.assertEqual((local, h_local), (utc, h_utc))


class HeatmapApiCacheTests(HeatmapApiTestCase):
    def test_second_identical_request_is_served_from_cache(self):
        first = self.post()
        self.assertEqual(first['X-Heatmap-Cache'], 'miss')
        self.assertEqual(len(self.weather.requests), 1)
        second = self.post()
        self.assertEqual(second['X-Heatmap-Cache'], 'hit')
        self.assertEqual(len(self.weather.requests), 1)  # no upstream call
        self.assertEqual(second.content, first.content)
        self.assertEqual(second['Content-Type'], 'application/json')

    def test_equivalent_requests_hit(self):
        self.post()
        line = [[-87.65, 41.85], [-87.25, 41.55], [-86.85, 41.25]]
        same = payload(departure_time='2026-12-01T10:45:00Z',  # same start hour (11:00)
                       load_lb=35000.0, corridor=[line])
        response = self.post(same)
        self.assertEqual(response['X-Heatmap-Cache'], 'hit')
        self.assertEqual(len(self.weather.requests), 1)
        self.assertIn('35000 lb', response.json()['legend']['wind_mph']['load_note'])

    def test_any_change_is_a_miss(self):
        self.post()
        changes = [
            payload(corridor=[[[-87.65, 41.85], [-87.25, 41.55], [-86.85, 41.2]]]),
            payload(departure_time='2026-12-01T11:20:00Z'),  # next start hour
            payload(load_lb=35001),
            payload(simplification_tolerance_deg=0.002),
        ]
        for i, body in enumerate(changes, start=2):
            with self.subTest(change=i):
                self.assertEqual(self.post(body)['X-Heatmap-Cache'], 'miss')
                self.assertEqual(len(self.weather.requests), i)

    def test_expired_entry_triggers_a_fresh_request(self):
        clock = FakeClock()
        with mock.patch.object(get_heatmap_cache(), '_clock', clock):
            self.post()
            clock.t += 899
            self.assertEqual(self.post()['X-Heatmap-Cache'], 'hit')
            clock.t += 1
            self.assertEqual(self.post()['X-Heatmap-Cache'], 'miss')
        self.assertEqual(len(self.weather.requests), 2)

    def test_failed_upstream_requests_are_never_cached(self):
        for exc in (RateLimitedError('Open-Meteo', '60'),
                    InvalidResponseError('Open-Meteo', 'response locations do not match the requested order'),
                    ExternalServiceError('Open-Meteo', 'request timed out')):
            with self.subTest(error=type(exc).__name__):
                get_heatmap_cache().clear()
                self.weather = RangeWeather(lambda p, h: (10.0, 0.0, 0.0, 0.0), error=exc)
                self.assertGreaterEqual(self.post().status_code, 500)
                self.assertEqual(len(get_heatmap_cache()), 0)
                self.weather = RangeWeather(lambda p, h: (10.0, 0.0, 0.0, 0.0))
                ok = self.post()
                self.assertEqual((ok.status_code, ok['X-Heatmap-Cache']), (200, 'miss'))
                self.assertEqual(len(self.weather.requests), 1)

    def test_incomplete_forecasts_are_served_but_not_cached(self):
        self.weather = RangeWeather(lambda p, h: (10.0, None, 0.0, 0.0))  # rain missing everywhere
        first, second = self.post(), self.post()
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertEqual([first['X-Heatmap-Cache'], second['X-Heatmap-Cache']], ['miss', 'miss'])
        self.assertEqual(len(self.weather.requests), 2)
        self.assertEqual(first.json()['cells'][0]['rain_in_hr'][0], None)

    def test_hours_beyond_the_forecast_range_do_not_prevent_caching(self):
        body = payload(departure_time='2026-12-15T12:00:00Z')  # 13 hours past the 16-day range
        self.assertEqual(self.post(body)['X-Heatmap-Cache'], 'miss')
        self.assertEqual(self.post(body)['X-Heatmap-Cache'], 'hit')

    def test_validation_errors_are_not_cached_and_do_not_touch_the_cache(self):
        self.assertEqual(self.post(payload(load_lb=-1)).status_code, 400)
        self.assertEqual(len(get_heatmap_cache()), 0)

    def test_capacity_is_bounded_at_the_api(self):  # default HEATMAP_CACHE_MAX_ENTRIES = 32
        for load in range(40):
            self.post(payload(load_lb=load))
        self.assertEqual(len(get_heatmap_cache()), 32)
        self.assertEqual(get_heatmap_cache().max_entries, 32)

    def test_gzip_applies_to_cached_responses(self):
        self.post()
        hit = self.post(HTTP_ACCEPT_ENCODING='gzip')
        self.assertEqual((hit['X-Heatmap-Cache'], hit['Content-Encoding']), ('hit', 'gzip'))
        self.assertEqual(json.loads(gzip.decompress(hit.content))['cell_count'], self.post().json()['cell_count'])

    def test_no_request_data_or_key_in_headers(self):
        response = self.post()
        headers = ' '.join(f'{k}: {v}' for k, v in response.items())
        self.assertNotIn('heatmap:v1', headers)
        self.assertNotIn('87.65', headers)


class CacheKeyCompletenessTests(HeatmapApiTestCase):
    """Inputs the key normalizes away really do not change the response (computed fresh)."""

    def fresh(self, body):
        get_heatmap_cache().clear()
        response = self.post(body)
        self.assertEqual(response['X-Heatmap-Cache'], 'miss')
        return response.content

    def test_departures_in_the_same_hour_give_identical_responses(self):
        self.assertEqual(self.fresh(payload(departure_time='2026-12-01T10:01:00Z')),
                         self.fresh(payload(departure_time='2026-12-01T11:00:00Z')))
        self.assertEqual(self.fresh(payload(departure_time='2026-12-01T10:20:00Z')),
                         self.fresh(payload(departure_time='2026-12-01T04:20:00-06:00')))

    def test_equal_loads_and_coordinates_give_identical_responses(self):
        self.assertEqual(self.fresh(payload(load_lb=35000)), self.fresh(payload(load_lb=35000.0)))
        self.assertEqual(self.fresh(payload(corridor=[[[-87, 41], [-86, 41]]])),
                         self.fresh(payload(corridor=[[[-87.0, 41.0], [-86.0, 41.0]]])))
        self.assertEqual(self.fresh(payload(simplification_tolerance_deg=0)),
                         self.fresh(payload(simplification_tolerance_deg=0.0)))

    def test_the_horizon_changes_the_response_so_it_must_be_in_the_key(self):
        body = payload(departure_time='2026-12-15T12:00:00Z')
        day1 = json.loads(self.fresh(body))
        with mock.patch('routing.views.timezone.now', return_value=datetime(2026, 12, 2, 0, 0, tzinfo=UTC)):
            get_heatmap_cache().clear()
            day2 = self.post(body).json()
        self.assertNotEqual(day1['beyond_forecast_range'], day2['beyond_forecast_range'])

    def test_a_cached_entry_is_not_served_after_utc_midnight(self):
        body = payload(departure_time='2026-12-15T12:00:00Z')
        with mock.patch('routing.views.timezone.now', return_value=datetime(2026, 12, 1, 23, 59, tzinfo=UTC)):
            self.assertEqual(self.post(body)['X-Heatmap-Cache'], 'miss')
            self.assertEqual(self.post(body)['X-Heatmap-Cache'], 'hit')
        with mock.patch('routing.views.timezone.now', return_value=datetime(2026, 12, 2, 0, 1, tzinfo=UTC)):
            after = self.post(body)
        self.assertEqual(after['X-Heatmap-Cache'], 'miss')
        self.assertEqual(after.json()['beyond_forecast_range'].count(True), 0)
