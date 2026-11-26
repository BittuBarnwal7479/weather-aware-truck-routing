import RecommendationSummary from './RecommendationSummary.jsx'
import RouteCard from './RouteCard.jsx'

export default function RouteComparison({ response, selectedRouteId, onSelectRoute }) {
  const count = response.routes.length
  return (
    <section aria-labelledby="comparison-heading" className="space-y-3">
      <h2 id="comparison-heading" className="text-lg font-semibold text-slate-900">
        Route comparison
      </h2>
      <RecommendationSummary response={response} />
      {count < 3 && (
        <p className="text-xs text-slate-600">
          Mapbox returned {count} {count === 1 ? 'route' : 'routes'} for this trip. Only routes Mapbox provides are shown.
        </p>
      )}
      <div className="space-y-3">
        {response.routes.map((route) => (
          <RouteCard key={route.route_id} route={route} selected={route.route_id === selectedRouteId}
            onSelect={onSelectRoute} />
        ))}
      </div>
    </section>
  )
}
