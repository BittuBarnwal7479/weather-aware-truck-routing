import { describe, expect, it, vi } from 'vitest'

import { readPublicToken } from '../config.js'
import { defaultDepartureValue, localInputToIso, toLocalInputValue } from './departure.js'
import { formatDuration, formatMiles } from './format.js'
import { validateTrip } from './tripValidation.js'

describe('readPublicToken', () => {
  it('accepts only public pk.* tokens', () => {
    expect(readPublicToken('pk.abc')).toBe('pk.abc')
    expect(readPublicToken('  pk.abc  ')).toBe('pk.abc')
    expect(readPublicToken('')).toBeNull()
    expect(readPublicToken(undefined)).toBeNull()
  })

  it('refuses secret sk.* tokens and anything else', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {})
    expect(readPublicToken('sk.secret')).toBeNull()
    expect(readPublicToken('tk.temp')).toBeNull()
    expect(spy).toHaveBeenCalledTimes(2)
    spy.mockRestore()
  })
})

describe('departure conversion', () => {
  it('converts local datetime-local values to UTC ISO 8601 with Z', () => {
    const local = new Date(2026, 11, 1, 14, 30) // 14:30 local
    expect(localInputToIso(toLocalInputValue(local))).toBe(local.toISOString().replace('.000Z', 'Z'))
  })

  it('rejects empty and malformed values', () => {
    for (const v of ['', null, '2026-12-01', '2026-12-01 14:00', 'tomorrow']) expect(localInputToIso(v)).toBeNull()
  })

  it('defaults to the next quarter hour, never in the past', () => {
    expect(defaultDepartureValue(new Date(2026, 11, 1, 14, 0, 30))).toBe('2026-12-01T14:15')
    expect(defaultDepartureValue(new Date(2026, 11, 1, 14, 7))).toBe('2026-12-01T14:15')
    expect(defaultDepartureValue(new Date(2026, 11, 1, 14, 50))).toBe('2026-12-01T15:00')
    expect(defaultDepartureValue(new Date(2026, 11, 31, 23, 55))).toBe('2027-01-01T00:00')
  })
})

describe('format', () => {
  it('formats durations and miles', () => {
    expect(formatDuration(59 * 60)).toBe('59 min')
    expect(formatDuration(2 * 3600)).toBe('2 h')
    expect(formatDuration(12000)).toBe('3 h 20 min')
    expect(formatMiles(12.5)).toBe('12.5 mi')
    expect(formatMiles(1234)).toBe('1,234.0 mi')
  })
})

describe('validateTrip', () => {
  const ok = { origin: { lat: 1, lon: 1 }, destination: { lat: 2, lon: 2 }, departure: '2026-12-01T14:00', load: '35000' }

  it('passes a complete trip', () => {
    expect(validateTrip(ok)).toEqual({})
  })

  it('flags each missing or invalid field', () => {
    expect(Object.keys(validateTrip({ ...ok, origin: null }))).toEqual(['origin'])
    expect(Object.keys(validateTrip({ ...ok, destination: null }))).toEqual(['destination'])
    expect(Object.keys(validateTrip({ ...ok, departure: '' }))).toEqual(['departure_time'])
    for (const load of ['', 'abc', '-1']) {
      expect(Object.keys(validateTrip({ ...ok, load })), load).toEqual(['load_lb'])
    }
    expect(validateTrip({ ...ok, load: '0' })).toEqual({})
  })
})
