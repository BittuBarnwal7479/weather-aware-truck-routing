import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import App from './App.jsx'
import fixture from './dev/devFixtureResponse.json'

// mapbox-gl needs WebGL, which jsdom does not have. The map is covered by
// routeSegments tests; here it is replaced by a stub that records its props.
const mapProps = vi.hoisted(() => ({ last: null }))
vi.mock('./components/RouteMap.jsx', () => ({
  default: (props) => {
    mapProps.last = props
    return <div data-testid="map-stub">map: {props.selectedRouteId ?? 'none'}</div>
  },
}))

function jsonResponse(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body }
}

// Test copies of the synthetic dev fixture (docs/API.md shape).
function response(mutate = (r) => r) {
  return mutate(structuredClone(fixture))
}

function fillAndSubmit() {
  fireEvent.change(screen.getByLabelText('Origin'), { target: { value: '41.8781, -87.6298' } })
  fireEvent.change(screen.getByLabelText('Destination'), { target: { value: '39.7684, -86.1581' } })
  fireEvent.change(screen.getByLabelText('Load weight (lb)'), { target: { value: '35000' } })
  fireEvent.click(screen.getByRole('button', { name: 'Find routes' }))
}

beforeEach(() => {
  mapProps.last = null
})

describe('App', () => {
  it('sends the trip to the API and shows ranked routes with the recommendation', async () => {
    let resolve
    const fetchImpl = vi.fn(() => new Promise((r) => { resolve = r }))
    render(<App token={null} fetchImpl={fetchImpl} />)

    fireEvent.change(screen.getByLabelText('Departure (your local time)'), { target: { value: '2026-12-01T08:00' } })
    fireEvent.click(screen.getByLabelText('50 mi'))
    fillAndSubmit()

    const body = JSON.parse(fetchImpl.mock.calls[0][1].body)
    expect(body).toEqual({
      origin: { lat: 41.8781, lon: -87.6298 },
      destination: { lat: 39.7684, lon: -86.1581 },
      departure_time: new Date(2026, 11, 1, 8, 0).toISOString().replace('.000Z', 'Z'),
      load_lb: 35000,
      checkpoint_interval_miles: 50,
    })

    // Loading state: button disabled with progress text.
    expect(screen.getByRole('button', { name: 'Evaluating routes…' }).disabled).toBe(true)
    expect(screen.getByText(/Fetching routes and forecasts/)).toBeTruthy()

    await act(async () => resolve(jsonResponse(response())))

    const cards = screen.getAllByRole('article')
    expect(cards.map((c) => c.getAttribute('aria-label'))).toEqual(
      fixture.routes.map((r) => `Route ${r.route_id}, rank ${r.rank}`),
    )
    expect(within(cards[0]).getByText('Recommended')).toBeTruthy()
    expect(screen.getByRole('heading', { name: `${fixture.recommended_route_id} is recommended` })).toBeTruthy()
    expect(screen.getByText(/fewer High miles than route-2/)).toBeTruthy()
    expect(screen.queryByText(/DEVELOPMENT FIXTURE/)).toBeNull() // API results are not labelled as fixtures
    expect(mapProps.last.selectedRouteId).toBe(fixture.recommended_route_id)
  })

  it('selecting another route updates the map and checkpoint table', async () => {
    render(<App token={null} fetchImpl={async () => jsonResponse(response())} />)
    fillAndSubmit()
    await screen.findAllByRole('article')
    const route1 = screen.getByRole('article', { name: /route-1,/ })
    fireEvent.click(within(route1).getByRole('button', { name: 'Show on map' }))
    expect(mapProps.last.selectedRouteId).toBe('route-1')
    expect(screen.getByText(/Checkpoints for route-1/)).toBeTruthy()
    expect(within(route1).getByText('Contains No Travel conditions')).toBeTruthy()
  })

  it('shows fewer than three routes without inventing any', async () => {
    const one = response((r) => {
      r.routes = r.routes.slice(0, 1)
      r.routes_returned = 1
      return r
    })
    render(<App token={null} fetchImpl={async () => jsonResponse(one)} />)
    fillAndSubmit()
    await screen.findByText(/Mapbox returned 1 route for this trip/)
    expect(screen.getAllByRole('article')).toHaveLength(1)
    expect(screen.getByRole('heading', { name: /is the only route returned/ })).toBeTruthy()
  })

  it('shows "No safe route available" with no recommended route', async () => {
    const none = response((r) => {
      r.routes.forEach((route) => { route.recommended = false; route.has_no_travel = true })
      r.recommended_route_id = null
      r.no_safe_route_available = true
      r.message = 'No safe route available'
      return r
    })
    render(<App token={null} fetchImpl={async () => jsonResponse(none)} />)
    fillAndSubmit()
    expect(await screen.findByRole('heading', { name: 'No safe route available' })).toBeTruthy()
    expect(screen.queryByText('Recommended')).toBeNull()
    expect(mapProps.last.selectedRouteId).toBe(none.routes[0].route_id)
  })

  it('shows server validation errors next to the fields', async () => {
    const error = { code: 'invalid_request', message: 'Request validation failed.',
      fields: { departure_time: ['Departure time is in the past.'], destination: ['Origin and destination must be different locations.'] } }
    render(<App token={null} fetchImpl={async () => jsonResponse({ error }, 400)} />)
    fillAndSubmit()
    expect(await screen.findByText('Departure time is in the past.')).toBeTruthy()
    expect(screen.getByText('Origin and destination must be different locations.')).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Please check the trip details' })).toBeTruthy()
  })

  it.each([
    [503, 'upstream_rate_limited', 'Open-Meteo rate limit reached. Try again later.'],
    [502, 'upstream_unavailable', 'Mapbox Directions is unavailable: request timed out.'],
    [422, 'forecast_unavailable', 'arrival hour is beyond the 16-day forecast range'],
  ])('shows API failure %s %s', async (status, code, message) => {
    render(<App token={null} fetchImpl={async () => jsonResponse({ error: { code, message } }, status)} />)
    fillAndSubmit()
    expect(await screen.findByText(message)).toBeTruthy()
    expect(screen.getByText(`Error code: ${code}`)).toBeTruthy()
    expect(screen.queryAllByRole('article')).toHaveLength(0)
  })

  it('shows a network error when the backend is unreachable', async () => {
    render(<App token={null} fetchImpl={async () => { throw new TypeError('Failed to fetch') }} />)
    fillAndSubmit()
    expect(await screen.findByText(/Could not reach the server/)).toBeTruthy()
  })

  it('does not call the API when the form is incomplete', () => {
    const fetchImpl = vi.fn()
    render(<App token={null} fetchImpl={fetchImpl} />)
    fireEvent.click(screen.getByRole('button', { name: 'Find routes' }))
    expect(fetchImpl).not.toHaveBeenCalled()
    expect(screen.getByText('Choose an origin.')).toBeTruthy()
    expect(screen.getByText('Enter the load weight in pounds.')).toBeTruthy()
  })

  it('rejects out-of-range typed coordinates', () => {
    const fetchImpl = vi.fn()
    render(<App token={null} fetchImpl={fetchImpl} />)
    fireEvent.change(screen.getByLabelText('Origin'), { target: { value: '95, -87.6' } })
    fireEvent.change(screen.getByLabelText('Destination'), { target: { value: '39.7, -186' } })
    fireEvent.change(screen.getByLabelText('Load weight (lb)'), { target: { value: '1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Find routes' }))
    expect(fetchImpl).not.toHaveBeenCalled()
    expect(screen.getByText('Choose an origin.')).toBeTruthy()
    expect(screen.getByText('Choose a destination.')).toBeTruthy()
  })

  it('labels the dev fixture clearly as synthetic data', async () => {
    render(<App token={null} fetchImpl={vi.fn()} devFixtureLoader={async () => response()} />)
    fireEvent.click(screen.getByRole('button', { name: /Load development fixture/ }))
    expect(await screen.findByText(/DEVELOPMENT FIXTURE/)).toBeTruthy()
    expect(screen.getByText(/not real routing or\s+forecast results/)).toBeTruthy()
  })

  it('without a public token the map explains it is unavailable (place search disabled)', async () => {
    render(<App token={null} fetchImpl={vi.fn()} />)
    await waitFor(() => expect(screen.getByTestId('map-stub')).toBeTruthy())
    expect(screen.getAllByText(/Place search needs VITE_MAPBOX_TOKEN/)).toHaveLength(2)
  })
})

describe('App: place search only with a loaded map (#32)', () => {
  function geocodeFetch() {
    return vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({
        features: [{ geometry: { coordinates: [-87.6298, 41.8781] }, properties: { mapbox_id: 'chi', full_address: 'Chicago, Illinois' } }],
      }),
    }))
  }

  it('token present but map still loading: no geocoding, coordinates still work', async () => {
    const fetchSpy = geocodeFetch()
    vi.stubGlobal('fetch', fetchSpy)
    try {
      render(<App token="pk.test-not-real" fetchImpl={vi.fn()} />)
      await waitFor(() => expect(mapProps.last).not.toBeNull())
      expect(screen.getAllByText(/Place search starts once the map has loaded/)).toHaveLength(2)
      fireEvent.change(screen.getByLabelText('Origin'), { target: { value: 'Chicago' } })
      await new Promise((r) => setTimeout(r, 400))
      expect(fetchSpy).not.toHaveBeenCalled()
      fireEvent.change(screen.getByLabelText('Origin'), { target: { value: '41.8781, -87.6298' } })
      expect(screen.getByText('Selected: 41.87810, -87.62980')).toBeTruthy()
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('enables search when the map reports ready, and hides it again if the map fails', async () => {
    const fetchSpy = geocodeFetch()
    vi.stubGlobal('fetch', fetchSpy)
    try {
      render(<App token="pk.test-not-real" fetchImpl={vi.fn()} />)
      await waitFor(() => expect(mapProps.last).not.toBeNull())
      act(() => mapProps.last.onStatusChange('ready'))
      fireEvent.change(screen.getByLabelText('Origin'), { target: { value: 'Chicago' } })
      expect(await screen.findByRole('button', { name: 'Chicago, Illinois' })).toBeTruthy()
      expect(fetchSpy).toHaveBeenCalledTimes(1)
      expect(String(fetchSpy.mock.calls[0][0])).toContain('/search/geocode/v6/forward')

      act(() => mapProps.last.onStatusChange('error'))
      expect(screen.queryByRole('button', { name: 'Chicago, Illinois' })).toBeNull()
      expect(screen.getAllByText(/Place search is off because the map could not load/).length).toBeGreaterThan(0)
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('with no token, place search stays off whatever the map reports', async () => {
    render(<App token={null} fetchImpl={vi.fn()} />)
    await waitFor(() => expect(mapProps.last).not.toBeNull())
    expect(screen.getAllByText(/Place search needs VITE_MAPBOX_TOKEN/)).toHaveLength(2)
  })
})

describe('App: route selection keeps the panel and the map in sync', () => {
  it('selecting on the map updates the cards and checkpoint table; selecting a card updates the map', async () => {
    render(<App token={null} fetchImpl={async () => jsonResponse(response())} />)
    fillAndSubmit()
    await screen.findAllByRole('article')

    // Map -> panel
    act(() => mapProps.last.onSelectRoute('route-2'))
    const route2 = screen.getByRole('article', { name: /route-2,/ })
    expect(within(route2).getByRole('button', { name: 'Shown on map' }).getAttribute('aria-pressed')).toBe('true')
    expect(screen.getAllByRole('button', { name: 'Shown on map' })).toHaveLength(1)
    expect(screen.getByText(/Checkpoints for route-2/)).toBeTruthy()
    expect(mapProps.last.selectedRouteId).toBe('route-2')

    // Panel -> map
    const route1 = screen.getByRole('article', { name: /route-1,/ })
    fireEvent.click(within(route1).getByRole('button', { name: 'Show on map' }))
    expect(mapProps.last.selectedRouteId).toBe('route-1')
    expect(screen.getByText(/Checkpoints for route-1/)).toBeTruthy()

    // The table lists route-1's own checkpoints.
    const expected = fixture.routes.find((r) => r.route_id === 'route-1').checkpoints.length
    expect(screen.getByText(`Checkpoints for route-1 (${expected})`)).toBeTruthy()
  })
})

describe('App: heatmap loading (#39)', () => {
  // Test copy of the synthetic dev heatmap fixture.
  async function heatmapResponse() {
    return structuredClone((await import('./dev/devHeatmapFixture.json')).default)
  }

  function routingFetch(heatmapHandler) {
    return vi.fn(async (url, init) => {
      if (url === '/api/heatmap/') return heatmapHandler(JSON.parse(init.body), init)
      return jsonResponse(response())
    })
  }

  it('requests the heatmap once per route result, with the simplified corridor', async () => {
    const heat = await heatmapResponse()
    const fetchImpl = routingFetch(() => jsonResponse(heat))
    render(<App token={null} fetchImpl={fetchImpl} />)
    fillAndSubmit()
    await screen.findByRole('slider')

    const heatCalls = fetchImpl.mock.calls.filter(([url]) => url === '/api/heatmap/')
    expect(heatCalls).toHaveLength(1)
    const body = JSON.parse(heatCalls[0][1].body)
    expect(body.departure_time).toBe(fixture.departure_time)
    expect(body.load_lb).toBe(fixture.load_lb)
    expect(body.corridor).toHaveLength(fixture.routes.length)
    expect(body.simplification_tolerance_deg).toBe(0)

    // Slider and variable changes never refetch.
    for (const hour of ['5', '20', '48']) fireEvent.change(screen.getByRole('slider'), { target: { value: hour } })
    fireEvent.click(screen.getByLabelText('Rain'))
    expect(fetchImpl.mock.calls.filter(([url]) => url === '/api/heatmap/')).toHaveLength(1)
    expect(mapProps.last.heatSettings).toEqual({ variable: 'rain_in_hr', hour: 48, visible: true })
    expect(mapProps.last.heatmap.cell_count).toBe(heat.cell_count)
  })

  it('a heatmap failure leaves the route results intact', async () => {
    const fetchImpl = routingFetch(() => jsonResponse(
      { error: { code: 'upstream_rate_limited', message: 'Open-Meteo rate limit reached. Try again later.' } }, 503))
    render(<App token={null} fetchImpl={fetchImpl} />)
    fillAndSubmit()
    expect(await screen.findByText(/Weather heatmap unavailable: Open-Meteo rate limit reached/)).toBeTruthy()
    expect(screen.getAllByRole('article')).toHaveLength(fixture.routes.length)
    expect(screen.getByRole('heading', { name: `${fixture.recommended_route_id} is recommended` })).toBeTruthy()
    expect(mapProps.last.heatmap).toBeNull()
  })

  it('a new trip aborts the previous heatmap request and resets the slider', async () => {
    const heat = await heatmapResponse()
    const signals = []
    let release = () => {}
    const fetchImpl = routingFetch((_body, init) => {
      signals.push(init.signal)
      return new Promise((resolve) => { release = () => resolve(jsonResponse(heat)) })
    })
    render(<App token={null} fetchImpl={fetchImpl} />)
    fillAndSubmit()
    await waitFor(() => expect(signals).toHaveLength(1))
    fireEvent.click(screen.getByRole('button', { name: 'Find routes' }))
    await waitFor(() => expect(signals).toHaveLength(2))
    expect(signals[0].aborted).toBe(true)
    await act(async () => release())
    expect((await screen.findByRole('slider')).value).toBe('0')
  })

  it('fixture results use the dev heatmap fixture, never the API', async () => {
    const heat = await heatmapResponse()
    const fetchImpl = vi.fn()
    render(<App token={null} fetchImpl={fetchImpl} devFixtureLoader={async () => response()}
      devHeatmapLoader={async () => heat} />)
    fireEvent.click(screen.getByRole('button', { name: /Load development fixture/ }))
    expect(await screen.findByRole('slider')).toBeTruthy()
    expect(fetchImpl).not.toHaveBeenCalled()
  })
})
