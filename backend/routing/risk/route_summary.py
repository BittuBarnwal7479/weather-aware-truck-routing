"""Per-route risk totals used for ranking.

Approved interpretations (docs/ASSUMPTIONS.md):
- #9: risk scores Low=0, Moderate=1, High=2, Severe=3, No Travel=4.
- #9a: average risk is distance-weighted:
  sum(segment_score * segment_miles) / total_route_miles.
- #11: segment accounting (see checkpoints.py).
- Severe, High and No Travel miles each count only segments at exactly that
  level. No Travel miles are never added to Severe miles (#13, approved).
- #17: all totals and the average are exact Decimals, never rounded here.
"""

from dataclasses import dataclass
from decimal import Decimal

from .checkpoints import segment_miles
from .errors import InvalidRouteError
from .levels import RiskLevel
from .numbers import to_non_negative_decimal


@dataclass(frozen=True)
class RouteRiskSummary:
    route_id: str
    total_miles: Decimal
    travel_time_s: Decimal
    severe_miles: Decimal
    high_miles: Decimal
    no_travel_miles: Decimal
    average_risk: Decimal

    @property
    def has_no_travel(self) -> bool:
        return self.no_travel_miles > 0


def summarize_route(
    route_id: str,
    positions: list[float],
    levels: list[RiskLevel],
    travel_time_s: float,
) -> RouteRiskSummary:
    """Summarize one route from checkpoint positions (miles) and their levels."""
    if len(positions) != len(levels):
        raise InvalidRouteError('positions and levels must have the same length')
    try:
        travel_time = to_non_negative_decimal(travel_time_s, 'travel time')
    except ValueError as exc:
        raise InvalidRouteError(str(exc)) from exc

    segments = segment_miles(positions)
    total_miles = sum(segments, Decimal(0))

    miles_at = {level: Decimal(0) for level in RiskLevel}
    weighted_score = Decimal(0)
    for miles, level in zip(segments, levels):
        level = RiskLevel(level)
        miles_at[level] += miles
        weighted_score += level.score * miles

    return RouteRiskSummary(
        route_id=route_id,
        total_miles=total_miles,
        travel_time_s=travel_time,
        severe_miles=miles_at[RiskLevel.SEVERE],
        high_miles=miles_at[RiskLevel.HIGH],
        no_travel_miles=miles_at[RiskLevel.NO_TRAVEL],
        average_risk=weighted_score / total_miles,
    )
