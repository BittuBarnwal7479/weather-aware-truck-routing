"""Heatmap time window, 16-day boundary, per-variable nulls, ordering (#35, #37)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from routing.risk import RiskLevel as L
from routing.services.errors import ForecastUnavailableError, InvalidResponseError
from routing.services.geo import Coordinate
from routing.services.heatmap import HEATMAP_HOURS, build_heatmap, heatmap_hours
from routing.services.open_meteo import OpenMeteoClient

from .fakes import FakeResponse, FakeSession, NoNetworkTestCase, RangeWeather, open_meteo_location

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
LINE = [(-87.65, 41.85), (-87.55, 41.85)]  # 2 cells wide at 0.1 -> 4 x 3 grid


def calm(point, hour):
    return (0.0, 0.0, 0.0, 0.0)


def build(weather, departure=datetime(2026, 12, 1, 10, 20, tzinfo=UTC), load=20_000, now=NOW, lines=None):
    return build_heatmap(lines=lines or [LINE], tolerance_deg=0.0, departure=departure,
                         load_lb=load, weather=weather, now=now)


class TimeAlignmentTests(NoNetworkTestCase):
    def test_start_is_departure_rounded_up_to_the_utc_hour(self):
        hours = heatmap_hours(datetime(2026, 12, 1, 10, 20, tzinfo=UTC))
        self.assertEqual(len(hours), 49)
        self.assertEqual(hours[0], datetime(2026, 12, 1, 11, tzinfo=UTC))
        self.assertEqual(hours[-1], datetime(2026, 12, 3, 11, tzinfo=UTC))
        self.assertTrue(all(b - a == timedelta(hours=1) for a, b in zip(hours, hours[1:])))

    def test_departure_exactly_on_the_hour_starts_there(self):
        self.assertEqual(heatmap_hours(datetime(2026, 12, 1, 11, tzinfo=UTC))[0], datetime(2026, 12, 1, 11, tzinfo=UTC))

    def test_offsets_convert_to_utc(self):
        from datetime import timezone
        local = datetime(2026, 12, 1, 4, 20, tzinfo=timezone(timedelta(hours=-6)))
        self.assertEqual(heatmap_hours(local)[0], datetime(2026, 12, 1, 11, tzinfo=UTC))

    def test_one_fetch_for_the_whole_window(self):
        weather = RangeWeather(calm)
        result = build(weather)
        self.assertEqual(len(weather.requests), 1)
        points, start, end = weather.requests[0]
        self.assertEqual((start, end), (result.hours[0], result.hours[-1]))
        self.assertEqual(len(points), len(result.cells))

    def test_each_hour_reads_its_own_value(self):
        # Wind (km/h) equal to the hour offset, so any misalignment would show.
        start = datetime(2026, 12, 1, 11, tzinfo=UTC)

        def by_hour(point, hour):
            return (float((hour - start).total_seconds() // 3600), 0.0, 0.0, 0.0)

        result = build(RangeWeather(by_hour))
        km_per_mile = D('1.609344')
        self.assertEqual(result.cells[0].values['wind_mph'], [D(h) / km_per_mile for h in range(49)])


class ForecastRangeTests(NoNetworkTestCase):
    def test_hours_beyond_16_days_are_not_requested_and_stay_null(self):
        # last forecast hour for NOW is 2026-12-16 23:00. Departure 2026-12-15 12:00
        # -> hours to 2026-12-17 12:00; the last 13 are out of range.
        weather = RangeWeather(calm)
        result = build(weather, departure=datetime(2026, 12, 15, 12, tzinfo=UTC))
        beyond = result.beyond_forecast_range
        self.assertEqual(beyond.count(True), 13)
        self.assertEqual(beyond[:36], [False] * 36)
        _, start, end = weather.requests[0]
        self.assertEqual(end, datetime(2026, 12, 16, 23, tzinfo=UTC))
        for cell in result.cells:
            for name in ('wind_mph', 'rain_in_hr', 'snow_in_hr'):
                self.assertEqual(cell.values[name][36:], [None] * 13)
                self.assertEqual(cell.levels[name][36:], [None] * 13)
        self.assertEqual(result.available['wind_mph'][36:], [False] * 13)

    def test_window_entirely_out_of_range_fails_before_fetching(self):
        weather = RangeWeather(calm)
        with self.assertRaises(ForecastUnavailableError):
            build(weather, departure=datetime(2026, 12, 17, 0, 30, tzinfo=UTC))
        self.assertEqual(weather.requests, [])


class PerVariableMissingTests(NoNetworkTestCase):
    """#37: a missing variable never hides the others, and is never filled in."""

    def test_missing_rain_keeps_wind_and_snow(self):
        def no_rain_at_hour_2(point, hour):
            missing = hour == datetime(2026, 12, 1, 13, tzinfo=UTC)
            return (16.09344, None if missing else 2.54, 0.0, 1.27)

        result = build(RangeWeather(no_rain_at_hour_2))
        cell = result.cells[0]
        self.assertIsNone(cell.values['rain_in_hr'][2])
        self.assertIsNone(cell.levels['rain_in_hr'][2])
        self.assertEqual(cell.values['wind_mph'][2], D(10))
        self.assertEqual(cell.values['snow_in_hr'][2], D('0.5'))
        self.assertEqual(cell.levels['snow_in_hr'][2], L.MODERATE)
        self.assertEqual(cell.values['rain_in_hr'][1], D('0.1'))
        self.assertFalse(result.available['rain_in_hr'][2])
        self.assertTrue(result.available['wind_mph'][2])
        self.assertTrue(result.available['snow_in_hr'][2])

    def test_missing_showers_makes_rain_missing_not_partial(self):
        result = build(RangeWeather(lambda p, h: (0.0, 2.54, None, 0.0)))
        self.assertEqual(result.cells[0].values['rain_in_hr'], [None] * 49)
        self.assertEqual(result.cells[0].values['wind_mph'][0], 0)

    def test_hour_missing_from_response_is_null_for_every_variable(self):
        class Gappy(RangeWeather):
            def fetch_hourly(self, points, start_hour, end_hour):
                result = super().fetch_hourly(points, start_hour, end_hour)
                gap = int((start_hour + timedelta(hours=5)).timestamp())
                for f in result:
                    del f.times[gap]
                return result

        result = build(Gappy(calm))
        for name in ('wind_mph', 'rain_in_hr', 'snow_in_hr'):
            self.assertIsNone(result.cells[0].values[name][5])
            self.assertEqual(result.cells[0].values[name][4], 0)
            self.assertFalse(result.available[name][5])

    def test_available_if_any_cell_has_a_value(self):
        def only_one_cell(point, hour):
            return (10.0 if point.lat > 41.9 else None, 0.0, 0.0, 0.0)

        result = build(RangeWeather(only_one_cell))
        self.assertTrue(all(result.available['wind_mph']))
        self.assertTrue(any(c.values['wind_mph'][0] is None for c in result.cells))


class ClassificationTests(NoNetworkTestCase):
    def test_wind_levels_are_load_adjusted_rain_and_snow_are_not(self):
        # 80 km/h = 49.7 mph (Severe; > 30,000 lb -> No Travel).
        weather = RangeWeather(lambda p, h: (80.0, 6.35, 0.0, 5.08))
        light = build(weather, load=30_000).cells[0]
        heavy = build(weather, load=30_001).cells[0]
        self.assertEqual(light.levels['wind_mph'][0], L.SEVERE)
        self.assertEqual(heavy.levels['wind_mph'][0], L.NO_TRAVEL)
        for cell in (light, heavy):
            self.assertEqual(cell.levels['rain_in_hr'][0], L.HIGH)  # 0.25 in/hr
            self.assertEqual(cell.levels['snow_in_hr'][0], L.SEVERE)  # 2.0 in/hr


class MultiLocationOrderingTests(NoNetworkTestCase):
    """Real OpenMeteoClient with a fake HTTP session: responses are matched by position."""

    def client_for(self, entries_by_batch):
        session = FakeSession(*[FakeResponse(200, entries) for entries in entries_by_batch])
        return OpenMeteoClient(session=session, batch_size=3), session

    def test_values_land_on_the_right_cells_across_batches(self):
        hours = heatmap_hours(datetime(2026, 12, 1, 10, 20, tzinfo=UTC))
        times = [int(h.timestamp()) for h in hours]
        # 12 cells -> batches of 3; Open-Meteo echoes the grid point it used.
        _, cells = __import__('routing.services.heatmap_grid', fromlist=['build_grid']).build_grid([LINE])
        batches, k = [], 0
        for i in range(0, len(cells), 3):
            batch = []
            for c in cells[i:i + 3]:
                lat, lon = c.center
                e = open_meteo_location(times, [float(k)] * 49, [0.0] * 49, [0.0] * 49,
                                        [0.0] * 49, lat=lat + 0.01, lon=lon - 0.01)
                if len(batch):
                    e['location_id'] = len(batch)  # live style: omitted for index 0
                batch.append(e)
                k += 1
            batches.append(batch)
        client, session = self.client_for(batches)
        result = build(client)
        self.assertEqual([c.values['wind_mph'][0] for c in result.cells],
                         [D(i) / D('1.609344') for i in range(len(cells))])
        self.assertEqual(len(session.calls), len(batches))
        first = result.cells[0]
        self.assertAlmostEqual(first.model_coordinate.lat, first.cell.center[0] + 0.01)

    def test_mis_ordered_response_is_rejected(self):
        hours = heatmap_hours(datetime(2026, 12, 1, 10, 20, tzinfo=UTC))
        times = [int(h.timestamp()) for h in hours]
        wrong = [open_meteo_location(times, [0.0] * 49, [0.0] * 49, [0.0] * 49, [0.0] * 49, lat=0.0, lon=0.0)
                 for _ in range(3)]
        client, _ = self.client_for([wrong] * 4)
        with self.assertRaises(InvalidResponseError):
            build(client)

    def test_values_at_uses_the_existing_conversions(self):
        times = [int(datetime(2026, 12, 1, 11, tzinfo=UTC).timestamp())]
        entry = open_meteo_location(times, [88.51392], [3.175], [3.175], [7.62])
        f = OpenMeteoClient(session=FakeSession(FakeResponse(200, entry))).fetch_hourly(
            [Coordinate(lat=41.85, lon=-87.65)], datetime(2026, 12, 1, 11, tzinfo=UTC),
            datetime(2026, 12, 1, 11, tzinfo=UTC))[0]
        v = f.values_at(datetime(2026, 12, 1, 11, tzinfo=UTC))
        self.assertEqual((v.wind_mph, v.rain_in_hr, v.snow_in_hr), (D(55), D('0.25'), D(3)))
        self.assertEqual(f.conditions_at(datetime(2026, 12, 1, 11, tzinfo=UTC)).wind_mph, v.wind_mph)

    def test_hours_length_constant(self):
        self.assertEqual(HEATMAP_HOURS, 49)
