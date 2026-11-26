import 'mapbox-gl/dist/mapbox-gl.css'

import mapboxgl from 'mapbox-gl'
import { useEffect, useRef, useState } from 'react'

import { MAP_LOAD_TIMEOUT_MS, MAP_STYLE } from '../lib/mapConfig.js'
import { cellsToGeoJSON, heatFillColor, heatFillOpacity } from '../lib/heatmapLayer.js'
import { heatPopupContent, popupContent } from '../lib/mapPopup.js'
import { RECOMMENDED_COLOR, RISK_LEVELS, UNKNOWN_RISK_COLOR } from '../lib/risk.js'
import { boundsOf, buildMapData } from '../lib/routeSegments.js'
import MapUnavailable from './MapUnavailable.jsx'

const EMPTY = { type: 'FeatureCollection', features: [] }

const RISK_COLOR_EXPRESSION = [
  'match', ['get', 'risk_level'],
  ...RISK_LEVELS.flatMap((r) => [r.key, r.color]),
  UNKNOWN_RISK_COLOR,
]

const HEAT_LAYER = 'heat-cells-fill'

function addLayers(map) {
  // Heatmap cells first, so routes and markers always draw above them (#42).
  map.addSource('heat-cells', { type: 'geojson', data: EMPTY })
  map.addSource('route-segments', { type: 'geojson', data: EMPTY })
  map.addSource('checkpoints', { type: 'geojson', data: EMPTY })

  // Blue halo under the recommended route.
  map.addLayer({
    id: 'recommended-halo',
    type: 'line',
    source: 'route-segments',
    filter: ['==', ['get', 'recommended'], true],
    layout: { 'line-join': 'round', 'line-cap': 'round' },
    paint: { 'line-color': RECOMMENDED_COLOR, 'line-width': 14, 'line-opacity': 0.35, 'line-blur': 1 },
  })
  map.addLayer({
    id: 'route-casing',
    type: 'line',
    source: 'route-segments',
    layout: { 'line-join': 'round', 'line-cap': 'round' },
    paint: {
      'line-color': '#ffffff',
      'line-width': ['case', ['get', 'selected'], 9, 6],
      'line-opacity': ['case', ['get', 'selected'], 1, 0.6],
    },
  })
  map.addLayer({
    id: 'route-risk',
    type: 'line',
    source: 'route-segments',
    layout: { 'line-join': 'round', 'line-cap': 'round' },
    paint: {
      'line-color': RISK_COLOR_EXPRESSION,
      'line-width': ['case', ['get', 'selected'], 6, 3],
      'line-opacity': ['case', ['get', 'selected'], 1, 0.55],
    },
  })
  // Inserted beneath the lowest route layer.
  map.addLayer({
    id: HEAT_LAYER,
    type: 'fill',
    source: 'heat-cells',
    layout: { visibility: 'none' },
    paint: { 'fill-color': heatFillColor('wind_mph', 0), 'fill-opacity': heatFillOpacity('wind_mph', 0) },
  }, 'recommended-halo')
  map.addLayer({
    id: 'checkpoint-points',
    type: 'circle',
    source: 'checkpoints',
    paint: {
      'circle-radius': 6,
      'circle-color': RISK_COLOR_EXPRESSION,
      'circle-stroke-color': '#ffffff',
      'circle-stroke-width': 2,
    },
  })
}

// Status reported to the parent: 'no_token' | 'loading' | 'ready' | 'error'.
// Place search is only enabled while the status is 'ready' (ASSUMPTIONS.md #32).
export default function RouteMap({ response, selectedRouteId, onSelectRoute, onStatusChange, token, heatmap = null,
  heatSettings = { variable: 'wind_mph', hour: 0, visible: true } }) {
  const container = useRef(null)
  const mapRef = useRef(null)
  const popupRef = useRef(null) // checkpoint popup
  const heatPopupRef = useRef(null) // heatmap cell popup (separate, so the slider never closes a checkpoint popup)
  const frameRef = useRef(null)
  // True from a zoom-to-fit until the user pans or zooms the map themselves.
  const autoFitRef = useRef(false)
  const latest = useRef({ response, selectedRouteId, onSelectRoute, onStatusChange, heatmap, heatSettings })
  const [ready, setReady] = useState(false)
  const [mapError, setMapError] = useState(null)

  useEffect(() => {
    latest.current = { response, selectedRouteId, onSelectRoute, onStatusChange, heatmap, heatSettings }
  })

  // Create the map once per token, and tear it down completely on cleanup.
  useEffect(() => {
    const report = (status) => latest.current.onStatusChange?.(status)
    if (!token) {
      report('no_token')
      return undefined
    }
    report('loading')

    let map
    try {
      mapboxgl.accessToken = token
      map = new mapboxgl.Map({ container: container.current, style: MAP_STYLE, center: [-96, 38.5], zoom: 3.3 })
    } catch {
      // Map creation failed (e.g. no WebGL): an external-system result, recorded once.
      // oxlint-disable-next-line react/set-state-in-effect
      setMapError('This browser cannot display the map (WebGL unavailable).')
      report('error')
      return undefined
    }

    // Mapbox GL only listens for window resizes, not container resizes. When the
    // layout changes (e.g. the heatmap panel appears above the map), resize the
    // canvas ourselves; map.resize() fires 'resize', which refits the routes.
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => map.resize())
    observer?.observe(container.current)

    let loaded = false
    let removed = false
    const removeMap = () => {
      if (removed) return
      removed = true
      observer?.disconnect()
      popupRef.current?.remove()
      popupRef.current = null
      heatPopupRef.current?.remove()
      heatPopupRef.current = null
      map.remove() // also removes every listener registered on the map
      if (import.meta.env.DEV && window.__routeMap === map) delete window.__routeMap
      mapRef.current = null
    }
    const fail = (message) => {
      if (removed) return
      clearTimeout(timer)
      removeMap()
      setReady(false)
      setMapError(message)
      report('error')
    }
    const timer = setTimeout(() => {
      if (!loaded) fail('The map did not finish loading. Check the network connection and Mapbox token.')
    }, MAP_LOAD_TIMEOUT_MS)

    map.addControl(new mapboxgl.NavigationControl({ showCompass: false }), 'top-right')

    map.on('error', (event) => {
      const status = event?.error?.status
      if (status === 401 || status === 403) {
        fail('The Mapbox token was rejected (check that it is a valid public pk.* token allowed for this URL).')
      } else if (!loaded && !event?.sourceId && !event?.tile) {
        // Style or sprite failed before the first render: the map is unusable.
        fail('The map style could not be loaded.')
      }
      // Errors after load for single tiles/sources do not disable the map.
    })

    map.on('load', () => {
      if (removed) return
      loaded = true
      clearTimeout(timer)
      addLayers(map)

      map.on('click', 'route-risk', (e) => {
        // A click on a checkpoint marker is handled by the marker, not the line below it.
        if (map.queryRenderedFeatures(e.point, { layers: ['checkpoint-points'] }).length) return
        const id = e.features?.[0]?.properties?.route_id
        if (id) latest.current.onSelectRoute(id)
      })

      map.on('click', 'checkpoint-points', (e) => {
        const props = e.features?.[0]?.properties
        const { response: current, selectedRouteId: selected } = latest.current
        if (!props || props.route_id !== selected) return
        const route = current?.routes.find((r) => r.route_id === selected)
        const cp = route?.checkpoints[props.index]
        if (!cp) return
        popupRef.current?.remove()
        popupRef.current = new mapboxgl.Popup({ offset: 10, maxWidth: '260px' })
          .setLngLat([cp.lon, cp.lat])
          .setDOMContent(popupContent(route, cp))
          .addTo(map)
      })

      // Heat cells: only when no checkpoint or route line is under the click.
      map.on('click', HEAT_LAYER, (e) => {
        if (map.queryRenderedFeatures(e.point, { layers: ['checkpoint-points', 'route-risk'] }).length) return
        const index = e.features?.[0]?.properties?.index
        const { heatmap: data, heatSettings: settings } = latest.current
        const cell = data?.cells[index]
        if (!cell) return
        heatPopupRef.current?.remove()
        heatPopupRef.current = new mapboxgl.Popup({ offset: 6, maxWidth: '280px' })
          .setLngLat([cell.lon, cell.lat])
          .setDOMContent(heatPopupContent(data, cell, settings.hour))
          .addTo(map)
      })

      // Keep the routes in view when the container changes size (e.g. the heatmap
      // panel appears above the map), unless the user has moved the map.
      const userMoved = (e) => { if (e.originalEvent) autoFitRef.current = false }
      map.on('dragstart', userMoved)
      map.on('zoomstart', userMoved)
      map.on('rotatestart', userMoved)
      map.on('resize', () => {
        const current = latest.current.response
        const bounds = current && autoFitRef.current ? boundsOf(current) : null
        if (bounds) map.fitBounds(bounds, { padding: 48, duration: 0 })
      })

      for (const layer of ['route-risk', 'checkpoint-points']) {
        map.on('mouseenter', layer, () => { map.getCanvas().style.cursor = 'pointer' })
        map.on('mouseleave', layer, () => { map.getCanvas().style.cursor = '' })
      }
      setReady(true)
      report('ready')
    })

    mapRef.current = map
    // Dev-only hook for the browser smoke test (scripts/e2e-smoke.mjs): WebGL
    // features cannot be inspected through the DOM. Removed from production builds.
    if (import.meta.env.DEV) window.__routeMap = map
    return () => {
      clearTimeout(timer)
      cancelAnimationFrame(frameRef.current)
      removeMap()
      setReady(false)
    }
  }, [token])

  // Replace both sources' data when the result or selection changes.
  // An open popup belongs to the old data, so it is closed.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    popupRef.current?.remove()
    popupRef.current = null
    const data = response ? buildMapData(response, selectedRouteId) : { segments: EMPTY, checkpoints: EMPTY }
    map.getSource('route-segments')?.setData(data.segments)
    map.getSource('checkpoints')?.setData(data.checkpoints)
  }, [ready, response, selectedRouteId])

  // Upload heatmap cells once per heatmap result.
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    heatPopupRef.current?.remove()
    heatPopupRef.current = null
    map.getSource('heat-cells')?.setData(heatmap ? cellsToGeoJSON(heatmap) : EMPTY)
  }, [ready, heatmap])

  // Slider / variable / visibility: restyle only (no data upload), at most once per frame.
  const { variable, hour, visible } = heatSettings
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map) return
    heatPopupRef.current?.remove() // its values belong to the previous hour/variable
    heatPopupRef.current = null
    cancelAnimationFrame(frameRef.current)
    frameRef.current = requestAnimationFrame(() => {
      if (!mapRef.current?.getLayer(HEAT_LAYER)) return
      map.setLayoutProperty(HEAT_LAYER, 'visibility', heatmap && visible ? 'visible' : 'none')
      map.setPaintProperty(HEAT_LAYER, 'fill-color', heatFillColor(variable, hour))
      map.setPaintProperty(HEAT_LAYER, 'fill-opacity', heatFillOpacity(variable, hour))
    })
  }, [ready, heatmap, variable, hour, visible])

  // Fit to the routes when a new result arrives (not when the selection changes).
  useEffect(() => {
    const map = mapRef.current
    if (!ready || !map || !response) return
    const bounds = boundsOf(response)
    if (bounds) {
      autoFitRef.current = true
      map.fitBounds(bounds, { padding: 48, duration: 600 })
    }
  }, [ready, response])

  if (!token || mapError) {
    return <MapUnavailable message={mapError} />
  }
  return <div ref={container} className="h-full min-h-64 w-full rounded-lg" aria-label="Route map" role="region" />
}
