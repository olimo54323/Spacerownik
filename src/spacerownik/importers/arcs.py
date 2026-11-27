"""Zamiana łuków okręgu z GML (gml:Arc, gml:ArcString, gml:Circle) na odcinki.

Shapely, tak jak GEOS i NetTopologySuite, nie ma krzywych, więc łuki trzeba wyprostować. Krok dobieramy tak,
żeby cięciwa odbiegała od łuku najwyżej o `max_deviation` (w jednostkach układu, tu metrach).
Przeniesienie `ArcLinearizer` z GeoBench.
"""

import math

Point = tuple[float, float]

# Największa odległość cięciwy od łuku: 5 mm
DEFAULT_MAX_DEVIATION = 0.005


def linearize_arc(start: Point, middle: Point, end: Point, max_deviation: float = DEFAULT_MAX_DEVIATION) -> list[Point]:
    """Punkty łuku od `start` przez `middle` do `end`, łącznie z końcami."""
    circle = _circle(start, middle, end)
    if circle is None:
        return [start, middle, end]  # punkty współliniowe: łuk jest odcinkiem
    center, radius = circle

    start_angle = _angle(center, start)
    sweep = (_angle(center, end) - start_angle) % (2 * math.pi)
    to_middle = (_angle(center, middle) - start_angle) % (2 * math.pi)
    if to_middle > sweep:
        sweep -= 2 * math.pi  # środkowy punkt leży po drugiej stronie: łuk zgodnie z ruchem wskazówek zegara

    points = _points(center, radius, start_angle, sweep, max_deviation)
    # Końce dokładnie jak w pliku, żeby kolejne segmenty pierścienia się stykały
    points[0] = start
    points[-1] = end
    return points


def linearize_circle(
    first: Point, second: Point, third: Point, max_deviation: float = DEFAULT_MAX_DEVIATION
) -> list[Point]:
    """Pełny okrąg przez trzy punkty, zaczynający się i kończący w pierwszym z nich."""
    circle = _circle(first, second, third)
    if circle is None:
        raise ValueError("Punkty okręgu są współliniowe.")
    center, radius = circle

    start_angle = _angle(center, first)
    direction = 1 if (_angle(center, second) - start_angle) % (2 * math.pi) < math.pi else -1
    points = _points(center, radius, start_angle, direction * 2 * math.pi, max_deviation)
    points[0] = first
    points[-1] = first
    return points


def _points(center: Point, radius: float, start_angle: float, sweep: float, max_deviation: float) -> list[Point]:
    # Strzałka cięciwy dla kąta s wynosi r(1 - cos(s/2)); krok to największe s, dla którego nie przekracza max_deviation
    step = math.pi / 2 if max_deviation >= radius else 2 * math.acos(1 - max_deviation / radius)
    count = max(2, math.ceil(abs(sweep) / step))
    cx, cy = center
    points = []
    for i in range(count + 1):
        angle = start_angle + sweep * i / count
        points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return points


def _circle(a: Point, b: Point, c: Point) -> tuple[Point, float] | None:
    """Środek i promień okręgu przez trzy punkty; None dla punktów współliniowych.

    Liczymy względem pierwszego punktu, bo duże współrzędne (miliony metrów w PL-2000) podniesione do kwadratu
    tracą precyzję.
    """
    bx, by = b[0] - a[0], b[1] - a[1]
    cx, cy = c[0] - a[0], c[1] - a[1]
    d = 2 * (bx * cy - by * cx)
    if abs(d) < 1e-12:
        return None
    b2 = bx * bx + by * by
    c2 = cx * cx + cy * cy
    ux = (cy * b2 - by * c2) / d
    uy = (bx * c2 - cx * b2) / d
    return (a[0] + ux, a[1] + uy), math.hypot(ux, uy)


def _angle(center: Point, point: Point) -> float:
    return math.atan2(point[1] - center[1], point[0] - center[0])
