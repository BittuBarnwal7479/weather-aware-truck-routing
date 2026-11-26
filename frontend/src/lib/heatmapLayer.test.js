import { describe, expect, it } from 'vitest'

import heatmapFixture from '../dev/devHeatmapFixture.json'
import { cellsToGeoJSON, heatFillColor, heatFillOpacity, NO_FORECAST_COLOR } from './heatmapLayer.js'
import { RISK_LEVELS } from './risk.js'

function cell(overrides = {}) {
  const n = 49
  return {
    bounds: [-87.7, 41.8, -87.6, 41.9],
    wind_level: Array(n).fill(0),
    rain_level: Array(n).fill(1),
    snow_level: Array(n).fill(null),
    ...overrides,
  }
}

describe('cellsToGeoJSON', () => {
  it('draws each cell as its exact square, with one scalar property per hour', () => {
    const geo = cellsToGeoJSON({ cells: [cell({ wind_level: [3, ...Array(48).fill(0)] })] })
    const [f] = geo.features
    expect(f.geometry.coordinates[0]).toEqual([[-87.7, 41.8], [-87.6, 41.8], [-87.6, 41.9], [-87.7, 41.9], [-87.7, 41.8]])
    expect(f.properties.w0).toBe(3)
    expect(f.properties.w48).toBe(0)
    expect(f.properties.r10).toBe(1)
    expect(f.properties.index).toBe(0)
  })

  it('leaves missing levels out (shown as No forecast), never fills them', () => {
    const geo = cellsToGeoJSON({ cells: [cell({ wind_level: [null, 2, ...Array(47).fill(null)] })] })
    const p = geo.features[0].properties
    expect('w0' in p).toBe(false)
    expect(p.w1).toBe(2)
    expect('w2' in p).toBe(false)
    expect(Object.keys(p).some((k) => k.startsWith('s'))).toBe(false) // snow all null
  })

  it('handles the full fixture', () => {
    const geo = cellsToGeoJSON(heatmapFixture)
    expect(geo.features).toHaveLength(heatmapFixture.cell_count)
  })
})

describe('heat style expressions', () => {
  it('reads the selected variable and hour', () => {
    expect(heatFillColor('rain_in_hr', 17)[1]).toEqual(['coalesce', ['get', 'r17'], -1])
    expect(heatFillColor('wind_mph', 0)[1]).toEqual(['coalesce', ['get', 'w0'], -1])
    expect(heatFillOpacity('snow_in_hr', 48)[1][1]).toEqual(['coalesce', ['get', 's48'], -1])
  })

  it('uses the route risk colours per level and grey for no forecast', () => {
    const expr = heatFillColor('wind_mph', 0)
    RISK_LEVELS.forEach((level, score) => {
      expect(expr[expr.indexOf(score) + 1]).toBe(level.color)
    })
    expect(expr.at(-1)).toBe(NO_FORECAST_COLOR)
  })
})
