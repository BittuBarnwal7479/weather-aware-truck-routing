"""Severe/High/No Travel miles and distance-weighted average risk (#9, #9a, #11)."""

from decimal import Decimal as D
from statistics import mean
from unittest import TestCase

from routing.risk import InvalidRouteError, RiskLevel as L, rank_routes, summarize_route


class RiskScoreTests(TestCase):
    def test_agreed_scores(self):
        self.assertEqual(
            [level.score for level in L],
            [0, 1, 2, 3, 4],
        )
        self.assertEqual(L.NO_TRAVEL.label, 'No Travel')


class AverageRiskTests(TestCase):
    def test_unequal_segments_weighted_by_distance(self):
        # Segments 0 (origin), 50, 50, 10 miles with scores -, 0, 0, 3.
        s = summarize_route('r', [0, 50, 100, 110], [L.LOW, L.LOW, L.LOW, L.SEVERE], 3600)
        self.assertEqual(s.average_risk, D(30) / D(110))

    def test_weighted_average_differs_from_simple_checkpoint_mean(self):
        positions = [0, 50, 100, 110]
        levels = [L.LOW, L.LOW, L.LOW, L.SEVERE]
        s = summarize_route('r', positions, levels, 3600)
        simple_mean = mean(D(level.score) for level in levels)  # 0.75 incl. origin
        simple_mean_no_origin = mean(D(level.score) for level in levels[1:])  # 1.0
        self.assertEqual(simple_mean, D('0.75'))
        self.assertEqual(simple_mean_no_origin, D(1))
        self.assertNotEqual(s.average_risk, simple_mean)
        self.assertNotEqual(s.average_risk, simple_mean_no_origin)
        self.assertLess(s.average_risk, simple_mean_no_origin)

    def test_long_bad_segment_outweighs_short_good_one(self):
        # 10 miles Low then 40 miles High: (0*10 + 2*40) / 50 = 1.6; simple mean = 1.0.
        s = summarize_route('r', [0, 10, 50], [L.LOW, L.LOW, L.HIGH], 3600)
        self.assertEqual(s.average_risk, D('1.6'))

    def test_origin_level_does_not_affect_average(self):
        a = summarize_route('a', [0, 25, 50], [L.LOW, L.MODERATE, L.MODERATE], 1)
        b = summarize_route('b', [0, 25, 50], [L.NO_TRAVEL, L.MODERATE, L.MODERATE], 1)
        self.assertEqual(a.average_risk, b.average_risk)
        self.assertEqual(b.no_travel_miles, 0)

    def test_all_no_travel_averages_to_four(self):
        s = summarize_route('r', [0, 10, 25], [L.NO_TRAVEL] * 3, 1)
        self.assertEqual(s.average_risk, D(4))


class MilesByLevelTests(TestCase):
    def test_miles_per_level_use_segment_lengths(self):
        s = summarize_route(
            'r',
            [0, 25, 50, 75, 100, 112],
            [L.LOW, L.HIGH, L.SEVERE, L.SEVERE, L.NO_TRAVEL, L.HIGH],
            7200,
        )
        self.assertEqual(s.high_miles, 25 + 12)
        self.assertEqual(s.severe_miles, 50)
        self.assertEqual(s.no_travel_miles, 25)
        self.assertEqual(s.total_miles, 112)
        self.assertTrue(s.has_no_travel)

    def test_no_travel_miles_are_not_counted_as_severe(self):
        s = summarize_route('r', [0, 10, 20], [L.LOW, L.NO_TRAVEL, L.SEVERE], 1)
        self.assertEqual(s.severe_miles, 10)
        self.assertEqual(s.no_travel_miles, 10)


class SummaryValidationTests(TestCase):
    def test_rejects_zero_distance_route(self):
        with self.assertRaises(InvalidRouteError):
            summarize_route('r', [0, 0], [L.LOW, L.LOW], 0)

    def test_rejects_mismatched_lengths(self):
        with self.assertRaises(InvalidRouteError):
            summarize_route('r', [0, 10], [L.LOW], 1)

    def test_rejects_negative_travel_time(self):
        with self.assertRaises(InvalidRouteError):
            summarize_route('r', [0, 10], [L.LOW, L.LOW], -1)


class ExactPrecisionTests(TestCase):
    """#17: no tolerance, no rounding before ranking."""

    def test_totals_are_decimal_and_exact(self):
        s = summarize_route('r', [0, 0.1, 0.3], [L.LOW, L.HIGH, L.SEVERE], 60)
        self.assertIsInstance(s.average_risk, D)
        self.assertEqual(s.high_miles, D('0.1'))
        self.assertEqual(s.severe_miles, D('0.2'))
        self.assertEqual(s.total_miles, D('0.3'))
        # (2*0.1 + 3*0.2) / 0.3 = 0.8 / 0.3
        self.assertEqual(s.average_risk, D('0.8') / D('0.3'))

    def test_tiny_average_difference_still_decides_ranking(self):
        # Identical Severe/High miles and travel time. Averages are
        # 1/(1e9+1) and 2/(1e9+2): rounding to 6 places would make them equal,
        # but full precision must still rank a (lower average) first.
        a = summarize_route('a', [0, D('1E+9'), D('1E+9') + 1], [L.LOW, L.LOW, L.MODERATE], 100)
        b = summarize_route('b', [0, D('1E+9'), D('1E+9') + 2], [L.LOW, L.LOW, L.MODERATE], 100)
        self.assertEqual(a.severe_miles, b.severe_miles)
        self.assertEqual(a.high_miles, b.high_miles)
        self.assertEqual(round(a.average_risk, 6), round(b.average_risk, 6))
        self.assertLess(a.average_risk, b.average_risk)
        self.assertEqual([r.route_id for r in rank_routes([b, a]).ranked], ['a', 'b'])
