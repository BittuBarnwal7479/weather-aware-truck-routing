// Map data and style for the heatmap cells (ASSUMPTIONS.md #36-#38).
//
// Each cell is a square polygon. Its levels for every hour are flattened into
// scalar properties (w0..w48, r0..r48, s0..s48), so moving the slider only
// changes which property the paint expression reads — no data is re-uploaded.
// A null level is simply left out, which the style shows as "No forecast".

import { RISK_LEVELS } from './risk.js'

export const HEAT_VARIABLES = {
  wind_mph: { prefix: 'w', levelKey: 'wind_level', label: 'Wind' },
  rain_in_hr: { prefix: 'r', levelKey: 'rain_level', label: 'Rain' },
  snow_in_hr: { prefix: 's', levelKey: 'snow_level', label: 'Snow' },
}

export const NO_FORECAST_COLOR = '#94a3b8'
export const HEAT_OPACITY = 0.45
export const NO_FORECAST_OPACITY = 0.2

export function cellsToGeoJSON(heatmap) {
  return {
    type: 'FeatureCollection',
    features: heatmap.cells.map((cell, index) => {
      const [w, s, e, n] = cell.bounds
      const properties = { index }
      for (const { prefix, levelKey } of Object.values(HEAT_VARIABLES)) {
        cell[levelKey].forEach((level, hour) => {
          if (level !== null && level !== undefined) properties[`${prefix}${hour}`] = level
        })
      }
      return {
        type: 'Feature',
        id: index,
        geometry: { type: 'Polygon', coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] },
        properties,
      }
    }),
  }
}

function levelExpression(variable, hour) {
  return ['coalesce', ['get', `${HEAT_VARIABLES[variable].prefix}${hour}`], -1]
}

export function heatFillColor(variable, hour) {
  // Level scores 0..4 map to the same colours as the route lines.
  const stops = RISK_LEVELS.flatMap((r, score) => [score, r.color])
  return ['match', levelExpression(variable, hour), ...stops, NO_FORECAST_COLOR]
}

export function heatFillOpacity(variable, hour) {
  return ['case', ['==', levelExpression(variable, hour), -1], NO_FORECAST_OPACITY, HEAT_OPACITY]
}
