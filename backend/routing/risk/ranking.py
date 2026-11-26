"""Route ranking.

The official criteria are in official_rules.official_ranking_key.

ENGINEERING DECISION (not an assessment requirement, docs/ASSUMPTIONS.md
item 10): when at least one route has zero No Travel miles, those viable
routes rank ahead of routes with No Travel miles. Within each group the
official criteria apply unchanged. If every route has No Travel miles there
is no recommendation and the UI shows "No safe route available".
Routes with equal keys keep their input order (stable sort).
"""

from dataclasses import dataclass

from .official_rules import official_ranking_key
from .route_summary import RouteRiskSummary

NO_SAFE_ROUTE_MESSAGE = 'No safe route available'


@dataclass(frozen=True)
class RankingResult:
    ranked: list[RouteRiskSummary]
    recommended: RouteRiskSummary | None
    no_safe_route_available: bool

    @property
    def message(self) -> str | None:
        return NO_SAFE_ROUTE_MESSAGE if self.no_safe_route_available else None


def _safeguarded_key(summary: RouteRiskSummary) -> tuple:
    # False (no No Travel miles) sorts before True.
    return (summary.has_no_travel, *official_ranking_key(summary))


def rank_routes(summaries: list[RouteRiskSummary]) -> RankingResult:
    if not summaries:
        raise ValueError('at least one route is required')
    ranked = sorted(summaries, key=_safeguarded_key)
    no_safe_route = all(s.has_no_travel for s in ranked)
    return RankingResult(
        ranked=ranked,
        recommended=None if no_safe_route else ranked[0],
        no_safe_route_available=no_safe_route,
    )
