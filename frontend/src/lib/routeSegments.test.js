import { describe, expect, it } from 'vitest'

import fixture from '../dev/devFixtureResponse.json'
import { boundsOf, buildMapData, locateOnLine, splitRouteByCheckpoints } from './routeSegments.js'

function cp(mile, lon, lat, risk_level) {
  return { mile, lon, lat, risk_level }
}

const STRAIGHT = {
  route_id: 'r',
  geometry: { coordinates: [[0, 0], [1, 0], [2, 0], [3, 0]] },
  checkpoints: [cp(0, 0, 0, 'low'), cp(50, 1.5, 0, 'high'), cp(100, 3, 0, 'severe')],
}

describe('splitRouteByCheckpoints', () => {
  it('splits at checkpoints and colors segment k with checkpoint k', () => {
    const features = splitRouteByCheckpoints(STRAIGHT)
    expect(features.map((f) => f.geometry.coordinates)).toEqual([
      [[0, 0], [1, 0], [1.5, 0]],
      [[1.5, 0], [2, 0], [3, 0]], // the end point is the checkpoint itself, not repeated
    ])
    expect(features.map((f) => f.properties.risk_level)).toEqual(['high', 'severe'])
    expect(features.map((f) => [f.properties.from_mile, f.properties.to_mile])).toEqual([[0, 50], [50, 100]])
  })

  it('handles two checkpoints on the same geometry segment', () => {
    const route = { ...STRAIGHT, checkpoints: [cp(0, 0, 0, 'low'), cp(10, 0.2, 0, 'moderate'), cp(20, 0.4, 0, 'low'), cp(100, 3, 0, 'low')] }
    const [first, second] = splitRouteByCheckpoints(route)
    expect(first.geometry.coordinates).toEqual([[0, 0], [0.2, 0]])
    expect(second.geometry.coordinates).toEqual([[0.2, 0], [0.4, 0]])
  })

  it('tolerates the API rounding coordinates to 5 decimals', () => {
    const route = { ...STRAIGHT, checkpoints: [cp(0, 0, 0, 'low'), cp(50, 1.500004, 0.000004, 'high'), cp(100, 3, 0, 'low')] }
    expect(locateOnLine(route.geometry.coordinates, [1.500004, 0.000004])).toBe(1)
    expect(splitRouteByCheckpoints(route)).toHaveLength(2)
  })

  it('searches forward, so a route that doubles back is split in order', () => {
    // Goes east, then comes back west on a parallel carriageway ~100 m away.
    const route = {
      route_id: 'loop',
      geometry: { coordinates: [[0, 0], [2, 0], [0, 0.001]] },
      checkpoints: [cp(0, 0, 0, 'low'), cp(10, 1, 0, 'low'), cp(30, 1, 0.0005, 'high')],
    }
    expect(splitRouteByCheckpoints(route)[1].geometry.coordinates).toEqual([[1, 0], [2, 0], [1, 0.0005]])
  })

  it('every vertex of every fixture route is covered, in order, with no gaps', () => {
    for (const route of fixture.routes) {
      const features = splitRouteByCheckpoints(route)
      expect(features).toHaveLength(route.checkpoints.length - 1)
      // Consecutive segments share their boundary point (no gaps).
      for (let i = 1; i < features.length; i += 1) {
        expect(features[i].geometry.coordinates[0]).toEqual(features[i - 1].geometry.coordinates.at(-1))
      }
      // Each original vertex (except the endpoints, which are checkpoints) appears exactly once.
      const inner = features.flatMap((f) => f.geometry.coordinates.slice(1, -1))
      expect(inner).toEqual(route.geometry.coordinates.slice(1, -1))
      expect(features.map((f) => f.properties.risk_level)).toEqual(route.checkpoints.slice(1).map((c) => c.risk_level))
    }
  })
})

describe('buildMapData', () => {
  it('marks recommended and selected segments, and shows checkpoints for the selected route only', () => {
    const data = buildMapData(fixture, 'route-2')
    const props = data.segments.features.map((f) => f.properties)
    expect(new Set(props.filter((p) => p.recommended).map((p) => p.route_id))).toEqual(new Set([fixture.recommended_route_id]))
    expect(new Set(props.filter((p) => p.selected).map((p) => p.route_id))).toEqual(new Set(['route-2']))
    const route2 = fixture.routes.find((r) => r.route_id === 'route-2')
    expect(data.checkpoints.features).toHaveLength(route2.checkpoints.length)
    expect(data.checkpoints.features.every((f) => f.properties.route_id === 'route-2')).toBe(true)
  })

  it('bounds cover all routes', () => {
    const [[minLon, minLat], [maxLon, maxLat]] = boundsOf(fixture)
    for (const route of fixture.routes) {
      for (const [lon, lat] of route.geometry.coordinates) {
        expect(lon).toBeGreaterThanOrEqual(minLon)
        expect(lon).toBeLessThanOrEqual(maxLon)
        expect(lat).toBeGreaterThanOrEqual(minLat)
        expect(lat).toBeLessThanOrEqual(maxLat)
      }
    }
  })
})
