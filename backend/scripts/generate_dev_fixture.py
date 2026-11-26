"""Generate the frontend DEVELOPMENT FIXTURES (synthetic data, not real results):
route response and corridor heatmap.

Runs the real backend pipeline (evaluate_trip -> present_trip) on made-up
routes and made-up weather, so the JSON matches the API contract exactly.
The frontend shows it only in dev mode, under a "development fixture" banner.

Usage (from backend/):
    .venv/Scripts/python.exe scripts/generate_dev_fixture.py
"""

import json
import math
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
os.environ.setdefault('DJANGO_SECRET_KEY', 'fixture-generation-only')

import django  # noqa: E402

django.setup()

from routing.heatmap_presenter import present_heatmap  # noqa: E402
from routing.presenters import present_trip  # noqa: E402
from routing.services.evaluation import evaluate_trip  # noqa: E402
from routing.services.geo import Coordinate  # noqa: E402
from routing.services.heatmap import build_heatmap  # noqa: E402
from routing.services.mapbox import DirectionsRoute  # noqa: E402
from routing.services.open_meteo import HourlyForecast  # noqa: E402

OUTPUT = BACKEND.parent / 'frontend' / 'src' / 'dev' / 'devFixtureResponse.json'
HEATMAP_OUTPUT = BACKEND.parent / 'frontend' / 'src' / 'dev' / 'devHeatmapFixture.json'

DEPART = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)
ORIGIN = Coordinate(lat=41.8781, lon=-87.6298)       # Chicago, IL
DESTINATION = Coordinate(lat=39.7684, lon=-86.1581)  # Indianapolis, IN

# Made-up corridors (lat, lon waypoints) and made-up average speeds (mph).
CORRIDORS = [
    ('route-1', [(41.8781, -87.6298), (41.45, -87.33), (40.85, -86.95), (40.20, -86.45), (39.7684, -86.1581)], 62),
    ('route-2', [(41.8781, -87.6298), (41.60, -86.90), (41.05, -86.25), (40.35, -85.95), (39.7684, -86.1581)], 60),
    ('route-3', [(41.8781, -87.6298), (41.30, -87.85), (40.55, -87.55), (39.95, -86.85), (39.7684, -86.1581)], 57),
]

# Made-up storm cell drifting east (center lat, lon at departure; km/h drift east).
STORM_CENTER = (40.95, -87.05)
STORM_DRIFT_DEG_PER_HOUR = 0.12


def haversine_m(a, b):
    r = 6_371_008.8
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def densify(waypoints, steps=40):
    points = []
    for (a, b) in zip(waypoints, waypoints[1:]):
        for i in range(steps):
            t = i / steps
            points.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
    points.append(waypoints[-1])
    return points


class FixtureDirections:
    def fetch_routes(self, origin, destination):
        routes = []
        for route_id, waypoints, mph in CORRIDORS:
            pts = densify(waypoints)
            seg_d = [haversine_m(a, b) for a, b in zip(pts, pts[1:])]
            seg_t = [d / (mph * 1609.344 / 3600) for d in seg_d]
            routes.append(DirectionsRoute(
                route_id=route_id,
                distance_m=round(sum(seg_d), 1),
                duration_s=round(sum(seg_t), 1),
                coordinates=[(lon, lat) for lat, lon in pts],
                segment_distances_m=seg_d,
                segment_durations_s=seg_t,
            ))
        return routes


class FixtureWeather:
    def fetch_hourly(self, points, start_hour, end_hour):
        hours = []
        h = start_hour
        while h <= end_hour:
            hours.append(h)
            h += timedelta(hours=1)
        forecasts = []
        for p in points:
            wind, rain, showers, snow = [], [], [], []
            for hour in hours:
                elapsed = (hour - DEPART).total_seconds() / 3600
                center = (STORM_CENTER[0], STORM_CENTER[1] + STORM_DRIFT_DEG_PER_HOUR * elapsed)
                d_km = haversine_m((p.lat, p.lon), center) / 1000
                intensity = math.exp(-((d_km / 70) ** 2))
                wind.append(round(20 + 70 * intensity, 1))       # km/h
                rain.append(round(11 * intensity, 2))             # mm
                showers.append(round(4 * intensity ** 2, 2))      # mm
                snow.append(0.0)                                   # cm
            forecasts.append(HourlyForecast(
                coordinate=p,
                times={int(h.timestamp()): i for i, h in enumerate(hours)},
                hourly={'wind_speed_10m': wind, 'rain': rain, 'showers': showers, 'snowfall': snow},
            ))
        return forecasts


def main():
    evaluation = evaluate_trip(
        origin=ORIGIN,
        destination=DESTINATION,
        departure=DEPART,
        interval_miles=25,
        load_lb=35_000,
        directions=FixtureDirections(),
        weather=FixtureWeather(),
        now=DEPART - timedelta(hours=1),
    )
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(present_trip(evaluation), indent=2) + '\n', encoding='utf-8')
    print(f'Wrote {OUTPUT}')
    for r in evaluation.routes:
        s = r.summary
        print(f'  {r.route_id}: severe={float(s.severe_miles):.1f} high={float(s.high_miles):.1f} '
              f'no_travel={float(s.no_travel_miles):.1f} avg={float(s.average_risk):.3f} '
              f'time={float(s.travel_time_s) / 60:.0f}min')
    print('recommended:', evaluation.ranking.recommended and evaluation.ranking.recommended.route_id)

    # Heatmap fixture: the same made-up storm, through the real heatmap pipeline.
    heatmap = build_heatmap(
        lines=[r.coordinates for r in evaluation.routes],
        tolerance_deg=0.0,
        departure=DEPART,
        load_lb=35_000,
        weather=FixtureWeather(),
        now=DEPART - timedelta(hours=1),
    )
    HEATMAP_OUTPUT.write_text(json.dumps(present_heatmap(heatmap), separators=(',', ':')) + chr(10), encoding='utf-8')
    print(f'Wrote {HEATMAP_OUTPUT} ({len(heatmap.cells)} cells, {heatmap.cell_size} deg)')


if __name__ == '__main__':
    main()
