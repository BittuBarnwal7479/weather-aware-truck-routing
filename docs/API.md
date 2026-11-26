# API

## `POST /api/routes/`

Evaluates the routes Mapbox returns (1 to 3; never padded) and ranks them.
Decisions referenced as `#N` are in [ASSUMPTIONS.md](ASSUMPTIONS.md).

### Request (`Content-Type: application/json`)

```json
{
  "origin": {"lat": 41.8781, "lon": -87.6298},
  "destination": {"lat": 39.1031, "lon": -84.5120},
  "departure_time": "2026-12-01T14:00:00Z",
  "load_lb": 35000,
  "checkpoint_interval_miles": 25
}
```

| Field | Rules |
|---|---|
| `origin`, `destination` | `lat` -90..90, `lon` -180..180, JSON numbers. Must differ at 5 decimal places (#25) |
| `departure_time` | ISO 8601 with UTC offset. Not more than 5 min in the past (#24); not beyond the 16-day forecast range |
| `load_lb` | JSON number >= 0 (#26) |
| `checkpoint_interval_miles` | Integer 10, 25 or 50 |

### Response 200

```json
{
  "departure_time": "2026-12-01T14:00:00Z",
  "load_lb": 35000.0,
  "checkpoint_interval_miles": 25,
  "recommended_route_id": "route-2",
  "no_safe_route_available": false,
  "message": null,
  "routes_returned": 3,
  "routes": [
    {
      "route_id": "route-2",
      "rank": 1,
      "recommended": true,
      "has_no_travel": false,
      "summary": {
        "distance_miles": 295.12,
        "travel_time_seconds": 17040,
        "arrival_time": "2026-12-01T18:44:00Z",
        "severe_miles": 0.0,
        "high_miles": 25.0,
        "no_travel_miles": 0.0,
        "average_risk": 0.254,
        "full_precision": {
          "distance_miles": "295.1187342519685039370078740",
          "travel_time_seconds": "17040.4",
          "severe_miles": "0",
          "high_miles": "25",
          "no_travel_miles": "0",
          "average_risk": "0.2540245841280837706340126591"
        }
      },
      "geometry": {"type": "LineString", "coordinates": [[-87.6298, 41.8781], "..."]},
      "checkpoints": [
        {
          "mile": 25.0, "lat": 41.61, "lon": -87.32,
          "eta": "2026-12-01T14:31:12Z", "forecast_hour": "2026-12-01T15:00:00Z",
          "weather": {"wind_mph": 12.4, "rain_in_hr": 0.012, "snow_in_hr": 0.0},
          "risk_level": "low", "risk_label": "Low", "risk_score": 0
        }
      ]
    }
  ]
}
```

- `routes` is in ranking order. `recommended` is true for at most one route.
- If every route has No Travel miles: `recommended_route_id` is `null`,
  `no_safe_route_available` is `true`, `message` is `"No safe route available"` (#10).
- Numbers are rounded for display only (#28).
- `summary.full_precision` holds the unrounded values the ranking used, as
  plain decimal strings (no exponent notation). They are strings because JSON
  numbers would be parsed as floats and lose precision. Clients that compare
  routes (for example, to explain a recommendation) must use these, not the
  rounded numbers. **Approved** (#29).

### Errors

All errors use `{"error": {"code", "message", ...}}`. No response contains
credentials or upstream request URLs.

| HTTP | `code` | When |
|---|---|---|
| 400 | `invalid_request` | Validation failed; `fields` lists each problem |
| 400 | `parse_error` | Body is not valid JSON |
| 405 | `method_not_allowed` | Not POST |
| 415 | `unsupported_media_type` | Not JSON |
| 422 | `no_route_found` | Mapbox found no drivable route |
| 422 | `invalid_route` | Route has zero distance (#15) |
| 422 | `forecast_unavailable` | A checkpoint's forecast hour is missing or beyond 16 days (#22) |
| 502 | `upstream_auth_failed` | Mapbox rejected the server token |
| 502 | `upstream_rejected` | Mapbox/Open-Meteo rejected the request (message explains) |
| 502 | `upstream_invalid_response` | Unexpected response shape or units |
| 502 | `upstream_unavailable` | Timeout, connection error or 5xx |
| 503 | `upstream_rate_limited` | HTTP 429 upstream; `Retry-After` passed through when given |
| 503 | `service_not_configured` | `MAPBOX_TOKEN` is not set |

## `POST /api/heatmap/`

0–48 h weather grid along the route corridor (decisions #35–#44). Independent
of route ranking. Responses are gzip-compressed when the client sends
`Accept-Encoding: gzip`.

### Request

```json
{
  "departure_time": "2026-12-01T14:00:00Z",
  "load_lb": 35000,
  "corridor": [[[-87.6298, 41.8781], [-87.33, 41.45], "..."]],
  "simplification_tolerance_deg": 0.0005
}
```

| Field | Rules |
|---|---|
| `departure_time`, `load_lb` | Same rules as `/api/routes/` |
| `corridor` | 1–3 routes; each 2–500 `[lon, lat]` JSON-number pairs, lon -180..180, lat -90..90 |
| `simplification_tolerance_deg` | 0..0.05; the RDP tolerance the client used (#40) |
| Body | ≤ 128 KB (else 413 `request_too_large`) |

### Response 200

```json
{
  "start_hour": "2026-12-01T14:00:00Z",
  "hours": 49,
  "hour_times": ["2026-12-01T14:00:00Z", "…"],
  "beyond_forecast_range": [false, "…"],
  "available": {"wind_mph": [true, "…"], "rain_in_hr": ["…"], "snow_in_hr": ["…"]},
  "cell_size_deg": 0.1,
  "simplification_tolerance_deg": 0.0005,
  "cell_count": 311,
  "cells": [{
    "id": "418_-877", "lat": 41.85, "lon": -87.65, "bounds": [-87.7, 41.8, -87.6, 41.9],
    "forecast_lat": 41.84, "forecast_lon": -87.66,
    "wind_mph": [14.1, null, "… 49 values"], "wind_level": [0, null, "…"],
    "rain_in_hr": ["…"], "rain_level": ["…"],
    "snow_in_hr": ["…"], "snow_level": ["…"]
  }],
  "legend": {
    "wind_mph": {"label": "Wind", "unit": "mph", "description": "…", "load_note": "…",
                 "bands": [{"base_level": "low", "level": "low", "min": null,
                            "max": {"value": "25", "inclusive": false}, "text": "< 25 mph"}, "…"]},
    "rain_in_hr": {"…": "…"}, "snow_in_hr": {"…": "…"},
    "levels": [{"score": 0, "key": "low", "label": "Low"}, "…"]
  },
  "notes": {"forecast_location": "…", "common_hour": "…", "missing": "…"}
}
```

- Arrays are indexed by hour offset 0..48. `null` = no forecast value; never filled in.
- Levels are risk scores 0–4, classified from unrounded values (wind load-adjusted).
- `available[variable][h]` is true if any cell has a value for that variable and hour.

### Caching

Complete, successful responses are cached on the server for **15 minutes**
(`HEATMAP_CACHE_TTL_S`, default 900) in a bounded in-memory cache of at most
**32 entries** (`HEATMAP_CACHE_MAX_ENTRIES`, least recently used evicted first).

- Cache key: SHA-256 of the normalized inputs that determine the response:
  the start hour (departure rounded up to the UTC hour), the load
  (`35000` and `35000.0` are equal), every corridor coordinate, the
  simplification tolerance, and the current 16-day forecast horizon (so
  entries do not carry over the UTC-midnight horizon change). Departures within
  the same hour therefore share an entry, because their responses are identical.
- A cache hit makes no Open-Meteo calls. Identical requests that arrive while
  the first is still running wait for it and receive its outcome — the same
  response, or the same error (errors are still not cached) — instead of
  calling Open-Meteo again. A waiter gives up after 60 s and fetches itself.
- Never cached: validation errors, `corridor_too_large`, any upstream error
  (rate limit, timeout, invalid response), and responses with a missing
  forecast value inside the 16-day range (served, but recomputed next time).
- Response header `X-Heatmap-Cache: miss | hit | shared` (`shared` = served
  from a concurrent identical request). The body is unchanged.
- The cache is per process: cleared on restart, not shared between workers.
- Cached values can be up to 15 minutes older than Open-Meteo's latest run.

### Errors

Same format as `/api/routes/`. Additional codes: 413 `request_too_large`,
422 `corridor_too_large` (with `cell_count` and `cell_limit`), 422
`forecast_unavailable` (every hour beyond the 16-day range), 502
`upstream_invalid_response` (including Open-Meteo locations that cannot be matched to their requested cells, #44).

## `GET /api/health/`

Returns `{"status": "ok"}`.
