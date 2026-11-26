"""Corridor weather heatmap: 49 hourly steps of forecasts on a grid of cells.

Independent of route evaluation and ranking: it only reads Open-Meteo values
and classifies each variable with the existing official classifiers.

- Time (#35): hour 0 is the departure rounded up to the next UTC hour (same
  rule as #18); hours 0..48. No temporal interpolation (#37).
- Space (#36): one Open-Meteo forecast per cell, requested at the cell centre.
  Open-Meteo answers from the model grid point it selects for that coordinate,
  so a cell's value is that forecast, not an observation at the exact centre.
- Missing values stay None, per variable (#37). Hours past the 16-day forecast
  range are never requested.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from routing.risk import RiskLevel
from routing.risk.numbers import to_non_negative_decimal
from routing.risk.official_rules import classify_rain, classify_snow, classify_wind_for_load

from .errors import ForecastUnavailableError
from .geo import Coordinate
from .heatmap_grid import Cell, build_grid
from .open_meteo import SERVICE as WEATHER_SERVICE
from .open_meteo import FORECAST_DAYS_MAX, HourValues, forecast_hour_for, last_forecast_hour

HEATMAP_HOURS = 49  # offsets 0..48
VARIABLES = ('wind_mph', 'rain_in_hr', 'snow_in_hr')


@dataclass(frozen=True)
class HeatmapCell:
    cell: Cell
    model_coordinate: Coordinate | None
    values: dict[str, list[Decimal | None]]  # variable -> 49 values
    levels: dict[str, list[RiskLevel | None]]  # variable -> 49 levels


@dataclass(frozen=True)
class Heatmap:
    start_hour: datetime
    hours: list[datetime]
    beyond_forecast_range: list[bool]
    available: dict[str, list[bool]]  # per variable, per hour: any cell has a value
    cell_size: Decimal
    tolerance_deg: float
    load_lb: Decimal
    cells: list[HeatmapCell]


def heatmap_hours(departure: datetime) -> list[datetime]:
    start = forecast_hour_for(departure)
    return [start + timedelta(hours=h) for h in range(HEATMAP_HOURS)]


def _classify(values: HourValues, load: Decimal) -> dict[str, RiskLevel | None]:
    return {
        'wind_mph': None if values.wind_mph is None else classify_wind_for_load(values.wind_mph, load),
        'rain_in_hr': None if values.rain_in_hr is None else classify_rain(values.rain_in_hr),
        'snow_in_hr': None if values.snow_in_hr is None else classify_snow(values.snow_in_hr),
    }


def build_heatmap(*, lines, tolerance_deg: float, departure: datetime, load_lb, weather,
                  now: datetime | None = None) -> Heatmap:
    if departure.tzinfo is None:
        raise ValueError('departure must be timezone-aware')
    load = to_non_negative_decimal(load_lb, 'load_lb')
    now = now or datetime.now(UTC)

    hours = heatmap_hours(departure)
    last_available = last_forecast_hour(now)
    beyond = [h > last_available for h in hours]
    requestable = [h for h, out in zip(hours, beyond) if not out]
    if not requestable:
        raise ForecastUnavailableError(
            WEATHER_SERVICE, f'every heatmap hour is beyond the {FORECAST_DAYS_MAX}-day forecast range'
        )

    cell_size, cells = build_grid(lines, tolerance_deg)  # raises CorridorTooLargeError
    points = [Coordinate(lat=c.center[0], lon=c.center[1]) for c in cells]
    forecasts = weather.fetch_hourly(points, requestable[0], requestable[-1])  # one batched fetch

    result_cells = []
    empty = HourValues(None, None, None)
    for cell, forecast in zip(cells, forecasts):
        values = {name: [] for name in VARIABLES}
        levels = {name: [] for name in VARIABLES}
        for hour, out in zip(hours, beyond):
            hv = empty if out else forecast.values_at(hour)
            classified = _classify(hv, load)
            for name in VARIABLES:
                values[name].append(getattr(hv, name))
                levels[name].append(classified[name])
        result_cells.append(HeatmapCell(cell, forecast.model_coordinate, values, levels))

    available = {
        name: [any(c.values[name][i] is not None for c in result_cells) for i in range(HEATMAP_HOURS)]
        for name in VARIABLES
    }
    return Heatmap(
        start_hour=hours[0],
        hours=hours,
        beyond_forecast_range=beyond,
        available=available,
        cell_size=cell_size,
        tolerance_deg=tolerance_deg,
        load_lb=load,
        cells=result_cells,
    )
