"""Przyciąganie punktów do dróg i wyszukiwanie tras po łukach grafu (A*, z zakazami skrętu).

Start i cel leżą zwykle w środku krawędzi: początek trasy to część krawędzi startu od punktu do węzła w kierunku
dozwolonej jazdy, koniec – część krawędzi celu od węzła do punktu. Cel na krawędzi startu jest osiągalny wprost,
gdy leży przed punktem startu w kierunku jazdy. `route` szuka jednej trasy z heurystyką odległości w linii prostej,
a `route_many` – tras do wielu celów jednym przeszukaniem (Dijkstra, macierz odległości przystanków).
"""

import heapq
import itertools
import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from shapely import LineString, Point
from shapely.ops import substring

from spacerownik.routing.graph import RoadGraph

# Najdalej od drogi, z jakiej punkt jest jeszcze przyciągany (m)
DEFAULT_SNAP_DISTANCE_M = 300.0
# Heurystyka lekko pomniejszona, żeby zaokrąglenia współrzędnych nie przeszacowały reszty drogi
_HEURISTIC_FACTOR = 0.999
_KMH_TO_MS = 1 / 3.6

# Odcinek trasy: krawędź i przejechany fragment od odległości do odległości wzdłuż jej geometrii
type Piece = tuple[int, float, float]
# Stan wyszukiwania: łuk wejściowy i obserwowane zakazy przez drogi
type State = tuple[int, frozenset[int]]


class Metric(StrEnum):
    """Co minimalizuje wyszukiwanie: długość trasy albo czas przejazdu (długość / prędkość drogi)."""

    DLUGOSC = "dlugosc"
    CZAS = "czas"


class RoutingError(ValueError):
    """Trasy nie da się wyznaczyć."""


class SnapError(RoutingError):
    """Punkt jest za daleko od dróg albo w bazie nie ma sieci drogowej."""


class NoRouteError(RoutingError):
    """Między punktami nie ma przejazdu (drogi jednokierunkowe, zakazy skrętu)."""


@dataclass(frozen=True)
class Snap:
    """Punkt przyciągnięty do krawędzi: odległość od jej początku (węzeł wezel_od) wzdłuż geometrii."""

    edge: int
    offset_m: float
    point: tuple[float, float]
    # Odległość punktu wejściowego od drogi
    distance_m: float


@dataclass(frozen=True)
class Route:
    """Trasa: linia w EPSG:2180, długość, czas oraz kolejne drogi OSM i nazwy ulic (bez powtórzeń obok siebie)."""

    coords: list[tuple[float, float]]
    length_m: float
    time_s: float
    ways: list[int]
    streets: list[str]

    @property
    def geometry(self) -> LineString | Point:
        return LineString(self.coords) if len(self.coords) > 1 else Point(self.coords[0])


def snap(graph: RoadGraph, x: float, y: float, max_distance_m: float = DEFAULT_SNAP_DISTANCE_M) -> Snap:
    """Najbliższy punkt na krawędzi przejezdnej największej składowej sieci (współrzędne w EPSG:2180)."""
    if graph.snap_tree is None:
        raise SnapError("Brak sieci drogowej w bazie (import: spacerownik-import osm).")
    point = Point(x, y)
    edge = graph.snap_edges[int(graph.snap_tree.nearest(point))]
    line = graph.edges[edge].geom
    distance = line.distance(point)
    if distance > max_distance_m:
        raise SnapError(f"Punkt jest {distance:.0f} m od najbliższej drogi (najwyżej {max_distance_m:.0f} m).")
    offset = line.project(point)
    nearest = line.interpolate(offset)
    return Snap(edge, offset, (nearest.x, nearest.y), distance)


def route(graph: RoadGraph, start: Snap, target: Snap, metric: Metric = Metric.DLUGOSC) -> Route:
    """Najkrótsza (albo najszybsza) trasa ze startu do celu; brak przejazdu zgłasza `NoRouteError`."""
    found = _search(graph, start, [target], metric, use_heuristic=True)[0]
    if found is None:
        raise NoRouteError("Brak przejazdu między punktami (drogi jednokierunkowe albo zakazy skrętu).")
    return found


def route_many(
    graph: RoadGraph, start: Snap, targets: Sequence[Snap], metric: Metric = Metric.DLUGOSC
) -> list[Route | None]:
    """Trasy ze startu do każdego celu jednym przeszukaniem; None dla celu bez przejazdu."""
    return _search(graph, start, targets, metric, use_heuristic=False)


def _search(
    graph: RoadGraph, start: Snap, targets: Sequence[Snap], metric: Metric, use_heuristic: bool
) -> list[Route | None]:
    by_length = metric is Metric.DLUGOSC

    def factor(edge: int) -> float:
        """Koszt metra krawędzi: 1 przy długości, sekundy na metr przy czasie."""
        return 1.0 if by_length else 1 / (graph.edges[edge].predkosc_kmh * _KMH_TO_MS)

    goal_x, goal_y = targets[0].point if targets else (0.0, 0.0)
    speed = 1.0 if by_length else graph.max_speed_ms

    def estimate(node: int) -> float:
        if not use_heuristic:
            return 0.0
        x, y = graph.nodes[node]
        return math.hypot(x - goal_x, y - goal_y) / speed * _HEURISTIC_FACTOR

    results: list[Route | None] = [None] * len(targets)
    remaining = len(targets)
    targets_by_edge: dict[int, list[int]] = defaultdict(list)
    for index, target in enumerate(targets):
        targets_by_edge[target.edge].append(index)
    # Wpisy kolejki: (priorytet, licznik, koszt, wpis); wpis celu albo stanu
    queue: list[tuple] = []
    counter = itertools.count()
    best: dict[State, float] = {}
    parents: dict[State, tuple[State | None, Piece]] = {}

    def push_goal(cost: float, previous: State | None, piece: Piece, target: int) -> None:
        heapq.heappush(queue, (cost, next(counter), cost, ("cel", target, previous, piece)))

    def push_state(cost: float, state: State, previous: State | None, piece: Piece) -> None:
        if cost < best.get(state, math.inf):
            best[state] = cost
            parents[state] = (previous, piece)
            arc = graph.arcs[state[0]]
            heapq.heappush(queue, (cost + estimate(arc.end), next(counter), cost, ("stan", state)))

    # Cel na krawędzi startu, przed startem w dozwolonym kierunku jazdy: wprost, bez węzłów
    for target_index in targets_by_edge.get(start.edge, ()):
        offset = targets[target_index].offset_m
        for arc_index in graph.edge_arcs[start.edge]:
            forward = graph.arcs[arc_index].forward
            if (offset >= start.offset_m) if forward else (offset <= start.offset_m):
                cost = abs(offset - start.offset_m) * factor(start.edge)
                push_goal(cost, None, (start.edge, start.offset_m, offset), target_index)
    # Początek: reszta krawędzi startu w każdym dozwolonym kierunku
    for arc_index in graph.edge_arcs[start.edge]:
        arc = graph.arcs[arc_index]
        end = arc.length_m if arc.forward else 0.0
        cost = abs(end - start.offset_m) * factor(start.edge)
        push_state(cost, (arc_index, frozenset()), None, (start.edge, start.offset_m, end))

    while queue and remaining:
        _, _, cost, entry = heapq.heappop(queue)
        if entry[0] == "cel":
            _, target_index, previous, piece = entry
            if results[target_index] is None:
                results[target_index] = _build_route(graph, parents, previous, piece)
                remaining -= 1
            continue
        state = entry[1]
        if cost > best[state]:
            continue
        arc_in, watch = state
        for arc_out in graph.out_arcs.get(graph.arcs[arc_in].end, ()):
            next_watch = graph.step(arc_in, watch, arc_out)
            if next_watch is None:
                continue
            out = graph.arcs[arc_out]
            begin, end = (0.0, out.length_m) if out.forward else (out.length_m, 0.0)
            for target_index in targets_by_edge.get(out.edge, ()):
                if results[target_index] is None:
                    offset = targets[target_index].offset_m
                    goal_cost = cost + abs(offset - begin) * factor(out.edge)
                    push_goal(goal_cost, state, (out.edge, begin, offset), target_index)
            step_cost = out.length_m if by_length else out.time_s
            push_state(cost + step_cost, (arc_out, next_watch), state, (out.edge, begin, end))
    return results


def _build_route(
    graph: RoadGraph, parents: dict[State, tuple[State | None, Piece]], previous: State | None, last: Piece
) -> Route:
    pieces = [last]
    while previous is not None:
        previous, piece = parents[previous]
        pieces.append(piece)
    pieces.reverse()

    coords: list[tuple[float, float]] = []
    length = time = 0.0
    ways: list[int] = []
    streets: list[str] = []
    for edge_index, begin, end in pieces:
        edge = graph.edges[edge_index]
        distance = abs(end - begin)
        if distance == 0:
            continue
        length += distance
        time += distance / (edge.predkosc_kmh * _KMH_TO_MS)
        for coordinate in substring(edge.geom, begin, end).coords:
            point = (coordinate[0], coordinate[1])
            if not coords or coords[-1] != point:
                coords.append(point)
        if not ways or ways[-1] != edge.id_drogi:
            ways.append(edge.id_drogi)
        if edge.nazwa and (not streets or streets[-1] != edge.nazwa):
            streets.append(edge.nazwa)
    if not coords:
        # Start i cel w tym samym miejscu
        edge_index, begin, _ = pieces[0]
        point = graph.edges[edge_index].geom.interpolate(begin)
        coords.append((point.x, point.y))
    return Route(coords, length, time, ways, streets)
