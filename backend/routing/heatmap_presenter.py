"""JSON for POST /api/heatmap/. Values are rounded here for display only (#28);
levels were classified from the unrounded values."""

from .heatmap_legend import build_legend
from .presenters import PRECIP_DP, WIND_DP, _iso, _round

DECIMALS = {'wind_mph': WIND_DP, 'rain_in_hr': PRECIP_DP, 'snow_in_hr': PRECIP_DP}
LEVEL_KEYS = {'wind_mph': 'wind_level', 'rain_in_hr': 'rain_level', 'snow_in_hr': 'snow_level'}

NOTES = {
    'forecast_location': (
        "Each cell shows Open-Meteo's forecast for the cell's centre coordinate. Open-Meteo "
        'derives it from the model grid point it selects for that coordinate (forecast_lat/'
        'forecast_lon when reported), so it is a model forecast, not an observation at the '
        'exact centre. The colour covers the whole cell; no smoothing between cells.'
    ),
    'common_hour': (
        'The heatmap shows every cell at the same selected hour. Route checkpoints show the '
        'forecast at each checkpoint\'s own arrival hour, so a checkpoint and the cell under it '
        'can differ.'
    ),
    'missing': 'null means Open-Meteo gave no value for that variable and hour; nothing is filled in.',
}


def present_heatmap(heatmap) -> dict:
    cells = []
    for hc in heatmap.cells:
        lat, lon = hc.cell.center
        entry = {
            'id': f'{hc.cell.row}_{hc.cell.col}',
            'lat': lat,
            'lon': lon,
            'bounds': [hc.cell.west, hc.cell.south, hc.cell.east, hc.cell.north],
            'forecast_lat': hc.model_coordinate.lat if hc.model_coordinate else None,
            'forecast_lon': hc.model_coordinate.lon if hc.model_coordinate else None,
        }
        for name, places in DECIMALS.items():
            entry[name] = [None if v is None else _round(v, places) for v in hc.values[name]]
            entry[LEVEL_KEYS[name]] = [None if lv is None else lv.score for lv in hc.levels[name]]
        cells.append(entry)

    return {
        'start_hour': _iso(heatmap.start_hour),
        'hours': len(heatmap.hours),
        'hour_times': [_iso(h) for h in heatmap.hours],
        'beyond_forecast_range': heatmap.beyond_forecast_range,
        'available': heatmap.available,
        'cell_size_deg': float(heatmap.cell_size),
        'simplification_tolerance_deg': heatmap.tolerance_deg,
        'cell_count': len(cells),
        'cells': cells,
        'legend': build_legend(heatmap.load_lb),
        'notes': NOTES,
    }
