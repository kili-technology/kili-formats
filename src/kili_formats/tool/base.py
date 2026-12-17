from typing import Dict, List, Tuple

Point = Tuple[float, float]


def reverse_rotation_vertices(normalized_vertices, rotation_angle) -> List[Dict]:
    """Allows to retrieve vertices without rotation."""
    vertices_before_rotate = []
    for vertice in normalized_vertices:
        new_x = vertice["x"]
        new_y = vertice["y"]
        if rotation_angle == 90:
            new_x = vertice["y"]
            new_y = 1 - vertice["x"]
        elif rotation_angle == 180:
            new_x = 1 - vertice["x"]
            new_y = 1 - vertice["y"]
        elif rotation_angle == 270:
            new_x = 1 - vertice["y"]
            new_y = vertice["x"]
        vertices_before_rotate.append({"x": new_x, "y": new_y})
    return vertices_before_rotate


def _signed_area(ring: List[Point]) -> float:
    """Twice the ring's signed area: its sign tells the ring's orientation."""
    return sum(x_1 * y_2 - x_2 * y_1 for (x_1, y_1), (x_2, y_2) in zip(ring, ring[1:] + ring[:1]))


def bridge_holes(ring: List[Point], holes: List[List[Point]]) -> List[Point]:
    """One ring that walks `ring` and every hole the other way round, each joined by a bridge of no
    width: filling the result leaves the holes empty, whichever fill rule is used.

    A fill cancels a bridge's two edges, but a rasterizer that also paints edges (OpenCV, PIL)
    draws the bridge, so it should run on the filled part. The holes are bridged from left to
    right, each towards its left: a bridge cannot cross its own hole, and a hole standing on its
    way is already part of the ring, its vertices the closest. A bridge can still cross a gap of a
    concave outline.
    """
    for hole in sorted((hole for hole in holes if len(hole) >= 3), key=min):
        ring = _bridge_hole(ring, hole)
    return ring


def _bridge_hole(ring: List[Point], hole: List[Point]) -> List[Point]:
    """`ring`, then `hole` the other way round, joined by a bridge from the hole's leftmost vertex
    to the closest ring vertex left of it — to the closest one of all when the hole reaches left of
    the ring. In linear time: a mask's outline can hold thousands of vertices."""
    if (_signed_area(ring) > 0) == (_signed_area(hole) > 0):
        hole = hole[::-1]
    j = min(range(len(hole)), key=lambda k: hole[k])
    i = min(
        [k for k in range(len(ring)) if ring[k][0] <= hole[j][0]] or range(len(ring)),
        key=lambda k: (ring[k][0] - hole[j][0]) ** 2 + (ring[k][1] - hole[j][1]) ** 2,
    )
    return ring[: i + 1] + hole[j:] + hole[:j] + [hole[j], ring[i]] + ring[i + 1 :]
