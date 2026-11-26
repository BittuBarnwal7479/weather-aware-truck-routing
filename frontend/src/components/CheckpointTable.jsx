import { formatDateTime } from '../lib/format.js'
import RiskBadge from './RiskBadge.jsx'

// Text version of the map's checkpoint markers (also used when no map token is set).
export default function CheckpointTable({ route }) {
  return (
    <details className="rounded-lg border border-slate-200 bg-white" open={false}>
      <summary className="cursor-pointer px-4 py-3 text-sm font-semibold text-slate-900">
        Checkpoints for {route.route_id} ({route.checkpoints.length})
      </summary>
      <div className="overflow-x-auto">
        <table className="min-w-full text-left text-xs">
          <thead className="bg-slate-50 text-slate-600">
            <tr>
              <th scope="col" className="px-3 py-2">Mile</th>
              <th scope="col" className="px-3 py-2">ETA</th>
              <th scope="col" className="px-3 py-2">Forecast hour</th>
              <th scope="col" className="px-3 py-2">Wind (mph)</th>
              <th scope="col" className="px-3 py-2">Rain (in/hr)</th>
              <th scope="col" className="px-3 py-2">Snow (in/hr)</th>
              <th scope="col" className="px-3 py-2">Risk</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {route.checkpoints.map((cp) => (
              <tr key={cp.mile}>
                <td className="px-3 py-1.5 tabular-nums">{cp.mile}</td>
                <td className="px-3 py-1.5 whitespace-nowrap">{formatDateTime(cp.eta)}</td>
                <td className="px-3 py-1.5 whitespace-nowrap">{formatDateTime(cp.forecast_hour)}</td>
                <td className="px-3 py-1.5 tabular-nums">{cp.weather.wind_mph}</td>
                <td className="px-3 py-1.5 tabular-nums">{cp.weather.rain_in_hr}</td>
                <td className="px-3 py-1.5 tabular-nums">{cp.weather.snow_in_hr}</td>
                <td className="px-3 py-1.5"><RiskBadge level={cp.risk_level} label={cp.risk_label} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}
