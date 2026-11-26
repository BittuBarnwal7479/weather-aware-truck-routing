import { useEffect, useState } from 'react'

import { fetchHeatmap } from '../api/routesApi.js'
import { buildCorridor } from '../lib/simplify.js'

// Loads the corridor heatmap once per route result (ASSUMPTIONS.md #39).
// - Never refetches on slider or variable changes.
// - A new result aborts the previous request.
// - Failure only affects the heatmap; route results are untouched.
// `result` is App's { response, source }. Fixture results use the dev
// heatmap fixture (dev builds only), never the API.
export function useHeatmap(result, { fetchImpl, devHeatmapLoader } = {}) {
  const [state, setState] = useState({ result: null, status: 'idle', data: null, error: null })

  useEffect(() => {
    if (!result) return undefined
    const controller = new AbortController()
    const settle = (patch) => {
      if (!controller.signal.aborted) setState({ result, data: null, error: null, ...patch })
    }

    let load
    if (result.source === 'fixture') {
      load = import.meta.env.DEV
        ? (devHeatmapLoader ?? (() => import('../dev/fixtures.js').then((m) => m.loadDevHeatmapFixture())))
        : () => Promise.reject(new Error('Fixtures are only available in development builds.'))
    } else {
      load = () => {
        const { response } = result
        const request = {
          departure_time: response.departure_time,
          load_lb: response.load_lb,
          ...buildCorridor(response.routes),
        }
        return fetchHeatmap(request, { signal: controller.signal, fetchImpl })
      }
    }

    Promise.resolve()
      .then(load)
      .then((data) => settle({ status: 'ready', data }))
      .catch((error) => {
        if (error?.name === 'AbortError') return
        settle({ status: 'error', error })
      })
    return () => controller.abort()
  }, [result, fetchImpl, devHeatmapLoader])

  if (!result) return { status: 'idle', data: null, error: null }
  if (state.result !== result) return { status: 'loading', data: null, error: null }
  return state
}
