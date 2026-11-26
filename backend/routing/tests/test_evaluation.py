"""End-to-end trip evaluation with fake clients (no network)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from routing.risk import InvalidRouteError, RiskLevel as L
from routing.services.errors import ForecastUnavailableError, NoRouteFoundError
from routing.services.evaluation import evaluate_trip
from routing.services.geo import METERS_PER_MILE, Coordinate
from routing.services.mapbox import DirectionsRoute
from routing.services.open_meteo import HourlyForecast

from .fakes import NoNetworkTestCase

MILE = float(METERS_PER_MILE)
DEPART = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
ORIGIN = Coordinate(lat=0, lon=0)
DEST = Coordinate(lat=0, lon=1)


def straight_route(route_id, miles, seconds, lat=0.0):
    """A straight east-west route with uniform speed."""
    return DirectionsRoute(
        route_id=route_id,
        distance_m=miles * MILE,
        duration_s=seconds,
        coordinates=[(0.0, lat), (1.0, lat)],
        segment_distances_m=[miles * MILE],
        segment_durations_s=[seconds],
    )


class FakeDirections:
    def __init__(self, routes):
        self.routes = routes
        self.calls = 0

    def fetch_routes(self, origin, destination):
        self.calls += 1
        return self.routes


class FakeWeather:
    """Hourly forecasts for every requested point; weather_for(coordinate, hour) -> metric values."""

    def __init__(self, weather_for, hours=48):
        self.weather_for = weather_for
        self.hours = hours
        self.requests = []

    def fetch_hourly(self, points, start_hour, end_hour):
        self.requests.append((list(points), start_hour, end_hour))
        hours = [DEPART + timedelta(hours=h) for h in range(self.hours)]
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


def calm(point, hour):
    return (0.0, 0.0, 0.0, 0.0)


def evaluate(routes, weather, **kwargs):
    params = dict(origin=ORIGIN, destination=DEST, departure=DEPART, interval_miles=50,
                  load_lb=20_000, directions=FakeDirections(routes), weather=weather, now=NOW)
    params.update(kwargs)
    return evaluate_trip(**params)


class EvaluateTripTests(NoNetworkTestCase):
    def test_checkpoints_etas_and_forecast_hours(self):
        # 110 miles in 2 h 12 min at constant speed: 50 mi = 60 min, 100 mi = 120 min.
        result = evaluate([straight_route('route-1', 110, 7920)], FakeWeather(calm))
        cps = result.routes[0].checkpoints
        self.assertEqual([c.mile for c in cps], [0, 50, 100, D('110')])
        self.assertEqual(
            [c.eta for c in cps],
            [DEPART, DEPART + timedelta(minutes=60), DEPART + timedelta(minutes=120),
             DEPART + timedelta(minutes=132)],
        )
        # ETAs on the hour use that hour; 14:12 rounds up to 15:00 (#18).
        self.assertEqual(
            [c.forecast_hour.hour for c in cps], [12, 13, 14, 15]
        )
        self.assertEqual(result.routes[0].summary.total_miles, D('110'))

    def test_weather_is_taken_at_the_checkpoint_arrival_hour(self):
        # Severe wind (80 km/h ~ 49.7 mph) only at 13:00, when the truck is at mile 50.
        def windy_at_13(point, hour):
            return (80.0 if hour.hour == 13 else 0.0, 0.0, 0.0, 0.0)

        result = evaluate([straight_route('route-1', 100, 7200)], FakeWeather(windy_at_13))
        self.assertEqual([c.level for c in result.routes[0].checkpoints], [L.LOW, L.SEVERE, L.LOW])
        self.assertEqual(result.routes[0].summary.severe_miles, 50)

    def test_load_adjustment_is_applied(self):
        def wind_80(point, hour):
            return (80.0, 0.0, 0.0, 0.0)  # 49.7 mph -> Severe, No Travel above 30,000 lb

        light = evaluate([straight_route('route-1', 100, 7200)], FakeWeather(wind_80), load_lb=30_000)
        heavy = evaluate([straight_route('route-1', 100, 7200)], FakeWeather(wind_80), load_lb=30_001)
        self.assertEqual(light.routes[0].summary.severe_miles, 100)
        self.assertEqual(heavy.routes[0].summary.no_travel_miles, 100)
        self.assertTrue(heavy.ranking.no_safe_route_available)

    def test_routes_are_ranked_by_the_risk_engine(self):
        # route-1 (lat 0) is rainy, route-2 (lat 1) is dry but slower.
        def rain_on_lat0(point, hour):
            return (0.0, 8.0 if point.lat == 0 else 0.0, 0.0, 0.0)  # 8 mm = 0.31 in -> High

        routes = [straight_route('route-1', 100, 7200, lat=0), straight_route('route-2', 100, 9000, lat=1)]
        result = evaluate(routes, FakeWeather(rain_on_lat0))
        self.assertEqual([r.route_id for r in result.routes], ['route-2', 'route-1'])
        self.assertEqual(result.ranking.recommended.route_id, 'route-2')
        self.assertEqual(result.routes[1].summary.high_miles, 100)

    def test_single_batched_weather_call_with_deduplicated_points(self):
        weather = FakeWeather(calm)
        routes = [straight_route('route-1', 100, 7200), straight_route('route-2', 100, 7200)]
        evaluate(routes, weather)
        self.assertEqual(len(weather.requests), 1)
        points, start, end = weather.requests[0]
        self.assertEqual(len(points), 3)  # identical geometry -> 3 unique points, not 6
        self.assertEqual((start, end), (DEPART, DEPART + timedelta(hours=2)))

    def test_missing_forecast_hour_fails_instead_of_substituting(self):
        weather = FakeWeather(calm, hours=2)  # 12:00 and 13:00 only; arrival needs 14:00
        with self.assertRaises(ForecastUnavailableError):
            evaluate([straight_route('route-1', 100, 7200)], weather)

    def test_arrival_beyond_forecast_range_fails_before_calling_weather(self):
        weather = FakeWeather(calm)
        far = DEPART + timedelta(days=16)
        with self.assertRaises(ForecastUnavailableError):
            evaluate([straight_route('route-1', 100, 7200)], weather, departure=far)
        self.assertEqual(weather.requests, [])

    def test_zero_distance_route_is_rejected_by_the_risk_engine(self):
        zero = DirectionsRoute('route-1', 0.0, 0.0, [(0.0, 0.0), (0.0, 0.0)], [0.0], [0.0])
        weather = FakeWeather(calm)
        with self.assertRaises(InvalidRouteError):
            evaluate([zero], weather)
        self.assertEqual(weather.requests, [])

    def test_no_route_propagates(self):
        class NoRoutes:
            def fetch_routes(self, origin, destination):
                raise NoRouteFoundError('Mapbox Directions', 'no route found (NoRoute)')

        with self.assertRaises(NoRouteFoundError):
            evaluate([], FakeWeather(calm), directions=NoRoutes())

    def test_input_validation(self):
        with self.assertRaises(ValueError):
            evaluate([straight_route('route-1', 100, 7200)], FakeWeather(calm),
                     departure=datetime(2026, 12, 1, 12))
        with self.assertRaises(ValueError):
            evaluate([straight_route('route-1', 100, 7200)], FakeWeather(calm), load_lb=-1)
        with self.assertRaises(InvalidRouteError):
            evaluate([straight_route('route-1', 100, 7200)], FakeWeather(calm), interval_miles=20)
