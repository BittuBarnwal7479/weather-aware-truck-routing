"""Official Spotter AI assessment rules.

Only rules stated by the assessment live here. Where a threshold boundary is
ambiguous, the approved interpretation is cited as "#N", which refers to the
table in docs/ASSUMPTIONS.md. Engineering decisions live in other modules.
Inputs are converted to Decimal and compared with exact Decimal thresholds (#17).
"""

from dataclasses import dataclass
from decimal import Decimal as D

from .levels import RiskLevel
from .numbers import to_non_negative_decimal

# Weather is sampled every 10, 25 or 50 miles.
SAMPLING_INTERVALS_MILES = (10, 25, 50)

# Truck load thresholds (lb). Comparisons are strict ">" as written (#6).
WIND_SEVERE_NO_TRAVEL_LOAD_LB = D('30000')
WIND_HIGH_SEVERE_LOAD_LB = D('40000')


@dataclass(frozen=True)
class Threshold:
    """A level starts at `value`; `inclusive` says whether `value` itself belongs to it."""

    level: RiskLevel
    value: D
    inclusive: bool

    def reached_by(self, x: D) -> bool:
        return x >= self.value if self.inclusive else x > self.value


# Authoritative threshold tables, ascending. Values below the first threshold
# are Low. The classifiers below and the heatmap legend both read these tables.
WIND_THRESHOLDS_MPH = (
    # Half-open bands so fractional speeds always fall in one band (#1).
    Threshold(RiskLevel.MODERATE, D('25'), inclusive=True),
    Threshold(RiskLevel.HIGH, D('35'), inclusive=True),
    Threshold(RiskLevel.SEVERE, D('45'), inclusive=True),
    Threshold(RiskLevel.NO_TRAVEL, D('55'), inclusive=True),  # ">= 55" (#5)
)
RAIN_THRESHOLDS_IN_HR = (
    # Shared boundaries go to the higher band (#2).
    Threshold(RiskLevel.MODERATE, D('0.10'), inclusive=True),
    Threshold(RiskLevel.HIGH, D('0.25'), inclusive=True),
    Threshold(RiskLevel.SEVERE, D('0.50'), inclusive=True),
    Threshold(RiskLevel.NO_TRAVEL, D('1.00'), inclusive=False),  # "above 1.00" (#3, #5)
)
SNOW_THRESHOLDS_IN_HR = (
    # Shared boundaries go to the higher band (#4).
    Threshold(RiskLevel.MODERATE, D('0.5'), inclusive=True),
    Threshold(RiskLevel.HIGH, D('1.0'), inclusive=True),
    Threshold(RiskLevel.SEVERE, D('2.0'), inclusive=True),
    Threshold(RiskLevel.NO_TRAVEL, D('3.0'), inclusive=False),  # "above 3.0" (#4, #5)
)


def _classify(value: D, thresholds) -> RiskLevel:
    for threshold in reversed(thresholds):
        if threshold.reached_by(value):
            return threshold.level
    return RiskLevel.LOW


def classify_wind(wind_mph: float) -> RiskLevel:
    """Wind (mph): Low < 25, Moderate 25-34, High 35-44, Severe 45-54, No Travel >= 55."""
    return _classify(to_non_negative_decimal(wind_mph, 'wind_mph'), WIND_THRESHOLDS_MPH)


def classify_rain(rain_in_hr: float) -> RiskLevel:
    """Rain (in/hr): Low < 0.10, Moderate 0.10-0.25, High 0.25-0.50,
    Severe 0.50-1.00, No Travel above 1.00.
    """
    return _classify(to_non_negative_decimal(rain_in_hr, 'rain_in_hr'), RAIN_THRESHOLDS_IN_HR)


def classify_snow(snow_in_hr: float) -> RiskLevel:
    """Snow (in/hr): Low < 0.5, Moderate 0.5-1.0, High 1.0-2.0,
    Severe 2.0-3.0, No Travel above 3.0.
    """
    return _classify(to_non_negative_decimal(snow_in_hr, 'snow_in_hr'), SNOW_THRESHOLDS_IN_HR)


def classify_wind_for_load(wind_mph: float, load_lb: float) -> RiskLevel:
    """Wind level after the official truck load adjustments.

    - Wind >= 55 mph: No Travel for every load.
    - Wind 45-54 mph AND load > 30,000 lb: No Travel.
    - Wind 35-44 mph AND load > 40,000 lb: Severe.

    Load affects wind only, not rain or snow (#7).
    """
    load_lb = to_non_negative_decimal(load_lb, 'load_lb')
    level = classify_wind(wind_mph)
    if level == RiskLevel.SEVERE and load_lb > WIND_SEVERE_NO_TRAVEL_LOAD_LB:
        return RiskLevel.NO_TRAVEL
    if level == RiskLevel.HIGH and load_lb > WIND_HIGH_SEVERE_LOAD_LB:
        return RiskLevel.SEVERE
    return level


def official_ranking_key(summary) -> tuple:
    """Official ranking order, lower is better:
    1. fewest Severe miles, 2. fewest High miles,
    3. lowest average risk, 4. shortest travel time.
    """
    return (
        summary.severe_miles,
        summary.high_miles,
        summary.average_risk,
        summary.travel_time_s,
    )
