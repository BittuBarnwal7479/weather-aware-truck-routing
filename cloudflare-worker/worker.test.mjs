// Worker tests: node --test cloudflare-worker/   (Node 20+, no dependencies)
// Upstream fetch is always a fake; these tests never reach Open-Meteo.
import assert from 'node:assert/strict'
import { test } from 'node:test'

import worker, { handleRequest, UPSTREAM_URL } from './worker.js'

const KEY = 'fake-proxy-key'
const ENV = { PROXY_KEY: KEY }
const QUERY = new URLSearchParams({
  latitude: '41.88000,39.10000',
  longitude: '-87.63000,-84.51000',
  hourly: 'wind_speed_10m,rain,showers,snowfall',
  timezone: 'GMT',
  timeformat: 'unixtime',
  start_hour: '2026-12-01T12:00',
  end_hour: '2026-12-03T12:00',
})

function request({ key = KEY, method = 'GET', path = '/v1/forecast', query = QUERY } = {}) {
  const headers = key === null ? {} : { 'X-Proxy-Key': key }
  return new Request(`https://proxy.example.workers.dev${path}?${query}`, { method, headers })
}

function fakeFetch(response) {
  const calls = []
  const impl = async (url, init) => {
    calls.push({ url, init })
    if (response instanceof Error) throw response
    return typeof response === 'function' ? response(url, init) : response
  }
  return { impl, calls }
}

const jsonResponse = (status, body, headers = {}) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } })

async function call(req, fetchImpl, env = ENV, timeoutMs) {
  const res = await handleRequest(req, env, { fetchImpl, timeoutMs })
  return { res, body: await res.json() }
}

// --- Authentication -------------------------------------------------------

test('missing key is rejected without calling Open-Meteo', async () => {
  const f = fakeFetch(jsonResponse(200, {}))
  const { res, body } = await call(request({ key: null }), f.impl)
  assert.equal(res.status, 401)
  assert.deepEqual(body, { error: true, reason: 'proxy: invalid or missing key' })
  assert.equal(f.calls.length, 0)
})

test('wrong key (same and different length) is rejected', async () => {
  for (const key of ['fake-proxy-kez', 'x', `${KEY}x`]) {
    const f = fakeFetch(jsonResponse(200, {}))
    const { res } = await call(request({ key }), f.impl)
    assert.equal(res.status, 401, key)
    assert.equal(f.calls.length, 0)
  }
})

test('without a configured PROXY_KEY every request is refused (fails closed)', async () => {
  for (const env of [{}, { PROXY_KEY: '' }, null]) {
    const f = fakeFetch(jsonResponse(200, {}))
    const { res, body } = await call(request({ key: '' }), f.impl, env)
    assert.equal(res.status, 500)
    assert.equal(body.reason, 'proxy: not configured')
    assert.equal(f.calls.length, 0)
  }
})

test('unauthenticated browser request with tracking parameters gets 401, not 400 or 500', async () => {
  // Regression: the request seen in the Cloudflare log (no key, browser UA, utm_source).
  const req = new Request('https://proxy.example.workers.dev/v1/forecast?utm_source=chatgpt.com', {
    headers: { 'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0' },
  })
  const f = fakeFetch(jsonResponse(200, {}))
  const { res, body } = await call(req, f.impl)
  assert.equal(res.status, 401)
  assert.deepEqual(body, { error: true, reason: 'proxy: invalid or missing key' })
  assert.equal(f.calls.length, 0)
})

test('authentication is checked before the method and path', async () => {
  const f = fakeFetch(jsonResponse(200, {}))
  assert.equal((await call(request({ key: 'bad', method: 'POST' }), f.impl)).res.status, 401)
  assert.equal((await call(request({ key: 'bad', path: '/v1/archive' }), f.impl)).res.status, 401)
})

// --- Allowlist and validation ---------------------------------------------

test('only GET /v1/forecast is allowed', async () => {
  const f = fakeFetch(jsonResponse(200, {}))
  const post = await call(request({ method: 'POST' }), f.impl)
  assert.equal(post.res.status, 405)
  assert.equal(post.res.headers.get('Allow'), 'GET')
  for (const path of ['/', '/v1/archive', '/v1/forecast/', '/v1/forecast/x', '/https://example.com/v1/forecast']) {
    assert.equal((await call(request({ path }), f.impl)).res.status, 404, path)
  }
  assert.equal(f.calls.length, 0)
})

test('invalid parameters are rejected with a reason and never forwarded', async () => {
  const cases = {
    'unsupported parameter url': { url: 'https://example.com' },
    'unsupported parameter apikey': { apikey: 'x' },
    'hourly contains an unsupported variable': { hourly: 'wind_speed_10m,temperature_2m' },
    'timezone must be GMT': { timezone: 'auto' },
    'timeformat must be unixtime': { timeformat: 'iso8601' },
    'start_hour must be YYYY-MM-DDTHH:MM': { start_hour: '2026-12-01' },
    'latitude must be a list of up to 50 numbers': { latitude: '41.88;DROP' },
    'longitude must be a list of up to 50 numbers': { longitude: Array(51).fill('1.00000').join(',') },
    'latitude and longitude must have the same number of values': { latitude: '41.88000' },
  }
  for (const [reason, override] of Object.entries(cases)) {
    const query = new URLSearchParams(QUERY)
    for (const [k, v] of Object.entries(override)) query.set(k, v)
    const f = fakeFetch(jsonResponse(200, {}))
    const { res, body } = await call(request({ query }), f.impl)
    assert.equal(res.status, 400, reason)
    assert.equal(body.reason, `proxy: ${reason}`)
    assert.equal(f.calls.length, 0)
  }
})

test('missing and duplicate parameters are rejected', async () => {
  const missing = new URLSearchParams(QUERY)
  missing.delete('end_hour')
  const duplicate = new URLSearchParams(QUERY)
  duplicate.append('latitude', '1.00000')
  const f = fakeFetch(jsonResponse(200, {}))
  assert.equal((await call(request({ query: missing }), f.impl)).body.reason, 'proxy: missing parameter end_hour')
  assert.equal((await call(request({ query: duplicate }), f.impl)).body.reason, 'proxy: duplicate parameter latitude')
  assert.equal(f.calls.length, 0)
})

function withCoordinates(latitude, longitude) {
  const query = new URLSearchParams(QUERY)
  query.set('latitude', latitude)
  query.set('longitude', longitude)
  return query
}

test('out-of-range coordinates are rejected and never forwarded', async () => {
  const cases = [
    ['90.00001', '0.00000', 'latitude must be between -90 and 90'],
    ['-90.00001', '0.00000', 'latitude must be between -90 and 90'],
    ['123.00000', '0.00000', 'latitude must be between -90 and 90'],
    ['0.00000', '180.00001', 'longitude must be between -180 and 180'],
    ['0.00000', '-180.00001', 'longitude must be between -180 and 180'],
    ['0.00000', '-999.00000', 'longitude must be between -180 and 180'],
    // One bad value in a multi-location list rejects the whole request.
    ['41.88000,91.00000', '-87.63000,-84.51000', 'latitude must be between -90 and 90'],
    ['41.88000,39.10000', '-87.63000,181.00000', 'longitude must be between -180 and 180'],
  ]
  for (const [lat, lon, reason] of cases) {
    const f = fakeFetch(jsonResponse(200, {}))
    const { res, body } = await call(request({ query: withCoordinates(lat, lon) }), f.impl)
    assert.equal(res.status, 400, `${lat} / ${lon}`)
    assert.equal(body.reason, `proxy: ${reason}`)
    assert.equal(f.calls.length, 0)
  }
})

test('boundary coordinates (±90, ±180) are accepted', async () => {
  const query = withCoordinates('90.00000,-90.00000,0.00000', '180.00000,-180.00000,-0.00000')
  const f = fakeFetch(jsonResponse(200, []))
  const { res } = await call(request({ query }), f.impl)
  assert.equal(res.status, 200)
  assert.equal(f.calls.length, 1)
  assert.equal(new URL(f.calls[0].url).searchParams.get('latitude'), '90.00000,-90.00000,0.00000')
})

// --- Forwarding -----------------------------------------------------------

test('a valid request is forwarded to the fixed Open-Meteo URL with the same parameters', async () => {
  const upstreamBody = [{ latitude: 41.875, longitude: -87.625, hourly: { time: [1] } }]
  const f = fakeFetch(jsonResponse(200, upstreamBody, { 'X-Upstream-Only': 'dropped' }))
  const { res, body } = await call(request(), f.impl)
  assert.equal(res.status, 200)
  assert.deepEqual(body, upstreamBody)
  assert.equal(res.headers.get('Content-Type'), 'application/json')
  assert.equal(res.headers.get('X-Upstream-Only'), null)
  assert.equal(f.calls.length, 1)
  const sent = new URL(f.calls[0].url)
  assert.equal(`${sent.origin}${sent.pathname}`, UPSTREAM_URL)
  assert.deepEqual(Object.fromEntries(sent.searchParams), Object.fromEntries(QUERY))
  assert.equal(f.calls[0].init.method, 'GET')
  assert.ok(f.calls[0].init.signal instanceof AbortSignal)
  // The shared secret is never sent to Open-Meteo.
  assert.equal(JSON.stringify(f.calls[0]).includes(KEY), false)
})

test('Open-Meteo 429 is passed through with Retry-After', async () => {
  const f = fakeFetch(jsonResponse(429, { error: true, reason: 'Minutely API request limit exceeded.' }, { 'Retry-After': '60' }))
  const { res, body } = await call(request(), f.impl)
  assert.equal(res.status, 429)
  assert.equal(res.headers.get('Retry-After'), '60')
  assert.equal(body.reason, 'Minutely API request limit exceeded.')
})

test('Open-Meteo 400 and 500 are passed through unchanged', async () => {
  for (const [status, body] of [[400, { error: true, reason: 'Parameter x invalid' }], [500, { error: true, reason: 'boom' }]]) {
    const f = fakeFetch(jsonResponse(status, body))
    const out = await call(request(), f.impl)
    assert.equal(out.res.status, status)
    assert.deepEqual(out.body, body)
  }
})

test('an upstream timeout becomes 504', async () => {
  // Real AbortSignal.timeout with a short limit and an upstream that never answers.
  const hang = (url, init) => new Promise((_, reject) => {
    init.signal.addEventListener('abort', () => reject(init.signal.reason))
  })
  const { res, body } = await call(request(), hang, ENV, 20)
  assert.equal(res.status, 504)
  assert.equal(body.reason, 'proxy: Open-Meteo timed out')
})

test('a network failure becomes 502 without leaking details', async () => {
  const f = fakeFetch(new TypeError('connect ECONNREFUSED 1.2.3.4'))
  const { res, body } = await call(request(), f.impl)
  assert.equal(res.status, 502)
  assert.deepEqual(body, { error: true, reason: 'proxy: Open-Meteo request failed' })
})

test('default export uses handleRequest', async () => {
  const res = await worker.fetch(request({ key: null }), ENV)
  assert.equal(res.status, 401)
})
