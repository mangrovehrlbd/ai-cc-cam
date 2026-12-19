"""Geometry helpers. All coordinates are normalised (0..1) image coordinates, y axis pointing down."""

from collections.abc import Sequence

Point = tuple[float, float]


def point_in_polygon(p: Point, polygon: Sequence[Sequence[float]]) -> bool:
    """Ray casting. Points exactly on an edge may fall either way."""
    x, y = p
    inside = False
    n = len(polygon)
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i][0], polygon[i][1]
        xj, yj = polygon[j][0], polygon[j][1]
        if (yi > y) != (yj > y):
            x_cross = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < x_cross:
                inside = not inside
        j = i
    return inside


def cross(a: Point, b: Point, p: Point) -> float:
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def side_of_line(start: Point, end: Point, p: Point) -> str | None:
    """'left' / 'right' of the directed line start→end as seen on screen (y down); None if on it.

    With y pointing down, a negative cross product means the point is on the viewer's left.
    """
    c = cross(start, end, p)
    if abs(c) < 1e-9:
        return None
    return "left" if c < 0 else "right"


def segments_intersect(p1: Point, p2: Point, q1: Point, q2: Point) -> bool:
    d1, d2 = cross(q1, q2, p1), cross(q1, q2, p2)
    d3, d4 = cross(p1, p2, q1), cross(p1, p2, q2)
    if ((d1 > 0) != (d2 > 0)) and d1 != 0 and d2 != 0 and ((d3 > 0) != (d4 > 0)) and d3 != 0 and d4 != 0:
        return True
    return False


def distance_to_line(start: Point, end: Point, p: Point) -> float:
    length = ((end[0] - start[0]) ** 2 + (end[1] - start[1]) ** 2) ** 0.5
    return abs(cross(start, end, p)) / length if length else 0.0


def foot_point(box_xyxy: Sequence[float], width: int, height: int) -> Point:
    """Bottom-centre of a pixel bounding box, normalised — where the person stands."""
    x1, _, x2, y2 = box_xyxy
    return (min(max((x1 + x2) / 2 / width, 0.0), 1.0), min(max(y2 / height, 0.0), 1.0))


def to_pixels(points: Sequence[Sequence[float]], width: int, height: int) -> list[tuple[int, int]]:
    return [(int(round(x * width)), int(round(y * height))) for x, y in points]
