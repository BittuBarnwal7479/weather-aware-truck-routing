# Assumptions and Engineering Decisions

This file records how ambiguous or unspecified parts of the Spotter AI
assessment rules are interpreted, and every engineering decision.
Items marked **ENGINEERING DECISION** are not official assessment requirements.

Approval status:
- #1–#9, #9a, #11, #12: approved individually by the project owner; #10 approved
  with the owner's modification (safety safeguard).
- Rows marked **Approved** below: approved individually.
- #14–#16 and #20–#23: proposed during Milestones 1–2 and accepted as part of
  those milestones' approval, not individually.
- #43: implements an explicit owner requirement (forecast-location wording).

## Official rules (verbatim source)

Wind (mph): Low < 25 · Moderate 25–34 · High 35–44 · Severe 45–54 · No Travel >= 55
Rain (in/hr): Low < 0.10 · Moderate 0.10–0.25 · High 0.25–0.50 · Severe 0.50–1.00 · No Travel > 1.00
Snow (in/hr): Low < 0.5 · Moderate 0.5–1.0 · High 1.0–2.0 · Severe 2.0–3.0 · No Travel > 3.0

Truck load adjustments:
- Wind >= 55 mph: No Travel for every load.
- Wind 45–54 mph AND load > 30,000 lb: No Travel.
- Wind 35–44 mph AND load > 40,000 lb: Severe.

Route ranking: (1) fewest Severe miles, (2) fewest High miles,
(3) lowest average risk, (4) shortest travel time.

## Interpretations

| # | Ambiguity | Decision |
|---|-----------|----------|
| 1 | Wind bands are integer ranges; forecast wind is fractional (e.g. 34.6) | Half-open bands: Moderate [25, 35), High [35, 45), Severe [45, 55), No Travel [55, ∞) |
| 2 | Rain boundaries 0.25 and 0.50 appear in two bands | Lower bound inclusive: 0.25 → High, 0.50 → Severe |
| 3 | Rain 1.00 is in Severe; No Travel is "above 1.00" | 1.00 → Severe; > 1.00 → No Travel |
| 4 | Snow boundaries 1.0, 2.0 overlap; 3.0 in Severe | 1.0 → High, 2.0 → Severe, 3.0 → Severe, > 3.0 → No Travel |
| 5 | Wind No Travel uses ">=", rain/snow use "above" | Kept exactly as written (wind inclusive, rain/snow exclusive) |
| 6 | Load exactly 30,000 / 40,000 lb | Rules say ">" — exactly 30,000 / 40,000 lb gets no adjustment |
| 7 | Load adjustments mention only wind | Load adjusts the wind level only; rain and snow are unaffected |
| 8 | How wind/rain/snow combine into one checkpoint level | Checkpoint level = the worst of the three |
| 9 | Numeric values for "average risk" | Low = 0, Moderate = 1, High = 2, Severe = 3, No Travel = 4 |
| 9a | How "average risk" is averaged | Distance-weighted. See "Average risk" below |
| 10 | No Travel is not part of the ranking | See "Safety safeguard" below |
| 11 | How route miles are assigned to checkpoints | See "Distance accounting" below |
| 12 | Sustained wind or gusts | Sustained wind (Open-Meteo `wind_speed_10m`) |
| 13 | Do No Travel miles count as Severe miles? | No. Severe, High and No Travel miles are separate totals; a No Travel segment never adds to Severe miles. **Approved** |
| 14 | Order of routes that tie on every ranking key | Input order is kept (stable sort) |
| 15 | Zero-distance route | Rejected as invalid input (`InvalidRouteError`); average risk would divide by zero |
| 16 | Invalid inputs (negative, NaN, infinite, non-numeric weather or load) | Rejected with `ValueError`, never silently classified |
| 17 | Floating-point precision in ranking | See "Numeric precision" below. **Approved** |
| 18 | Which hourly forecast applies to an ETA | Ceiling to the next full UTC hour; an ETA exactly on the hour uses that hour (10:20 → 11:00; 11:00 → 11:00). See "Forecast valid times" below. **Approved** |
| 19 | What counts as "Rain (in/hr)" | Open-Meteo `rain` (large-scale) + `showers` (convective), summed in mm and converted once to in/hr before the thresholds. Each counted once; `precipitation` is not used because it also includes snow. **Approved** |
| 20 | Fewer than 3 routes from Mapbox | Mapbox returns "up to two alternatives". Whatever it returns (1-3) is evaluated; routes are never invented or padded |
| 21 | Mapbox per-segment annotations vs route totals | Checkpoint positions and ETAs are interpolated from the per-segment `distance`/`duration` annotations, scaled so they sum exactly to the route's `distance`/`duration`. Route totals are used for miles and travel time |
| 22 | Forecast missing (hour outside the 16-day range, absent hour, or null value) | The trip fails with `ForecastUnavailableError`. Current or nearby weather is never substituted |
| 24 | Past departure times | Rejected if more than 5 minutes before the server's current time. The grace period lets a form submitted with "now" pass despite clock drift or network delay. ENGINEERING DECISION. **Approved** |
| 25 | Same origin and destination | Rejected (400) if the coordinates are equal at 5 decimal places (~1 m). If Mapbox still returns a zero-distance route, the risk engine rejects it (422, #15). **Approved** |
| 26 | Load weight limits | Must be a JSON number >= 0. Zero (empty truck) is valid. No upper limit: the assessment gives none. **Approved** |
| 27 | Request field types | JSON numbers only (no numeric strings, no booleans); interval must be the integer 10, 25 or 50; departure must be ISO 8601 with a UTC offset (naive times are ambiguous). **Approved** |
| 28 | Displayed precision | Rounded only in the API response (half-up): miles 2 dp, average risk 3 dp, wind 1 dp, rain/snow 3 dp, coordinates 5 dp, travel time whole seconds. Ranking is already decided at full precision. **Approved** |
| 23 | Routing profile and truck parameters | `mapbox/driving`, no `depart_at`, no `max_weight`/`max_height`. Mapbox has no truck profile; `max_weight` is gross vehicle weight in tonnes, which the assessment's cargo load is not, so it is not sent |

## Frontend decisions (Milestone 4) — approved

| # | Question | Decision |
|---|---|---|
| 29 | How the UI explains a recommendation at full precision | API adds `summary.full_precision` (unrounded values as plain decimal strings; additive contract change, see docs/API.md). The UI compares these exactly (BigInt) and never re-ranks. **Approved** |
| 30 | Coloring the route line by risk | The line between checkpoint k-1 and k takes checkpoint k's level, matching distance accounting (#11). Split points are found on the API geometry; no new distances are computed. **Approved** |
| 31 | Which checkpoint markers are shown | Markers (with ETA/weather popups) for the selected route only; other routes show risk-colored lines. Default selection is the recommended route (rank 1 if none). **Approved** |
| 32 | Location input | "lat, lon" can always be typed. Mapbox Geocoding v6 place search (temporary results, not stored, no country restriction) is enabled **only while the Mapbox map has successfully loaded** — not merely when a token exists. Map failures that keep search off: WebGL unavailable, token rejected (401/403), style error before first load, load timeout (20 s), map code failing to download. Tile errors after load do not disable the map. **Approved with this condition** |
| 33 | Departure time zone | Entered in the browser's local time, sent as UTC ISO 8601. Times are displayed in the viewer's local zone with its name. Defaults: next quarter hour, 25-mile interval. **Approved** |
| 34 | Development fixture | Synthetic data generated by running the real backend pipeline on made-up routes/weather (`backend/scripts/generate_dev_fixture.py`). Loaded only in dev builds (button or `?fixture=1`), always under a "DEVELOPMENT FIXTURE" banner; excluded from production builds. **Approved** |

## Weather heatmap decisions (Milestone 5) — approved

| # | Question | Decision |
|---|---|---|
| 35 | Timeline | 49 hourly steps, offsets 0..48 h. Hour 0 = departure rounded **up** to the next UTC hour (same rule as #18). Absolute times shown in the viewer's local zone. **Approved** |
| 36 | Spatial sampling | Discrete square lat/lon cells; no spatial smoothing; Mapbox's density `heatmap` layer is not used. Cell size: first of 0.1°, 0.25°, 0.5° that covers the full corridor (every cell within the simplification tolerance of any route, plus a one-cell border) in ≤ 400 cells. If even 0.5° needs more, the request fails with `corridor_too_large` — cells are never silently dropped. Border cells beyond the poles (which do not exist) are removed and longitudes wrap; routes crossing the antimeridian are not supported. **Approved with conditions** |
| 37 | Missing values | No temporal interpolation. Missing values stay null **per variable** (missing rain never hides wind). Rain is null if either `rain` or `showers` is null (no partial sums). Hours past the 16-day range are never requested and are null. **Approved** |
| 38 | Colours and legend | Official risk-level colours via the existing classifiers; wind is load-adjusted (`classify_wind_for_load`). The legend is generated from the same threshold tables the classifiers read (`official_rules.WIND/RAIN/SNOW_THRESHOLDS_*`); tests check every legend edge against the classifier functions. **Approved** |
| 39 | Endpoint | Separate `POST /api/heatmap/`, one request per route result, cached in the browser. Slider/variable changes never call the API. A heatmap failure never affects route results. **Approved** |
| 40 | Corridor geometry | Client simplifies each route with Ramer–Douglas–Peucker (geometry-preserving), using the smallest tolerance from 0, 0.0001, 0.0002, 0.0005, 0.001, 0.002, 0.005, 0.01, 0.02, 0.05° that gives ≤ 500 points. The tolerance is sent; the backend widens the corridor by it, so the original route's cells are always covered. Backend validates ≤ 3 routes, 2..500 points each, coordinate ranges/types, tolerance ≤ 0.05°, body ≤ 128 KB. **Approved with conditions** |
| 41 | Compression | Django `GZipMiddleware` (verified on a real HTTP response). **Approved** |
| 42 | Common hour vs arrival hours | Explained in the UI and API `notes`: the heatmap shows all cells at one selected hour; checkpoints show each checkpoint's own arrival hour. Checkpoint markers are never dimmed. **Approved** |
| 43 | Forecast location | Each cell's value is Open-Meteo's forecast for the cell-centre coordinate, which Open-Meteo derives from a model grid point it selects. The reported grid point is returned as `forecast_lat/lon` and shown in the popup; values are labelled as model forecasts, not observations. |
| 44 | Multi-location ordering | The docs do not guarantee response order ("the JSON output changes to a list of structures"). Live JSON responses carry `location_id` (request index; omitted for index 0), documented only for CSV/XLSX. Each batch is matched or rejected: (1) if any entry has `location_id`, every id must equal its position; (2) otherwise each returned grid coordinate must be strictly nearer its own requested point than any other in the batch (catches swapped neighbouring cells); entries with neither ids nor coordinates are rejected. Plus a 1° sanity check. Rejection may be over-strict for a coarse model grid without ids; values are never mis-assigned. **Approved (review fix)** |

| # | Question | Decision |
|---|---|---|
| 45 | Heatmap response cache | Requested by the owner. 15-minute, process-local, bounded (32 entries, LRU) cache of complete successful `/api/heatmap/` responses, stored as rendered JSON. Key = SHA-256 of start hour, normalized load, corridor coordinates, tolerance and forecast horizon. Errors and responses with in-range missing values are never cached. Concurrent identical requests share one computation and its outcome, including its error (so an upstream failure is not multiplied); the in-flight slot is released on every path. Keys include the UTC forecast horizon, so no entry is served after the horizon changes at UTC midnight. The load is normalized before building (`35000.0` → `35000`), so the legend's load sentence is identical for equivalent requests. No new dependencies. |

Note on #38: to make the classifiers and the legend share one source, the
thresholds in `official_rules.py` were moved from inline comparisons into
tables that the unchanged classifier functions read. Behaviour is identical:
the existing boundary tests pass unmodified and a mutation check (flipping
table inclusivity / values) fails them.

## Numeric precision (item 17)

- Distances, segment lengths, weather values, Severe/High/No Travel miles and
  average risk are `decimal.Decimal`. Floats are converted through their
  shortest repr (`Decimal(str(x))`), so `0.1` becomes exactly `Decimal('0.1')`.
- Thresholds are exact Decimals (`Decimal('0.10')`, not the float `0.10`).
- No comparison tolerance is used, and nothing is rounded before ranking.
  Division uses Python's default 28 significant digits.
- Values are rounded only for presentation (API response / UI, Milestone 3+).
- Route geometry (latitude/longitude) stays float; it is used for map display
  and forecast lookup, never for ranking.

## Forecast valid times (items 18 and 19)

For the selected forecast hour H:

- **Wind** (`wind_speed_10m`) is the instantaneous value at H.
- **Rain and showers** are accumulated over the preceding hour (H-1h, H].
  Ceiling the ETA to H guarantees that this window contains the ETA.
- **Snowfall** is also accumulated over (H-1h, H].
- `rain_in_hr = (rain_mm + showers_mm) / 25.4`; `snow_in_hr = snowfall_cm / 2.54`.
  Snowfall is never added to rain, and a `precipitation` total is never used.

## External APIs (Milestone 2)

- **Mapbox Directions** (`https://docs.mapbox.com/api/navigation/directions/`):
  `alternatives=true`, `geometries=geojson`, `overview=full`,
  `annotations=distance,duration`. Token from `MAPBOX_TOKEN` in `backend/.env`.
- **Open-Meteo** (`https://open-meteo.com/en/docs`): hourly `wind_speed_10m`,
  `rain`, `showers`, `snowfall` in default units (km/h, mm, cm), converted with
  exact constants (1 mi = 1.609344 km, 1 in = 25.4 mm = 2.54 cm). The response's
  `hourly_units` must match, otherwise the response is rejected. The docs do
  not say whether `precipitation_unit=inch` also changes snowfall, so metric is
  requested on purpose. Locations are batched (50 per request, no documented
  maximum).

## Where each rule lives in code

| Module (`backend/routing/risk/`) | Contents |
|---|---|
| `official_rules.py` | **Official rules only**: thresholds, load adjustments, sampling intervals, the 4-key ranking order |
| `levels.py` | Level order (official) and scores (#9) |
| `checkpoints.py` | Worst-of combination (#8), checkpoint placement and distance accounting (#11), zero-distance check (#15) |
| `route_summary.py` | Miles per level (#13), distance-weighted average (#9a) |
| `ranking.py` | Official ranking plus the No Travel safeguard (ENGINEERING DECISION, #10) and stable ties (#14) |
| `numbers.py` | Decimal conversion (#17) |

| Module (`backend/routing/services/`) | Contents |
|---|---|
| `mapbox.py` | Directions client and response validation (#20, #23) |
| `open_meteo.py` | Forecast client, unit conversion, forecast-hour choice (#18, #19, #22) |
| `geo.py` | Coordinates, meters to miles, checkpoint location and elapsed time (#21) |
| `evaluation.py` | Wires routes, ETAs and forecasts into the risk engine; no risk logic of its own |
| `http.py`, `errors.py` | Timeouts, HTTP status handling, error types (token never in messages) |

Tests in `backend/routing/tests/` cite the same item numbers.

## Average risk (item 9a)

```
average_risk = sum(segment_risk_score * segment_distance_miles) / total_route_distance_miles
```

- Each segment uses the risk score of its checkpoint (see "Distance accounting").
- The origin checkpoint covers 0 miles, so it does not affect the average.
- This is not a simple mean of checkpoint scores. A short final segment
  counts in proportion to its length.
- Required tests: unequal segment lengths; a case where the weighted
  result differs from the simple checkpoint mean.

## Safety safeguard (item 10) — ENGINEERING DECISION

Not an official assessment requirement. Added as a safety measure.

- The four official ranking criteria are applied unchanged, in order.
- No Travel miles are computed and displayed separately for every route.
- A route with any No Travel miles is never labelled safe.
- If at least one route has zero No Travel miles, routes with zero No Travel
  miles are ranked ahead of routes with No Travel miles. Within each group the
  four official criteria apply.
- If every route has No Travel miles, the UI shows "No safe route available".

## Distance accounting (item 11)

- Checkpoints are placed at the origin (mile 0), every N miles (N = 10, 25 or
  50), and at the destination. If the destination falls exactly on an N-mile
  mark, it is not duplicated.
- Segment k covers the interval (checkpoint k-1, checkpoint k]. Its miles take
  checkpoint k's risk level.
- The origin checkpoint covers 0 miles. The final segment may be shorter than N.
- Every route mile belongs to exactly one segment: the sum of segment miles
  equals the route distance. Tests must assert this.
