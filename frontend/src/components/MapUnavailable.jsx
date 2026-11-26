export default function MapUnavailable({ message }) {
  return (
    <div className="flex h-full min-h-64 items-center justify-center rounded-lg border border-dashed border-slate-300 bg-slate-50 p-6 text-center text-sm text-slate-600">
      <div>
        <p className="font-semibold text-slate-800">Map unavailable</p>
        <p className="mt-1">
          {message ?? 'Set a public Mapbox token (pk.*) as VITE_MAPBOX_TOKEN in frontend/.env.local to show the map.'}
        </p>
        <p className="mt-1">Route details and checkpoints are still listed in the panel. Coordinates can be entered as "lat, lon".</p>
      </div>
    </div>
  )
}
