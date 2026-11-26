import { describe, expect, it, vi } from 'vitest'

import { ApiError, flattenFieldErrors, planRoutes } from './routesApi.js'

function jsonResponse(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body }
}

const REQUEST = {
  origin: { lat: 41.88, lon: -87.63 },
  destination: { lat: 39.1, lon: -84.51 },
  departure_time: '2026-12-01T14:00:00Z',
  load_lb: 35000,
  checkpoint_interval_miles: 25,
}

describe('planRoutes', () => {
  it('POSTs JSON to /api/routes/ and returns the body', async () => {
    const body = { routes: [], recommended_route_id: null }
    const fetchImpl = vi.fn(async () => jsonResponse(body))
    expect(await planRoutes(REQUEST, { fetchImpl })).toBe(body)
    const [url, init] = fetchImpl.mock.calls[0]
    expect(url).toBe('/api/routes/')
    expect(init.method).toBe('POST')
    expect(init.headers['Content-Type']).toBe('application/json')
    expect(JSON.parse(init.body)).toEqual(REQUEST)
  })

  it('turns API error bodies into ApiError with code, fields and service', async () => {
    const error = { code: 'invalid_request', message: 'Request validation failed.', fields: { load_lb: ['Must be >= 0.'] } }
    const fetchImpl = async () => jsonResponse({ error }, 400)
    await expect(planRoutes(REQUEST, { fetchImpl })).rejects.toMatchObject({
      name: 'ApiError', status: 400, code: 'invalid_request', fields: error.fields,
    })
  })

  it('keeps upstream error details from the API', async () => {
    const fetchImpl = async () => jsonResponse({ error: { code: 'upstream_rate_limited', message: 'Open-Meteo rate limit reached.', service: 'Open-Meteo' } }, 503)
    await expect(planRoutes(REQUEST, { fetchImpl })).rejects.toMatchObject({ status: 503, code: 'upstream_rate_limited', service: 'Open-Meteo' })
  })

  it('handles non-JSON error pages', async () => {
    const fetchImpl = async () => ({ ok: false, status: 502, json: async () => { throw new SyntaxError() } })
    await expect(planRoutes(REQUEST, { fetchImpl })).rejects.toMatchObject({ code: 'http_error', message: 'Request failed (HTTP 502).' })
  })

  it('rejects a 200 response that does not match the contract', async () => {
    await expect(planRoutes(REQUEST, { fetchImpl: async () => jsonResponse({ nope: true }) }))
      .rejects.toMatchObject({ code: 'bad_response' })
  })

  it('maps network failures to network_error', async () => {
    const fetchImpl = async () => { throw new TypeError('Failed to fetch') }
    const error = await planRoutes(REQUEST, { fetchImpl }).catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error.code).toBe('network_error')
  })

  it('lets aborts through unchanged', async () => {
    const abort = Object.assign(new Error('aborted'), { name: 'AbortError' })
    await expect(planRoutes(REQUEST, { fetchImpl: async () => { throw abort } })).rejects.toBe(abort)
  })
})

describe('flattenFieldErrors', () => {
  it('flattens DRF nested and list errors', () => {
    expect(flattenFieldErrors({
      origin: { lat: ['Must be less than or equal to 90.'] },
      load_lb: ['Must be greater than or equal to 0.'],
      destination: ['Origin and destination must be different locations.'],
    })).toEqual({
      origin: 'lat: Must be less than or equal to 90.',
      load_lb: 'Must be greater than or equal to 0.',
      destination: 'Origin and destination must be different locations.',
    })
    expect(flattenFieldErrors(null)).toEqual({})
  })
})
