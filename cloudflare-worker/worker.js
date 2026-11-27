// Cloudflare Worker: authenticated, allowlisted proxy for the one Open-Meteo
// endpoint the Django backend uses (GET /v1/forecast).
//
// Why: Open-Meteo rate-limits by IP, and Render's shared outbound IPs are
// already over the free limit. Open-Meteo's terms suggest Cloudflare Workers,
// "as we apply limits per Cloudflare user" (https://open-meteo.com/en/terms).
//
// - Only GET /v1/forecast, only the query parameters the backend sends, and a
//   fixed upstream URL: it cannot be used to fetch arbitrary URLs.
// - Requests must carry the shared secret in X-Proxy-Key (Worker secret
//   PROXY_KEY). Without PROXY_KEY configured, every request is refused.
// - Open-Meteo's status, body, Content-Type and Retry-After are passed through
//   unchanged, so the backend's error handling works as with direct access.
// - No caching here (the backend caches heatmaps), no CORS (server-to-server).
// Deployment: docs/CLOUDFLARE_WORKER.md

export const UPSTREAM_URL = 'https://api.open-meteo.com/v1/forecast'
export const PROXY_PATH = '/v1/forecast'
// Below the backend's 10 s request timeout, so the backend gets a clear 504
// instead of timing out itself.
export const UPSTREAM_TIMEOUT_MS = 9000

const MAX_LOCATIONS = 50 // backend batch size (MAX_LOCATIONS_PER_REQUEST)
const HOURLY_VARIABLES = new Set(['wind_speed_10m', 'rain', 'showers', 'snowfall'])
const NUMBER = '-?\\d{1,3}(?:\\.\\d{1,5})?'
const NUMBER_LIST = new RegExp(`^${NUMBER}(?:,${NUMBER}){0,${MAX_LOCATIONS - 1}}$`)
const HOUR = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/

// Comma-separated list of up to 50 numbers, each within [-limit, limit].
function coordinateList(name, limit) {
  return (v) => {
    if (!NUMBER_LIST.test(v)) return `${name} must be a list of up to 50 numbers`
    const inRange = v.split(',').every((n) => Math.abs(Number(n)) <= limit)
    return inRange ? null : `${name} must be between -${limit} and ${limit}`
  }
}

// name -> validator returning an error reason, or null when the value is valid.
const PARAMETERS = {
  latitude: coordinateList('latitude', 90),
  longitude: coordinateList('longitude', 180),
  hourly: (v) => {
    const names = v.split(',')
    const valid = names.every((n) => HOURLY_VARIABLES.has(n)) && new Set(names).size === names.length
    return valid ? null : 'hourly contains an unsupported variable'
  },
  timezone: (v) => (v === 'GMT' ? null : 'timezone must be GMT'),
  timeformat: (v) => (v === 'unixtime' ? null : 'timeformat must be unixtime'),
  start_hour: (v) => (HOUR.test(v) ? null : 'start_hour must be YYYY-MM-DDTHH:MM'),
  end_hour: (v) => (HOUR.test(v) ? null : 'end_hour must be YYYY-MM-DDTHH:MM'),
}

// Same shape as Open-Meteo's own errors ({"error": true, "reason": ...}), so the
// backend reports the reason. Reasons start with "proxy:" to tell them apart.
function proxyError(status, reason, extraHeaders = {}) {
  return new Response(JSON.stringify({ error: true, reason: `proxy: ${reason}` }), {
    status,
    headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store', ...extraHeaders },
  })
}

async function sha256(text) {
  return new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text)))
}

// Constant-time comparison of fixed-length digests (no early exit, no length leak).
async function keyMatches(given, expected) {
  const [a, b] = await Promise.all([sha256(given), sha256(expected)])
  let diff = 0
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i]
  return diff === 0
}

// Returns [upstreamSearchParams, null] or [null, reason].
export function validateQuery(searchParams) {
  const seen = new Map()
  for (const [name, value] of searchParams) {
    if (!Object.hasOwn(PARAMETERS, name)) return [null, `unsupported parameter ${name}`]
    if (seen.has(name)) return [null, `duplicate parameter ${name}`]
    seen.set(name, value)
  }
  const upstream = new URLSearchParams()
  for (const [name, validate] of Object.entries(PARAMETERS)) {
    if (!seen.has(name)) return [null, `missing parameter ${name}`]
    const reason = validate(seen.get(name))
    if (reason) return [null, reason]
    upstream.set(name, seen.get(name))
  }
  if (seen.get('latitude').split(',').length !== seen.get('longitude').split(',').length) {
    return [null, 'latitude and longitude must have the same number of values']
  }
  return [upstream, null]
}

export async function handleRequest(request, env, { fetchImpl = fetch, timeoutMs = UPSTREAM_TIMEOUT_MS } = {}) {
  if (!env?.PROXY_KEY) return proxyError(500, 'not configured')
  if (!(await keyMatches(request.headers.get('X-Proxy-Key') ?? '', env.PROXY_KEY))) {
    return proxyError(401, 'invalid or missing key')
  }
  if (request.method !== 'GET') return proxyError(405, 'only GET is allowed', { Allow: 'GET' })
  const url = new URL(request.url)
  if (url.pathname !== PROXY_PATH) return proxyError(404, 'not found')
  const [query, reason] = validateQuery(url.searchParams)
  if (!query) return proxyError(400, reason)

  let upstream
  try {
    upstream = await fetchImpl(`${UPSTREAM_URL}?${query}`, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(timeoutMs),
    })
  } catch (err) {
    if (err?.name === 'TimeoutError' || err?.name === 'AbortError') {
      return proxyError(504, 'Open-Meteo timed out')
    }
    return proxyError(502, 'Open-Meteo request failed')
  }
  const headers = { 'Cache-Control': 'no-store' }
  for (const name of ['Content-Type', 'Retry-After']) {
    const value = upstream.headers.get(name)
    if (value) headers[name] = value
  }
  return new Response(upstream.body, { status: upstream.status, headers })
}

export default {
  fetch: (request, env) => handleRequest(request, env),
}
