"""Coordinates, unit conversion and positions along a route geometry."""

import math
from bisect import bisect_right
from dataclasses import dataclass
from decimal import Decimal
from itertools import accumulate

from routing.risk.numbers import to_decimal

METERS_PER_MILE = Decimal('1609.344')  # exact, international mile


@dataclass(frozen=True)
class Coordinate:
    lat: float
    lon: float

    def __post_init__(self):
        for name, value, limit in (('lat', self.lat, 90), ('lon', self.lon, 180)):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f'{name} must be a number, got {value!r}')
            if not math.isfinite(value) or not -limit <= value <= limit:
                raise ValueError(f'{name} must be between -{limit} and {limit}, got {value!r}')


@dataclass(frozen=True)
class RoutePoint:
    """A point at a given mile along a route and the driving time to reach it."""

    mile: Decimal
    coordinate: Coordinate
    elapsed_s: float


def meters_to_miles(meters) -> Decimal:
    return to_decimal(meters, 'meters') / METERS_PER_MILE


def locate_along_route(route, positions_miles) -> list[RoutePoint]:
    """Place each mile position on the route geometry and interpolate elapsed time.

    Uses Mapbox's per-segment distance/duration annotations. Their sums can
    differ slightly from the route's total distance/duration, so both are
    scaled to the route totals (#21). This keeps the destination checkpoint
    exactly at the route distance and its elapsed time exactly at the route
    duration.
    """
    coords = route.coordinates
    seg_d = route.segment_distances_m
    seg_t = route.segment_durations_s
    cum_d = [0.0, *accumulate(seg_d)]
    cum_t = [0.0, *accumulate(seg_t)]
    distance_scale = route.distance_m / cum_d[-1]
    time_scale = route.duration_s / cum_t[-1] if cum_t[-1] > 0 else 0.0

    points = []
    for mile in positions_miles:
        target = float(mile * METERS_PER_MILE) / distance_scale
        target = min(max(target, 0.0), cum_d[-1])
        i = min(bisect_right(cum_d, target) - 1, len(seg_d) - 1)
        fraction = (target - cum_d[i]) / seg_d[i] if seg_d[i] > 0 else 0.0
        (lon0, lat0), (lon1, lat1) = coords[i], coords[i + 1]
        points.append(
            RoutePoint(
                mile=mile,
                coordinate=Coordinate(
                    lat=lat0 + fraction * (lat1 - lat0),
                    lon=lon0 + fraction * (lon1 - lon0),
                ),
                elapsed_s=(cum_t[i] + fraction * seg_t[i]) * time_scale,
            )
        )
    return points
