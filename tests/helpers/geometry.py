def inside(point, polygon):
    """Even-odd ray casting: what a fill leaves inside."""
    x, y = point
    is_inside = False
    for (x_1, y_1), (x_2, y_2) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y_1 > y) != (y_2 > y) and x < x_1 + (y - y_1) * (x_2 - x_1) / (y_2 - y_1):
            is_inside = not is_inside
    return is_inside


def bridges(polygon, rings):
    """The edges of `polygon` that join two of `rings`: there and back for each bridge."""
    ring_of = {point: index for index, ring in enumerate(rings) for point in ring}
    edges = zip(polygon, polygon[1:] + polygon[:1])
    return [(start, end) for start, end in edges if ring_of[start] != ring_of[end]]


def crosses(edge, ring):
    """Whether the edge runs inside `ring`, its two ends apart."""
    (x_1, y_1), (x_2, y_2) = edge
    steps = [step / 20 for step in range(1, 20)]
    return any(inside((x_1 + (x_2 - x_1) * t, y_1 + (y_2 - y_1) * t), ring) for t in steps)
