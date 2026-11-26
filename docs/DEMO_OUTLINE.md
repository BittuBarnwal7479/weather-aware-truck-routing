# Walkthrough outline (5–10 minutes)

Say clearly on screen which data is live and which is the synthetic fixture.
Record the live parts only with real tokens configured
(`backend/.env` `MAPBOX_TOKEN`, `frontend/.env.local` `VITE_MAPBOX_TOKEN=pk.…`).

| Time | Section | What to show | Say |
|---|---|---|---|
| 0:00–0:45 | Problem and stack | README "How it works" diagram | Up to 3 Mapbox routes, Open-Meteo hourly forecasts at each checkpoint's ETA, official risk rules, recommendation, 0–48 h corridor heatmap. Django + DRF, React + Vite + Tailwind, Mapbox GL |
| 0:45–1:45 | Assessment rules | `backend/routing/risk/official_rules.py` (threshold tables), docs/ASSUMPTIONS.md table | Official rules are isolated in one module; every ambiguity and decision (#1–#45) is written down with its approval; the No Travel safeguard is an engineering decision, not an assessment rule |
| 1:45–3:30 | Live trip | Search origin/destination (place search appears once the map loads), departure, load (e.g. 35,000 lb), interval | Coordinates can also be typed. Submit; point out loading state |
| | Results | Route lines coloured by risk, blue halo on the recommended route, comparison cards | Severe / High / No Travel miles, distance-weighted average risk, distance, travel time. Read the recommendation sentence: which criterion decided it, compared at full precision |
| 3:30–4:30 | Route selection and checkpoints | Click another route (card or line); click checkpoint markers | Popup: ETA, forecast hour (ETA rounded up), wind/rain/snow in assessment units, risk level. Checkpoint table is the text version |
| 4:30–6:00 | Heatmap | Toggle Wind → Rain → Snow; drag the slider 0 → 48 h; click a cell | One request per trip; slider makes no API calls. Each cell is Open-Meteo's model forecast for the cell centre, not an observation; no smoothing; grey = no forecast. Heatmap shows one common hour, checkpoints show each arrival hour |
| 6:00–7:00 | Failure handling | Show a heatmap failure (e.g. rate limit) leaving routes intact; typed coordinates when search is unavailable; "No safe route available" if it occurs | Errors are contained and never expose credentials |
| 7:00–8:30 | Quality | Run `manage.py test`, `npm test`; show `node scripts/e2e-live.mjs` output (live, 23 checks) and `e2e-smoke.mjs` (failure paths) | Mocked external APIs, boundary and mutation-checked tests, Decimal precision, gzip, strict validation |
| 8:30–9:30 | Limits and next steps | README "Known limitations" | No truck profile in Mapbox; Open-Meteo rate limits (observed 429 on repeated large heatmaps; repeat views now served by the 15-minute heatmap cache, which is per process); next: shared cache for multiple workers, parallel forecast fetches, Web Worker for simplification |

If live tokens are not available at recording time, use the development
fixture (`?fixture=1`) and keep its "DEVELOPMENT FIXTURE" banner visible;
do not present it as live results.
