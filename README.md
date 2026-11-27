# Weather-Aware Truck Routing

Compares up to three driving routes for a truck trip using hourly weather
forecasts at each checkpoint's estimated arrival time, classifies risk with the
Spotter AI assessment rules, recommends a route, and shows a 0–48 hour weather
heatmap along the trip corridor.

- **Backend:** Django 6.1 + Django REST Framework (Python 3.14)
- **Frontend:** React 19 + Vite 8 + Tailwind CSS 4 + Mapbox GL JS 3
- **Data:** Mapbox Directions (routes), Mapbox Geocoding v6 (place search),
  Open-Meteo (forecasts, through a Cloudflare Worker in production)

Features:

- Origin/destination by place search or `lat, lon`; departure time, load
  (lb) and checkpoint interval (10, 25 or 50 miles).
- 1–3 Mapbox driving alternatives (never padded), each with checkpoints, ETAs
  and the hourly forecast (wind, rain, snow) at each checkpoint's arrival hour.
- Risk per checkpoint from the assessment's wind/rain/snow thresholds and load
  adjustments; per-route Severe/High/No Travel miles and distance-weighted
  average risk; ranked recommendation with a "No safe route available" safeguard.
- Map with risk-coloured route segments, route selection from the map or the
  list, checkpoint popups.
- 0–48 h wind/rain/snow heatmap along the corridor with an hourly time slider.

Further documentation:

- [docs/API.md](docs/API.md) — API contract (`POST /api/routes/`, `POST /api/heatmap/`)
- [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md) — every interpretation of the assessment
  rules and every engineering decision (numbered #1–#45), with approval status
- [docs/CLOUDFLARE_WORKER.md](docs/CLOUDFLARE_WORKER.md) — Open-Meteo proxy:
  why, security, deployment, Render configuration
- [docs/DEMO_OUTLINE.md](docs/DEMO_OUTLINE.md) — walkthrough outline

## Production deployment

| Component | Where | URL |
|---|---|---|
| Frontend | Render Static Site | <https://weather-aware-truck-routing-1a8v.onrender.com> |
| Backend API (primary) | Render Python web service, Free plan, Frankfurt ([`render.frankfurt.yaml`](render.frankfurt.yaml)) | <https://weather-aware-truck-routing-api-7che.onrender.com> |
| Open-Meteo proxy | Cloudflare Worker, Free plan ([`cloudflare-worker/`](cloudflare-worker/)) | `https://open-meteo-proxy.kumarbittuu26.workers.dev` (server-to-server only; requests without the key get 401) |
| Routing / geocoding | Mapbox Directions and Geocoding v6 | — |
| Weather | Open-Meteo forecast API (free tier) | — |

The Oregon service from [`render.yaml`](render.yaml) still exists as a
fallback; it was not configured with the Worker proxy during verification, so
its weather requests are expected to be rate-limited (see Known limitations).

Production request flow:

```
Browser ──▶ Render Static Site (frontend/dist)
              │  /api/*  (rewrite rule)
              ▼
            Django API, Render Frankfurt ──▶ Mapbox Directions (routes)
              │  GET /v1/forecast + X-Proxy-Key
              ▼
            Cloudflare Worker (allowlisted, authenticated) ──▶ Open-Meteo
Browser ──▶ Mapbox (map tiles, place search; public pk. token)
```

The frontend calls the API with relative `/api/...` paths, so the static
site forwards `/api/*` to the Frankfurt service with a rewrite rule; the
browser sees one origin and no CORS configuration is needed.

## How it works

```
Browser (React)                         Django API                         External
─────────────────                       ──────────                         ────────
Trip form ──POST /api/routes/──────────▶ validate ─▶ Mapbox Directions ──▶ 1–3 routes
                                          checkpoints every 10/25/50 mi
                                          ETA per checkpoint (Mapbox annotations)
                                          Open-Meteo (batched; via Worker) ▶ hourly forecast
                                          risk engine: classify ▶ summarize ▶ rank
          ◀── ranked routes, checkpoints, recommendation ──
Map + comparison panel
          ──POST /api/heatmap/ (once per result) ─▶ corridor grid ▶ Open-Meteo ▶ 49 h × cells
Heatmap slider (client-side only, no further requests)
```

- **Risk engine** (`backend/routing/risk/`): pure Python, no Django or network.
  `official_rules.py` holds only the assessment's thresholds, load adjustments
  and ranking order. Every other decision lives in separate modules and is
  documented in ASSUMPTIONS.md. Decimal arithmetic throughout; values are
  rounded only for display.
- **Ranking:** fewest Severe miles → fewest High miles → lowest distance-weighted
  average risk → shortest travel time. Safety safeguard (engineering decision,
  #10): routes without No Travel miles rank first; if every route has No Travel
  miles the UI shows "No safe route available".

## API endpoints

Full contract, validation rules and error codes: [docs/API.md](docs/API.md).

| Method and path | Purpose |
|---|---|
| `GET /api/health/` | `{"status": "ok"}`; Render health check. Does not call Mapbox or Open-Meteo |
| `POST /api/routes/` | Body: `origin`/`destination` (`{lat, lon}`), `departure_time` (ISO 8601 UTC), `load_lb`, `checkpoint_interval_miles` (10, 25, 50). Returns ranked routes with checkpoints, weather, risk and the recommendation |
| `POST /api/heatmap/` | Body: `departure_time`, `load_lb`, `corridor` (1–3 lines of `[lon, lat]`), `simplification_tolerance_deg`. Returns a 49-hour grid of wind/rain/snow values and levels. Cached 15 minutes (`X-Heatmap-Cache`) |

Errors always use `{"error": {"code", "message", ...}}`, e.g. 400
`invalid_request` (with `fields`), 400 `parse_error`, 503
`upstream_rate_limited`, 503 `service_not_configured`.

## Local setup

Prerequisites: Python 3.12+ (developed on 3.14), Node 22+ (developed on 24).

### Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # Linux/macOS: source .venv/bin/activate
python -m pip install -r requirements.txt
copy .env.example .env                 # then edit .env
python manage.py check
python manage.py runserver             # http://127.0.0.1:8000
```

`backend/.env` (never commit it):

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Required. Generate one: `python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"` |
| `DJANGO_DEBUG` | `True` for local development only. Defaults to `False` |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names |
| `CORS_ALLOWED_ORIGINS` | Only needed if the frontend is served from a different origin |
| `MAPBOX_TOKEN` | Server-side Mapbox token for the Directions API. Without it `/api/routes/` returns 503 `service_not_configured` |
| `DJANGO_SECURE_SSL_REDIRECT`, `DJANGO_SECURE_HSTS_SECONDS`, `DJANGO_SECURE_PROXY_SSL_HEADER` | Production only (used when `DEBUG` is off). Defaults: redirect on, HSTS 3600 s, proxy header off |
| `HEATMAP_CACHE_TTL_S`, `HEATMAP_CACHE_MAX_ENTRIES` | Optional heatmap cache tuning. Defaults 900 s and 32 entries |
| `OPEN_METEO_PROXY_URL`, `OPEN_METEO_PROXY_KEY` | Optional: send Open-Meteo requests through a Cloudflare Worker ([docs/CLOUDFLARE_WORKER.md](docs/CLOUDFLARE_WORKER.md)). Both empty (default): direct access |

Open-Meteo itself needs no key. Example `backend/.env` for local development
(placeholders only; see `backend/.env.example`):

```dotenv
DJANGO_SECRET_KEY=<generated-secret>
DJANGO_DEBUG=True
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
MAPBOX_TOKEN=<mapbox-token>
# Optional, both or neither:
OPEN_METEO_PROXY_URL=
OPEN_METEO_PROXY_KEY=
```

### Frontend

```powershell
cd frontend
npm ci
copy .env.example .env.local           # set VITE_MAPBOX_TOKEN=pk.... (public token only)
npm run dev                            # http://localhost:5173, proxies /api to Django
```

`VITE_MAPBOX_TOKEN` must be a **public `pk.*` token** (the app refuses `sk.*`).
Restrict it to your site's URLs in the Mapbox account. It is used for map tiles
and place search; place search is only enabled once the map has loaded (#32).
Without it, coordinates can still be typed as `lat, lon` and route results and
the heatmap panel still work, but no map is drawn.

**Development fixture:** in dev builds, "Load development fixture" (or
`?fixture=1`) loads synthetic routes and a synthetic heatmap generated by
running the real backend pipeline on made-up data
(`backend/scripts/generate_dev_fixture.py`). It is always shown under a
"DEVELOPMENT FIXTURE" banner and is excluded from production builds.

## Tests

```powershell
# Backend (no network: every external call is mocked)
cd backend; .\.venv\Scripts\python.exe manage.py test

# Frontend unit/component tests (mapbox-gl is faked: jsdom has no WebGL)
cd frontend; npm test; npm run lint; npm run build

# Live end-to-end test (real Mapbox + Open-Meteo, no fixtures; needs both tokens
# and both dev servers running). Prints no token values.
cd frontend; node scripts/e2e-live.mjs

# Browser smoke test (real headless Chrome, needs both dev servers running).
# Without a Mapbox token, /api/routes/ is answered with the synthetic fixture;
# /api/heatmap/ goes to the real backend and live Open-Meteo.
cd frontend; node scripts/e2e-smoke.mjs

# Cloudflare Worker (Node 20+, no dependencies, upstream fetch is faked)
node --test cloudflare-worker/worker.test.mjs
```

Current results: backend 256 tests OK (including 13 for the Worker proxy
integration), frontend 140 tests, Worker 16 tests; frontend and Worker lint
clean; production build succeeds.

## Deployment

General requirements for any host (the backend Render setup follows below):

1. **Frontend:** `npm ci && npm run build` → static files in `frontend/dist/`.
   Serve them from any static host or CDN. Set `VITE_MAPBOX_TOKEN` at build time.
2. **Backend:** run Django behind Gunicorn (`gunicorn==27.0.1`, in
   `requirements.txt`; Linux only) with `DJANGO_DEBUG` unset or `False`. The
   API is stateless and uses no database tables, migrations or static files.
3. **Same origin:** put both behind one HTTPS host and reverse-proxy `/api/*` to
   Django. Then CORS is not needed; otherwise list the frontend origin in
   `CORS_ALLOWED_ORIGINS`.
4. **HTTPS settings** (active when `DEBUG` is off): HTTPS redirect, HSTS (3600 s
   default), secure cookies. Behind a TLS-terminating proxy set
   `DJANGO_SECURE_PROXY_SSL_HEADER=True`. `python manage.py check --deploy`
   then reports only `SECURE_HSTS_INCLUDE_SUBDOMAINS` / `SECURE_HSTS_PRELOAD`,
   which depend on the final domain's policy.
5. **Quotas:** Open-Meteo's free API is non-commercial with rate limits
   (600/min, 5,000/hour, 10,000/day). Mapbox Directions and Geocoding are billed
   per request.
6. **Heatmap cache:** complete heatmap responses are cached for 15 minutes in
   each server process (at most 32 entries, about 0.2–0.6 MB each, so tens of
   MB at most; tune with `HEATMAP_CACHE_TTL_S` / `HEATMAP_CACHE_MAX_ENTRIES`).
   It is in memory: cleared on restart and **not shared between worker
   processes**, so with N workers the same corridor can be fetched up to N
   times. A shared cache (e.g. Redis via Django's cache framework) would be the
   next step for multi-worker deployments; it is not included. See
   [docs/API.md](docs/API.md#caching).

### Frontend on Render (Static Site)

The production frontend is a Render Static Site built from `frontend/`. It is
configured in the Render Dashboard (no Blueprint file in the repository). It needs:

| Setting | Value |
|---|---|
| Root directory | `frontend` |
| Build command | `npm ci && npm run build` |
| Publish directory | `dist` |
| Environment variable | `VITE_MAPBOX_TOKEN=<public pk. token>` (bundled into the browser code; never an `sk.` token) |
| Rewrite rule | `/api/*` → `https://weather-aware-truck-routing-api-7che.onrender.com/api/*` |

The rewrite keeps the browser on one origin, so `CORS_ALLOWED_ORIGINS` on the
backend can stay empty.

### Backend on Render (Free plan)

The repository includes two Render Blueprints for the Django API in
`backend/`; neither needs a database or paid add-on:

- [`render.frankfurt.yaml`](render.frankfurt.yaml) — the production service
  (`weather-aware-truck-routing-api-frankfurt`, region Frankfurt), created with
  **Blueprint Path: `render.frankfurt.yaml`**.
- [`render.yaml`](render.yaml) — the original Oregon service, kept as a fallback.

Both use the same settings:

| Setting | Value |
|---|---|
| Service | Python web service, plan `free`, `rootDir: backend` |
| Python | `PYTHON_VERSION=3.14.6` (the version the tests run on) |
| Build command | `pip install -r requirements.txt && python manage.py check --deploy` |
| Start command | `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 120` |
| Health check path | `/api/health/` |
| Auto-deploy | on every push to the linked branch (`autoDeployTrigger: commit`) |

Environment variables (set by the Blueprint unless noted):

| Variable | Value | Notes |
|---|---|---|
| `DJANGO_SECRET_KEY` | generated by Render (`generateValue: true`) | never committed |
| `DJANGO_DEBUG` | `False` | |
| `DJANGO_SECURE_SSL_REDIRECT` | `False` | Render's edge already redirects HTTP → HTTPS; avoids redirect loops |
| `DJANGO_SECURE_PROXY_SSL_HEADER` | `False` | Not enabled: Render does not document whether its proxy sets or overwrites `X-Forwarded-Proto`. See "HTTPS on Render" below |
| `MAPBOX_TOKEN` | **you enter it** in the Render Dashboard | server-side only; a public `pk.` token works, no `sk.` scope needed |
| `CORS_ALLOWED_ORIGINS` | **you enter it** only if the frontend calls the API cross-origin | exact origin(s), comma-separated; unset = no cross-origin access (not needed with the static-site rewrite). A `*` wildcard fails the build (`corsheaders.E013`) |
| `OPEN_METEO_PROXY_URL` | **you enter it** in the Dashboard (not in the Blueprint) | `https://<worker-name>.<subdomain>.workers.dev`, origin only. Set on the Frankfurt service |
| `OPEN_METEO_PROXY_KEY` | **you enter it** in the Dashboard (not in the Blueprint) | the Worker's `PROXY_KEY` secret; never committed or exposed to the frontend |
| `RENDER_EXTERNAL_HOSTNAME` | set automatically by Render | added to `ALLOWED_HOSTS`; also the health-check `Host` header |

HTTPS on Render: Render's edge redirects HTTP to HTTPS and terminates TLS,
then forwards requests to Django over plain HTTP. Because Render does not
document how it handles `X-Forwarded-Proto`, Django does not trust that header
(`DJANGO_SECURE_PROXY_SSL_HEADER=False`). As a result Django treats every
request as HTTP:

- Its own HTTPS redirect must stay off (`DJANGO_SECURE_SSL_REDIRECT=False`);
  turning it on without the proxy header would redirect forever. Users are
  still always on HTTPS because Render's edge redirects.
- Django does not send the HSTS header (it only does so on requests it
  considers secure), so browsers get no HSTS from the app. The first visit over
  plain HTTP still relies on Render's redirect.
- No other effect on this API: it uses no cookies, sessions or absolute URLs.

To enable the header later, verify Render's behaviour first: with
`DJANGO_SECURE_PROXY_SSL_HEADER=True`, request `/api/health/` over HTTPS and
check for a `Strict-Transport-Security` header (Render sets the header), then
repeat with `-H "X-Forwarded-Proto: http"` (the HSTS header must still be
present, showing Render overwrites client values). If either check fails,
keep it `False`.

Setup:

1. Render Dashboard → **New → Blueprint** → connect the GitHub repository and
   select the branch. Render reads `render.yaml`; for the Frankfurt service set
   **Blueprint Path** to `render.frankfurt.yaml`.
2. Enter `MAPBOX_TOKEN` when prompted. Leave `CORS_ALLOWED_ORIGINS` empty when
   the frontend reaches the API through the static-site rewrite (as in
   production); set it only for a cross-origin frontend.
3. Under **Environment**, add `OPEN_METEO_PROXY_URL` and `OPEN_METEO_PROXY_KEY`
   to use the Cloudflare Worker (see below).
4. Apply. After the build, `https://<service>.onrender.com/api/health/` should
   return `{"status": "ok"}`.

Redeploying: push to the linked branch and Render rebuilds automatically, or use
**Manual Deploy → Deploy latest commit**. Changing environment variables in the
Dashboard also triggers a redeploy. Only changes inside `backend/` (the
`rootDir`) trigger a build.

Free-plan limitations (from Render's documentation):

- The service **spins down after 15 minutes without traffic**; the next request
  waits about a minute while it starts.
- 512 MB RAM and 0.1 CPU; one instance only; 750 free instance hours per
  workspace per month (spun-down time does not count).
- The filesystem is temporary and the **heatmap cache is lost** on every
  restart, spin-down or redeploy (it is in memory anyway).
- Render may restart Free services at any time and may suspend a Free service
  that sends an unusually high volume of outbound traffic.
- Open-Meteo applies rate limits per IP address and notes that hosting platforms
  such as Render may hit them earlier because of shared outbound addresses;
  expect occasional `upstream_rate_limited` responses. Without the proxy both
  Render services (Oregon and Frankfurt) were rate-limited on every weather
  request; with the Cloudflare Worker proxy configured, Frankfurt's route and
  heatmap requests succeed (see Verification status).

### Cloudflare Worker (Open-Meteo proxy)

Open-Meteo limits its free API by IP and names Render among hosts that hit the
limit early; its terms suggest Cloudflare Workers, "as we apply limits per
Cloudflare user". The backend therefore sends its Open-Meteo requests to a
Worker on a free Cloudflare account. Details, deployment steps and tests:
[docs/CLOUDFLARE_WORKER.md](docs/CLOUDFLARE_WORKER.md).

- Configuration: Worker code `cloudflare-worker/worker.js` (pasted into the
  Cloudflare dashboard or deployed with Wrangler), one Worker secret
  `PROXY_KEY`, and on Render `OPEN_METEO_PROXY_URL` + `OPEN_METEO_PROXY_KEY`.
  Both Render variables empty: direct Open-Meteo access. Only one set, or a
  non-`https` URL: 503 `service_not_configured` (no silent fallback).
- Authentication: shared secret in the `X-Proxy-Key` header (never in the
  URL), compared in constant time; missing or wrong key → 401. Without a
  configured `PROXY_KEY` the Worker refuses every request (500).
- Allowlist: only `GET /v1/forecast` and the 7 query parameters the backend
  sends, with format and range checks (latitude -90..90, longitude
  -180..180, up to 50 locations, only the 4 hourly variables). The upstream
  URL is fixed, so it is not an open proxy; the key is never forwarded.
- Behaviour: Open-Meteo's status, body, `Content-Type` and `Retry-After` pass
  through unchanged (a 429 is still reported as `upstream_rate_limited`);
  9 s upstream timeout → 504; network failure → 502; no caching, no CORS.

## Security notes

- Secrets only come from environment files that are git-ignored; the server
  refuses to start without `DJANGO_SECRET_KEY`.
- The backend Mapbox token never reaches the browser (Vite only bundles
  `VITE_*`), and is never included in error messages or logs (request URLs are
  never put into exceptions).
- API errors use a fixed `{"error": {"code", "message"}}` format; upstream
  authentication details are replaced by generic messages.
- No authentication, sessions or database are used; the Django admin is not routed.
- Request bodies are validated strictly (JSON numbers only, ranges, sizes).
- HTTPS on Render: TLS is terminated by Render's load balancer, which also
  redirects HTTP to HTTPS and forwards requests to Django over plain HTTP.
  Django does **not** currently trust the forwarded scheme header
  (`X-Forwarded-Proto`; `DJANGO_SECURE_PROXY_SSL_HEADER=False`), because Render
  does not document whether it sets or overwrites it. Django therefore sees
  every request as HTTP: its own HTTPS redirect is off
  (`DJANGO_SECURE_SSL_REDIRECT=False`, to avoid a redirect loop), and although
  `SECURE_HSTS_SECONDS` is 3600, Django sends the `Strict-Transport-Security`
  header only on requests it considers secure, so **no HSTS header is sent** on
  Render. Encryption in transit is provided by Render's edge. See "HTTPS on
  Render" above for how to verify and enable the header.
- CORS allows only the exact origins in `CORS_ALLOWED_ORIGINS` (none by default
  in production); a `*` wildcard fails `check --deploy` and therefore the build.
- The Open-Meteo proxy key lives only in the Worker secret, the Render
  Dashboard and the git-ignored `backend/.env`; it is sent only in a request
  header, never logged, and hidden on Django debug pages (setting name
  contains `KEY`).

## Verification status

| Area | Status |
|---|---|
| Risk engine, ranking, safeguard, distance accounting | Tested (unit tests, boundary tests, mutation checks) |
| Mapbox Directions client | Mocked tests **and** live: Chicago → Indianapolis returned 2 routes (shown as 2, not padded); one live 10 s timeout observed and reported as `upstream_unavailable` |
| Open-Meteo client | Mocked tests **and** live requests: units, multi-location matching, rain + showers, heatmap |
| `/api/routes/` | Mocked tests and live end-to-end (Mapbox Directions + Open-Meteo); 503 without a token also verified |
| `/api/heatmap/` | Mocked tests and live end-to-end request through the server (gzip verified) |
| Frontend logic and components | Unit/component tests with a fake mapbox-gl |
| Full UI workflow in a real browser | `scripts/e2e-live.mjs` (live, no fixtures): place search, live routes, real map rendering, selection from cards and map lines, real checkpoint and heat-cell popups, heatmap variable/slider, phone layout, console — 23/23 checks passed. `scripts/e2e-smoke.mjs` covers injected failure paths with the synthetic fixture |
| Real Mapbox map (route lines, markers, popups, heatmap layer, place search) | Verified live in headless Chrome (software WebGL) with a public token, and in the production frontend by the project owner (see below) |
| Render deployment | Oregon (`render.yaml`) and Frankfurt (`render.frankfurt.yaml`) deployed and serving through Gunicorn; health 200 on both. Without the proxy, both returned 503 `upstream_rate_limited` for every weather request |
| Cloudflare Worker (deployed) | No key → 401; correct key → 200 with real Open-Meteo data; out-of-range latitude/longitude → 400; ±90/±180 accepted. Django's client through the Worker returned values identical to direct access |
| Production API, Frankfurt + Worker (2026-11-27) | `POST /api/routes/` Chicago → Indianapolis: 200, 2 Mapbox alternatives, 9 checkpoints each with live weather and risk, recommendation returned. `POST /api/heatmap/` (4-point corridor): 200, 118 cells × 49 h, no missing values. Validation errors: 400 `invalid_request` / `parse_error`. Worker requests confirmed in the Cloudflare logs |
| Production frontend | Checked manually in a browser by the project owner: route generation and alternatives, map, route selection and recommendation, checkpoint weather and risk, wind/rain/snow heatmap layers, time slider. The automated browser tests have not been run against the production URL |

## Known limitations

- Tokens: a single public (`pk.`) token works for both the browser and the
  server (Directions and Geocoding accept public tokens). For production, use
  a URL-restricted public token in the browser and a separate unrestricted
  token on the server (server requests carry no browser URL, so URL
  restrictions would block them). No secret (`sk.`) scope is required.

- Mapbox has no truck profile; routes are standard driving routes and may
  return fewer than three alternatives (never padded).
- Mapbox `depart_at` is not sent, so ETAs use Mapbox's default traffic model.
- Open-Meteo rate limits (free tier, non-commercial use: 600/min,
  5,000/hour, 10,000/day; in production applied per Cloudflare account through
  the Worker): during testing a second large heatmap within about a minute was
  rejected with HTTP 429 (surfaced as `upstream_rate_limited`; route results
  unaffected). How Open-Meteo counts multi-location requests is not
  documented; the observed behaviour suggests each location counts toward the
  limit, so an uncached heatmap can cost up to ~400 calls. Repeat views of the
  same trip are served from the 15-minute heatmap cache; new corridors and
  route evaluations still call Open-Meteo.
- The heatmap cache is per process (see Deployment) and can serve data up to
  15 minutes older than Open-Meteo's latest model run.
- Heatmap forecast requests run sequentially (~3–4 s for ~300 cells observed).
- Route simplification for very long geometries runs on the main thread
  (~0.9 s for 50,000 points).
- Routes crossing the antimeridian are not supported by the heatmap grid.
- Production runs on free tiers: Render Free (spin-down and other limits under
  "Backend on Render") and Cloudflare Workers Free (100,000 requests/day; the
  public `workers.dev` URL refuses requests without the key, but they still
  count toward that limit).
- The Oregon fallback service has no Worker proxy configured and is expected
  to stay rate-limited by Open-Meteo.
