"""Weather risk and route ranking engine. Pure Python: no Django, no network."""

from .checkpoints import (
    WeatherConditions,
    checkpoint_positions,
    classify_checkpoint,
    segment_miles,
    validate_route_distance,
)
from .errors import InvalidRouteError
from .levels import RiskLevel
from .ranking import NO_SAFE_ROUTE_MESSAGE, RankingResult, rank_routes
from .route_summary import RouteRiskSummary, summarize_route

__all__ = [
    'InvalidRouteError',
    'NO_SAFE_ROUTE_MESSAGE',
    'RankingResult',
    'RiskLevel',
    'RouteRiskSummary',
    'WeatherConditions',
    'checkpoint_positions',
    'classify_checkpoint',
    'rank_routes',
    'segment_miles',
    'summarize_route',
    'validate_route_distance',
]
