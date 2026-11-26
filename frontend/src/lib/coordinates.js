// Parses "lat, lon" typed by the user (e.g. "41.8781, -87.6298").
// Returns { lat, lon } or null. Latitude comes first; the order is not guessed.
// Valid ranges: latitude -90..90, longitude -180..180 (inclusive).
const PATTERN = /^\s*([+-]?\d+(?:\.\d+)?)\s*(?:,\s*|\s+)([+-]?\d+(?:\.\d+)?)\s*$/

export function isValidLat(lat) {
  return Number.isFinite(lat) && lat >= -90 && lat <= 90
}

export function isValidLon(lon) {
  return Number.isFinite(lon) && lon >= -180 && lon <= 180
}

export function parseLatLon(text) {
  const match = PATTERN.exec(text ?? '')
  if (!match) return null
  const lat = Number(match[1])
  const lon = Number(match[2])
  if (!isValidLat(lat) || !isValidLon(lon)) return null
  return { lat, lon }
}

export function formatLatLon({ lat, lon }) {
  return `${lat.toFixed(5)}, ${lon.toFixed(5)}`
}
