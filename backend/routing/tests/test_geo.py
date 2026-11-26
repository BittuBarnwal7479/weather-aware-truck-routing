"""Positions and elapsed time along a route geometry (#21)."""

from decimal import Decimal as D
from unittest import TestCase

from routing.risk import checkpoint_positions
from routing.services.geo import METERS_PER_MILE, Coordinate, locate_along_route, meters_to_miles
from routing.services.mapbox import DirectionsRoute


def route(coords, seg_d, seg_t, distance=None, duration=None):
    return DirectionsRoute(
        route_id='r',
        distance_m=sum(seg_d) if distance is None else distance,
        duration_s=sum(seg_t) if duration is None else duration,
        coordinates=coords,
        segment_distances_m=seg_d,
        segment_durations_s=seg_t,
    )


MILE = float(METERS_PER_MILE)


class CoordinateTests(TestCase):
    def test_rejects_out_of_range_and_non_numbers(self):
        for lat, lon in ((91, 0), (0, 181), (float('nan'), 0), ('1', 0), (True, 0)):
            with self.subTest(lat=lat, lon=lon), self.assertRaises(ValueError):
                Coordinate(lat=lat, lon=lon)


class MetersToMilesTests(TestCase):
    def test_exact(self):
        self.assertEqual(meters_to_miles(1609.344), 1)
        self.assertEqual(meters_to_miles(160934.4), 100)


class LocateAlongRouteTests(TestCase):
    def test_interpolates_position_and_time_within_segments(self):
        # Two segments: 10 miles in 600 s, then 10 miles in 1200 s.
        r = route([(0, 0), (0, 1), (0, 2)], [10 * MILE, 10 * MILE], [600, 1200])
        points = locate_along_route(r, [D(0), D(5), D(10), D(15), D(20)])
        self.assertEqual([p.elapsed_s for p in points], [0, 300, 600, 1200, 1800])
        self.assertEqual([round(p.coordinate.lat, 9) for p in points], [0, 0.5, 1, 1.5, 2])
        self.assertEqual([p.mile for p in points], [0, 5, 10, 15, 20])

    def test_unequal_speeds_change_eta_not_position(self):
        # Same distance, the second half is three times slower.
        r = route([(0, 0), (1, 0), (2, 0)], [25 * MILE, 25 * MILE], [1000, 3000])
        positions = checkpoint_positions(meters_to_miles(r.distance_m), 25)
        points = locate_along_route(r, positions)
        self.assertEqual([p.elapsed_s for p in points], [0, 1000, 4000])

    def test_destination_lands_exactly_on_route_totals_when_annotations_differ(self):
        # Annotations sum to 99% of the route distance and 90% of its duration.
        r = route([(0, 0), (0, 1)], [0.99 * 10 * MILE], [900], distance=10 * MILE, duration=1000)
        last = locate_along_route(r, [meters_to_miles(r.distance_m)])[0]
        # Coordinates are float geometry (map/weather lookup only, not ranking).
        self.assertAlmostEqual(last.coordinate.lat, 1, places=12)
        self.assertEqual(last.coordinate.lon, 0)
        self.assertAlmostEqual(last.elapsed_s, 1000, places=9)

    def test_zero_length_segment_does_not_divide_by_zero(self):
        r = route([(0, 0), (0, 0), (0, 1)], [0, 10 * MILE], [0, 600])
        points = locate_along_route(r, [D(0), D(5), D(10)])
        self.assertEqual([p.elapsed_s for p in points], [0, 300, 600])
