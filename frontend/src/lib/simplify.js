// Geometry-preserving line simplification for the heatmap request (ASSUMPTIONS.md #40).
//
// Ramer–Douglas–Peucker in plain degree space: every removed vertex is within
// `tolerance` degrees of the simplified line. The tolerance is sent to the
// backend, which widens the corridor by it, so no part of the real route is
// left out of the grid.

export const MAX_POINTS_PER_ROUTE = 500
// Tried in order until the line has <= MAX_POINTS_PER_ROUTE points.
// 0.0001° ≈ 11 m; 0.05° ≈ 5.5 km (the backend's maximum).
export const TOLERANCES_DEG = [0, 0.0001, 0.0002, 0.0005, 0.001, 0.002, 0.005, 0.01, 0.02, 0.05]

function perpendicularDistance([px, py], [ax, ay], [bx, by]) {
  const dx = bx - ax
  const dy = by - ay
  const lengthSq = dx * dx + dy * dy
  const t = lengthSq === 0 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lengthSq))
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy))
}

// Iterative RDP (no recursion, safe for long routes). Keeps both endpoints.
export function rdp(points, tolerance) {
  if (points.length <= 2) return points.slice()
  const keep = new Uint8Array(points.length)
  keep[0] = 1
  keep[points.length - 1] = 1
  const stack = [[0, points.length - 1]]
  while (stack.length) {
    const [first, last] = stack.pop()
    let maxDistance = -1
    let index = -1
    for (let i = first + 1; i < last; i += 1) {
      const d = perpendicularDistance(points[i], points[first], points[last])
      if (d > maxDistance) {
        maxDistance = d
        index = i
      }
    }
    if (index !== -1 && maxDistance > tolerance) {
      keep[index] = 1
      stack.push([first, index], [index, last])
    }
  }
  return points.filter((_, i) => keep[i])
}

// Smallest listed tolerance that brings the line to <= maxPoints.
// RDP with a larger tolerance never keeps more points, so a binary search over
// the list finds the same tolerance as trying each in turn, with fewer passes.
export function simplifyLine(points, maxPoints = MAX_POINTS_PER_ROUTE) {
  if (points.length <= maxPoints) return { coordinates: points.slice(), tolerance: 0 }
  let lo = 0
  let hi = TOLERANCES_DEG.length - 1
  let best = null
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    const simplified = rdp(points, TOLERANCES_DEG[mid])
    if (simplified.length <= maxPoints) {
      best = { coordinates: simplified, tolerance: TOLERANCES_DEG[mid] }
      hi = mid - 1
    } else {
      lo = mid + 1
    }
  }
  if (!best) throw new Error(`Route cannot be simplified to ${maxPoints} points within ${TOLERANCES_DEG.at(-1)}°.`)
  return best
}

// Corridor for POST /api/heatmap/: every route, one shared (largest) tolerance.
export function buildCorridor(routes, maxPoints = MAX_POINTS_PER_ROUTE) {
  const simplified = routes.map((r) => simplifyLine(r.geometry.coordinates, maxPoints))
  return {
    corridor: simplified.map((s) => s.coordinates),
    simplification_tolerance_deg: Math.max(0, ...simplified.map((s) => s.tolerance)),
  }
}
