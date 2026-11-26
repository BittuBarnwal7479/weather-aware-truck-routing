import { formatDateTime, formatDuration, formatMiles, formatRisk } from '../lib/format.js'

function Stat({ label, value, emphasis }) {
  return (
    <div>
      <dt className="text-xs text-slate-500">{label}</dt>
      <dd className={`text-sm font-semibold ${emphasis ?? 'text-slate-900'}`}>{value}</dd>
    </div>
  )
}

export default function RouteCard({ route, selected, onSelect }) {
  const s = route.summary
  return (
    <article
      aria-label={`Route ${route.route_id}, rank ${route.rank}`}
      className={`rounded-lg border bg-white p-4 shadow-sm transition ${
        selected ? 'border-blue-600 ring-2 ring-blue-200' : 'border-slate-200'
      }`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-xs font-bold text-white">#{route.rank}</span>
        <h3 className="font-semibold text-slate-900">{route.route_id}</h3>
        {route.recommended && (
          <span className="rounded-full bg-blue-100 px-2 py-0.5 text-xs font-semibold text-blue-800">Recommended</span>
        )}
        {route.has_no_travel && (
          <span className="rounded-full bg-purple-100 px-2 py-0.5 text-xs font-semibold text-purple-900">
            Contains No Travel conditions
          </span>
        )}
        <button
          type="button"
          onClick={() => onSelect(route.route_id)}
          aria-pressed={selected}
          className="ml-auto rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 focus:outline-none focus:ring-2 focus:ring-blue-500"
        >
          {selected ? 'Shown on map' : 'Show on map'}
        </button>
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-4">
        <Stat label="Severe miles" value={formatMiles(s.severe_miles)} emphasis={s.severe_miles > 0 ? 'text-red-700' : undefined} />
        <Stat label="High miles" value={formatMiles(s.high_miles)} emphasis={s.high_miles > 0 ? 'text-orange-700' : undefined} />
        <Stat label="No Travel miles" value={formatMiles(s.no_travel_miles)} emphasis={s.no_travel_miles > 0 ? 'text-purple-800' : undefined} />
        <Stat label="Avg. risk (0–4)" value={formatRisk(s.average_risk)} />
        <Stat label="Distance" value={formatMiles(s.distance_miles)} />
        <Stat label="Travel time" value={formatDuration(s.travel_time_seconds)} />
        <div className="col-span-2">
          <Stat label="Arrival" value={formatDateTime(s.arrival_time)} />
        </div>
      </dl>
    </article>
  )
}
