"""Trip evaluation: routes -> checkpoints -> ETAs -> forecasts -> risk -> ranking.

All risk logic comes from routing.risk; this module only wires data through it.
Clients are passed in, so tests use fakes and never call live APIs.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from routing.risk import (
    RankingResult,
    RiskLevel,
    RouteRiskSummary,
    WeatherConditions,
    checkpoint_positions,
    classify_checkpoint,
    rank_routes,
    summarize_route,
)
from routing.risk.numbers import to_non_negative_decimal

from .errors import ForecastUnavailableError
from .geo import Coordinate, locate_along_route, meters_to_miles
from .open_meteo import (
    COORDINATE_DECIMALS,
    FORECAST_DAYS_MAX,
    SERVICE as WEATHER_SERVICE,
    forecast_hour_for,
    last_forecast_hour,
)


@dataclass(frozen=True)
class EvaluatedCheckpoint:
    mile: Decimal
    coordinate: Coordinate
    eta: datetime
    forecast_hour: datetime
    conditions: WeatherConditions
    level: RiskLevel


@dataclass(frozen=True)
class EvaluatedRoute:
    route_id: str
    coordinates: list[tuple[float, float]]
    checkpoints: list[EvaluatedCheckpoint]
    summary: RouteRiskSummary


@dataclass(frozen=True)
class TripEvaluation:
    departure: datetime
    interval_miles: int
    load_lb: Decimal
    routes: list[EvaluatedRoute]  # in ranking order
    ranking: RankingResult


def _point_key(c: Coordinate) -> tuple[float, float]:
    return (round(c.lat, COORDINATE_DECIMALS), round(c.lon, COORDINATE_DECIMALS))


def evaluate_trip(
    *,
    origin: Coordinate,
    destination: Coordinate,
    departure: datetime,
    interval_miles: int,
    load_lb,
    directions,
    weather,
    now: datetime | None = None,
) -> TripEvaluation:
    if departure.tzinfo is None:
        raise ValueError('departure must be timezone-aware')
    load = to_non_negative_decimal(load_lb, 'load_lb')
    departure = departure.astimezone(UTC)
    now = now or datetime.now(UTC)

    routes = directions.fetch_routes(origin, destination)

    # 1. Checkpoints and ETAs for every route.
    planned = []
    for route in routes:
        positions = checkpoint_positions(meters_to_miles(route.distance_m), interval_miles)
        points = locate_along_route(route, positions)
        stops = []
        for point in points:
            eta = departure + timedelta(seconds=point.elapsed_s)
            stops.append((point, eta, forecast_hour_for(eta)))
        planned.append((route, positions, stops))

    # 2. One batched forecast request window for all unique checkpoint locations.
    all_stops = [stop for _, _, stops in planned for stop in stops]
    first_hour = min(hour for _, _, hour in all_stops)
    last_hour = max(hour for _, _, hour in all_stops)
    if last_hour > last_forecast_hour(now):
        raise ForecastUnavailableError(
            WEATHER_SERVICE,
            f'arrival hour {last_hour.isoformat()} is beyond the {FORECAST_DAYS_MAX}-day forecast range',
        )
    unique_points = {}
    for point, _, _ in all_stops:
        unique_points.setdefault(_point_key(point.coordinate), point.coordinate)
    keys = list(unique_points)
    forecasts = weather.fetch_hourly([unique_points[k] for k in keys], first_hour, last_hour)
    forecast_by_key = dict(zip(keys, forecasts))

    # 3. Classify each checkpoint and summarize each route with the risk engine.
    evaluated = []
    for route, positions, stops in planned:
        checkpoints = []
        for point, eta, hour in stops:
            conditions = forecast_by_key[_point_key(point.coordinate)].conditions_at(hour)
            checkpoints.append(
                EvaluatedCheckpoint(
                    mile=point.mile,
                    coordinate=point.coordinate,
                    eta=eta,
                    forecast_hour=hour,
                    conditions=conditions,
                    level=classify_checkpoint(conditions, load),
                )
            )
        summary = summarize_route(
            route.route_id, positions, [c.level for c in checkpoints], route.duration_s
        )
        evaluated.append(EvaluatedRoute(route.route_id, route.coordinates, checkpoints, summary))

    ranking = rank_routes([r.summary for r in evaluated])
    by_id = {r.route_id: r for r in evaluated}
    return TripEvaluation(
        departure=departure,
        interval_miles=interval_miles,
        load_lb=load,
        routes=[by_id[s.route_id] for s in ranking.ranked],
        ranking=ranking,
    )
