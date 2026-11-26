"""Official assessment thresholds and load rules, including every boundary.

"#N" refers to the interpretation table in docs/ASSUMPTIONS.md.
"""

import math
from unittest import TestCase

from routing.risk.levels import RiskLevel as L
from routing.risk.official_rules import (
    classify_rain,
    classify_snow,
    classify_wind,
    classify_wind_for_load,
)


class ThresholdTestMixin:
    classify = None
    cases = ()

    def test_boundaries(self):
        for value, expected in self.cases:
            with self.subTest(value=value):
                self.assertEqual(type(self).classify(value), expected)

    def test_rejects_invalid_values(self):
        for bad in (-0.01, math.nan, math.inf, None, '10', True):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                type(self).classify(bad)


class WindClassificationTests(ThresholdTestMixin, TestCase):
    classify = staticmethod(classify_wind)
    # Half-open bands so fractional speeds between integer bands are covered (#1).
    cases = (
        (0, L.LOW),
        (24.99, L.LOW),
        (25, L.MODERATE),
        (34, L.MODERATE),
        (34.6, L.MODERATE),  # gap between 34 and 35 (#1)
        (34.99, L.MODERATE),
        (35, L.HIGH),
        (44, L.HIGH),
        (44.99, L.HIGH),
        (45, L.SEVERE),
        (54, L.SEVERE),
        (54.99, L.SEVERE),
        (55, L.NO_TRAVEL),  # ">= 55" is inclusive (#5)
        (120, L.NO_TRAVEL),
    )


class RainClassificationTests(ThresholdTestMixin, TestCase):
    classify = staticmethod(classify_rain)
    cases = (
        (0, L.LOW),
        (0.0999, L.LOW),
        (0.10, L.MODERATE),
        (0.2499, L.MODERATE),
        (0.25, L.HIGH),  # shared boundary goes to higher band (#2)
        (0.4999, L.HIGH),
        (0.50, L.SEVERE),  # shared boundary goes to higher band (#2)
        (0.9999, L.SEVERE),
        (1.00, L.SEVERE),  # "above 1.00" is exclusive (#3)
        (1.0001, L.NO_TRAVEL),
        (5, L.NO_TRAVEL),
    )


class SnowClassificationTests(ThresholdTestMixin, TestCase):
    classify = staticmethod(classify_snow)
    cases = (
        (0, L.LOW),
        (0.4999, L.LOW),
        (0.5, L.MODERATE),
        (0.9999, L.MODERATE),
        (1.0, L.HIGH),  # (#4)
        (1.9999, L.HIGH),
        (2.0, L.SEVERE),  # (#4)
        (2.9999, L.SEVERE),
        (3.0, L.SEVERE),  # "above 3.0" is exclusive (#4)
        (3.0001, L.NO_TRAVEL),
        (10, L.NO_TRAVEL),
    )


class LoadAdjustmentTests(TestCase):
    def test_wind_55_is_no_travel_for_every_load(self):
        for load in (0, 10_000, 30_000, 40_000, 80_000):
            with self.subTest(load=load):
                self.assertEqual(classify_wind_for_load(55, load), L.NO_TRAVEL)

    def test_wind_45_to_54_load_boundary_30000(self):
        cases = (
            (45, 30_000, L.SEVERE),  # exactly 30,000 is not "> 30,000" (#6)
            (45, 30_000.01, L.NO_TRAVEL),
            (54.99, 30_000, L.SEVERE),
            (54.99, 30_001, L.NO_TRAVEL),
            (50, 0, L.SEVERE),
        )
        for wind, load, expected in cases:
            with self.subTest(wind=wind, load=load):
                self.assertEqual(classify_wind_for_load(wind, load), expected)

    def test_wind_35_to_44_load_boundary_40000(self):
        cases = (
            (35, 40_000, L.HIGH),  # exactly 40,000 is not "> 40,000" (#6)
            (35, 40_000.01, L.SEVERE),
            (44.99, 40_000, L.HIGH),
            (44.99, 40_001, L.SEVERE),
            (40, 35_000, L.HIGH),  # > 30,000 rule applies to 45-54 only
        )
        for wind, load, expected in cases:
            with self.subTest(wind=wind, load=load):
                self.assertEqual(classify_wind_for_load(wind, load), expected)

    def test_heavy_load_does_not_change_low_or_moderate_wind(self):
        self.assertEqual(classify_wind_for_load(24.99, 80_000), L.LOW)
        self.assertEqual(classify_wind_for_load(34.99, 80_000), L.MODERATE)

    def test_load_just_below_wind_band_has_no_effect(self):
        # 34.99 mph is Moderate, so the 35-44 load rule does not apply.
        self.assertEqual(classify_wind_for_load(34.99, 40_001), L.MODERATE)
        # 44.99 mph is High, so the 45-54 (> 30,000 lb) rule does not apply.
        self.assertEqual(classify_wind_for_load(44.99, 30_001), L.HIGH)

    def test_rejects_invalid_load(self):
        for bad in (-1, math.nan, None):
            with self.subTest(load=bad), self.assertRaises(ValueError):
                classify_wind_for_load(10, bad)
