// <input type="datetime-local"> works in the browser's local time without a
// zone. The API needs an explicit offset (#27), so we convert to UTC ISO 8601.

const pad = (n) => String(n).padStart(2, '0')

export function toLocalInputValue(date) {
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
    `T${pad(date.getHours())}:${pad(date.getMinutes())}`
  )
}

// Next quarter hour from `now`, as a datetime-local value.
export function defaultDepartureValue(now = new Date()) {
  const d = new Date(now)
  d.setSeconds(0, 0)
  d.setMinutes(Math.ceil((d.getMinutes() + 1) / 15) * 15)
  return toLocalInputValue(d)
}

// "2026-12-01T14:00" (local) -> "2026-12-01T20:00:00Z" (UTC), or null if invalid.
export function localInputToIso(value) {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(value ?? '')) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  return date.toISOString().replace(/\.\d{3}Z$/, 'Z')
}
