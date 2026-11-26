"""Checkpoint placement, distance accounting (#11) and worst-of combination (#8)."""

import math
from decimal import Decimal as D
from unittest import TestCase

from routing.risk import (
    InvalidRouteError,
    RiskLevel as L,
    WeatherConditions as W,
    checkpoint_positions,
    classify_checkpoint,
    segment_miles,
    validate_route_distance,
)


class CheckpointPositionTests(TestCase):
    def test_destination_between_marks_gets_its_own_checkpoint(self):
        self.assertEqual(checkpoint_positions(110, 50), [0, 50, 100, 110])

    def test_destination_on_mark_is_not_duplicated(self):
        self.assertEqual(checkpoint_positions(100, 25), [0, 25, 50, 75, 100])

    def test_route_shorter_than_interval(self):
        self.assertEqual(checkpoint_positions(7.5, 10), [0, 7.5])

    def test_all_official_intervals(self):
        for interval in (10, 25, 50):
            with self.subTest(interval=interval):
                positions = checkpoint_positions(123.4, interval)
                self.assertEqual(positions[0], 0)
                self.assertEqual(positions[-1], D('123.4'))

    def test_rejects_unofficial_interval(self):
        for interval in (0, 5, 20, 100, 25.0001):
            with self.subTest(interval=interval), self.assertRaises(InvalidRouteError):
                checkpoint_positions(100, interval)


class DistanceAccountingTests(TestCase):
    def test_every_mile_belongs_to_exactly_one_segment(self):
        for total in (0.1, 9.99, 10, 10.01, 49.5, 50, 333.3, 2789.42):
            for interval in (10, 25, 50):
                with self.subTest(total=total, interval=interval):
                    segments = segment_miles(checkpoint_positions(total, interval))
                    # Exact equality: Decimal segment sums have no rounding error (#17).
                    self.assertEqual(sum(segments), D(str(total)))
                    self.assertTrue(all(s >= 0 for s in segments))

    def test_float_sums_would_drift_but_decimal_does_not(self):
        # 0.1 + 0.2 != 0.3 in float; segment accounting must stay exact.
        self.assertNotEqual(0.1 + 0.2, 0.3)
        segments = segment_miles([0, 0.1, 0.3])
        self.assertEqual(segments, [D('0'), D('0.1'), D('0.2')])
        self.assertEqual(sum(segments), D('0.3'))

    def test_origin_covers_zero_miles_and_final_segment_may_be_short(self):
        self.assertEqual(segment_miles([0, 50, 100, 110]), [0, 50, 50, 10])

    def test_rejects_non_zero_origin(self):
        with self.assertRaises(InvalidRouteError):
            segment_miles([5, 50, 100])

    def test_rejects_duplicate_or_decreasing_positions(self):
        for positions in ([0, 50, 50, 100], [0, 60, 50, 100]):
            with self.subTest(positions=positions), self.assertRaises(InvalidRouteError):
                segment_miles(positions)

    def test_rejects_single_checkpoint(self):
        with self.assertRaises(InvalidRouteError):
            segment_miles([0])


class ZeroDistanceValidationTests(TestCase):
    def test_rejects_zero_negative_and_non_finite_distance(self):
        for bad in (0, 0.0, -1, math.nan, math.inf, None, True):
            with self.subTest(distance=bad), self.assertRaises(InvalidRouteError):
                validate_route_distance(bad)
            if isinstance(bad, (int, float)) and not isinstance(bad, bool):
                with self.subTest(positions_for=bad), self.assertRaises(InvalidRouteError):
                    checkpoint_positions(bad, 10)

    def test_rejects_zero_length_positions(self):
        with self.assertRaises(InvalidRouteError):
            segment_miles([0, 0])

    def test_accepts_tiny_positive_distance(self):
        validate_route_distance(0.01)


class WorstConditionTests(TestCase):
    def test_all_low(self):
        self.assertEqual(classify_checkpoint(W(10, 0.05, 0.1), 20_000), L.LOW)

    def test_worst_of_three_wins(self):
        cases = (
            (W(36, 0.10, 0), L.HIGH),  # wind High > rain Moderate
            (W(10, 0.60, 0.5), L.SEVERE),  # rain Severe
            (W(10, 0, 3.5), L.NO_TRAVEL),  # snow No Travel
            (W(26, 0.26, 2.1), L.SEVERE),  # Moderate / High / Severe
        )
        for conditions, expected in cases:
            with self.subTest(conditions=conditions):
                self.assertEqual(classify_checkpoint(conditions, 20_000), expected)

    def test_load_adjusted_wind_is_used(self):
        # Wind 40 is High; with > 40,000 lb it becomes Severe, beating rain High.
        self.assertEqual(classify_checkpoint(W(40, 0.30, 0), 40_000), L.HIGH)
        self.assertEqual(classify_checkpoint(W(40, 0.30, 0), 45_000), L.SEVERE)
        # Wind 50 with > 30,000 lb becomes No Travel.
        self.assertEqual(classify_checkpoint(W(50, 0, 0), 30_001), L.NO_TRAVEL)

    def test_load_does_not_affect_rain_or_snow(self):
        # (#7) Heavy load leaves rain/snow levels unchanged.
        self.assertEqual(classify_checkpoint(W(0, 0.30, 1.5), 80_000), L.HIGH)
