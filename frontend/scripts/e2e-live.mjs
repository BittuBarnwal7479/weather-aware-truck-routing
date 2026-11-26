// LIVE end-to-end verification in headless Chrome (real Mapbox + Open-Meteo).
//
// Nothing is intercepted and no fixture is used. Requires:
//   - backend/.env MAPBOX_TOKEN (server-side token) and Django running on :8000
//   - frontend/.env.local VITE_MAPBOX_TOKEN=pk.... and `npm run dev` on :5173
// Output never contains token values: every printed URL/message is redacted.
// If a token or service fails, the failure category is reported and the run
// fails; it never falls back to fixtures.
//
// Usage: node scripts/e2e-live.mjs   (env: CHROME_PATH, APP_URL, SCREENSHOT_DIR,
//        E2E_ORIGIN, E2E_DESTINATION, E2E_LOAD_LB)

import { spawn } from 'node:child_process'
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const CHROME = process.env.CHROME_PATH ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe'
const APP = process.env.APP_URL ?? 'http://localhost:5173/'
const OUT = process.env.SCREENSHOT_DIR ?? join(tmpdir(), 'weather-route-e2e-live')
const ORIGIN_QUERY = process.env.E2E_ORIGIN ?? 'Chicago, Illinois'
const DEST_QUERY = process.env.E2E_DESTINATION ?? 'Indianapolis, Indiana'
const LOAD = process.env.E2E_LOAD_LB ?? '35000'
const PORT = 9334

mkdirSync(OUT, { recursive: true })
const results = []
const problems = []
const facts = {}

// Never print token values.
const redact = (text) => String(text)
  .replace(/access_token=[^&\s"']+/g, 'access_token=[redacted]')
  .replace(/\b(pk|sk|tk)\.[A-Za-z0-9._-]{10,}/g, '$1.[redacted]')
const check = (name, ok, detail = '') => {
  results.push({ name, ok })
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? ` — ${redact(detail)}` : ''}`)
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

// ---- Chrome with software WebGL (headless has no GPU) ----
const chrome = spawn(CHROME, [
  '--headless=new', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist',
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${mkdtempSync(join(tmpdir(), 'e2e-live-'))}`,
  '--window-size=1440,1000', 'about:blank',
], { stdio: 'ignore' })
for (let i = 0; ; i += 1) {
  try { await fetch(`http://127.0.0.1:${PORT}/json/version`); break } catch { if (i > 50) throw new Error('Chrome did not start'); await sleep(200) }
}
const target = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: 'PUT' })).json()
const ws = new WebSocket(target.webSocketDebuggerUrl)
await new Promise((r) => ws.addEventListener('open', r, { once: true }))
let nextId = 0
const pending = new Map()
const listeners = new Map()
ws.addEventListener('message', (event) => {
  const msg = JSON.parse(event.data)
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id)
    pending.delete(msg.id)
    if (msg.error) reject(new Error(msg.error.message)); else resolve(msg.result)
  } else if (msg.method) for (const fn of listeners.get(msg.method) ?? []) fn(msg.params)
})
const send = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++nextId
  pending.set(id, { resolve, reject })
  ws.send(JSON.stringify({ id, method, params }))
})
const on = (method, fn) => listeners.set(method, [...(listeners.get(method) ?? []), fn])

// ---- Console, exceptions and HTTP failures ----
on('Runtime.exceptionThrown', (p) => problems.push(`exception: ${p.exceptionDetails.exception?.description ?? p.exceptionDetails.text}`))
on('Runtime.consoleAPICalled', (p) => {
  if (p.type === 'error' || p.type === 'warning') problems.push(`console.${p.type}: ${p.args.map((a) => a.value ?? a.description).join(' ')}`)
})
on('Log.entryAdded', (p) => { if (p.entry.level === 'error') problems.push(`log.error: ${p.entry.text} ${p.entry.url ?? ''}`) })
const apiResponses = new Map() // requestId -> { url, status }
const httpFailures = []
on('Network.responseReceived', ({ requestId, response }) => {
  const u = new URL(response.url)
  if (u.pathname.startsWith('/api/')) apiResponses.set(requestId, { path: u.pathname, status: response.status })
  if (response.status >= 400) httpFailures.push(`${response.status} ${u.origin}${u.pathname}`)
})
const apiBodies = []
on('Network.loadingFinished', async ({ requestId }) => {
  const meta = apiResponses.get(requestId)
  if (!meta) return
  try {
    const { body } = await send('Network.getResponseBody', { requestId })
    apiBodies.push({ ...meta, json: JSON.parse(body) })
  } catch { /* body unavailable */ }
})

await send('Runtime.enable')
await send('Log.enable')
await send('Page.enable')
await send('Network.enable')
await send('Page.addScriptToEvaluateOnNewDocument', { source: `
  window.__t = {
    field(label) {
      const l = [...document.querySelectorAll('label')].find((x) => x.textContent.trim().startsWith(label) && x.htmlFor)
      return l && document.getElementById(l.htmlFor)
    },
    set(el, value) {
      Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set.call(el, value)
      el.dispatchEvent(new Event('input', { bubbles: true }))
      el.dispatchEvent(new Event('change', { bubbles: true }))
    },
    button(name) { return [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === name) },
    article(id) { return [...document.querySelectorAll('article')].find((a) => a.getAttribute('aria-label').startsWith('Route ' + id + ',')) },
    async until(fn, ms = 30000) {
      const start = Date.now()
      while (Date.now() - start < ms) { try { const v = fn(); if (v) return v } catch {} await new Promise((r) => setTimeout(r, 150)) }
      throw new Error('timed out waiting for: ' + fn)
    },
    idle(m) { return new Promise((r) => { if (m.loaded() && !m.isMoving()) setTimeout(r, 300); m.once('idle', () => r()) }) },
  }` })

async function evaluate(expression) {
  const r = await send('Runtime.evaluate', { expression: `(async () => { ${expression} })()`, awaitPromise: true, returnByValue: true })
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text)
  return r.result.value
}
async function open() {
  const loaded = new Promise((r) => on('Page.loadEventFired', r))
  await send('Page.navigate', { url: APP })
  await loaded
}
async function click(x, y) {
  for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) {
    await send('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 })
  }
}
// Screen position of a [lon, lat] on the live map canvas.
async function screenPoint(lonLat) {
  return evaluate(`const m = window.__routeMap; const r = m.getCanvas().getBoundingClientRect();
    const p = m.project(${JSON.stringify(lonLat)}); return { x: r.left + p.x, y: r.top + p.y }`)
}
async function screenshot(name, fullPage = false) {
  const params = { format: 'png' }
  if (fullPage) {
    const { cssContentSize } = await send('Page.getLayoutMetrics')
    Object.assign(params, { captureBeyondViewport: true, clip: { x: 0, y: 0, width: cssContentSize.width, height: cssContentSize.height, scale: 1 } })
  }
  const { data } = await send('Page.captureScreenshot', params)
  const file = join(OUT, `${name}.png`)
  writeFileSync(file, Buffer.from(data, 'base64'))
  return file
}
const latest = (path) => [...apiBodies].reverse().find((b) => b.path === path)

function mapFailureCategory(text) {
  if (/token was rejected/.test(text)) return 'PUBLIC TOKEN REJECTED (401/403: invalid, or URL-restricted for this origin)'
  if (/style could not be loaded/.test(text)) return 'MAP STYLE FAILED TO LOAD'
  if (/WebGL/.test(text)) return 'WEBGL UNAVAILABLE in this browser'
  if (/did not finish loading/.test(text)) return 'MAP LOAD TIMEOUT'
  if (/VITE_MAPBOX_TOKEN/.test(text)) return 'PUBLIC TOKEN MISSING (frontend/.env.local)'
  return 'MAP UNAVAILABLE (unknown reason)'
}

try {
  // ---------------- 1. Real map and place search ----------------
  console.log('\n[LIVE 1] Map initialisation and place search (Mapbox Geocoding v6)')
  await open()
  const webgl = await evaluate(`const c = document.createElement('canvas'); const gl = c.getContext('webgl2') || c.getContext('webgl');
    if (!gl) return null; const info = gl.getExtension('WEBGL_debug_renderer_info');
    return info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : 'available'`)
  check('browser can create a WebGL context (needed by Mapbox GL)', !!webgl, webgl ?? 'none')
  const mapState = await evaluate(`
    await __t.until(() => /Search for a place|Map unavailable/.test(document.body.innerText), 40000)
    if (/Map unavailable/.test(document.body.innerText)) return { ok: false, text: document.body.innerText }
    const m = window.__routeMap
    await __t.until(() => m.isStyleLoaded(), 30000); await __t.idle(m)
    return { ok: true, loaded: m.isStyleLoaded(), style: m.getStyle().name, layers: m.getStyle().layers.map((l) => l.id).filter((id) => /heat|route|recommended|checkpoint/.test(id)) }`)
  if (!mapState.ok) {
    check('real Mapbox map rendered', false, mapFailureCategory(mapState.text))
    throw new Error('stopping: no live map (no fixture fallback)')
  }
  facts.mapRendered = true
  check('real Mapbox map rendered (style loaded, app layers present)', mapState.loaded,
    `style "${mapState.style}", layers bottom→top: ${mapState.layers.join(', ')}`)
  check('heat layer is below every route layer', mapState.layers[0] === 'heat-cells-fill')

  for (const [label, query] of [['Origin', ORIGIN_QUERY], ['Destination', DEST_QUERY]]) {
    const r = await evaluate(`
      __t.set(__t.field('${label}'), ${JSON.stringify(query)})
      const list = await __t.until(() => document.querySelector('[role=listbox]') || /Place search (rate limit|is not authorized|is unreachable|failed)/.test(document.body.innerText), 15000)
      if (!list || !list.querySelectorAll) return { error: document.body.innerText.match(/Place search[^\\n]*/)?.[0] }
      const options = [...list.querySelectorAll('button')].map((b) => b.textContent)
      list.querySelector('button').click()
      await new Promise((r) => setTimeout(r, 100))
      return { options, selected: __t.field('${label}').closest('div').innerText.match(/Selected: [^\\n]*/)?.[0] }`)
    if (r.error) check(`place search: ${label}`, false, r.error)
    else check(`place search: ${label} "${query}"`, r.options.length > 0 && !!r.selected,
      `${r.options.length} suggestions; chose "${r.options[0]}"; ${r.selected}`)
  }

  // ---------------- 2. Live routes ----------------
  console.log('\n[LIVE 2] POST /api/routes/ (live Mapbox Directions + Open-Meteo)')
  await evaluate(`__t.set(__t.field('Load weight'), ${JSON.stringify(LOAD)}); __t.button('Find routes').click()`)
  const outcome = await evaluate(`
    await __t.until(() => document.querySelectorAll('article').length || document.querySelector('[role=alert] h2'), 90000)
    return document.querySelectorAll('article').length ? 'ok' : document.querySelector('[role=alert]').innerText`)
  await sleep(300)
  const routesBody = latest('/api/routes/')
  if (outcome !== 'ok') {
    const code = routesBody?.json?.error?.code
    const category = {
      service_not_configured: 'SERVER TOKEN MISSING (backend/.env MAPBOX_TOKEN)',
      upstream_auth_failed: 'SERVER TOKEN REJECTED by Mapbox (401/403)',
      upstream_rate_limited: 'RATE LIMITED (Mapbox or Open-Meteo)',
      no_route_found: 'NO ROUTE FOUND',
      forecast_unavailable: 'FORECAST UNAVAILABLE',
    }[code] ?? `API ERROR ${code ?? 'unknown'}`
    check('live /api/routes/ succeeded', false, `${category}: ${outcome.replace(/\n/g, ' ')}`)
    throw new Error('stopping: live routes failed (no fixture fallback)')
  }
  const data = routesBody.json
  facts.routeCount = data.routes.length
  check('live /api/routes/ succeeded', routesBody.status === 200,
    `${data.routes_returned} route(s) from Mapbox; recommended ${data.recommended_route_id ?? 'none'}; ` +
    data.routes.map((r) => `${r.route_id}: ${r.summary.distance_miles} mi, ${Math.round(r.summary.travel_time_seconds / 60)} min, ` +
      `severe ${r.summary.severe_miles} / high ${r.summary.high_miles} / no-travel ${r.summary.no_travel_miles} mi, avg ${r.summary.average_risk}, ` +
      `${r.checkpoints.length} checkpoints, ${r.geometry.coordinates.length} geometry points`).join(' | '))
  check('route count is what Mapbox returned (1–3, never padded)',
    data.routes.length >= 1 && data.routes.length <= 3 && data.routes.length === data.routes_returned)
  const ids = data.routes.map((r) => r.route_id)
  const cards = await evaluate(`return [...document.querySelectorAll('article')].map((a) => a.getAttribute('aria-label'))`)
  check('cards match API ranking order', cards.every((c, i) => c.startsWith(`Route ${ids[i]},`)), cards.join(' | '))
  const explanation = await evaluate(`return [...document.querySelectorAll('h2')].map((h) => h.textContent).find((t) => /recommended|only route|No safe route/.test(t)) + ' — ' + (document.querySelector('[role=status] p, [role=alert] p')?.textContent ?? '')`)
  check('recommendation explained', /recommended|only route|No safe route/.test(explanation), explanation)

  // Checkpoint placement: geometry checks against the API data.
  const placement = data.routes.map((r) => {
    const cps = r.checkpoints
    const first = cps[0]; const last = cps.at(-1)
    const [lon0, lat0] = r.geometry.coordinates[0]; const [lonN, latN] = r.geometry.coordinates.at(-1)
    const spacingOk = cps.slice(1, -1).every((c, i) => Math.abs(c.mile - (i + 1) * data.checkpoint_interval_miles) < 1e-6)
    const etaOrdered = cps.every((c, i) => i === 0 || Date.parse(c.eta) >= Date.parse(cps[i - 1].eta))
    return { id: r.route_id, endpoints: Math.abs(first.lon - lon0) < 1e-4 && Math.abs(first.lat - lat0) < 1e-4 && Math.abs(last.lon - lonN) < 1e-4 && Math.abs(last.lat - latN) < 1e-4,
             spacingOk, etaOrdered, lastMile: last.mile, distance: r.summary.distance_miles }
  })
  check('checkpoints: start/end on the route, every interval miles, ETAs increasing',
    placement.every((p) => p.endpoints && p.spacingOk && p.etaOrdered && Math.abs(p.lastMile - p.distance) < 0.01),
    placement.map((p) => `${p.id}: ends ${p.endpoints}, spacing ${p.spacingOk}, ETAs ${p.etaOrdered}`).join(' | '))

  // ---------------- 3. Map rendering of the live result ----------------
  console.log('\n[LIVE 3] Map rendering, selection and popups')
  const rendered = await evaluate(`
    const m = window.__routeMap; await __t.idle(m)
    const routeIds = [...new Set(m.queryRenderedFeatures({ layers: ['route-risk'] }).map((f) => f.properties.route_id))]
    const halo = [...new Set(m.queryRenderedFeatures({ layers: ['recommended-halo'] }).map((f) => f.properties.route_id))]
    const cps = m.queryRenderedFeatures({ layers: ['checkpoint-points'] }).map((f) => f.properties.route_id + ':' + f.properties.index)
    return { routeIds, halo, cps: [...new Set(cps)] }`)
  const selected0 = data.recommended_route_id ?? ids[0]
  const inView = await evaluate(`
    const m = window.__routeMap; await __t.idle(m)
    const b = m.getBounds(); const pts = ${JSON.stringify(data.routes.flatMap((r) => [r.geometry.coordinates[0], r.geometry.coordinates.at(-1)]))}
    const c = m.getContainer(); const cv = m.getCanvas()
    // Pixel test: each endpoint must land inside the visible canvas.
    const w = m.getCanvas().clientWidth; const h = m.getCanvas().clientHeight
    const px = pts.map((p) => m.project(p))
    return { ok: px.every((p) => p.x >= 0 && p.y >= 0 && p.x <= w && p.y <= h),
             pixels: px.map((p) => [Math.round(p.x), Math.round(p.y)]),
             bounds: [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((v) => +v.toFixed(3)),
             pts: pts.map(([x, y]) => [+x.toFixed(3), +y.toFixed(3)]),
             container: [c.clientWidth, c.clientHeight], canvas: [cv.clientWidth, cv.clientHeight], zoom: +m.getZoom().toFixed(2) }`)
  check('route start and end points are inside the map view', inView.ok, JSON.stringify(inView))
  check('all live routes drawn on the map', ids.every((id) => rendered.routeIds.includes(id)), `drawn: ${rendered.routeIds.join(', ')}`)
  check('recommended route has the halo', data.recommended_route_id ? rendered.halo.join() === data.recommended_route_id : rendered.halo.length === 0, `halo: ${rendered.halo.join(', ') || 'none'}`)
  const expectedCps = data.routes.find((r) => r.route_id === selected0).checkpoints.length
  check('checkpoint markers = selected route checkpoints', rendered.cps.length === expectedCps && rendered.cps.every((c) => c.startsWith(selected0 + ':')),
    `${rendered.cps.length} markers for ${selected0} (API: ${expectedCps})`)

  // Click a real checkpoint marker and read the popup.
  const selRoute = data.routes.find((r) => r.route_id === selected0)
  const cpIndex = Math.min(2, selRoute.checkpoints.length - 1)
  const cp = selRoute.checkpoints[cpIndex]
  const pt = await screenPoint([cp.lon, cp.lat])
  await click(pt.x, pt.y)
  const popup = await evaluate(`return (await __t.until(() => document.querySelector('.mapboxgl-popup-content'), 8000)).innerText`).catch((e) => `ERROR ${e.message}`)
  check('checkpoint popup shows that checkpoint (mile, risk, ETA, weather)',
    popup.includes(`mile ${cp.mile}`) && popup.includes(`Risk: ${cp.risk_label}`) && popup.includes(`Wind: ${cp.weather.wind_mph} mph`),
    popup.replace(/\n/g, ' | '))

  if (ids.length > 1) {
    const other = ids.find((id) => id !== selected0)
    await evaluate(`__t.article('${other}').querySelector('button').click()`)
    const sel = await evaluate(`
      const m = window.__routeMap; await new Promise((r) => setTimeout(r, 300)); await __t.idle(m)
      const cps = [...new Set(m.queryRenderedFeatures({ layers: ['checkpoint-points'] }).map((f) => f.properties.route_id))]
      return { cps, pressed: [...document.querySelectorAll('article button[aria-pressed=true]')].map((b) => b.closest('article').getAttribute('aria-label')),
               table: [...document.querySelectorAll('summary')].map((s) => s.textContent).find((t) => /Checkpoints for/.test(t)) }`)
    check(`selecting ${other} from its card updates panel and map`, sel.cps.join() === other && sel.pressed.length === 1 && sel.pressed[0].includes(other) && sel.table.includes(other),
      `map markers: ${sel.cps.join()}, table: ${sel.table}`)

    // Select back by clicking the recommended route's line on the map.
    const line = data.routes.find((r) => r.route_id === selected0).geometry.coordinates
    const mid = line[Math.floor(line.length / 2)]
    const lp = await screenPoint(mid)
    await click(lp.x, lp.y)
    const back = await evaluate(`await new Promise((r) => setTimeout(r, 400));
      return [...document.querySelectorAll('article button[aria-pressed=true]')].map((b) => b.closest('article').getAttribute('aria-label'))`)
    check(`clicking ${selected0}'s line on the map selects it`, back.length === 1 && back[0].includes(selected0), back.join())
  } else {
    console.log('      (only one route returned: route switching not applicable)')
  }

  // ---------------- 4. Live heatmap ----------------
  console.log('\n[LIVE 4] Heatmap overlay (live Open-Meteo)')
  const heatState = await evaluate(`
    await __t.until(() => document.querySelector('#heat-hour') || /heatmap unavailable/i.test(document.body.innerText), 90000)
    if (!document.querySelector('#heat-hour')) return { error: document.querySelector('[role=alert]')?.textContent }
    const m = window.__routeMap; await new Promise((r) => setTimeout(r, 300)); await __t.idle(m)
    return { visibility: m.getLayoutProperty('heat-cells-fill', 'visibility'), cells: new Set(m.queryRenderedFeatures({ layers: ['heat-cells-fill'] }).map((f) => f.properties.index)).size,
             color: JSON.stringify(m.getPaintProperty('heat-cells-fill', 'fill-color')).slice(0, 60), label: document.querySelector('label[for=heat-hour]').innerText }`)
  const hm = latest('/api/heatmap/')
  if (heatState.error) {
    check('live heatmap rendered', false, `${heatState.error} (HTTP ${hm?.status}, ${hm?.json?.error?.code ?? ''})`)
  } else {
    facts.heatmapRendered = true
    check('live heatmap rendered on the real map', heatState.visibility === 'visible' && heatState.cells > 0,
      `${heatState.cells} cells drawn of ${hm?.json?.cell_count} (${hm?.json?.cell_size_deg}°); ${heatState.label.replace(/\n/g, ' ')}`)
    const steps = await evaluate(`
      const m = window.__routeMap; const out = []
      const read = async () => { await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); return JSON.stringify(m.getPaintProperty('heat-cells-fill', 'fill-color')).match(/"get","([wrs]\\d+)"/)[1] }
      out.push('wind h0 → ' + await read())
      document.querySelector('input[name=heat-variable][value=rain_in_hr]').click(); out.push('rain → ' + await read())
      __t.set(document.querySelector('#heat-hour'), '24'); out.push('slider 24 → ' + await read())
      document.querySelector('input[name=heat-variable][value=snow_in_hr]').click(); out.push('snow → ' + await read())
      __t.set(document.querySelector('#heat-hour'), '48'); out.push('slider 48 → ' + await read())
      out.push('legend: ' + document.querySelector('[aria-label="Heatmap legend"]').innerText.split('\\n')[0])
      return out`)
    check('weather type and slider restyle the live layer (w0 → r0 → r24 → s24 → s48)',
      ['w0', 'r0', 'r24', 's24', 's48'].every((k, i) => steps[i].endsWith(k)), steps.join(' | '))
    check('slider/variable changes made no new heatmap request', apiBodies.filter((b) => b.path === '/api/heatmap/').length === 1)

    // Click a heat cell away from routes and markers.
    const cellClick = await evaluate(`
      const m = window.__routeMap; const r = m.getCanvas().getBoundingClientRect()
      const feats = m.queryRenderedFeatures({ layers: ['heat-cells-fill'] })
      for (const f of feats) {
        const ring = f.geometry.coordinates[0]
        const c = [(ring[0][0] + ring[2][0]) / 2, (ring[0][1] + ring[2][1]) / 2]
        const p = m.project(c)
        if (p.x < 5 || p.y < 5 || p.x > r.width - 5 || p.y > r.height - 5) continue
        if (m.queryRenderedFeatures([[p.x - 8, p.y - 8], [p.x + 8, p.y + 8]], { layers: ['route-risk', 'checkpoint-points', 'recommended-halo'] }).length) continue
        return { x: r.left + p.x, y: r.top + p.y }
      }
      return null`)
    if (cellClick) {
      await evaluate(`document.querySelectorAll('.mapboxgl-popup').forEach((p) => p.remove())`)
      await click(cellClick.x, cellClick.y)
      const cellPopup = await evaluate(`return (await __t.until(() => document.querySelector('.mapboxgl-popup-content'), 8000)).innerText`).catch((e) => `ERROR ${e.message}`)
      check('heat cell popup shows forecast values with the model caveat', /Forecast for .*\(\+48 h\)/.test(cellPopup) && /not an observation/.test(cellPopup),
        cellPopup.replace(/\n/g, ' | '))
    }
  }
  console.log('      screenshot:', await screenshot('live-desktop'))

  // ---------------- 5. Phone layout (same trip: heatmap should be a cache hit) ----------------
  console.log('\n[LIVE 5] Phone viewport 390x844, same trip')
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await open()
  const o = data.routes[0].checkpoints[0]; const d = data.routes[0].checkpoints.at(-1)
  const phone = await evaluate(`
    await __t.until(() => /Search for a place|Map unavailable/.test(document.body.innerText), 40000)
    __t.set(__t.field('Origin'), '${o.lat}, ${o.lon}')
    __t.set(__t.field('Destination'), '${d.lat}, ${d.lon}')
    __t.set(__t.field('Load weight'), ${JSON.stringify(LOAD)})
    __t.button('Find routes').click()
    await __t.until(() => document.querySelectorAll('article').length || document.querySelector('[role=alert] h2'), 90000)
    await __t.until(() => document.querySelector('#heat-hour') || /heatmap unavailable/i.test(document.body.innerText), 90000)
    const pm = window.__routeMap; if (pm) await __t.idle(pm)
    return { scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth,
             cards: document.querySelectorAll('article').length, map: !!pm && pm.isStyleLoaded(),
             heat: !!document.querySelector('#heat-hour') }`)
  check('phone: no horizontal overflow, map and results shown', phone.scrollWidth <= phone.innerWidth && phone.cards > 0 && phone.map && phone.heat,
    `scrollWidth ${phone.scrollWidth}/${phone.innerWidth}, ${phone.cards} cards, map ${phone.map}, heatmap ${phone.heat}`)
  console.log('      screenshot:', await screenshot('live-phone', true))
} catch (error) {
  check('live run completed', false, error.message)
} finally {
  console.log('\nLive facts:', JSON.stringify(facts))
  console.log(`API calls observed: ${apiBodies.map((b) => `${b.path} ${b.status}`).join(', ') || 'none'}`)
  console.log(`HTTP failures (any origin): ${httpFailures.length ? redact(httpFailures.join('; ')) : 'none'}`)
  console.log(`Browser console problems: ${problems.length}`)
  for (const p of problems) console.log('  ' + redact(p).slice(0, 300))
  check('no browser exceptions or console errors', problems.length === 0)
  const failed = results.filter((r) => !r.ok).length
  console.log(`\n${results.length - failed} passed, ${failed} failed`)
  ws.close()
  chrome.kill()
  process.exitCode = failed ? 1 : 0
}
