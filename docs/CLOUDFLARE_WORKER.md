# Open-Meteo via a Cloudflare Worker

## Why

Open-Meteo's free API limits requests by IP address. Render's outbound IPs are
shared with many other services, so production requests get HTTP 429 even at
very low volume (seen on both the Oregon and Frankfurt services, while the same
request from a home connection succeeds). Open-Meteo's terms
(<https://open-meteo.com/en/terms>) say:

> If you are using providers like Vercel, Netlify, Render, or Google Sheets you
> might be rate-limited earlier then expected. Consider using Cloudflare
> Workers, as we apply limits per Cloudflare user.

So the backend can send its Open-Meteo requests through a small Worker on your
own free Cloudflare account. The free Open-Meteo limits (600 calls/minute,
5,000/hour, 10,000/day, non-commercial use only) then apply to your Cloudflare
account instead of Render's shared IPs.

```
Django (Render) --GET /v1/forecast?<same params>--> Cloudflare Worker --> api.open-meteo.com
                   X-Proxy-Key: <shared secret>       (allowlisted, fixed upstream)
```

Nothing else changes: same parameters, same Open-Meteo response, same
calculations, same API responses, same heatmap cache. With the two
environment variables unset, Django calls Open-Meteo directly, as before.

## What the Worker allows (`cloudflare-worker/worker.js`)

- Requests must send the shared secret in `X-Proxy-Key`; otherwise 401. If the
  Worker has no `PROXY_KEY` secret, every request gets 500 (fails closed).
- Only `GET /v1/forecast` (else 405/404).
- Only the 7 query parameters the backend sends: `latitude` (-90..90) and
  `longitude` (-180..180), up to 50 numbers each with the same count, `hourly` (only `wind_speed_10m`, `rain`,
  `showers`, `snowfall`), `timezone=GMT`, `timeformat=unixtime`, `start_hour`,
  `end_hour`. Anything else: 400.
- The upstream URL is fixed (`https://api.open-meteo.com/v1/forecast`), so it
  cannot be used as an open proxy. The key is never forwarded to Open-Meteo.
- Open-Meteo's status code, body, `Content-Type` and `Retry-After` are passed
  through, so a 429 still becomes `503 upstream_rate_limited` in our API.
- Open-Meteo not answering within 9 s: 504 (the backend's own timeout is 10 s).
  Network failure: 502. Worker errors read `{"error": true, "reason": "proxy: ..."}`.
- No caching and no CORS headers (only the backend calls it).

Tests (no network, no dependencies, Node 20+): `node --test cloudflare-worker/worker.test.mjs`

## Cost

Cloudflare Workers Free plan: 100,000 requests/day, no card required. One
Worker request is one Open-Meteo batch (up to 50 locations); CPU use is about
1 ms of the 10 ms limit (waiting for Open-Meteo does not count). Open-Meteo's
free tier has no key and no cost. Nothing in this setup needs a paid plan.

## 1. Create the shared secret (on your machine)

```bash
node -e "console.log(require('crypto').randomBytes(32).toString('base64url'))"
```

Keep the output in your password manager. It goes into exactly two places:
the Worker secret `PROXY_KEY` and the Render variable `OPEN_METEO_PROXY_KEY`
(plus `backend/.env` for a local test). Never commit it, paste it in chat or
put it in a frontend (`VITE_*`) variable.

## 2. Deploy the Worker (Cloudflare dashboard, no install)

1. Sign in or sign up (free) at <https://dash.cloudflare.com>.
2. **Compute (Workers) → Workers & Pages → Create → Create Worker** (start from
   "Hello World"). Name it `open-meteo-proxy` and click **Deploy**.
3. **Edit code**: replace everything with the contents of
   `cloudflare-worker/worker.js` and click **Deploy**.
4. **Settings → Variables and Secrets → Add**: type **Secret**, name
   `PROXY_KEY`, value = the secret from step 1. **Deploy**.
5. Note the URL: `https://open-meteo-proxy.<your-subdomain>.workers.dev`.

Alternative with the CLI (downloads Wrangler temporarily; not a project dependency):

```bash
cd cloudflare-worker
npx wrangler login
npx wrangler deploy
npx wrangler secret put PROXY_KEY   # paste the secret at the prompt
```

## 3. Check the Worker on its own

```bash
W=https://open-meteo-proxy.<your-subdomain>.workers.dev
Q='latitude=41.88190&longitude=-87.63240&hourly=wind_speed_10m,rain,showers,snowfall&timezone=GMT&timeformat=unixtime&start_hour=2026-12-01T12:00&end_hour=2026-12-01T13:00'
# Use a start_hour within the next 16 days.

curl -s -o /dev/null -w '%{http_code}\n' "$W/v1/forecast?$Q"                       # expect 401
read -rs KEY                                                                        # paste secret, not echoed
curl -s -w '\n%{http_code}\n' -H "X-Proxy-Key: $KEY" "$W/v1/forecast?$Q" | tail -c 300  # expect JSON + 200
unset KEY
```

A 200 with hourly data means Open-Meteo accepted the request from Cloudflare.
A 429 means the proxy works but the request was still rate-limited (see
Limitations).

## 4. Test Django locally through the Worker (optional)

Add both values to `backend/.env` (git-ignored), restart `runserver`, and plan
a route in the app. Remove them to go back to direct access.

## 5. Render configuration

On each Render service that should use the Worker (Oregon and/or Frankfurt):
**Environment → Add Environment Variable**:

| Key | Value |
|---|---|
| `OPEN_METEO_PROXY_URL` | `https://open-meteo-proxy.<your-subdomain>.workers.dev` (origin only, no path) |
| `OPEN_METEO_PROXY_KEY` | the secret from step 1 |

Saving redeploys the service. `render.yaml` and `render.frankfurt.yaml` are
unchanged; the variables are set in the dashboard only. Confirm after the
next Blueprint sync that both variables are still present.

Rules enforced by the backend:
- Both empty: direct Open-Meteo access (current behaviour).
- Only one set, or a URL that is not `https://`: Open-Meteo requests fail with
  `503 service_not_configured` (no silent fallback, no key sent in clear).
- A wrong key: `502 upstream_auth_failed`; the server log shows
  `proxy: invalid or missing key`.

Rollback: delete both variables on Render.

## Limitations

- Open-Meteo still rate-limits, now per Cloudflare account: 600/min, 5,000/hour,
  10,000/day. Each location appears to count as one call (two uncached
  311-cell heatmaps within a minute were rate-limited locally), so an uncached
  heatmap costs up to ~400 calls and a route plan ~10–30. The 15-minute
  heatmap cache reduces repeats.
- How Open-Meteo identifies the Cloudflare account is not documented in
  detail. Verified in practice (2026-11-27): while Render's own IPs were
  rate-limited, the Frankfurt service's authenticated requests through the
  deployed Worker returned HTTP 200 with real forecast data (confirmed in the
  Cloudflare logs), for both `/api/routes/` and `/api/heatmap/`. This can
  change if Open-Meteo changes how it applies limits.
- Free API: non-commercial use only (no subscriptions or advertising), no
  uptime guarantee.
- Worker Free plan: 100,000 requests/day; beyond that Cloudflare answers with
  an error page until the daily reset (shown by our API as
  `upstream_rate_limited` or `upstream_unavailable`, depending on its status code).
- The `workers.dev` URL is public; without the key every request is refused,
  but it still counts toward the Worker's daily request limit.
