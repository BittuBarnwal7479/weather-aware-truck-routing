"""Open-Meteo client, unit conversion and forecast-hour selection (mocked HTTP)."""

from datetime import UTC, datetime
from decimal import Decimal as D
from unittest import TestCase

import requests

from routing.risk import RiskLevel as L, classify_checkpoint
from routing.services.errors import (
    ExternalServiceError,
    ForecastUnavailableError,
    InvalidResponseError,
    RateLimitedError,
    UpstreamRequestRejectedError,
)
from routing.services.geo import Coordinate
from routing.services.open_meteo import (
    OpenMeteoClient,
    cm_to_inches,
    forecast_hour_for,
    kmh_to_mph,
    last_forecast_hour,
    mm_to_inches,
)

from .fakes import FakeResponse, FakeSession, NoNetworkTestCase, open_meteo_location

H0 = datetime(2026, 12, 1, 12, tzinfo=UTC)
T0 = int(H0.timestamp())
P1 = Coordinate(lat=41.88, lon=-87.63)
P2 = Coordinate(lat=39.1, lon=-84.51)


def location(location_id=None, **overrides):
    values = dict(
        times=[T0, T0 + 3600],
        wind_kmh=[10.0, 20.0],
        rain_mm=[0.0, 1.0],
        showers_mm=[0.0, 0.5],
        snow_cm=[0.0, 0.0],
    )
    values.update(overrides)
    entry = open_meteo_location(**values)
    if location_id:  # live responses omit location_id for index 0
        entry['location_id'] = location_id
    return entry


class UnitConversionTests(TestCase):
    def test_exact_conversions(self):
        self.assertEqual(kmh_to_mph(D('1.609344')), 1)
        self.assertEqual(mm_to_inches(D('25.4')), 1)
        self.assertEqual(cm_to_inches(D('2.54')), 1)

    def test_converted_values_land_exactly_on_official_boundaries(self):
        # These metric values equal the official thresholds exactly. Float
        # division would risk landing just below a boundary.
        self.assertEqual(kmh_to_mph(88.51392), 55)  # 55 mph -> No Travel
        self.assertEqual(kmh_to_mph(56.32704), 35)  # 35 mph -> High
        self.assertEqual(mm_to_inches(6.35), D('0.25'))  # 0.25 in -> High
        self.assertEqual(mm_to_inches(2.54), D('0.1'))
        self.assertEqual(cm_to_inches(1.27), D('0.5'))  # 0.5 in -> Moderate
        self.assertEqual(cm_to_inches(7.62), 3)  # 3.0 in -> Severe, not No Travel

    def test_rejects_negative_values(self):
        for fn in (kmh_to_mph, mm_to_inches, cm_to_inches):
            with self.subTest(fn=fn.__name__), self.assertRaises(ValueError):
                fn(-0.1)


class ForecastHourTests(TestCase):
    def test_rounds_up_to_the_hour_whose_window_contains_the_eta(self):
        cases = (
            (datetime(2026, 12, 1, 13, 0, tzinfo=UTC), datetime(2026, 12, 1, 13, tzinfo=UTC)),
            (datetime(2026, 12, 1, 13, 0, 1, tzinfo=UTC), datetime(2026, 12, 1, 14, tzinfo=UTC)),
            (datetime(2026, 12, 1, 13, 40, tzinfo=UTC), datetime(2026, 12, 1, 14, tzinfo=UTC)),
            (datetime(2026, 12, 31, 23, 30, tzinfo=UTC), datetime(2027, 1, 1, 0, tzinfo=UTC)),
        )
        for eta, expected in cases:
            with self.subTest(eta=eta):
                self.assertEqual(forecast_hour_for(eta), expected)

    def test_approved_examples(self):
        # #18 as approved: 10:20 -> 11:00, exactly 11:00 -> 11:00.
        self.assertEqual(
            forecast_hour_for(datetime(2026, 12, 1, 10, 20, tzinfo=UTC)),
            datetime(2026, 12, 1, 11, tzinfo=UTC),
        )
        self.assertEqual(
            forecast_hour_for(datetime(2026, 12, 1, 11, 0, tzinfo=UTC)),
            datetime(2026, 12, 1, 11, tzinfo=UTC),
        )

    def test_between_hours_never_rounds_down(self):
        for minute, second in ((0, 1), (1, 0), (29, 59), (30, 0), (59, 59)):
            with self.subTest(minute=minute, second=second):
                eta = datetime(2026, 12, 1, 10, minute, second, tzinfo=UTC)
                self.assertEqual(forecast_hour_for(eta), datetime(2026, 12, 1, 11, tzinfo=UTC))

    def test_sub_second_after_the_hour_rounds_up(self):
        eta = datetime(2026, 12, 1, 11, 0, 0, 1, tzinfo=UTC)
        self.assertEqual(forecast_hour_for(eta), datetime(2026, 12, 1, 12, tzinfo=UTC))

    def test_converts_other_timezones_to_utc(self):
        from datetime import timedelta, timezone
        eta = datetime(2026, 12, 1, 7, 30, tzinfo=timezone(timedelta(hours=-6)))
        self.assertEqual(forecast_hour_for(eta), datetime(2026, 12, 1, 14, tzinfo=UTC))

    def test_rejects_naive_datetime(self):
        with self.assertRaises(ValueError):
            forecast_hour_for(datetime(2026, 12, 1, 13))

    def test_last_forecast_hour_is_16_days_from_midnight_utc(self):
        now = datetime(2026, 12, 1, 15, 45, tzinfo=UTC)
        self.assertEqual(last_forecast_hour(now), datetime(2026, 12, 16, 23, tzinfo=UTC))


class OpenMeteoRequestTests(NoNetworkTestCase):
    def test_batched_request_parameters(self):
        session = FakeSession(FakeResponse(200, [location(), location(location_id=1)]))
        OpenMeteoClient(session=session, timeout_s=5).fetch_hourly([P1, P2], H0, H0)
        params = session.calls[0]['params']
        self.assertEqual(session.calls[0]['url'], 'https://api.open-meteo.com/v1/forecast')
        self.assertEqual(params['latitude'], '41.88000,39.10000')
        self.assertEqual(params['longitude'], '-87.63000,-84.51000')
        self.assertEqual(params['hourly'], 'wind_speed_10m,rain,showers,snowfall')
        self.assertEqual(params['timezone'], 'GMT')
        self.assertEqual(params['timeformat'], 'unixtime')
        self.assertEqual(params['start_hour'], '2026-12-01T12:00')
        self.assertEqual(params['end_hour'], '2026-12-01T12:00')
        self.assertNotIn('wind_speed_unit', params)  # defaults (km/h, mm, cm) on purpose
        self.assertNotIn('precipitation_unit', params)
        self.assertEqual(session.calls[0]['timeout'], 5)

    def test_splits_points_into_batches_and_keeps_order(self):
        points = [Coordinate(lat=i, lon=i) for i in range(5)]
        session = FakeSession(
            FakeResponse(200, [location(wind_kmh=[i, i], location_id=i % 2) for i in range(2)]),
            FakeResponse(200, [location(wind_kmh=[i, i], location_id=i % 2) for i in range(2, 4)]),
            FakeResponse(200, location(wind_kmh=[4, 4])),  # single location: plain object
        )
        result = OpenMeteoClient(session=session, batch_size=2).fetch_hourly(points, H0, H0)
        self.assertEqual(len(session.calls), 3)
        self.assertEqual([f.coordinate for f in result], points)
        self.assertEqual([f.hourly['wind_speed_10m'][0] for f in result], [0, 1, 2, 3, 4])

    def test_rejects_reversed_window(self):
        with self.assertRaises(ValueError):
            OpenMeteoClient(session=FakeSession()).fetch_hourly([P1], H0, datetime(2020, 1, 1, tzinfo=UTC))


class OpenMeteoConditionsTests(NoNetworkTestCase):
    def forecast(self, **overrides):
        session = FakeSession(FakeResponse(200, location(**overrides)))
        return OpenMeteoClient(session=session).fetch_hourly([P1], H0, H0)[0]

    def test_converts_to_official_units_and_adds_showers_to_rain(self):
        c = self.forecast().conditions_at(datetime(2026, 12, 1, 13, tzinfo=UTC))
        self.assertEqual(c.wind_mph, D('20') / D('1.609344'))
        self.assertEqual(c.rain_in_hr, D('1.5') / D('25.4'))
        self.assertEqual(c.snow_in_hr, 0)

    def test_reads_values_at_the_selected_hour_only(self):
        # Hour 12:00 and 13:00 differ; each hour returns only its own values.
        f = self.forecast()
        self.assertEqual(f.conditions_at(H0).rain_in_hr, 0)
        self.assertEqual(f.conditions_at(datetime(2026, 12, 1, 13, tzinfo=UTC)).rain_in_hr,
                         D('1.5') / D('25.4'))


class RainPlusShowersTests(NoNetworkTestCase):
    """#19: rain_in_hr = (rain_mm + showers_mm) / 25.4, each counted once."""

    def conditions(self, rain, showers, snow=0.0, extra=None):
        body = location(rain_mm=[rain, 0], showers_mm=[showers, 0], snow_cm=[snow, 0])
        body['hourly'].update(extra or {})
        f = OpenMeteoClient(session=FakeSession(FakeResponse(200, body))).fetch_hourly([P1], H0, H0)[0]
        return f.conditions_at(H0)

    def test_sum_is_converted_once_to_inches(self):
        c = self.conditions(rain=1.27, showers=1.27)  # 2.54 mm
        self.assertEqual(c.rain_in_hr, D('0.1'))

    def test_each_alone_moderate_combined_high(self):
        # 3.175 mm = 0.125 in each (Moderate); combined 6.35 mm = 0.25 in (High).
        self.assertEqual(classify_checkpoint(self.conditions(3.175, 0), 0), L.MODERATE)
        self.assertEqual(classify_checkpoint(self.conditions(0, 3.175), 0), L.MODERATE)
        combined = self.conditions(3.175, 3.175)
        self.assertEqual(combined.rain_in_hr, D('0.25'))
        self.assertEqual(classify_checkpoint(combined, 0), L.HIGH)

    def test_combined_boundaries(self):
        cases = (
            (12.7, 12.7, D('1.0'), L.SEVERE),  # exactly 1.00 in -> Severe (#3)
            (12.7, 12.8, D('25.5') / D('25.4'), L.NO_TRAVEL),  # above 1.00 in
            (6.35, 6.35, D('0.5'), L.SEVERE),
            (1.27, 1.2699, D('2.5399') / D('25.4'), L.LOW),  # just below 0.10 in
        )
        for rain, showers, expected_in, expected_level in cases:
            with self.subTest(rain=rain, showers=showers):
                c = self.conditions(rain, showers)
                self.assertEqual(c.rain_in_hr, expected_in)
                self.assertEqual(classify_checkpoint(c, 0), expected_level)

    def test_no_double_counting(self):
        # Rain only, showers only: each counted exactly once.
        self.assertEqual(self.conditions(2.54, 0).rain_in_hr, D('0.1'))
        self.assertEqual(self.conditions(0, 2.54).rain_in_hr, D('0.1'))
        # Snowfall is not added to rain, and rain is not added to snow.
        c = self.conditions(2.54, 0, snow=2.54)
        self.assertEqual(c.rain_in_hr, D('0.1'))
        self.assertEqual(c.snow_in_hr, 1)
        # A `precipitation` total in the response (rain + showers + snow) is ignored.
        c = self.conditions(2.54, 2.54, extra={'precipitation': [999.0, 0]})
        self.assertEqual(c.rain_in_hr, D('0.2'))

    def test_negative_showers_rejected(self):
        with self.assertRaises(InvalidResponseError):
            self.conditions(1.0, -0.1)


class OpenMeteoForecastValueTests(NoNetworkTestCase):
    def forecast(self, **overrides):
        session = FakeSession(FakeResponse(200, location(**overrides)))
        return OpenMeteoClient(session=session).fetch_hourly([P1], H0, H0)[0]

    def test_conditions_feed_the_risk_engine(self):
        f = self.forecast(wind_kmh=[88.51392, 0], rain_mm=[0, 0], showers_mm=[0, 0])
        self.assertEqual(classify_checkpoint(f.conditions_at(H0), 0), L.NO_TRAVEL)

    def test_missing_hour_is_not_substituted(self):
        f = self.forecast()
        with self.assertRaises(ForecastUnavailableError):
            f.conditions_at(datetime(2026, 12, 1, 15, tzinfo=UTC))

    def test_null_values_are_not_substituted(self):
        for field in ('wind_kmh', 'rain_mm', 'showers_mm', 'snow_cm'):
            with self.subTest(field=field):
                f = self.forecast(**{field: [None, 1.0]})
                with self.assertRaises(ForecastUnavailableError):
                    f.conditions_at(H0)
                f.conditions_at(datetime(2026, 12, 1, 13, tzinfo=UTC))  # other hour still fine

    def test_negative_value_is_invalid(self):
        f = self.forecast(rain_mm=[-1.0, 0.0])
        with self.assertRaises(InvalidResponseError):
            f.conditions_at(H0)


class OpenMeteoErrorTests(NoNetworkTestCase):
    def fetch(self, *responses, points=(P1,)):
        return OpenMeteoClient(session=FakeSession(*responses)).fetch_hourly(list(points), H0, H0)

    def test_invalid_responses(self):
        imperial = {'time': 'unixtime', 'wind_speed_10m': 'mph', 'rain': 'inch',
                    'showers': 'inch', 'snowfall': 'inch'}
        cases = {
            'not json': FakeResponse(200, raw_text='oops'),
            'wrong units': FakeResponse(200, location(units=imperial)),
            'missing hourly': FakeResponse(200, {'hourly_units': {}}),
            'short array': FakeResponse(200, location(rain_mm=[0.0])),
            'iso times': FakeResponse(200, location(times=['2026-12-01T12:00', '2026-12-01T13:00'])),
            'count mismatch': FakeResponse(200, [location(), location()]),
            'error flag': FakeResponse(200, {'error': True, 'reason': 'x'}),
            'scalar body': FakeResponse(200, 42),
        }
        for name, response in cases.items():
            with self.subTest(case=name), self.assertRaises(InvalidResponseError):
                self.fetch(response)

    def test_api_error_400_includes_reason(self):
        body = {'error': True, 'reason': 'Parameter start_hour is out of range'}
        with self.assertRaises(UpstreamRequestRejectedError) as ctx:
            self.fetch(FakeResponse(400, body))
        self.assertIn('out of range', str(ctx.exception))

    def test_rate_limited(self):
        with self.assertRaises(RateLimitedError):
            self.fetch(FakeResponse(429, {'error': True, 'reason': 'Too many requests'}))

    def test_server_and_network_errors(self):
        for item in (FakeResponse(502, raw_text='bad gateway'), requests.Timeout()):
            with self.subTest(item=type(item).__name__), self.assertRaises(ExternalServiceError):
                self.fetch(item)


class MultiLocationAssociationTests(NoNetworkTestCase):
    """#44: each response entry must belong to the cell at its position, or the response is rejected."""

    # Two neighbouring 0.1-degree cells, as in the heatmap grid.
    A = Coordinate(lat=41.85, lon=-87.65)
    B = Coordinate(lat=41.95, lon=-87.65)

    def entry(self, wind, grid=None, location_id=None):
        coords = {} if grid is None else {'lat': grid[0], 'lon': grid[1]}
        e = open_meteo_location([T0], [wind], [0.0], [0.0], [0.0], **coords)
        if location_id is not None:
            e['location_id'] = location_id
        return e

    def fetch(self, entries, points=None):
        session = FakeSession(FakeResponse(200, entries))
        return OpenMeteoClient(session=session).fetch_hourly(points or [self.A, self.B], H0, H0)

    def test_swapped_nearby_locations_without_ids_are_rejected(self):
        # Grid points as returned live (a few km from the request), but in swapped order.
        a_grid, b_grid = (41.85271, -87.65361), (41.962704, -87.67416)
        with self.assertRaises(InvalidResponseError):
            self.fetch([self.entry(20.0, b_grid), self.entry(10.0, a_grid)])
        # Both are well within the old 1-degree check, which could not catch this.
        self.assertLess(abs(b_grid[0] - self.A.lat), 1.0)

    def test_swapped_nearby_locations_with_ids_are_rejected(self):
        a_grid, b_grid = (41.85271, -87.65361), (41.962704, -87.67416)
        with self.assertRaises(InvalidResponseError):
            self.fetch([self.entry(20.0, b_grid, location_id=1), self.entry(10.0, a_grid)])

    def test_correct_order_with_live_style_ids_is_accepted(self):
        a_grid, b_grid = (41.85271, -87.65361), (41.962704, -87.67416)
        result = self.fetch([self.entry(10.0, a_grid), self.entry(20.0, b_grid, location_id=1)])
        self.assertEqual([f.hourly['wind_speed_10m'][0] for f in result], [10.0, 20.0])
        self.assertEqual(result[1].model_coordinate, Coordinate(lat=b_grid[0], lon=b_grid[1]))

    def test_correct_order_without_ids_is_accepted_when_unambiguous(self):
        result = self.fetch([self.entry(10.0, (41.852, -87.654)), self.entry(20.0, (41.948, -87.66))])
        self.assertEqual([f.hourly['wind_speed_10m'][0] for f in result], [10.0, 20.0])

    def test_ids_must_match_positions_exactly(self):
        for ids in ((None, 2), (1, None), (0, 0), (None, True), (None, '1')):
            with self.subTest(ids=ids):
                with self.assertRaises(InvalidResponseError):
                    self.fetch([self.entry(10.0, location_id=ids[0]), self.entry(20.0, location_id=ids[1])])

    def test_three_way_permutation_with_ids_is_rejected(self):
        c = Coordinate(lat=41.85, lon=-87.55)
        with self.assertRaises(InvalidResponseError):
            self.fetch([self.entry(1.0), self.entry(3.0, location_id=2), self.entry(2.0, location_id=1)],
                       points=[self.A, self.B, c])

    def test_no_ids_and_no_coordinates_cannot_be_matched(self):
        with self.assertRaises(InvalidResponseError):
            self.fetch([self.entry(10.0), self.entry(20.0)])

    def test_ambiguous_grid_point_without_ids_is_rejected_not_guessed(self):
        # A coarse grid point for A that lies nearer to B: cannot be matched safely.
        with self.assertRaises(InvalidResponseError):
            self.fetch([self.entry(10.0, (41.91, -87.65)), self.entry(20.0, (41.96, -87.65))])

    def test_ids_are_trusted_over_geometry(self):
        # With correct ids, a coarse grid point nearer the neighbour is still accepted.
        result = self.fetch([self.entry(10.0, (41.91, -87.65)), self.entry(20.0, (41.96, -87.65), location_id=1)])
        self.assertEqual(len(result), 2)

    def test_single_location_needs_no_matching(self):
        session = FakeSession(FakeResponse(200, self.entry(10.0)))
        self.assertEqual(len(OpenMeteoClient(session=session).fetch_hourly([self.A], H0, H0)), 1)
