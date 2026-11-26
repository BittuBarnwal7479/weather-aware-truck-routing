"""Corridor grid for the weather heatmap (ASSUMPTIONS.md #36, #40).

Square latitude/longitude cells. Geometry is in plain degree space, the same
space the client simplifies the route lines in.

Coverage guarantee: the client sends lines simplified with a tolerance `tol`
(every original vertex is within `tol` degrees of the simplified line). Any
cell the ORIGINAL route touches is therefore within `tol` of the simplified
line. Border cells beyond the poles are dropped and longitudes wrap; routes
that cross the antimeridian are not supported (see ASSUMPTIONS.md #36).
 We select every cell whose square lies within `tol` of a simplified
segment, then add a one-cell border. The result contains the original route's
cells plus their one-cell border. Nothing is sampled or skipped.
"""

import math
from dataclasses import dataclass
from decimal import Decimal

CELL_SIZES_DEG = (Decimal('0.1'), Decimal('0.25'), Decimal('0.5'))
MAX_CELLS = 400
BORDER_CELLS = 1


class CorridorTooLargeError(ValueError):
    def __init__(self, cell_count: int, cell_size: Decimal):
        self.cell_count = cell_count
        self.cell_size = cell_size
        super().__init__(
            f'The route corridor needs {cell_count} cells even at {cell_size}°; the limit is {MAX_CELLS}.'
        )


@dataclass(frozen=True)
class Cell:
    row: int  # floor(lat / size)
    col: int  # floor(lon / size)
    size: Decimal

    @property
    def south(self) -> float:
        return float(self.row * self.size)

    @property
    def west(self) -> float:
        return float(self.col * self.size)

    @property
    def north(self) -> float:
        return float((self.row + 1) * self.size)

    @property
    def east(self) -> float:
        return float((self.col + 1) * self.size)

    @property
    def center(self) -> tuple[float, float]:
        """(lat, lon) of the cell centre."""
        half = Decimal('0.5')
        return float((self.row + half) * self.size), float((self.col + half) * self.size)


def _point_segment_distance(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    t = 0.0 if length_sq == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _segment_hits_rect(ax, ay, bx, by, x0, y0, x1, y1) -> bool:
    """Liang-Barsky: does segment (a, b) intersect rectangle [x0, x1] x [y0, y1]?"""
    t0, t1 = 0.0, 1.0
    dx, dy = bx - ax, by - ay
    for p, q in ((-dx, ax - x0), (dx, x1 - ax), (-dy, ay - y0), (dy, y1 - ay)):
        if p == 0:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def segment_rect_distance(a, b, rect) -> float:
    """Euclidean distance (degrees) between segment a-b and an axis-aligned rectangle.

    a, b are (x=lon, y=lat); rect is (west, south, east, north).
    """
    (ax, ay), (bx, by) = a, b
    x0, y0, x1, y1 = rect
    if _segment_hits_rect(ax, ay, bx, by, x0, y0, x1, y1):
        return 0.0

    def point_rect(px, py):
        return math.hypot(max(x0 - px, 0.0, px - x1), max(y0 - py, 0.0, py - y1))

    corners = ((x0, y0), (x0, y1), (x1, y0), (x1, y1))
    return min(
        point_rect(ax, ay),
        point_rect(bx, by),
        *(_point_segment_distance(cx, cy, ax, ay, bx, by) for cx, cy in corners),
    )


def corridor_cells(lines, size: Decimal, tolerance_deg: float = 0.0) -> set[tuple[int, int]]:
    """(row, col) of every cell within `tolerance_deg` of any line, plus a one-cell border.

    lines: iterable of [(lon, lat), ...] polylines with at least two points.
    """
    s = float(size)
    touched: set[tuple[int, int]] = set()
    for line in lines:
        for a, b in zip(line, line[1:]):
            west = min(a[0], b[0]) - tolerance_deg
            east = max(a[0], b[0]) + tolerance_deg
            south = min(a[1], b[1]) - tolerance_deg
            north = max(a[1], b[1]) + tolerance_deg
            for row in range(math.floor(south / s), math.floor(north / s) + 1):
                for col in range(math.floor(west / s), math.floor(east / s) + 1):
                    if (row, col) in touched:
                        continue
                    rect = (col * s, row * s, (col + 1) * s, (row + 1) * s)
                    if segment_rect_distance(a, b, rect) <= tolerance_deg:
                        touched.add((row, col))
    border = {
        (row + dr, col + dc)
        for row, col in touched
        for dr in range(-BORDER_CELLS, BORDER_CELLS + 1)
        for dc in range(-BORDER_CELLS, BORDER_CELLS + 1)
    }
    return _on_the_globe(touched | border, size)


def _on_the_globe(cells, size: Decimal) -> set[tuple[int, int]]:
    """Drop border cells beyond the poles (no area exists there) and wrap
    longitudes into [-180, 180). Route cells themselves are always on the globe."""
    columns = int(Decimal(360) / size)
    half = columns // 2
    result = set()
    for row, col in cells:
        if row * size < -90 or (row + 1) * size > 90:
            continue
        result.add((row, (col + half) % columns - half))
    return result


def build_grid(lines, tolerance_deg: float = 0.0) -> tuple[Decimal, list[Cell]]:
    """Smallest cell size (0.1, 0.25, then 0.5 degrees) whose corridor has <= MAX_CELLS cells.

    Raises CorridorTooLargeError rather than dropping any part of the corridor.
    """
    count = 0
    for size in CELL_SIZES_DEG:
        keys = corridor_cells(lines, size, tolerance_deg)
        count = len(keys)
        if count <= MAX_CELLS:
            return size, [Cell(row, col, size) for row, col in sorted(keys)]
    raise CorridorTooLargeError(count, CELL_SIZES_DEG[-1])
