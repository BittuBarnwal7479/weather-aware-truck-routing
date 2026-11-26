import { formatDateTime } from './format.js'
import { HEAT_VARIABLES } from './heatmapLayer.js'

// Popup content built with DOM nodes and textContent (no HTML injection).
export function popupContent(route, cp) {
  const root = document.createElement('div')
  root.className = 'text-xs leading-5 text-slate-800'
  const rows = [
    [`${route.route_id} · mile ${cp.mile}`, null],
    ['Risk', cp.risk_label],
    ['ETA', formatDateTime(cp.eta)],
    ['Forecast hour', formatDateTime(cp.forecast_hour)],
    ['Wind', `${cp.weather.wind_mph} mph`],
    ['Rain', `${cp.weather.rain_in_hr} in/hr`],
    ['Snow', `${cp.weather.snow_in_hr} in/hr`],
  ]
  for (const [name, value] of rows) {
    const line = document.createElement('div')
    if (value === null) {
      line.className = 'font-semibold'
      line.textContent = name
    } else {
      const label = document.createElement('span')
      label.className = 'text-slate-500'
      label.textContent = `${name}: `
      line.append(label, document.createTextNode(value))
    }
    root.append(line)
  }
  return root
}

// Heatmap cell popup: the actual forecast values for the selected hour, labelled
// so they are not mistaken for an observation at the exact cell centre.
export function heatPopupContent(heatmap, cell, hour) {
  const root = document.createElement('div')
  root.className = 'text-xs leading-5 text-slate-800'
  const add = (text, className) => {
    const line = document.createElement('div')
    if (className) line.className = className
    line.textContent = text
    root.append(line)
  }
  add(`Forecast for ${formatDateTime(heatmap.hour_times[hour])} (+${hour} h)`, 'font-semibold')
  const levelLabel = (score) => heatmap.legend.levels.find((l) => l.score === score)?.label
  for (const [key, meta] of Object.entries(HEAT_VARIABLES)) {
    const value = cell[key][hour]
    const unit = heatmap.legend[key].unit
    add(value === null
      ? `${meta.label}: no forecast`
      : `${meta.label}: ${value} ${unit} (${levelLabel(cell[meta.levelKey][hour])})`)
  }
  add(`Cell centre ${cell.lat.toFixed(3)}, ${cell.lon.toFixed(3)} (${heatmap.cell_size_deg}° cell)`, 'mt-1 text-slate-500')
  if (cell.forecast_lat !== null) {
    add(`Open-Meteo model grid point: ${cell.forecast_lat.toFixed(3)}, ${cell.forecast_lon.toFixed(3)}`, 'text-slate-500')
  }
  add('Model forecast, not an observation at this exact point.', 'text-slate-500')
  return root
}
