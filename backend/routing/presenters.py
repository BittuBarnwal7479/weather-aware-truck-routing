"""JSON representation of a TripEvaluation.

This is the only place values are rounded (#17). Ranking has already been
decided at full precision by the risk engine; nothing here reorders routes.
Each summary also carries `full_precision`: the unrounded values as strings.
"""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

# Display precision (decimal places).
MILES_DP = 2
AVERAGE_RISK_DP = 3
WIND_DP = 1
PRECIP_DP = 3
COORD_DP = 5


def _round(value, places: int) -> float:
    exponent = Decimal(1).scaleb(-places)
    return float(Decimal(value).quantize(exponent, rounding=ROUND_HALF_UP))


def _plain(value) -> str:
    """Full-precision Decimal as a plain decimal string (never exponent notation).

    Sent as a string because a JSON number would be parsed as a float and lose
    precision again.
    """
    return format(Decimal(value), 'f')


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace('+00:00', 'Z')


def _level(level) -> dict:
    return {'risk_level': level.name.lower(), 'risk_label': level.label, 'risk_score': level.score}


def present_checkpoint(cp) -> dict:
    return {
        'mile': _round(cp.mile, MILES_DP),
        'lat': round(cp.coordinate.lat, COORD_DP),
        'lon': round(cp.coordinate.lon, COORD_DP),
        'eta': _iso(cp.eta),
        'forecast_hour': _iso(cp.forecast_hour),
        'weather': {
            'wind_mph': _round(cp.conditions.wind_mph, WIND_DP),
            'rain_in_hr': _round(cp.conditions.rain_in_hr, PRECIP_DP),
            'snow_in_hr': _round(cp.conditions.snow_in_hr, PRECIP_DP),
        },
        **_level(cp.level),
    }


def present_route(route, rank: int, recommended_id: str | None) -> dict:
    s = route.summary
    return {
        'route_id': route.route_id,
        'rank': rank,
        'recommended': route.route_id == recommended_id,
        'has_no_travel': s.has_no_travel,
        'summary': {
            'distance_miles': _round(s.total_miles, MILES_DP),
            'travel_time_seconds': int(_round(s.travel_time_s, 0)),
            'arrival_time': _iso(route.checkpoints[-1].eta),
            'severe_miles': _round(s.severe_miles, MILES_DP),
            'high_miles': _round(s.high_miles, MILES_DP),
            'no_travel_miles': _round(s.no_travel_miles, MILES_DP),
            'average_risk': _round(s.average_risk, AVERAGE_RISK_DP),
            # Unrounded values the ranking used, for exact comparisons in clients.
            'full_precision': {
                'distance_miles': _plain(s.total_miles),
                'travel_time_seconds': _plain(s.travel_time_s),
                'severe_miles': _plain(s.severe_miles),
                'high_miles': _plain(s.high_miles),
                'no_travel_miles': _plain(s.no_travel_miles),
                'average_risk': _plain(s.average_risk),
            },
        },
        'geometry': {
            'type': 'LineString',
            'coordinates': [[round(lon, COORD_DP), round(lat, COORD_DP)] for lon, lat in route.coordinates],
        },
        'checkpoints': [present_checkpoint(cp) for cp in route.checkpoints],
    }


def present_trip(evaluation) -> dict:
    ranking = evaluation.ranking
    recommended_id = ranking.recommended.route_id if ranking.recommended else None
    return {
        'departure_time': _iso(evaluation.departure),
        'load_lb': float(evaluation.load_lb),
        'checkpoint_interval_miles': evaluation.interval_miles,
        'recommended_route_id': recommended_id,
        'no_safe_route_available': ranking.no_safe_route_available,
        'message': ranking.message,
        'routes_returned': len(evaluation.routes),
        'routes': [
            present_route(route, rank, recommended_id)
            for rank, route in enumerate(evaluation.routes, start=1)
        ],
    }
