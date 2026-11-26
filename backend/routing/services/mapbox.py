"""Mapbox Directions API client.

Docs: https://docs.mapbox.com/api/navigation/directions/
- `alternatives=true`: "Up to two alternatives may be returned", so we get
  1 to 3 routes. Fewer than three is passed on as-is, never padded (#20).
- `annotations=distance,duration` requires `overview=full`; values are per
  coordinate pair, in meters and seconds.
- `code` NoRoute / NoSegment come back with HTTP 200.
"""

import math
from dataclasses import dataclass

import requests

from .errors import InvalidResponseError, NoRouteFoundError, ServiceConfigurationError
from .geo import Coordinate
from .http import DEFAULT_TIMEOUT_S, get_json

SERVICE = 'Mapbox Directions'
DIRECTIONS_URL = 'https://api.mapbox.com/directions/v5/mapbox/driving/{coordinates}'


@dataclass(frozen=True)
class DirectionsRoute:
    route_id: str
    distance_m: float
    duration_s: float
    coordinates: list[tuple[float, float]]  # (lon, lat), as GeoJSON
    segment_distances_m: list[float]
    segment_durations_s: list[float]


def _number(value, name: str, allow_zero: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidResponseError(SERVICE, f'{name} is not a number')
    value = float(value)
    if not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero):
        raise InvalidResponseError(SERVICE, f'{name} is out of range')
    return value


def _parse_route(index: int, raw) -> DirectionsRoute:
    try:
        coordinates_raw = raw['geometry']['coordinates']
        legs = raw['legs']
        seg_d_raw, seg_t_raw = [], []
        for leg in legs:
            seg_d_raw.extend(leg['annotation']['distance'])
            seg_t_raw.extend(leg['annotation']['duration'])
        # Zero is passed through: the risk engine rejects zero-distance routes (#15).
        distance = _number(raw['distance'], 'route distance')
        duration = _number(raw['duration'], 'route duration')
    except (KeyError, TypeError) as exc:
        raise InvalidResponseError(SERVICE, f'route {index + 1} is missing {exc}') from None

    if not isinstance(coordinates_raw, list) or len(coordinates_raw) < 2:
        raise InvalidResponseError(SERVICE, f'route {index + 1} geometry has fewer than 2 points')
    coordinates = []
    for point in coordinates_raw:
        if not isinstance(point, list) or len(point) < 2:
            raise InvalidResponseError(SERVICE, f'route {index + 1} has a malformed coordinate')
        try:
            c = Coordinate(lat=point[1], lon=point[0])
        except ValueError:
            raise InvalidResponseError(SERVICE, f'route {index + 1} has an invalid coordinate') from None
        coordinates.append((c.lon, c.lat))

    if not (len(seg_d_raw) == len(seg_t_raw) == len(coordinates) - 1):
        raise InvalidResponseError(
            SERVICE, f'route {index + 1} annotations do not match its geometry'
        )
    seg_d = [_number(v, 'segment distance') for v in seg_d_raw]
    seg_t = [_number(v, 'segment duration') for v in seg_t_raw]
    if distance > 0 and sum(seg_d) <= 0:
        raise InvalidResponseError(SERVICE, f'route {index + 1} annotations have zero length')

    return DirectionsRoute(
        route_id=f'route-{index + 1}',
        distance_m=distance,
        duration_s=duration,
        coordinates=coordinates,
        segment_distances_m=seg_d,
        segment_durations_s=seg_t,
    )


class MapboxDirectionsClient:
    def __init__(self, access_token: str, session=None, timeout_s: float = DEFAULT_TIMEOUT_S):
        if not access_token:
            raise ServiceConfigurationError(SERVICE, 'MAPBOX_TOKEN is not configured')
        self._token = access_token
        self._session = session or requests.Session()
        self._timeout_s = timeout_s

    def fetch_routes(self, origin: Coordinate, destination: Coordinate) -> list[DirectionsRoute]:
        """Return 1-3 routes in Mapbox's recommendation order."""
        url = DIRECTIONS_URL.format(
            coordinates=f'{origin.lon},{origin.lat};{destination.lon},{destination.lat}'
        )
        params = {
            'alternatives': 'true',
            'geometries': 'geojson',
            'overview': 'full',
            'annotations': 'distance,duration',
            'steps': 'false',
            'access_token': self._token,
        }
        body = get_json(self._session, url, params, self._timeout_s, SERVICE)
        if not isinstance(body, dict):
            raise InvalidResponseError(SERVICE, 'response is not a JSON object')

        code = body.get('code')
        if code in ('NoRoute', 'NoSegment'):
            raise NoRouteFoundError(SERVICE, f'no route found ({code})')
        if code != 'Ok':
            raise InvalidResponseError(SERVICE, f'unexpected response code {code!r}')

        routes = body.get('routes')
        if not isinstance(routes, list):
            raise InvalidResponseError(SERVICE, 'routes is missing')
        if not routes:
            raise NoRouteFoundError(SERVICE, 'no route found')
        return [_parse_route(i, raw) for i, raw in enumerate(routes)]
