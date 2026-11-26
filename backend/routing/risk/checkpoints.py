"""Checkpoint placement, segment accounting and per-checkpoint risk.

Approved interpretations (docs/ASSUMPTIONS.md):
- #8: a checkpoint's level is the worst of its wind, rain and snow levels.
- #11: checkpoints sit at mile 0, every N miles, and at the destination.
  Segment k covers (checkpoint k-1, checkpoint k] and takes checkpoint k's
  level. The origin covers 0 miles. Every mile belongs to exactly one segment.
- #17: positions and segment lengths are Decimal, so they sum exactly.
"""

from dataclasses import dataclass
from decimal import Decimal

from .errors import InvalidRouteError
from .levels import RiskLevel
from .numbers import to_decimal
from .official_rules import (
    SAMPLING_INTERVALS_MILES,
    classify_rain,
    classify_snow,
    classify_wind_for_load,
)


@dataclass(frozen=True)
class WeatherConditions:
    wind_mph: float
    rain_in_hr: float
    snow_in_hr: float


def classify_checkpoint(conditions: WeatherConditions, load_lb: float) -> RiskLevel:
    """Worst of the load-adjusted wind, rain and snow levels (#8)."""
    return max(
        classify_wind_for_load(conditions.wind_mph, load_lb),
        classify_rain(conditions.rain_in_hr),
        classify_snow(conditions.snow_in_hr),
    )


def validate_route_distance(total_miles) -> Decimal:
    """Return the route distance as a Decimal; it must be positive and finite.

    Zero distance (origin == destination) is rejected: there is nothing to
    route and the average risk would divide by zero (#15).
    """
    try:
        total = to_decimal(total_miles, 'route distance')
    except ValueError as exc:
        raise InvalidRouteError(str(exc)) from exc
    if total <= 0:
        raise InvalidRouteError(f'route distance must be > 0 miles, got {total_miles!r}')
    return total


def checkpoint_positions(total_miles, interval_miles: int) -> list[Decimal]:
    """Miles from origin of each checkpoint: 0, N, 2N, ..., destination.

    The destination is not duplicated when it falls exactly on an N-mile mark.
    """
    total = validate_route_distance(total_miles)
    if isinstance(interval_miles, bool) or interval_miles not in SAMPLING_INTERVALS_MILES:
        raise InvalidRouteError(
            f'interval must be one of {SAMPLING_INTERVALS_MILES}, got {interval_miles!r}'
        )
    step = Decimal(interval_miles)
    positions = []
    k = 0
    while k * step < total:
        positions.append(k * step)
        k += 1
    positions.append(total)
    return positions


def segment_miles(positions) -> list[Decimal]:
    """Miles covered by each checkpoint (same length as positions).

    positions[0] must be 0 (the origin, which covers 0 miles) and values must
    strictly increase. The result sums exactly to positions[-1], the route
    distance, because Decimal subtraction and addition here are exact.
    """
    if len(positions) < 2:
        raise InvalidRouteError('a route needs at least an origin and a destination checkpoint')
    try:
        points = [to_decimal(p, 'checkpoint position') for p in positions]
    except ValueError as exc:
        raise InvalidRouteError(str(exc)) from exc
    if points[0] != 0:
        raise InvalidRouteError(f'first checkpoint must be at mile 0, got {positions[0]!r}')
    validate_route_distance(points[-1])
    segments = [Decimal(0)]
    for previous, current in zip(points, points[1:]):
        if current <= previous:
            raise InvalidRouteError('checkpoint positions must strictly increase')
        segments.append(current - previous)
    return segments
