import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { createPlaceSearch, DEBOUNCE_MS, GeocodeError, MIN_QUERY_LENGTH, searchPlaces } from './geocode.js'

const TOKEN = 'pk.test-not-real'

function jsonResponse(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body }
}

function feature(name, lon, lat, extra = {}) {
  return {
    type: 'Feature',
    id: `id-${name}`,
    geometry: { type: 'Point', coordinates: [lon, lat] },
    properties: { mapbox_id: `id-${name}`, full_address: name, ...extra },
  }
}

describe('searchPlaces', () => {
  it('calls Geocoding v6 forward with temporary geocoding and parses features', async () => {
    const fetchImpl = vi.fn(async () => jsonResponse({ features: [feature('Chicago, Illinois', -87.6298, 41.8781)] }))
    const results = await searchPlaces('Chicago', TOKEN, { fetchImpl })
    const url = new URL(fetchImpl.mock.calls[0][0])
    expect(url.origin + url.pathname).toBe('https://api.mapbox.com/search/geocode/v6/forward')
    expect(url.searchParams.get('q')).toBe('Chicago')
    expect(url.searchParams.get('access_token')).toBe(TOKEN)
    expect(url.searchParams.has('permanent')).toBe(false)
    expect(results).toEqual([{ id: 'id-Chicago, Illinois', label: 'Chicago, Illinois', lat: 41.8781, lon: -87.6298 }])
  })

  it('builds a label from name + place_formatted when full_address is missing', async () => {
    const f = feature('x', 1, 2)
    f.properties = { name: 'Main St', place_formatted: 'Springfield, Illinois' }
    const [r] = await searchPlaces('Main', TOKEN, { fetchImpl: async () => jsonResponse({ features: [f] }) })
    expect(r.label).toBe('Main St, Springfield, Illinois')
  })

  it('returns an empty list for no results', async () => {
    expect(await searchPlaces('zzzz', TOKEN, { fetchImpl: async () => jsonResponse({ features: [] }) })).toEqual([])
  })

  it('drops features with invalid or out-of-range coordinates or no label', async () => {
    const body = {
      features: [
        feature('bad lat', 0, 95),
        feature('bad lon', 200, 0),
        { geometry: { coordinates: ['a', 'b'] }, properties: { full_address: 'strings' } },
        { geometry: { coordinates: [1, 1] }, properties: {} },
        feature('ok', 1, 1),
      ],
    }
    const results = await searchPlaces('test', TOKEN, { fetchImpl: async () => jsonResponse(body) })
    expect(results.map((r) => r.label)).toEqual(['ok'])
  })

  it.each([
    ['rate limit', async () => jsonResponse({}, 429), 'rate_limited'],
    ['unauthorized', async () => jsonResponse({}, 401), 'unauthorized'],
    ['forbidden', async () => jsonResponse({}, 403), 'unauthorized'],
    ['server error', async () => jsonResponse({}, 500), 'http_error'],
    ['network error', async () => { throw new TypeError('Failed to fetch') }, 'network'],
    ['not JSON', async () => ({ ok: true, status: 200, json: async () => { throw new SyntaxError() } }), 'invalid_response'],
    ['wrong shape', async () => jsonResponse({ features: 'nope' }), 'invalid_response'],
    ['null body', async () => jsonResponse(null), 'invalid_response'],
  ])('%s -> GeocodeError(%s)', async (_name, fetchImpl, code) => {
    await expect(searchPlaces('test', TOKEN, { fetchImpl })).rejects.toMatchObject({ name: 'GeocodeError', code })
  })

  it('lets aborts propagate as AbortError', async () => {
    const abort = Object.assign(new Error('aborted'), { name: 'AbortError' })
    await expect(searchPlaces('test', TOKEN, { fetchImpl: async () => { throw abort } })).rejects.toBe(abort)
  })
})

describe('createPlaceSearch', () => {
  let onResults, onError, onLoading

  beforeEach(() => {
    vi.useFakeTimers()
    onResults = vi.fn()
    onError = vi.fn()
    onLoading = vi.fn()
  })

  afterEach(() => vi.useRealTimers())

  // fetch whose responses are resolved manually, in any order.
  function controllableFetch() {
    const pending = []
    const fetchImpl = vi.fn((url, { signal }) => new Promise((resolve, reject) => {
      pending.push({ q: new URL(url).searchParams.get('q'), resolve, reject, signal })
    }))
    return { fetchImpl, pending }
  }

  it('does not search below the minimum length and clears results', () => {
    const { fetchImpl } = controllableFetch()
    const s = createPlaceSearch({ token: TOKEN, onResults, onError, fetchImpl })
    s.search('ch')
    s.search('  c  ')
    vi.advanceTimersByTime(DEBOUNCE_MS * 2)
    expect(MIN_QUERY_LENGTH).toBe(3)
    expect(fetchImpl).not.toHaveBeenCalled()
    expect(onResults).toHaveBeenCalledWith([])
  })

  it('debounces keystrokes into a single request', () => {
    const { fetchImpl } = controllableFetch()
    const s = createPlaceSearch({ token: TOKEN, onResults, onError, fetchImpl })
    for (const text of ['chi', 'chic', 'chica', 'chicag', 'chicago']) {
      s.search(text)
      vi.advanceTimersByTime(DEBOUNCE_MS - 1)
    }
    expect(fetchImpl).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    expect(fetchImpl).toHaveBeenCalledTimes(1)
    expect(new URL(fetchImpl.mock.calls[0][0]).searchParams.get('q')).toBe('chicago')
  })

  it('ignores a slow stale response that arrives after a newer one', async () => {
    const { fetchImpl, pending } = controllableFetch()
    const s = createPlaceSearch({ token: TOKEN, onResults, onError, onLoading, fetchImpl })

    s.search('chicago')
    vi.advanceTimersByTime(DEBOUNCE_MS)
    s.search('cincinnati')
    vi.advanceTimersByTime(DEBOUNCE_MS)
    expect(pending.map((p) => p.q)).toEqual(['chicago', 'cincinnati'])
    expect(pending[0].signal.aborted).toBe(true) // older request is aborted

    pending[1].resolve(jsonResponse({ features: [feature('Cincinnati', -84.5, 39.1)] }))
    await vi.runAllTimersAsync()
    pending[0].resolve(jsonResponse({ features: [feature('Chicago', -87.6, 41.9)] }))
    await vi.runAllTimersAsync()

    const delivered = onResults.mock.calls.map(([r]) => r.map((x) => x.label))
    expect(delivered).toEqual([['Cincinnati']])
    expect(onLoading).toHaveBeenLastCalledWith(false)
  })

  it('ignores a stale error after a newer query', async () => {
    const { fetchImpl, pending } = controllableFetch()
    const s = createPlaceSearch({ token: TOKEN, onResults, onError, fetchImpl })
    s.search('first')
    vi.advanceTimersByTime(DEBOUNCE_MS)
    s.search('second')
    vi.advanceTimersByTime(DEBOUNCE_MS)
    pending[0].resolve(jsonResponse({}, 429))
    pending[1].resolve(jsonResponse({ features: [] }))
    await vi.runAllTimersAsync()
    expect(onError).not.toHaveBeenCalled()
    expect(onResults).toHaveBeenCalledWith([])
  })

  it('ignores results that arrive after the query became too short', async () => {
    const { fetchImpl, pending } = controllableFetch()
    const s = createPlaceSearch({ token: TOKEN, onResults, onError, fetchImpl })
    s.search('chicago')
    vi.advanceTimersByTime(DEBOUNCE_MS)
    s.search('ch')
    pending[0].resolve(jsonResponse({ features: [feature('Chicago', -87.6, 41.9)] }))
    await vi.runAllTimersAsync()
    expect(onResults.mock.calls).toEqual([[[]]])
  })

  it('reports errors for the current query', async () => {
    const { fetchImpl, pending } = controllableFetch()
    const s = createPlaceSearch({ token: TOKEN, onResults, onError, fetchImpl })
    s.search('chicago')
    vi.advanceTimersByTime(DEBOUNCE_MS)
    pending[0].resolve(jsonResponse({}, 429))
    await vi.runAllTimersAsync()
    expect(onError).toHaveBeenCalledTimes(1)
    expect(onError.mock.calls[0][0]).toBeInstanceOf(GeocodeError)
    expect(onError.mock.calls[0][0].code).toBe('rate_limited')
  })

  it('cancel() aborts the in-flight request and drops its result', async () => {
    const { fetchImpl, pending } = controllableFetch()
    const s = createPlaceSearch({ token: TOKEN, onResults, onError, fetchImpl })
    s.search('chicago')
    vi.advanceTimersByTime(DEBOUNCE_MS)
    s.cancel()
    expect(pending[0].signal.aborted).toBe(true)
    pending[0].resolve(jsonResponse({ features: [feature('Chicago', -87.6, 41.9)] }))
    await vi.runAllTimersAsync()
    expect(onResults).not.toHaveBeenCalled()
  })

  it('never caches: the same query searched twice makes two requests', async () => {
    const { fetchImpl, pending } = controllableFetch()
    const s = createPlaceSearch({ token: TOKEN, onResults, onError, fetchImpl })
    for (let i = 0; i < 2; i += 1) {
      s.search('chicago')
      vi.advanceTimersByTime(DEBOUNCE_MS)
      pending[i].resolve(jsonResponse({ features: [] }))
      await vi.runAllTimersAsync()
    }
    expect(fetchImpl).toHaveBeenCalledTimes(2)
  })
})
