import { describe, expect, it } from 'vitest'

import { explainRecommendation } from './explain.js'

// Minimal route objects shaped like docs/API.md. Test data only.
function route(id, rank, exact, { recommended = false, hasNoTravel = false, shown = {} } = {}) {
  const full = {
    distance_miles: '100',
    travel_time_seconds: '7200',
    severe_miles: '0',
    high_miles: '0',
    no_travel_miles: hasNoTravel ? '10' : '0',
    average_risk: '0',
    ...exact,
  }
  return {
    route_id: id,
    rank,
    recommended,
    has_no_travel: hasNoTravel,
    summary: {
      distance_miles: Number(full.distance_miles),
      travel_time_seconds: Math.round(Number(full.travel_time_seconds)),
      severe_miles: Number(Number(full.severe_miles).toFixed(2)),
      high_miles: Number(Number(full.high_miles).toFixed(2)),
      no_travel_miles: Number(Number(full.no_travel_miles).toFixed(2)),
      average_risk: Number(Number(full.average_risk).toFixed(3)),
      ...shown,
      full_precision: full,
    },
  }
}

function response(routes, extra = {}) {
  return { routes, no_safe_route_available: false, message: null, ...extra }
}

describe('explainRecommendation: official tie-breakers in order', () => {
  it('1. fewer Severe miles', () => {
    const r = explainRecommendation(response([
      route('route-2', 1, { severe_miles: '5', high_miles: '90' }, { recommended: true }),
      route('route-1', 2, { severe_miles: '10', high_miles: '0' }),
    ]))
    expect(r.kind).toBe('severe_miles')
    expect(r.detail).toBe('It has fewer Severe miles than route-1 (5 mi vs 10 mi).')
  })

  it('2. fewer High miles when Severe ties', () => {
    const r = explainRecommendation(response([
      route('a', 1, { severe_miles: '5', high_miles: '10', average_risk: '2.9' }, { recommended: true }),
      route('b', 2, { severe_miles: '5', high_miles: '20', average_risk: '0.1' }),
    ]))
    expect(r.kind).toBe('high_miles')
    expect(r.detail).toBe('Tied with b on Severe miles; it has fewer High miles than b (10 mi vs 20 mi).')
  })

  it('3. lower average risk when Severe and High tie', () => {
    const r = explainRecommendation(response([
      route('a', 1, { average_risk: '1.1', travel_time_seconds: '9000' }, { recommended: true }),
      route('b', 2, { average_risk: '1.2', travel_time_seconds: '1000' }),
    ]))
    expect(r.kind).toBe('average_risk')
    expect(r.detail).toContain('Tied with b on Severe miles, High miles; it has a lower average risk')
    expect(r.detail).toContain('(1.100 vs 1.200)')
  })

  it('4. shorter travel time when everything else ties', () => {
    const r = explainRecommendation(response([
      route('a', 1, { travel_time_seconds: '7000' }, { recommended: true }),
      route('b', 2, { travel_time_seconds: '7200' }),
    ]))
    expect(r.kind).toBe('travel_time_seconds')
    expect(r.detail).toContain('a shorter travel time than b (117 min vs 120 min)')
  })
})

describe('explainRecommendation: full precision, not rounded values', () => {
  it('uses exact values when the rounded ones look tied', () => {
    // Both display 0.500; route-b is faster, so a rounded comparison would
    // wrongly credit travel time.
    const r = explainRecommendation(response([
      route('route-a', 1, { average_risk: '0.5', travel_time_seconds: '7200' }, { recommended: true }),
      route('route-b', 2, { average_risk: '0.5000009999980000039999920000', travel_time_seconds: '7000' }),
    ]))
    expect(r.kind).toBe('average_risk')
    expect(r.detail).toContain('0.500 vs 0.500 when rounded; exactly 0.5 vs 0.5000009999980000039999920000')
  })

  it('a difference beyond float precision still decides', () => {
    const r = explainRecommendation(response([
      route('a', 1, { severe_miles: '0.30000000000000000001' }, { recommended: true }),
      route('b', 2, { severe_miles: '0.30000000000000000002' }),
    ]))
    expect(r.kind).toBe('severe_miles')
  })

  it('ignores misleading rounded values entirely', () => {
    // Rounded fields say b is better; exact values say a is. Exact wins.
    const r = explainRecommendation(response([
      route('a', 1, { high_miles: '10' }, { recommended: true, shown: { high_miles: 99 } }),
      route('b', 2, { high_miles: '20' }, { shown: { high_miles: 1 } }),
    ]))
    expect(r.kind).toBe('high_miles')
  })

  it('reports an exact full tie (Mapbox order kept)', () => {
    const r = explainRecommendation(response([
      route('a', 1, {}, { recommended: true }),
      route('b', 2, { severe_miles: '0.000', average_risk: '0.0' }),
    ]))
    expect(r.kind).toBe('full_tie')
    expect(r.detail).toContain("Tied routes keep Mapbox's original order")
  })

  it('does not invent a reason if the received values contradict the ranking', () => {
    const r = explainRecommendation(response([
      route('a', 1, { severe_miles: '9' }, { recommended: true }),
      route('b', 2, { severe_miles: '1' }),
    ]))
    expect(r.kind).toBe('inconsistent')
  })
})

describe('explainRecommendation: safeguard and special cases', () => {
  it('explains the No Travel safeguard as an engineering decision', () => {
    const r = explainRecommendation(response([
      route('ok', 1, { severe_miles: '50' }, { recommended: true }),
      route('bad', 2, {}, { hasNoTravel: true }),
    ]))
    expect(r.kind).toBe('safeguard')
    expect(r.detail).toContain('engineering decision, not an assessment rule')
  })

  it('compares normally when the runner-up is also viable', () => {
    const r = explainRecommendation(response([
      route('a', 1, { severe_miles: '1' }, { recommended: true }),
      route('b', 2, { severe_miles: '2' }),
      route('c', 3, {}, { hasNoTravel: true }),
    ]))
    expect(r.kind).toBe('severe_miles')
  })

  it('single route', () => {
    const r = explainRecommendation(response([route('route-1', 1, {}, { recommended: true })]))
    expect(r.kind).toBe('only_route')
  })

  it('no safe route', () => {
    const r = explainRecommendation(response(
      [route('a', 1, {}, { hasNoTravel: true }), route('b', 2, {}, { hasNoTravel: true })],
      { no_safe_route_available: true, message: 'No safe route available' },
    ))
    expect(r.kind).toBe('no_safe_route')
    expect(r.title).toBe('No safe route available')
  })
})
