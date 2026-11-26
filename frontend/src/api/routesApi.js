// Client for POST /api/routes/ and POST /api/heatmap/ (contract: docs/API.md).

export class ApiError extends Error {
  constructor({ status, code, message, fields = null, service = null }) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.fields = fields
    this.service = service
  }
}

export function planRoutes(request, options = {}) {
  return postJson('/api/routes/', request, { ...options, isValid: (body) => Array.isArray(body?.routes) })
}

// POST /api/heatmap/ (docs/API.md).
export function fetchHeatmap(request, options = {}) {
  return postJson('/api/heatmap/', request, { ...options, isValid: (body) => Array.isArray(body?.cells) })
}

// Shared JSON POST with the API's error format.
export async function postJson(url, request, { signal, fetchImpl = fetch, isValid = () => true } = {}) {
  let response
  try {
    response = await fetchImpl(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(request),
      signal,
    })
  } catch (error) {
    if (error?.name === 'AbortError') throw error
    throw new ApiError({
      status: 0,
      code: 'network_error',
      message: 'Could not reach the server. Check that the backend is running.',
    })
  }

  let body = null
  try {
    body = await response.json()
  } catch {
    body = null
  }

  if (response.ok) {
    if (!body || !isValid(body)) {
      throw new ApiError({ status: response.status, code: 'bad_response', message: 'The server returned an unexpected response.' })
    }
    return body
  }

  const error = body?.error
  throw new ApiError({
    status: response.status,
    code: error?.code ?? 'http_error',
    message: error?.message ?? `Request failed (HTTP ${response.status}).`,
    fields: error?.fields ?? null,
    service: error?.service ?? null,
  })
}

// Flattens DRF field errors ({lat: ["..."]} or ["..."]) into one string per field.
export function flattenFieldErrors(fields) {
  const result = {}
  for (const [name, value] of Object.entries(fields ?? {})) {
    const messages = []
    const walk = (v, prefix) => {
      if (Array.isArray(v)) v.forEach((m) => (typeof m === 'string' ? messages.push(prefix + m) : walk(m, prefix)))
      else if (v && typeof v === 'object') Object.entries(v).forEach(([k, sub]) => walk(sub, `${k}: `))
      else if (typeof v === 'string') messages.push(prefix + v)
    }
    walk(value, '')
    result[name] = messages.join(' ')
  }
  return result
}
