import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import fixture from '../dev/devFixtureResponse.json'
import { formatDateTime } from '../lib/format.js'
import { MAP_LOAD_TIMEOUT_MS } from '../lib/mapConfig.js'
import RouteMap from './RouteMap.jsx'

// A fake mapbox-gl that records what RouteMap does (jsdom has no WebGL).
const gl = vi.hoisted(() => {
  const state = { maps: [], popups: [], throwOnCreate: false }

  class FakeMap {
    constructor(options) {
      if (state.throwOnCreate) throw new Error('WebGL not supported')
      this.options = options
      this.handlers = []
      this.sources = {}
      this.layers = []
      this.layerSpecs = {}
      this.paintCalls = []
      this.layoutCalls = []
      this.rendered = []
      this.fitted = []
      this.removed = false
      this.canvas = { style: {} }
      state.maps.push(this)
    }
    on(type, layerOrFn, fn) {
      const layer = typeof layerOrFn === 'string' ? layerOrFn : null
      this.handlers.push({ type, layer, fn: fn ?? layerOrFn })
    }
    fire(type, event = {}, layer = null) {
      for (const h of [...this.handlers]) if (h.type === type && h.layer === layer) h.fn(event)
    }
    addControl() {}
    addSource(id, source) {
      this.sources[id] = { data: source.data, setData(d) { this.data = d } }
    }
    addLayer(layer, beforeId) {
      // Same semantics as mapbox-gl: insert below `beforeId` when given.
      const at = beforeId ? this.layers.indexOf(beforeId) : -1
      if (at === -1) this.layers.push(layer.id)
      else this.layers.splice(at, 0, layer.id)
      this.layerSpecs[layer.id] = structuredClone(layer)
    }
    getLayer(id) { return this.layers.includes(id) ? this.layerSpecs[id] : undefined }
    setPaintProperty(id, name, value) {
      this.paintCalls.push([id, name, value])
      this.layerSpecs[id].paint[name] = value
    }
    setLayoutProperty(id, name, value) {
      this.layoutCalls.push([id, name, value])
      this.layerSpecs[id].layout = { ...this.layerSpecs[id].layout, [name]: value }
    }
    getSource(id) { return this.sources[id] }
    getCanvas() { return this.canvas }
    resize() { this.resizeCalls = (this.resizeCalls ?? 0) + 1; this.fire('resize') }
    fitBounds(bounds) { this.fitted.push(bounds) }
    queryRenderedFeatures() { return this.rendered }
    remove() {
      this.removed = true
      this.handlers = [] // mapbox-gl drops all listeners on remove()
    }
  }

  class FakePopup {
    constructor() {
      this.removed = false
      state.popups.push(this)
    }
    setLngLat(lngLat) { this.lngLat = lngLat; return this }
    setDOMContent(el) { this.el = el; return this }
    addTo(map) { this.map = map; return this }
    remove() { this.removed = true }
  }

  return { state, FakeMap, FakePopup }
})

vi.mock('mapbox-gl', () => ({
  default: { Map: gl.FakeMap, Popup: gl.FakePopup, NavigationControl: class {}, accessToken: null },
}))

const TOKEN = 'pk.test-not-real'

function renderMap(props = {}) {
  const onStatusChange = vi.fn()
  const onSelectRoute = vi.fn()
  const all = { response: fixture, selectedRouteId: 'route-3', token: TOKEN, onStatusChange, onSelectRoute, ...props }
  const view = render(<RouteMap {...all} />)
  return { ...view, onStatusChange, onSelectRoute, props: all }
}

function loadedMap() {
  const map = gl.state.maps.at(-1)
  act(() => map.fire('load'))
  return map
}

beforeEach(() => {
  gl.state.maps.length = 0
  gl.state.popups.length = 0
  gl.state.throwOnCreate = false
})

describe('RouteMap initialization and status', () => {
  it('without a token creates no map and reports no_token', () => {
    const { onStatusChange } = renderMap({ token: null })
    expect(gl.state.maps).toHaveLength(0)
    expect(onStatusChange).toHaveBeenLastCalledWith('no_token')
    expect(screen.getByText('Map unavailable')).toBeTruthy()
  })

  it('reports loading, then ready only after the map load event', () => {
    const { onStatusChange } = renderMap()
    expect(onStatusChange).toHaveBeenLastCalledWith('loading')
    const map = loadedMap()
    expect(onStatusChange).toHaveBeenLastCalledWith('ready')
    // Draw order, bottom to top: heatmap cells under every route layer.
    expect(map.layers).toEqual(['heat-cells-fill', 'recommended-halo', 'route-casing', 'route-risk', 'checkpoint-points'])
  })

  it('WebGL failure reports error and keeps the page usable', () => {
    gl.state.throwOnCreate = true
    const { onStatusChange } = renderMap()
    expect(onStatusChange).toHaveBeenLastCalledWith('error')
    expect(screen.getByText(/WebGL unavailable/)).toBeTruthy()
    expect(screen.getByText(/Coordinates can be entered/)).toBeTruthy()
  })

  it.each([401, 403])('a rejected token (%s) reports error and removes the map', (status) => {
    const { onStatusChange } = renderMap()
    const map = gl.state.maps[0]
    act(() => map.fire('error', { error: { status } }))
    expect(onStatusChange).toHaveBeenLastCalledWith('error')
    expect(map.removed).toBe(true)
    expect(screen.getByText(/token was rejected/)).toBeTruthy()
  })

  it('a style error before load reports error', () => {
    const { onStatusChange } = renderMap()
    act(() => gl.state.maps[0].fire('error', { error: { status: 404 } }))
    expect(onStatusChange).toHaveBeenLastCalledWith('error')
    expect(screen.getByText(/style could not be loaded/)).toBeTruthy()
  })

  it('a single tile error does not disable the map, before or after load', () => {
    const { onStatusChange } = renderMap()
    const map = gl.state.maps[0]
    act(() => map.fire('error', { sourceId: 'composite', tile: {}, error: { status: 404 } }))
    expect(onStatusChange).toHaveBeenLastCalledWith('loading')
    loadedMap()
    act(() => map.fire('error', { error: { status: 500 } }))
    expect(onStatusChange).toHaveBeenLastCalledWith('ready')
    expect(map.removed).toBe(false)
  })

  it('a map that never loads times out with an error', () => {
    vi.useFakeTimers()
    try {
      const { onStatusChange } = renderMap()
      act(() => vi.advanceTimersByTime(MAP_LOAD_TIMEOUT_MS))
      expect(onStatusChange).toHaveBeenLastCalledWith('error')
      expect(gl.state.maps[0].removed).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('RouteMap data, selection and popups', () => {
  it('draws all routes and the selected route checkpoints, and fits the bounds once', () => {
    renderMap()
    const map = loadedMap()
    const segments = map.sources['route-segments'].data.features
    expect(new Set(segments.map((f) => f.properties.route_id))).toEqual(new Set(['route-1', 'route-2', 'route-3']))
    const selected = fixture.routes.find((r) => r.route_id === 'route-3')
    const points = map.sources.checkpoints.data.features
    expect(points.map((f) => f.geometry.coordinates)).toEqual(selected.checkpoints.map((c) => [c.lon, c.lat]))
    expect(map.fitted).toHaveLength(1)
  })

  it('changing the selection swaps checkpoints, closes the popup and does not refit', () => {
    const { rerender, props } = renderMap()
    const map = loadedMap()
    act(() => map.fire('click', { features: [{ properties: { route_id: 'route-3', index: 1 } }] }, 'checkpoint-points'))
    const popup = gl.state.popups[0]

    rerender(<RouteMap {...props} selectedRouteId="route-1" />)

    const route1 = fixture.routes.find((r) => r.route_id === 'route-1')
    const points = map.sources.checkpoints.data.features
    expect(points.map((f) => f.properties.route_id)).toEqual(route1.checkpoints.map(() => 'route-1'))
    expect(points.map((f) => f.properties.risk_level)).toEqual(route1.checkpoints.map((c) => c.risk_level))
    expect(map.sources['route-segments'].data.features.filter((f) => f.properties.selected)
      .every((f) => f.properties.route_id === 'route-1')).toBe(true)
    expect(popup.removed).toBe(true)
    expect(map.fitted).toHaveLength(1)
  })

  it('a checkpoint popup shows that checkpoint’s ETA, forecast hour and weather', () => {
    renderMap({ selectedRouteId: 'route-1' })
    const map = loadedMap()
    const route1 = fixture.routes.find((r) => r.route_id === 'route-1')
    // Pick the No Travel checkpoint so the values are distinctive.
    const index = route1.checkpoints.findIndex((c) => c.risk_level === 'no_travel')
    const cp = route1.checkpoints[index]
    act(() => map.fire('click', { features: [{ properties: { route_id: 'route-1', index } }] }, 'checkpoint-points'))

    const popup = gl.state.popups.at(-1)
    expect(popup.lngLat).toEqual([cp.lon, cp.lat])
    const text = popup.el.textContent
    expect(text).toContain(`route-1 · mile ${cp.mile}`)
    expect(text).toContain('Risk: No Travel')
    expect(text).toContain(`ETA: ${formatDateTime(cp.eta)}`)
    expect(text).toContain(`Forecast hour: ${formatDateTime(cp.forecast_hour)}`)
    expect(text).toContain(`Wind: ${cp.weather.wind_mph} mph`)
    expect(text).toContain(`Rain: ${cp.weather.rain_in_hr} in/hr`)
    expect(text).toContain(`Snow: ${cp.weather.snow_in_hr} in/hr`)
  })

  it('only one popup is open at a time', () => {
    renderMap()
    const map = loadedMap()
    for (const index of [1, 2]) {
      act(() => map.fire('click', { features: [{ properties: { route_id: 'route-3', index } }] }, 'checkpoint-points'))
    }
    expect(gl.state.popups.map((p) => p.removed)).toEqual([true, false])
  })

  it('ignores a checkpoint click for a route that is not selected', () => {
    renderMap()
    const map = loadedMap()
    act(() => map.fire('click', { features: [{ properties: { route_id: 'route-1', index: 1 } }] }, 'checkpoint-points'))
    expect(gl.state.popups).toHaveLength(0)
  })

  it('clicking a route line selects that route, unless a checkpoint marker is under the click', () => {
    const { onSelectRoute } = renderMap()
    const map = loadedMap()
    act(() => map.fire('click', { point: {}, features: [{ properties: { route_id: 'route-2' } }] }, 'route-risk'))
    expect(onSelectRoute).toHaveBeenCalledWith('route-2')

    onSelectRoute.mockClear()
    map.rendered = [{ properties: { route_id: 'route-3', index: 0 } }]
    act(() => map.fire('click', { point: {}, features: [{ properties: { route_id: 'route-1' } }] }, 'route-risk'))
    expect(onSelectRoute).not.toHaveBeenCalled()
  })

  it('click handlers use the latest response and selection', () => {
    const { rerender, props } = renderMap()
    const map = loadedMap()
    rerender(<RouteMap {...props} selectedRouteId="route-2" />)
    act(() => map.fire('click', { features: [{ properties: { route_id: 'route-2', index: 2 } }] }, 'checkpoint-points'))
    const cp = fixture.routes.find((r) => r.route_id === 'route-2').checkpoints[2]
    expect(gl.state.popups.at(-1).el.textContent).toContain(`route-2 · mile ${cp.mile}`)
  })
})

describe('RouteMap cleanup', () => {
  afterEach(() => vi.useRealTimers())

  it('unmount removes the map (and its listeners), closes popups and cancels the load timeout', () => {
    vi.useFakeTimers()
    const { unmount, onStatusChange } = renderMap()
    const map = gl.state.maps[0]
    unmount()
    expect(map.removed).toBe(true)
    expect(map.handlers).toHaveLength(0)
    onStatusChange.mockClear()
    vi.advanceTimersByTime(MAP_LOAD_TIMEOUT_MS * 2)
    expect(onStatusChange).not.toHaveBeenCalled()
  })

  it('unmount after load closes an open popup', () => {
    const { unmount } = renderMap()
    const map = loadedMap()
    act(() => map.fire('click', { features: [{ properties: { route_id: 'route-3', index: 1 } }] }, 'checkpoint-points'))
    unmount()
    expect(gl.state.popups[0].removed).toBe(true)
    expect(map.removed).toBe(true)
  })

  it('a load event after removal is ignored', () => {
    const { onStatusChange, unmount } = renderMap()
    const map = gl.state.maps[0]
    const loadHandler = map.handlers.find((h) => h.type === 'load').fn
    unmount()
    onStatusChange.mockClear()
    act(() => loadHandler())
    expect(onStatusChange).not.toHaveBeenCalled()
    expect(map.layers).toHaveLength(0)
  })
})

describe('RouteMap heatmap layer', () => {
  // Synthetic dev fixture used as test data.
  let heatmapFixture
  beforeEach(async () => {
    heatmapFixture = (await import('../dev/devHeatmapFixture.json')).default
  })

  async function flushFrame() {
    await act(async () => { await new Promise((r) => requestAnimationFrame(() => r())) })
  }

  it('uploads cells once and restyles on slider/variable changes without re-uploading', async () => {
    const { rerender, props } = renderMap({ heatmap: heatmapFixture, heatSettings: { variable: 'wind_mph', hour: 0, visible: true } })
    const map = loadedMap()
    await flushFrame()
    const source = map.sources['heat-cells']
    const uploaded = source.data
    expect(uploaded.features).toHaveLength(heatmapFixture.cell_count)
    expect(map.layerSpecs['heat-cells-fill'].layout.visibility).toBe('visible')

    for (const hour of [1, 2, 3, 24, 48]) {
      rerender(<RouteMap {...props} heatmap={heatmapFixture} heatSettings={{ variable: 'rain_in_hr', hour, visible: true }} />)
    }
    await flushFrame()
    expect(source.data).toBe(uploaded) // same object: no re-upload
    const color = map.layerSpecs['heat-cells-fill'].paint['fill-color']
    expect(color[1]).toEqual(['coalesce', ['get', 'r48'], -1])
    // Rapid slider moves within one frame collapse into a single restyle.
    const colorCalls = map.paintCalls.filter(([, name]) => name === 'fill-color')
    expect(colorCalls.length).toBeLessThanOrEqual(2)
  })

  it('hides the layer when the heatmap is switched off or absent', async () => {
    const { rerender, props } = renderMap({ heatmap: heatmapFixture })
    const map = loadedMap()
    rerender(<RouteMap {...props} heatmap={heatmapFixture} heatSettings={{ variable: 'wind_mph', hour: 0, visible: false }} />)
    await flushFrame()
    expect(map.layerSpecs['heat-cells-fill'].layout.visibility).toBe('none')
    rerender(<RouteMap {...props} heatmap={null} heatSettings={{ variable: 'wind_mph', hour: 0, visible: true }} />)
    await flushFrame()
    expect(map.layerSpecs['heat-cells-fill'].layout.visibility).toBe('none')
    expect(map.sources['heat-cells'].data.features).toHaveLength(0)
  })

  it('moving the slider keeps an open checkpoint popup and the route selection', async () => {
    const { rerender, props, onSelectRoute } = renderMap({ heatmap: heatmapFixture })
    const map = loadedMap()
    act(() => map.fire('click', { features: [{ properties: { route_id: 'route-3', index: 2 } }] }, 'checkpoint-points'))
    const checkpointPopup = gl.state.popups[0]
    const checkpoints = map.sources.checkpoints.data
    rerender(<RouteMap {...props} heatmap={heatmapFixture} heatSettings={{ variable: 'snow_in_hr', hour: 30, visible: true }} />)
    await flushFrame()
    expect(checkpointPopup.removed).toBe(false)
    expect(map.sources.checkpoints.data).toBe(checkpoints)
    expect(onSelectRoute).not.toHaveBeenCalled()
  })

  it('cell popup shows actual values for the selected hour, and yields to markers and route lines', () => {
    const { rerender, props } = renderMap({ heatmap: heatmapFixture, heatSettings: { variable: 'wind_mph', hour: 4, visible: true } })
    const map = loadedMap()
    const index = 7
    const cell = heatmapFixture.cells[index]

    map.rendered = [{ properties: { route_id: 'route-1' } }] // a route line is under the click
    act(() => map.fire('click', { point: {}, features: [{ properties: { index } }] }, 'heat-cells-fill'))
    expect(gl.state.popups).toHaveLength(0)

    map.rendered = []
    act(() => map.fire('click', { point: {}, features: [{ properties: { index } }] }, 'heat-cells-fill'))
    const popup = gl.state.popups[0]
    const text = popup.el.textContent
    expect(popup.lngLat).toEqual([cell.lon, cell.lat])
    expect(text).toContain('(+4 h)')
    const wind = cell.wind_mph[4]
    expect(text).toContain(wind === null ? 'Wind: no forecast' : `Wind: ${wind} mph`)
    expect(text).toContain('Model forecast, not an observation')

    // Changing the hour closes it: its values belong to the old hour.
    rerender(<RouteMap {...props} heatmap={heatmapFixture} heatSettings={{ variable: 'wind_mph', hour: 5, visible: true }} />)
    expect(popup.removed).toBe(true)
  })

  it('a cell popup shows "no forecast" for a missing variable', () => {
    const data = structuredClone(heatmapFixture)
    data.cells[0].rain_in_hr[0] = null
    data.cells[0].rain_level[0] = null
    renderMap({ heatmap: data })
    const map = loadedMap()
    act(() => map.fire('click', { point: {}, features: [{ properties: { index: 0 } }] }, 'heat-cells-fill'))
    expect(gl.state.popups[0].el.textContent).toContain('Rain: no forecast')
  })
})

describe('RouteMap keeps the routes in view when the container resizes', () => {
  it('refits after a resize (e.g. the heatmap panel appearing above the map)', () => {
    renderMap()
    const map = loadedMap()
    expect(map.fitted).toHaveLength(1)
    act(() => map.fire('resize'))
    expect(map.fitted).toHaveLength(2)
    expect(map.fitted[1]).toEqual(map.fitted[0])
  })

  it('does not refit after the user has panned or zoomed', () => {
    renderMap()
    const map = loadedMap()
    act(() => map.fire('dragstart', { originalEvent: {} }))
    act(() => map.fire('resize'))
    expect(map.fitted).toHaveLength(1)
  })

  it('programmatic moves do not count as user moves', () => {
    renderMap()
    const map = loadedMap()
    act(() => map.fire('zoomstart', {})) // no originalEvent: caused by fitBounds itself
    act(() => map.fire('resize'))
    expect(map.fitted).toHaveLength(2)
  })

  it('a new result re-enables refitting after a user move', () => {
    const { rerender, props } = renderMap()
    const map = loadedMap()
    act(() => map.fire('dragstart', { originalEvent: {} }))
    rerender(<RouteMap {...props} response={structuredClone(fixture)} />)
    act(() => map.fire('resize'))
    expect(map.fitted).toHaveLength(3)
  })

  it('no result, no refit', () => {
    renderMap({ response: null })
    const map = loadedMap()
    act(() => map.fire('resize'))
    expect(map.fitted).toHaveLength(0)
  })
})

describe('RouteMap observes its container size', () => {
  it('resizes the map when the container changes size and stops observing on unmount', () => {
    const observers = []
    class FakeResizeObserver {
      constructor(cb) { this.cb = cb; this.targets = []; this.disconnected = false; observers.push(this) }
      observe(el) { this.targets.push(el) }
      disconnect() { this.disconnected = true }
    }
    vi.stubGlobal('ResizeObserver', FakeResizeObserver)
    try {
      const { unmount } = renderMap()
      const map = loadedMap()
      expect(observers).toHaveLength(1)
      expect(observers[0].targets).toHaveLength(1)
      act(() => observers[0].cb([]))
      expect(map.resizeCalls).toBe(1)
      expect(map.fitted).toHaveLength(2) // resize -> refit to the routes
      unmount()
      expect(observers[0].disconnected).toBe(true)
    } finally {
      vi.unstubAllGlobals()
    }
  })
})
