"""Official ranking tie-breakers and the No Travel safety safeguard (item 10)."""

from unittest import TestCase

from routing.risk import NO_SAFE_ROUTE_MESSAGE, RouteRiskSummary, rank_routes


def route(route_id, severe=0.0, high=0.0, avg=0.0, time=3600.0, no_travel=0.0):
    return RouteRiskSummary(
        route_id=route_id,
        total_miles=100.0,
        travel_time_s=time,
        severe_miles=severe,
        high_miles=high,
        no_travel_miles=no_travel,
        average_risk=avg,
    )


def ids(result):
    return [r.route_id for r in result.ranked]


class OfficialTieBreakerTests(TestCase):
    def test_1_fewest_severe_miles_beats_everything_else(self):
        a = route('a', severe=10, high=0, avg=0.1, time=1000)
        b = route('b', severe=5, high=90, avg=3.0, time=9000)
        self.assertEqual(ids(rank_routes([a, b])), ['b', 'a'])

    def test_2_fewest_high_miles_when_severe_ties(self):
        a = route('a', severe=5, high=20, avg=0.1, time=1000)
        b = route('b', severe=5, high=10, avg=2.0, time=9000)
        self.assertEqual(ids(rank_routes([a, b])), ['b', 'a'])

    def test_3_lowest_average_risk_when_severe_and_high_tie(self):
        a = route('a', severe=5, high=10, avg=1.2, time=1000)
        b = route('b', severe=5, high=10, avg=1.1, time=9000)
        self.assertEqual(ids(rank_routes([a, b])), ['b', 'a'])

    def test_4_shortest_travel_time_when_all_else_ties(self):
        a = route('a', severe=5, high=10, avg=1.1, time=9000)
        b = route('b', severe=5, high=10, avg=1.1, time=8000)
        self.assertEqual(ids(rank_routes([a, b])), ['b', 'a'])

    def test_full_tie_keeps_input_order(self):
        a, b = route('a'), route('b')
        self.assertEqual(ids(rank_routes([a, b])), ['a', 'b'])
        self.assertEqual(ids(rank_routes([b, a])), ['b', 'a'])

    def test_three_routes(self):
        a = route('a', severe=0, high=30, avg=1.0, time=5000)
        b = route('b', severe=0, high=30, avg=1.0, time=4000)
        c = route('c', severe=0, high=10, avg=1.5, time=6000)
        result = rank_routes([a, b, c])
        self.assertEqual(ids(result), ['c', 'b', 'a'])
        self.assertEqual(result.recommended.route_id, 'c')
        self.assertFalse(result.no_safe_route_available)
        self.assertIsNone(result.message)

    def test_requires_at_least_one_route(self):
        with self.assertRaises(ValueError):
            rank_routes([])


class NoTravelSafeguardTests(TestCase):
    """ENGINEERING DECISION, not an official assessment requirement."""

    def test_viable_route_ranks_ahead_despite_worse_official_key(self):
        bad = route('bad', severe=0, high=0, avg=0.1, time=1000, no_travel=1)
        ok = route('ok', severe=50, high=40, avg=2.9, time=9000)
        result = rank_routes([bad, ok])
        self.assertEqual(ids(result), ['ok', 'bad'])
        self.assertEqual(result.recommended.route_id, 'ok')
        self.assertFalse(result.no_safe_route_available)

    def test_official_order_applies_within_each_group(self):
        v1 = route('v1', severe=10)
        v2 = route('v2', severe=5)
        n1 = route('n1', severe=0, no_travel=20)
        n2 = route('n2', severe=0, no_travel=5)
        # n1/n2 tie on official keys; No Travel miles are not a ranking key.
        self.assertEqual(ids(rank_routes([n1, v1, n2, v2])), ['v2', 'v1', 'n1', 'n2'])

    def test_all_routes_with_no_travel_means_no_safe_route(self):
        a = route('a', severe=10, no_travel=5)
        b = route('b', severe=0, no_travel=50)
        result = rank_routes([a, b])
        self.assertTrue(result.no_safe_route_available)
        self.assertIsNone(result.recommended)
        self.assertEqual(result.message, NO_SAFE_ROUTE_MESSAGE)
        self.assertEqual(result.message, 'No safe route available')
        # Still ranked by the official criteria so the user can compare.
        self.assertEqual(ids(result), ['b', 'a'])

    def test_no_travel_route_is_never_flagged_safe(self):
        r = route('r', no_travel=0.01)
        self.assertTrue(r.has_no_travel)
        self.assertIsNone(rank_routes([r]).recommended)

    def test_single_viable_route_is_recommended(self):
        result = rank_routes([route('only', severe=99)])
        self.assertEqual(result.recommended.route_id, 'only')
