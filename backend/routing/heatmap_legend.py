"""Heatmap legend, derived from the official threshold tables (#38).

Nothing here repeats a threshold value: bands come from the same tables the
classifiers use, and the wind band levels come from calling the official
load-adjusted classifier for this trip's load.
"""

from decimal import Decimal

from routing.risk import RiskLevel
from routing.risk.official_rules import (
    RAIN_THRESHOLDS_IN_HR,
    SNOW_THRESHOLDS_IN_HR,
    WIND_HIGH_SEVERE_LOAD_LB,
    WIND_SEVERE_NO_TRAVEL_LOAD_LB,
    WIND_THRESHOLDS_MPH,
    classify_wind_for_load,
)

VARIABLE_META = {
    'wind_mph': ('Wind', 'mph', WIND_THRESHOLDS_MPH,
                 'Sustained wind speed at 10 m, instantaneous at the selected hour.'),
    'rain_in_hr': ('Rain', 'in/hr', RAIN_THRESHOLDS_IN_HR,
                   'Rain + showers accumulated over the hour ending at the selected hour.'),
    'snow_in_hr': ('Snow', 'in/hr', SNOW_THRESHOLDS_IN_HR,
                   'Snowfall accumulated over the hour ending at the selected hour.'),
}


def _fmt(value: Decimal) -> str:
    return format(value, 'f')


def _bands(thresholds, unit: str):
    """One entry per level, Low first. Bounds come straight from the table."""
    bands = []
    starts = [None, *thresholds]
    for i, start in enumerate(starts):
        end = thresholds[i] if i < len(thresholds) else None
        lower = None if start is None else {'value': _fmt(start.value), 'inclusive': start.inclusive}
        # The next band's start value belongs to the next band iff it is inclusive there.
        upper = None if end is None else {'value': _fmt(end.value), 'inclusive': not end.inclusive}
        parts = []
        if lower:
            parts.append(f"{'≥' if lower['inclusive'] else '>'} {lower['value']}")
        if upper:
            parts.append(f"{'≤' if upper['inclusive'] else '<'} {upper['value']}")
        level = RiskLevel.LOW if start is None else start.level
        bands.append({
            'base_level': level.name.lower(),
            'level': level.name.lower(),
            'min': lower,
            'max': upper,
            'text': f"{' and '.join(parts)} {unit}",
        })
    return bands


def build_legend(load_lb: Decimal) -> dict:
    legend = {}
    for key, (label, unit, thresholds, description) in VARIABLE_META.items():
        bands = _bands(thresholds, unit)
        note = None
        if key == 'wind_mph':
            # Effective level for this load, from the official classifier itself.
            for band in bands:
                if band['min'] is None:
                    probe = Decimal(0)
                else:
                    probe = Decimal(band['min']['value'])
                    if not band['min']['inclusive']:
                        probe += Decimal('1E-9')  # just inside an exclusive lower bound
                band['level'] = classify_wind_for_load(probe, load_lb).name.lower()
            note = (
                f'Includes the truck-load adjustment for {_fmt(load_lb)} lb: above '
                f'{_fmt(WIND_SEVERE_NO_TRAVEL_LOAD_LB)} lb, Severe wind is No Travel; above '
                f'{_fmt(WIND_HIGH_SEVERE_LOAD_LB)} lb, High wind is Severe.'
            )
        legend[key] = {'label': label, 'unit': unit, 'description': description,
                       'bands': bands, 'load_note': note}
    legend['levels'] = [{'score': lvl.score, 'key': lvl.name.lower(), 'label': lvl.label} for lvl in RiskLevel]
    return legend
