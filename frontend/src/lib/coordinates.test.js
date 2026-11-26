import { describe, expect, it } from 'vitest'

import { formatLatLon, parseLatLon } from './coordinates.js'

describe('parseLatLon', () => {
  it('parses comma or space separated lat, lon', () => {
    expect(parseLatLon('41.8781, -87.6298')).toEqual({ lat: 41.8781, lon: -87.6298 })
    expect(parseLatLon('  41.8781 -87.6298 ')).toEqual({ lat: 41.8781, lon: -87.6298 })
    expect(parseLatLon('+10,+20')).toEqual({ lat: 10, lon: 20 })
  })

  it('accepts the exact range boundaries', () => {
    for (const [text, expected] of [
      ['90, 180', { lat: 90, lon: 180 }],
      ['-90, -180', { lat: -90, lon: -180 }],
      ['0, 0', { lat: 0, lon: 0 }],
    ]) {
      expect(parseLatLon(text)).toEqual(expected)
    }
  })

  it('rejects values just outside the ranges', () => {
    for (const text of ['90.000001, 0', '-90.000001, 0', '0, 180.000001', '0, -180.000001', '91, 0', '0, 200']) {
      expect(parseLatLon(text), text).toBeNull()
    }
  })

  it('rejects malformed input', () => {
    for (const text of ['', 'Chicago', '41.8', '41.8,', ',87', '1e1, 2', 'NaN, 0', 'Infinity, 0', '1,2,3', null, undefined]) {
      expect(parseLatLon(text), String(text)).toBeNull()
    }
  })

  it('formats to 5 decimals', () => {
    expect(formatLatLon({ lat: 41.8781, lon: -87.6298 })).toBe('41.87810, -87.62980')
  })
})
