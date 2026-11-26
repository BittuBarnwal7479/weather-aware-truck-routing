// Splits a route's geometry into risk-colored segments at its checkpoints.
//
// The API's checkpoints lie on the route polyline (linear interpolation), and
// segment k (checkpoint k-1 -> k) takes checkpoint k's risk level, as in the
// backend's distance accounting (ASSUMPTIONS.md #11). Every part of the line
// belongs to exactly one segment.

// Coordinates are rounded to 5 decimals by the API, so allow ~2e-5 degrees.
const ON_LINE_TOLERANCE = 2e-5

function distanceToSegment([px, py], [ax, ay], [bx, by]) {
  const dx = bx - ax
  const dy = by - ay
  const lengthSq = dx * dx + dy * dy
  const t = lengthSq === 0 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lengthSq))
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy))
}

// Index i of the geometry segment coords[i] -> coords[i+1] holding the point,
// searching forward from `start` so routes that loop back are handled.
export function locateOnLine(coords, point, start = 0) {
  let best = start
  let bestDistance = Infinity
  for (let i = start; i < coords.length - 1; i += 1) {
    const d = distanceToSegment(point, coords[i], coords[i + 1])
    if (d <= ON_LINE_TOLERANCE) return i
    if (d < bestDistance) {
      bestDistance = d
      best = i
    }
  }
  return best
}

export function splitRouteByCheckpoints(route) {
  const coords = route.geometry.coordinates
  const checkpoints = route.checkpoints
  const features = []
  if (coords.length < 2 || checkpoints.length < 2) return features

  let prevPoint = [checkpoints[0].lon, checkpoints[0].lat]
  let prevIndex = locateOnLine(coords, prevPoint, 0)

  for (let k = 1; k < checkpoints.length; k += 1) {
    const cp = checkpoints[k]
    const point = [cp.lon, cp.lat]
    const index = locateOnLine(coords, point, prevIndex)
    const line = [prevPoint, ...coords.slice(prevIndex + 1, index + 1), point]
    features.push({
      type: 'Feature',
      geometry: { type: 'LineString', coordinates: line },
      properties: {
        route_id: route.route_id,
        risk_level: cp.risk_level,
        from_mile: checkpoints[k - 1].mile,
        to_mile: cp.mile,
      },
    })
    prevPoint = point
    prevIndex = index
  }
  return features
}

// GeoJSON for the map: all routes' risk segments and the selected route's checkpoints.
export function buildMapData(response, selectedRouteId) {
  const segments = []
  for (const route of response.routes) {
    for (const feature of splitRouteByCheckpoints(route)) {
      feature.properties.recommended = route.recommended
      feature.properties.selected = route.route_id === selectedRouteId
      segments.push(feature)
    }
  }
  const selected = response.routes.find((r) => r.route_id === selectedRouteId)
  const checkpoints = (selected?.checkpoints ?? []).map((cp, index) => ({
    type: 'Feature',
    geometry: { type: 'Point', coordinates: [cp.lon, cp.lat] },
    properties: { index, route_id: selected.route_id, risk_level: cp.risk_level },
  }))
  return {
    segments: { type: 'FeatureCollection', features: segments },
    checkpoints: { type: 'FeatureCollection', features: checkpoints },
  }
}

export function boundsOf(response) {
  let minLon = Infinity, minLat = Infinity, maxLon = -Infinity, maxLat = -Infinity
  for (const route of response.routes) {
    for (const [lon, lat] of route.geometry.coordinates) {
      minLon = Math.min(minLon, lon)
      minLat = Math.min(minLat, lat)
      maxLon = Math.max(maxLon, lon)
      maxLat = Math.max(maxLat, lat)
    }
  }
  return Number.isFinite(minLon) ? [[minLon, minLat], [maxLon, maxLat]] : null
}
