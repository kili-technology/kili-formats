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


def bridge_hole(ring: List[Point], hole: List[Point]) -> List[Point]:
    """One ring that walks `ring`, crosses to `hole`, walks the hole the other way round and comes
    back: the bridge has no width, and filling the result leaves the hole empty, whichever fill
    rule is used.

    The bridge's two edges cancel out wherever it runs, so its ends only keep it short: the hole's
    leftmost vertex and the ring's vertex closest to it, in linear time — a mask's outline can hold
    thousands of vertices.
    """
    if len(hole) < 3:
        return ring
    if (_signed_area(ring) > 0) == (_signed_area(hole) > 0):
        hole = hole[::-1]
    j = min(range(len(hole)), key=lambda k: hole[k])
    i = min(
        range(len(ring)),
        key=lambda k: (ring[k][0] - hole[j][0]) ** 2 + (ring[k][1] - hole[j][1]) ** 2,
    )
    return ring[: i + 1] + hole[j:] + hole[:j] + [hole[j], ring[i]] + ring[i + 1 :]
