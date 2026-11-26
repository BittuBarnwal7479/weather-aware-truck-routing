import { formatDateTime } from '../lib/format.js'
import { HEAT_VARIABLES, NO_FORECAST_COLOR } from '../lib/heatmapLayer.js'
import { riskColor } from '../lib/risk.js'

const MAX_OFFSET = 48

// Controls, legend and explanations for the corridor heatmap (#35-#42).
export default function HeatmapPanel({ heatmap, settings, onChange }) {
  if (heatmap.status === 'idle') return null
  if (heatmap.status === 'loading') {
    return <p role="status" className="text-xs text-slate-600">Loading 48-hour weather along the corridor…</p>
  }
  if (heatmap.status === 'error') {
    return (
      <p role="alert" className="rounded-md border border-amber-300 bg-amber-50 p-2 text-xs text-amber-900">
        Weather heatmap unavailable: {heatmap.error?.message ?? 'unknown error'} Route results are not affected.
      </p>
    )
  }

  const data = heatmap.data
  const { variable, hour, visible } = settings
  const legend = data.legend[variable]
  const hourTime = data.hour_times[hour]
  const beyond = data.beyond_forecast_range[hour]
  const available = data.available[variable][hour]

  return (
    <section aria-label="Weather heatmap" className="space-y-2 rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700">
      <div className="flex flex-wrap items-center gap-2">
        <label className="inline-flex items-center gap-1.5 font-medium text-slate-900">
          <input type="checkbox" checked={visible} onChange={(e) => onChange({ visible: e.target.checked })} />
          Weather heatmap
        </label>
        <div role="radiogroup" aria-label="Heatmap weather" className="inline-flex rounded-md shadow-sm">
          {Object.entries(HEAT_VARIABLES).map(([key, meta], i, all) => (
            <label key={key} className={`cursor-pointer border px-2.5 py-1 ${i === 0 ? 'rounded-l-md' : '-ml-px'} ${
              i === all.length - 1 ? 'rounded-r-md' : ''} ${variable === key ? 'z-10 border-blue-600 bg-blue-600 text-white' : 'border-slate-300 bg-white'}`}>
              <input type="radio" name="heat-variable" value={key} checked={variable === key} className="sr-only"
                onChange={() => onChange({ variable: key })} />
              {meta.label}
            </label>
          ))}
        </div>
      </div>

      <div>
        <label htmlFor="heat-hour" className="flex flex-wrap justify-between gap-x-2">
          <span>Forecast hour: <strong>+{hour} h</strong> · {formatDateTime(hourTime)}</span>
          <span className="text-slate-500">0–{MAX_OFFSET} h from {formatDateTime(data.start_hour)}</span>
        </label>
        <input id="heat-hour" type="range" min="0" max={MAX_OFFSET} step="1" value={hour}
          onChange={(e) => onChange({ hour: Number(e.target.value) })} className="mt-1 w-full accent-blue-600"
          aria-valuetext={`+${hour} hours, ${formatDateTime(hourTime)}`} />
        {beyond ? (
          <p className="text-amber-800">This hour is beyond the 16-day forecast range: no forecast (grey).</p>
        ) : !available ? (
          <p className="text-amber-800">No {legend.label.toLowerCase()} forecast for this hour: cells are grey.</p>
        ) : null}
      </div>

      <div aria-label="Heatmap legend">
        <p className="font-medium text-slate-900">{legend.label} ({legend.unit}) — {legend.description}</p>
        <ul className="mt-1 grid grid-cols-1 gap-x-3 gap-y-0.5 sm:grid-cols-2">
          {legend.bands.map((band) => (
            <li key={band.base_level} className="flex items-center gap-1.5">
              <span aria-hidden="true" className="h-3 w-3 rounded-sm" style={{ backgroundColor: riskColor(band.level), opacity: 0.8 }} />
              <span>{data.legend.levels.find((l) => l.key === band.level)?.label}: {band.text}</span>
            </li>
          ))}
          <li className="flex items-center gap-1.5">
            <span aria-hidden="true" className="h-3 w-3 rounded-sm" style={{ backgroundColor: NO_FORECAST_COLOR, opacity: 0.5 }} />
            <span>No forecast</span>
          </li>
        </ul>
        {legend.load_note && <p className="mt-1 text-slate-600">{legend.load_note}</p>}
      </div>

      <details>
        <summary className="cursor-pointer text-slate-600">How to read the heatmap</summary>
        <ul className="mt-1 list-disc space-y-1 pl-4 text-slate-600">
          <li>{data.notes.common_hour}</li>
          <li>{data.notes.forecast_location}</li>
          <li>Cells are {data.cell_size_deg}° squares; values are not interpolated between cells or hours.</li>
        </ul>
      </details>
    </section>
  )
}
