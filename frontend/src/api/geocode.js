// Mapbox Geocoding v6 forward search with the public token.
// Docs: https://docs.mapbox.com/api/search/geocoding/
//
// - Temporary geocoding only: `permanent` is never sent, and results are not
//   cached or stored (the docs: "Temporary results are not allowed to be cached").
// - Results "may only be used in conjunction with a Mapbox map": search is only
//   enabled when the public token is set, which is also when the map renders.
// - Every request is billed, so input is debounced and has a minimum length.

const ENDPOINT = 'https://api.mapbox.com/search/geocode/v6/forward'

export const MIN_QUERY_LENGTH = 3
export const DEBOUNCE_MS = 300
export const MAX_QUERY_LENGTH = 256 // documented limit

export class GeocodeError extends Error {
  constructor(code, message) {
    super(message)
    this.name = 'GeocodeError'
    this.code = code
  }
}

function parseFeatures(body) {
  if (!body || typeof body !== 'object' || !Array.isArray(body.features)) {
    throw new GeocodeError('invalid_response', 'Place search returned an unexpected response.')
  }
  const results = []
  for (const f of body.features) {
    const [lon, lat] = Array.isArray(f?.geometry?.coordinates) ? f.geometry.coordinates : []
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) continue
    const p = f.properties ?? {}
    const label = p.full_address ?? [p.name, p.place_formatted].filter(Boolean).join(', ')
    if (!label) continue
    results.push({ id: p.mapbox_id ?? f.id ?? `${lat},${lon}`, label, lat, lon })
  }
  return results
}

export async function searchPlaces(query, token, { signal, fetchImpl = fetch, limit = 5 } = {}) {
  const params = new URLSearchParams({
    q: query.slice(0, MAX_QUERY_LENGTH),
    access_token: token,
    limit: String(limit),
    autocomplete: 'true',
  })
  let response
  try {
    response = await fetchImpl(`${ENDPOINT}?${params}`, { signal })
  } catch (error) {
    if (error?.name === 'AbortError') throw error
    throw new GeocodeError('network', 'Place search is unreachable. You can still enter coordinates.')
  }
  if (response.status === 429) {
    throw new GeocodeError('rate_limited', 'Place search rate limit reached. Try again shortly.')
  }
  if (response.status === 401 || response.status === 403) {
    throw new GeocodeError('unauthorized', 'Place search is not authorized for this token.')
  }
  if (!response.ok) {
    throw new GeocodeError('http_error', `Place search failed (HTTP ${response.status}).`)
  }
  let body
  try {
    body = await response.json()
  } catch {
    throw new GeocodeError('invalid_response', 'Place search returned an unexpected response.')
  }
  return parseFeatures(body)
}

// Debounced search with stale-request protection: only the latest query's
// result (or error) is ever delivered; older requests are aborted and ignored.
export function createPlaceSearch({
  token,
  onResults,
  onError,
  onLoading = () => {},
  fetchImpl = fetch,
  debounceMs = DEBOUNCE_MS,
  minLength = MIN_QUERY_LENGTH,
}) {
  let timer = null
  let controller = null
  let generation = 0

  function cancel() {
    clearTimeout(timer)
    timer = null
    controller?.abort()
    controller = null
    generation += 1
    onLoading(false)
  }

  function search(text) {
    cancel()
    const query = (text ?? '').trim()
    if (query.length < minLength) {
      onResults([])
      return
    }
    const current = generation
    timer = setTimeout(async () => {
      controller = new AbortController()
      onLoading(true)
      try {
        const results = await searchPlaces(query, token, { signal: controller.signal, fetchImpl })
        if (current === generation) onResults(results)
      } catch (error) {
        if (current !== generation || error?.name === 'AbortError') return
        onError(error instanceof GeocodeError ? error : new GeocodeError('unknown', 'Place search failed.'))
      } finally {
        if (current === generation) onLoading(false)
      }
    }, debounceMs)
  }

  return { search, cancel }
}
