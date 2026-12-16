def inside(point, polygon):
    """Even-odd ray casting: what a fill leaves inside."""
    x, y = point
    is_inside = False
    for (x_1, y_1), (x_2, y_2) in zip(polygon, polygon[1:] + polygon[:1]):
        if (y_1 > y) != (y_2 > y) and x < x_1 + (y - y_1) * (x_2 - x_1) / (y_2 - y_1):
            is_inside = not is_inside
    return is_inside
