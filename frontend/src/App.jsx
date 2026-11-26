import { Component, lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'

import { flattenFieldErrors, planRoutes } from './api/routesApi.js'
import CheckpointTable from './components/CheckpointTable.jsx'
import HeatmapPanel from './components/HeatmapPanel.jsx'
import MapUnavailable from './components/MapUnavailable.jsx'
import RiskLegend from './components/RiskLegend.jsx'
import RouteComparison from './components/RouteComparison.jsx'
import TripForm from './components/TripForm.jsx'
import { MAPBOX_PUBLIC_TOKEN } from './config.js'
import { useHeatmap } from './hooks/useHeatmap.js'

const IS_DEV = import.meta.env.DEV

// mapbox-gl is large; load it separately so the form and panel render first.
const RouteMap = lazy(() => import('./components/RouteMap.jsx'))

// Why place search is off, by map status. Search runs only on a loaded map (#32).
const SEARCH_HINTS = {
  no_token: 'Place search needs VITE_MAPBOX_TOKEN.',
  loading: 'Place search starts once the map has loaded.',
  error: 'Place search is off because the map could not load.',
}

// Catches a failed download of the map code (lazy chunk) and reports it.
class MapBoundary extends Component {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch() {
    this.props.onError()
  }

  render() {
    return this.state.failed ? <MapUnavailable message="The map could not be loaded." /> : this.props.children
  }
}

function initialSelection(response) {
  return response.recommended_route_id ?? response.routes[0]?.route_id ?? null
}

const DEFAULT_HEAT_SETTINGS = { variable: 'wind_mph', hour: 0, visible: true }

export default function App({ token = MAPBOX_PUBLIC_TOKEN, fetchImpl, devFixtureLoader, devHeatmapLoader }) {
  const [status, setStatus] = useState('idle') // idle | loading | success | error
  const [result, setResult] = useState(null) // { response, source: 'api' | 'fixture' }
  const [selectedRouteId, setSelectedRouteId] = useState(null)
  const [error, setError] = useState(null)
  const [fieldErrors, setFieldErrors] = useState({})
  const [mapStatus, setMapStatus] = useState(token ? 'loading' : 'no_token')
  const [heatSettings, setHeatSettings] = useState(DEFAULT_HEAT_SETTINGS)
  const inFlight = useRef(null)
  const handleMapError = useCallback(() => setMapStatus('error'), [])

  useEffect(() => () => inFlight.current?.abort(), [])

  const show = useCallback((response, source) => {
    setResult({ response, source })
    setSelectedRouteId(initialSelection(response))
    setHeatSettings((s) => ({ ...s, hour: 0 })) // new trip: timeline restarts at its departure
    setStatus('success')
  }, [])

  async function handleSubmit(request) {
    inFlight.current?.abort()
    const controller = new AbortController()
    inFlight.current = controller
    setStatus('loading')
    setError(null)
    setFieldErrors({})
    try {
      const response = await planRoutes(request, { signal: controller.signal, fetchImpl })
      if (controller.signal.aborted) return
      show(response, 'api')
    } catch (e) {
      if (e?.name === 'AbortError') return
      setResult(null)
      setStatus('error')
      setError(e)
      setFieldErrors(flattenFieldErrors(e.fields))
    }
  }

  async function loadFixture() {
    const loader = devFixtureLoader ?? (await import('./dev/fixtures.js')).loadDevFixture
    show(await loader(), 'fixture')
  }

  // Dev only: ?fixture=1 loads the synthetic fixture on start (for screenshots).
  useEffect(() => {
    if (!IS_DEV || !new URLSearchParams(window.location.search).has('fixture')) return
    import('./dev/fixtures.js').then(({ loadDevFixture }) => loadDevFixture()).then((r) => show(r, 'fixture'))
  }, [show])

  const response = result?.response
  // One heatmap request per route result; slider changes never refetch (#39).
  const heatmap = useHeatmap(status === 'success' ? result : null, { fetchImpl, devHeatmapLoader })
  const updateHeat = useCallback((patch) => setHeatSettings((s) => ({ ...s, ...patch })), [])
  const selectedRoute = response?.routes.find((r) => r.route_id === selectedRouteId)

  return (
    <div className="flex min-h-screen flex-col bg-slate-100 text-slate-900 lg:h-screen">
      <header className="border-b border-slate-200 bg-white px-4 py-3">
        <h1 className="text-lg font-semibold">Weather-Aware Truck Routing</h1>
        <p className="text-xs text-slate-600">
          Compares up to three routes using forecast wind, rain and snow at each checkpoint's arrival time.
        </p>
      </header>

      {IS_DEV && result?.source === 'fixture' && <FixtureBanner />}

      <main className="flex flex-1 flex-col gap-4 p-4 lg:min-h-0 lg:flex-row">
        <aside className="flex flex-col gap-4 lg:w-[440px] lg:shrink-0 lg:overflow-y-auto lg:pr-1">
          <section className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="mb-3 text-lg font-semibold">Trip</h2>
            <TripForm onSubmit={handleSubmit} loading={status === 'loading'} serverErrors={fieldErrors}
              token={mapStatus === 'ready' ? token : null} searchHint={SEARCH_HINTS[mapStatus]} />
            {IS_DEV && (
              <button type="button" onClick={loadFixture}
                className="mt-3 w-full rounded-md border border-dashed border-amber-500 px-3 py-1.5 text-xs font-medium text-amber-800 hover:bg-amber-50">
                Load development fixture (synthetic data, dev only)
              </button>
            )}
          </section>

          {status === 'loading' && (
            <p role="status" className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-slate-700">
              Fetching routes and forecasts for every checkpoint…
            </p>
          )}
          {status === 'error' && error && <ErrorPanel error={error} />}
          {status === 'success' && response && (
            <>
              <RouteComparison response={response} selectedRouteId={selectedRouteId} onSelectRoute={setSelectedRouteId} />
              {selectedRoute && <CheckpointTable route={selectedRoute} />}
            </>
          )}
          {status === 'idle' && (
            <p className="text-sm text-slate-600">Enter a trip to compare routes.</p>
          )}
        </aside>

        <section className="flex min-h-[55vh] flex-1 flex-col gap-2 lg:min-h-0" aria-label="Map">
          <RiskLegend />
          <HeatmapPanel heatmap={heatmap} settings={heatSettings} onChange={updateHeat} />
          <div className="flex-1">
            <MapBoundary onError={handleMapError}>
              <Suspense fallback={<p className="p-4 text-sm text-slate-600">Loading map…</p>}>
                <RouteMap response={response} selectedRouteId={selectedRouteId} onSelectRoute={setSelectedRouteId}
                  onStatusChange={setMapStatus} token={token}
                  heatmap={heatmap.status === 'ready' ? heatmap.data : null} heatSettings={heatSettings} />
              </Suspense>
            </MapBoundary>
          </div>
        </section>
      </main>
    </div>
  )
}

function FixtureBanner() {
  return (
    <div role="alert" className="border-b border-amber-300 bg-amber-100 px-4 py-2 text-sm font-medium text-amber-900">
      DEVELOPMENT FIXTURE — synthetic routes and weather generated for UI testing. These are not real routing or
      forecast results.
    </div>
  )
}

function ErrorPanel({ error }) {
  const isValidation = error.code === 'invalid_request'
  return (
    <section role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-900">
      <h2 className="font-semibold">{isValidation ? 'Please check the trip details' : 'Could not plan routes'}</h2>
      <p className="mt-1">{error.message}</p>
      {error.status === 503 && error.code === 'upstream_rate_limited' && (
        <p className="mt-1 text-xs">The weather or routing service is busy. Wait a minute and try again.</p>
      )}
      {error.code && <p className="mt-2 text-xs text-red-700">Error code: {error.code}</p>}
    </section>
  )
}
