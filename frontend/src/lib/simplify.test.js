import { describe, expect, it } from 'vitest'

import fixture from '../dev/devFixtureResponse.json'
import { buildCorridor, MAX_POINTS_PER_ROUTE, rdp, simplifyLine, TOLERANCES_DEG } from './simplify.js'

function distanceToSegment([px, py], [ax, ay], [bx, by]) {
  const dx = bx - ax
  const dy = by - ay
  const lengthSq = dx * dx + dy * dy
  const t = lengthSq === 0 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lengthSq))
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy))
}

function maxDeviation(original, simplified) {
  let worst = 0
  for (const p of original) {
    let best = Infinity
    for (let i = 0; i < simplified.length - 1; i += 1) best = Math.min(best, distanceToSegment(p, simplified[i], simplified[i + 1]))
    worst = Math.max(worst, best)
  }
  return worst
}

// A long winding test line (lon, lat): 3000 points.
const WIGGLY = Array.from({ length: 3000 }, (_, i) => {
  const t = i / 2999
  return [-120 + 40 * t + 0.05 * Math.sin(t * 400), 35 + 5 * t + 0.03 * Math.cos(t * 300)]
})

describe('rdp', () => {
  it('keeps endpoints and every vertex stays within the tolerance', () => {
    for (const tol of [0.0005, 0.005, 0.02]) {
      const s = rdp(WIGGLY, tol)
      expect(s[0]).toEqual(WIGGLY[0])
      expect(s.at(-1)).toEqual(WIGGLY.at(-1))
      expect(maxDeviation(WIGGLY, s)).toBeLessThanOrEqual(tol + 1e-12)
    }
  })

  it('keeps the shape (not every-nth sampling): a sharp detour survives', () => {
    const line = [[0, 0], [1, 0], [1.001, 0.5], [1.002, 0], [2, 0]]
    expect(rdp(line, 0.01)).toContainEqual([1.001, 0.5])
  })

  it('removes collinear points at tolerance 0', () => {
    expect(rdp([[0, 0], [1, 0], [2, 0], [3, 0]], 0)).toEqual([[0, 0], [3, 0]])
  })
})

describe('simplifyLine', () => {
  it('leaves short lines untouched with tolerance 0', () => {
    const line = fixture.routes[0].geometry.coordinates
    const { coordinates, tolerance } = simplifyLine(line)
    expect(tolerance).toBe(0)
    expect(coordinates).toEqual(line)
  })

  it('uses the smallest listed tolerance that fits 500 points', () => {
    const { coordinates, tolerance } = simplifyLine(WIGGLY)
    expect(coordinates.length).toBeLessThanOrEqual(MAX_POINTS_PER_ROUTE)
    const previous = TOLERANCES_DEG[TOLERANCES_DEG.indexOf(tolerance) - 1]
    expect(rdp(WIGGLY, previous).length).toBeGreaterThan(MAX_POINTS_PER_ROUTE)
    expect(maxDeviation(WIGGLY, coordinates)).toBeLessThanOrEqual(tolerance + 1e-12)
  })

  it('throws instead of exceeding the backend maximum tolerance', () => {
    // Every vertex is a 1° spike, so no tolerance up to 0.05° can drop any of them.
    const zigzag = Array.from({ length: 600 }, (_, i) => [i * 0.01, i % 2 ? 1 : 0])
    expect(() => simplifyLine(zigzag)).toThrow(/cannot be simplified/)
  })
})

describe('buildCorridor', () => {
  it('sends every route and the largest tolerance used', () => {
    const routes = [{ geometry: { coordinates: WIGGLY } }, { geometry: { coordinates: [[0, 0], [1, 1]] } }]
    const body = buildCorridor(routes)
    expect(body.corridor).toHaveLength(2)
    expect(body.corridor[1]).toEqual([[0, 0], [1, 1]])
    expect(body.simplification_tolerance_deg).toBe(simplifyLine(WIGGLY).tolerance)
    expect(body.corridor.every((line) => line.length <= 500)).toBe(true)
  })
})
