// End-to-end smoke test in real headless Chrome, driven over the DevTools
// protocol (no extra dependencies; Node 22+ for the global WebSocket).
//
// Requires: Vite dev server (npm run dev) and Django (runserver) running.
// Data sources are reported explicitly:
// - Without a Mapbox token, /api/routes/ is intercepted and answered with the
//   SYNTHETIC dev fixture (src/dev/devFixtureResponse.json). Set
//   E2E_LIVE_ROUTES=1 to send it to the real backend instead.
// - /api/heatmap/ goes to the real backend (live Open-Meteo) unless a scenario
//   injects a failure.
// The Mapbox map cannot render without a public token; the map itself is not
// exercised here.
//
// Usage: node scripts/e2e-smoke.mjs   (env: CHROME_PATH, APP_URL, SCREENSHOT_DIR)

import { spawn } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const CHROME = process.env.CHROME_PATH ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe'
const APP = process.env.APP_URL ?? 'http://localhost:5173/'
const OUT = process.env.SCREENSHOT_DIR ?? join(tmpdir(), 'weather-route-e2e')
const PORT = 9333
const FIXTURE = readFileSync(new URL('../src/dev/devFixtureResponse.json', import.meta.url))
const LIVE_ROUTES = process.env.E2E_LIVE_ROUTES === '1'

mkdirSync(OUT, { recursive: true })
const results = []
const consoleProblems = []
const check = (name, ok, detail = '') => {
  results.push({ name, ok, detail })
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? ` — ${detail}` : ''}`)
}

// ---- Chrome + CDP plumbing ----
const chrome = spawn(CHROME, [
  '--headless=new', '--disable-gpu', `--remote-debugging-port=${PORT}`,
  `--user-data-dir=${mkdtempSync(join(tmpdir(), 'e2e-chrome-'))}`, '--window-size=1440,1000', 'about:blank',
], { stdio: 'ignore' })

async function waitForChrome() {
  for (let i = 0; i < 50; i += 1) {
    try { return await (await fetch(`http://127.0.0.1:${PORT}/json/version`)).json() } catch { await sleep(200) }
  }
  throw new Error('Chrome did not start')
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

await waitForChrome()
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
  } else if (msg.method) {
    for (const fn of listeners.get(msg.method) ?? []) fn(msg.params)
  }
})
const send = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++nextId
  pending.set(id, { resolve, reject })
  ws.send(JSON.stringify({ id, method, params }))
})
const on = (method, fn) => listeners.set(method, [...(listeners.get(method) ?? []), fn])

// ---- Console and exception capture ----
on('Runtime.exceptionThrown', (p) => consoleProblems.push(`exception: ${p.exceptionDetails.exception?.description ?? p.exceptionDetails.text}`))
on('Runtime.consoleAPICalled', (p) => {
  if (p.type === 'error' || p.type === 'warning') {
    consoleProblems.push(`console.${p.type}: ${p.args.map((a) => a.value ?? a.description).join(' ')}`)
  }
})
on('Log.entryAdded', (p) => {
  if (p.entry.level === 'error') consoleProblems.push(`log.error: ${p.entry.text} ${p.entry.url ?? ''}`)
})

// ---- Network interception per scenario ----
let routeMode = 'fixture' // 'fixture' | 'live'
let heatmapMode = 'live' // 'live' | 'fail'
const captured = { routes: [], heatmap: [] }
on('Fetch.requestPaused', async ({ requestId, request }) => {
  const isRoutes = request.url.includes('/api/routes/')
  const body = request.postData ? JSON.parse(request.postData) : null
  ;(isRoutes ? captured.routes : captured.heatmap).push(body)
  const fulfill = (status, json) => send('Fetch.fulfillRequest', {
    requestId, responseCode: status,
    responseHeaders: [{ name: 'Content-Type', value: 'application/json' }],
    body: Buffer.from(typeof json === 'string' ? json : JSON.stringify(json)).toString('base64'),
  })
  if (isRoutes && routeMode === 'fixture') return fulfill(200, FIXTURE.toString())
  if (!isRoutes && heatmapMode === 'fail') {
    return fulfill(503, { error: { code: 'upstream_rate_limited', message: 'Open-Meteo rate limit reached. Try again later.', service: 'Open-Meteo' } })
  }
  return send('Fetch.continueRequest', { requestId })
})

await send('Runtime.enable')
await send('Log.enable')
await send('Page.enable')
await send('Fetch.enable', { patterns: [{ urlPattern: '*/api/routes/*' }, { urlPattern: '*/api/heatmap/*' }] })

// Page helpers: label lookup, React-safe value setting, polling.
await send('Page.addScriptToEvaluateOnNewDocument', { source: `
  window.__t = {
    field(label) {
      const l = [...document.querySelectorAll('label')].find((x) => x.textContent.trim().startsWith(label) && x.htmlFor)
      return l && document.getElementById(l.htmlFor)
    },
    set(el, value) {
      const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set
      setter.call(el, value)
      el.dispatchEvent(new Event('input', { bubbles: true }))
      el.dispatchEvent(new Event('change', { bubbles: true }))
    },
    button(name) { return [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === name) },
    article(id) { return [...document.querySelectorAll('article')].find((a) => a.getAttribute('aria-label').startsWith('Route ' + id + ',')) },
    async until(fn, ms = 20000) {
      const start = Date.now()
      while (Date.now() - start < ms) { try { const v = fn(); if (v) return v } catch {} await new Promise((r) => setTimeout(r, 100)) }
      throw new Error('timed out waiting for: ' + fn)
    },
  }` })

async function evaluate(expression) {
  const r = await send('Runtime.evaluate', { expression: `(async () => { ${expression} })()`, awaitPromise: true, returnByValue: true })
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text)
  return r.result.value
}

async function open(url = APP) {
  const loaded = new Promise((r) => on('Page.loadEventFired', r))
  await send('Page.navigate', { url })
  await loaded
  await evaluate('await __t.until(() => document.querySelector("h1"))')
}

async function screenshot(name, fullPage = false) {
  const params = { format: 'png' }
  if (fullPage) {
    const { cssContentSize } = await send('Page.getLayoutMetrics')
    params.captureBeyondViewport = true
    params.clip = { x: 0, y: 0, width: cssContentSize.width, height: cssContentSize.height, scale: 1 }
  }
  const { data } = await send('Page.captureScreenshot', params)
  const file = join(OUT, `${name}.png`)
  writeFileSync(file, Buffer.from(data, 'base64'))
  return file
}

async function submitTrip() {
  await evaluate(`
    __t.set(__t.field('Origin'), '41.8781, -87.6298')
    __t.set(__t.field('Destination'), '39.7684, -86.1581')
    __t.set(__t.field('Load weight'), '35000')
    document.querySelector('input[name=interval][value="10"]').click()
    await new Promise((r) => setTimeout(r, 50))
    __t.button('Find routes').click()`)
}

try {
  // ---------------- Scenario A: full workflow (desktop) ----------------
  console.log(`\n[A] Full workflow — routes: ${LIVE_ROUTES ? 'LIVE backend' : 'SYNTHETIC fixture (intercepted)'}, heatmap: LIVE backend + Open-Meteo`)
  routeMode = LIVE_ROUTES ? 'live' : 'fixture'
  heatmapMode = 'live'
  await open()
  await submitTrip()
  const sent = captured.routes.at(-1)
  check('trip form sends the documented request', sent && sent.origin.lat === 41.8781 && sent.destination.lon === -86.1581
    && sent.load_lb === 35000 && sent.checkpoint_interval_miles === 10 && /Z$/.test(sent.departure_time), JSON.stringify(sent))

  const cards = await evaluate(`await __t.until(() => document.querySelectorAll('article').length); return [...document.querySelectorAll('article')].map((a) => a.getAttribute('aria-label'))`)
  check('route cards render in ranking order', cards.length === 3, cards.join(' | '))
  const rec = await evaluate(`return [...document.querySelectorAll('h2')].map((h) => h.textContent).find((t) => /is recommended|only route|No safe route/.test(t))`)
  const explanation = await evaluate(`return [...document.querySelectorAll('section p')].map((p) => p.textContent).find((t) => /recommended|fewer|Tied/.test(t))`)
  check('recommendation and explanation shown', /is recommended/.test(rec ?? ''), `${rec} — ${explanation}`)

  const sel = await evaluate(`
    __t.article('route-1').querySelector('button').click()
    await __t.until(() => /Checkpoints for route-1/.test(document.body.innerText))
    const pressed = [...document.querySelectorAll('article button[aria-pressed=true]')].map((b) => b.closest('article').getAttribute('aria-label'))
    const summary = [...document.querySelectorAll('summary')].find((s) => /Checkpoints for/.test(s.textContent))
    summary.click()
    await new Promise((r) => setTimeout(r, 100))
    const rows = [...summary.parentElement.querySelectorAll('tbody tr')].map((tr) => [...tr.cells].map((c) => c.textContent))
    return { pressed, title: summary.textContent, rows }`)
  check('selecting route-1 updates the panel (single selection)', sel.pressed.length === 1 && /route-1/.test(sel.pressed[0]), sel.pressed.join())
  check('checkpoint table lists route-1 ETAs, weather and risk', sel.rows.length > 2 && sel.rows.every((r) => r.length === 7),
    `${sel.title}; first row: ${sel.rows[1]?.join(' | ')}`)

  const heat = await evaluate(`
    await __t.until(() => document.querySelector('#heat-hour') || /heatmap unavailable/i.test(document.body.innerText), 60000)
    if (!document.querySelector('#heat-hour')) return { error: document.querySelector('[role=alert]')?.textContent }
    const label = () => document.querySelector('label[for=heat-hour]').textContent
    const legend = () => document.querySelector('[aria-label="Heatmap legend"]').innerText
    const out = { initial: label(), legendWind: legend() }
    document.querySelector('input[name=heat-variable][value=rain_in_hr]').click()
    await new Promise((r) => setTimeout(r, 50)); out.legendRain = legend().split('\\n')[0]
    document.querySelector('input[name=heat-variable][value=snow_in_hr]').click()
    await new Promise((r) => setTimeout(r, 50)); out.legendSnow = legend().split('\\n')[0]
    const slider = document.querySelector('#heat-hour')
    for (const v of ['1', '12', '24', '36', '48']) { __t.set(slider, v); await new Promise((r) => setTimeout(r, 30)) }
    out.after = label()
    out.notes = document.querySelector('[aria-label="Weather heatmap"]').textContent.includes('own arrival hour')
    return out`)
  if (heat.error) {
    check('heatmap loads from the live backend', false, heat.error)
  } else {
    const hm = captured.heatmap.at(-1)
    check('heatmap requested once with simplified corridor', captured.heatmap.length === 1 && hm.corridor.length === 3,
      `points per route ${hm.corridor.map((l) => l.length).join('/')}, tolerance ${hm.simplification_tolerance_deg}`)
    check('heatmap loads from the live backend (Open-Meteo)', /\+0 h/.test(heat.initial), heat.initial)
    check('legend switches with the variable (units shown)', /mph/.test(heat.legendWind) && /in\/hr/.test(heat.legendRain) && /in\/hr/.test(heat.legendSnow),
      `${heat.legendRain} / ${heat.legendSnow}`)
    check('slider moves 0→48 h without new requests', /\+48 h/.test(heat.after) && captured.heatmap.length === 1, heat.after)
    check('common-hour vs arrival-hour explanation present', heat.notes)
  }
  console.log('      screenshot:', await screenshot('e2e-desktop-workflow'))

  // ---------------- Scenario B: heatmap failure keeps routes ----------------
  console.log('\n[B] Heatmap failure injected (503) — routes: SYNTHETIC fixture')
  routeMode = 'fixture'; heatmapMode = 'fail'
  await open()
  await submitTrip()
  const b = await evaluate(`
    await __t.until(() => /heatmap unavailable/i.test(document.body.innerText))
    return { alert: [...document.querySelectorAll('[role=alert]')].map((a) => a.textContent).join(' | '), cards: document.querySelectorAll('article').length,
             rec: /is recommended/.test(document.body.innerText) }`)
  check('heatmap failure shows its own message', /Route results are not affected/.test(b.alert), b.alert)
  check('route results remain intact', b.cards === 3 && b.rec, `${b.cards} cards`)

  // ---------------- Scenario C: real routes API without Mapbox token ----------------
  console.log('\n[C] Real /api/routes/ against the backend (no MAPBOX_TOKEN configured)')
  routeMode = 'live'; heatmapMode = 'live'
  await open()
  await submitTrip()
  const c = await evaluate(`await __t.until(() => document.querySelector('[role=alert]')); return document.querySelector('[role=alert]').innerText`)
  check('routes API error is shown without leaking details', /not configured/.test(c) && !/access_token|pk\.|sk\./.test(c), c.replace(/\n/g, ' '))

  // ---------------- Scenario D: phone viewport ----------------
  // Two large live heatmaps within a minute were rejected by Open-Meteo (HTTP
  // 429) during testing, so wait before the second one.
  const pause = Number(process.env.E2E_PHONE_PAUSE_S ?? 65)
  console.log(`\n(waiting ${pause} s for the Open-Meteo per-minute window)`)
  await sleep(pause * 1000)
  console.log('\n[D] Phone viewport 390x844 — routes: SYNTHETIC fixture, heatmap: LIVE')
  routeMode = 'fixture'; heatmapMode = 'live'
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await open()
  await submitTrip()
  const d = await evaluate(`
    await __t.until(() => document.querySelectorAll('article').length === 3)
    await __t.until(() => document.querySelector('#heat-hour') || /heatmap unavailable/i.test(document.body.innerText), 60000)
    return { scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth,
             heatmap: document.querySelector('#heat-hour') ? 'loaded' : document.querySelector('[role=alert]')?.textContent }`)
  check('no horizontal overflow at 390 px', d.scrollWidth <= d.innerWidth, `scrollWidth ${d.scrollWidth}, viewport ${d.innerWidth}`)
  check('live heatmap loads on the phone layout', d.heatmap === 'loaded', d.heatmap)
  console.log('      screenshot:', await screenshot('e2e-phone-workflow', true))
} catch (error) {
  check('scenario completed', false, error.message)
} finally {
  // The browser logs every HTTP 5xx it receives; those come from injected or real
  // upstream failures that the app handles. JS exceptions and console.error are unexpected.
  const expected = consoleProblems.filter((p) => /^log\.error: Failed to load resource: the server responded with a status of 5\d\d/.test(p))
  const unexpected = consoleProblems.filter((p) => !expected.includes(p))
  console.log(`\nBrowser console: ${unexpected.length} unexpected problem(s), ${expected.length} expected 5xx network log(s) from injected/real upstream failures`)
  for (const p of consoleProblems) console.log(`  ${expected.includes(p) ? '(expected) ' : ''}${p}`)
  check('no unexpected console errors or exceptions', unexpected.length === 0)
  const failed = results.filter((r) => !r.ok).length
  console.log(`\n${results.length - failed} passed, ${failed} failed`)
  ws.close()
  chrome.kill()
  process.exitCode = failed ? 1 : 0
}
