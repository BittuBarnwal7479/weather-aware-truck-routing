// Display formatting only. Values are already rounded by the API (#28).

export function formatMiles(value) {
  return `${Number(value).toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 2 })} mi`
}

export function formatDuration(totalSeconds) {
  const minutes = Math.round(totalSeconds / 60)
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  if (h === 0) return `${m} min`
  return m === 0 ? `${h} h` : `${h} h ${m} min`
}

// Shows the time in the viewer's local time zone, with the zone name.
export function formatDateTime(iso, timeZone) {
  return new Date(iso).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZoneName: 'short',
    ...(timeZone ? { timeZone } : {}),
  })
}

export function formatRisk(value) {
  return Number(value).toFixed(3)
}
