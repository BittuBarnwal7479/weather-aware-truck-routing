"""Corridor grid: coverage, border, cell sizing and the 400-cell limit (#36, #40)."""

import math
from decimal import Decimal as D
from unittest import TestCase

from routing.services.heatmap_grid import (
    MAX_CELLS,
    CorridorTooLargeError,
    build_grid,
    corridor_cells,
    segment_rect_distance,
)


def cell_of(lon, lat, size):
    s = float(size)
    return (math.floor(lat / s), math.floor(lon / s))


def rdp(points, tol):
    """Reference Ramer-Douglas-Peucker (same algorithm as the frontend)."""
    if len(points) < 3:
        return list(points)
    (ax, ay), (bx, by) = points[0], points[-1]
    best, index = -1.0, 0
    for i in range(1, len(points) - 1):
        px, py = points[i]
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        t = 0 if length_sq == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / length_sq))
        d = math.hypot(px - (ax + t * dx), py - (ay + t * dy))
        if d > best:
            best, index = d, i
    if best <= tol:
        return [points[0], points[-1]]
    return rdp(points[:index + 1], tol)[:-1] + rdp(points[index:], tol)


def densify(line, steps=200):
    out = []
    for (ax, ay), (bx, by) in zip(line, line[1:]):
        out += [(ax + (bx - ax) * t / steps, ay + (by - ay) * t / steps) for t in range(steps)]
    return out + [line[-1]]


def wiggly_route():
    """A winding route (lon, lat) from Chicago-ish to Indianapolis-ish."""
    pts = []
    for i in range(400):
        t = i / 399
        pts.append((-87.63 + 1.47 * t + 0.03 * math.sin(t * 60), 41.88 - 2.11 * t + 0.02 * math.cos(t * 45)))
    return pts


class SegmentRectDistanceTests(TestCase):
    def test_crossing_and_inside_are_zero(self):
        self.assertEqual(segment_rect_distance((-1, 0.5), (2, 0.5), (0, 0, 1, 1)), 0.0)
        self.assertEqual(segment_rect_distance((0.2, 0.2), (0.3, 0.3), (0, 0, 1, 1)), 0.0)

    def test_parallel_and_corner_distances(self):
        self.assertAlmostEqual(segment_rect_distance((0, 1.5), (1, 1.5), (0, 0, 1, 1)), 0.5)
        self.assertAlmostEqual(segment_rect_distance((2, 2), (3, 3), (0, 0, 1, 1)), math.sqrt(2))
        self.assertAlmostEqual(segment_rect_distance((1.5, -1), (1.5, 2), (0, 0, 1, 1)), 0.5)


class CorridorCoverageTests(TestCase):
    def test_every_cell_on_the_line_plus_one_cell_border(self):
        line = [(0.05, 0.05), (0.95, 0.05)]  # along the bottom row of 0.1 cells
        cells = corridor_cells([line], D('0.1'))
        touched = {(0, c) for c in range(10)}
        border = {(r, c) for r in (-1, 0, 1) for c in range(-1, 11)}
        self.assertTrue(touched <= cells)
        self.assertEqual(cells, border)

    def test_diagonal_line_has_no_gaps(self):
        line = [(0.0, 0.0), (1.0, 0.73)]
        cells = corridor_cells([line], D('0.1'))
        for lon, lat in densify(line, 2000):
            row, col = cell_of(lon, lat, D('0.1'))
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    self.assertIn((row + dr, col + dc), cells)

    def test_simplified_line_with_tolerance_still_covers_the_original_route(self):
        original = wiggly_route()
        for tol in (0.001, 0.005, 0.02):
            simplified = rdp(original, tol)
            self.assertLess(len(simplified), len(original))
            for size in (D('0.1'), D('0.25')):
                with self.subTest(tol=tol, size=size):
                    cells = corridor_cells([simplified], size, tol)
                    for lon, lat in densify(original, 20):
                        row, col = cell_of(lon, lat, size)
                        for dr in (-1, 0, 1):
                            for dc in (-1, 0, 1):
                                self.assertIn((row + dr, col + dc), cells)

    def test_without_tolerance_a_simplified_line_can_miss_cells(self):
        # Shows why the tolerance must be applied: a large wiggle dropped by
        # simplification is outside the zero-tolerance corridor.
        original = [(0.0, 0.0), (0.5, 0.35), (1.0, 0.0)]
        simplified = [(0.0, 0.0), (1.0, 0.0)]
        cells = corridor_cells([simplified], D('0.1'), 0.0)
        self.assertNotIn(cell_of(0.5, 0.35, D('0.1')), cells)
        cells = corridor_cells([simplified], D('0.1'), 0.35)
        self.assertIn(cell_of(0.5, 0.35, D('0.1')), cells)

    def test_multiple_routes_are_all_covered(self):
        a = [(0.0, 0.0), (1.0, 0.0)]
        b = [(0.0, 0.0), (0.0, 1.0)]
        cells = corridor_cells([a, b], D('0.1'))
        self.assertIn(cell_of(0.95, 0.05, D('0.1')), cells)
        self.assertIn(cell_of(0.05, 0.95, D('0.1')), cells)


class BuildGridTests(TestCase):
    def test_uses_smallest_size_that_fits(self):
        size, cells = build_grid([[(0.05, 0.05), (0.95, 0.05)]])
        self.assertEqual(size, D('0.1'))
        self.assertEqual(len(cells), 36)  # (10 + 2 border) x (1 + 2 border)

    def test_line_on_a_cell_boundary_covers_both_sides(self):
        # Cells are floor(lat / size), so a point exactly on lat 0 belongs to row 0.
        # The one-cell border then includes the row below as well.
        _, cells = build_grid([[(0.05, 0.0), (0.95, 0.0)]])
        self.assertEqual({c.row for c in cells}, {-1, 0, 1})

    def test_falls_back_to_larger_cells(self):
        # 20 degrees long: 0.1 -> ~600 cells, 0.25 -> ~246 cells.
        size, cells = build_grid([[(0.0, 0.05), (20.0, 0.05)]])
        self.assertEqual(size, D('0.25'))
        self.assertLessEqual(len(cells), MAX_CELLS)

    def test_uses_half_degree_when_needed(self):
        size, cells = build_grid([[(0.0, 0.1), (40.0, 0.1)]])
        self.assertEqual(size, D('0.5'))
        self.assertLessEqual(len(cells), MAX_CELLS)

    def test_too_large_raises_instead_of_dropping_cells(self):
        with self.assertRaises(CorridorTooLargeError) as ctx:
            build_grid([[(-120.0, 30.0), (-70.0, 45.0)], [(-120.0, 45.0), (-70.0, 30.0)]])
        self.assertGreater(ctx.exception.cell_count, MAX_CELLS)
        self.assertEqual(ctx.exception.cell_size, D('0.5'))

    def test_cell_geometry_is_exact(self):
        size, cells = build_grid([[(-87.63, 41.88), (-87.61, 41.87)]])
        cell = next(c for c in cells if (c.row, c.col) == cell_of(-87.63, 41.88, size))
        self.assertEqual((cell.south, cell.north), (41.8, 41.9))
        self.assertEqual((cell.west, cell.east), (-87.7, -87.6))
        self.assertEqual(cell.center, (41.85, -87.65))


class GlobeEdgeTests(TestCase):
    def test_border_cells_beyond_the_poles_are_dropped(self):
        _, cells = build_grid([[(-180.0, -90.0), (-179.95, -89.95)]])
        self.assertTrue(all(-90 <= c.south and c.north <= 90 for c in cells))
        self.assertTrue(cells)

    def test_longitudes_wrap_at_the_antimeridian(self):
        _, cells = build_grid([[(179.95, 10.05), (179.99, 10.05)]])
        self.assertTrue(all(-180 <= c.west and c.east <= 180 for c in cells))
        self.assertIn(-180.0, {c.west for c in cells})  # the border wrapped to -180
