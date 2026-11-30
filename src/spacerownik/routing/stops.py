"""Kolejność przystanków trasy samochodowej: macierz kosztów przejazdu i jej optymalizacja.

Macierz liczy `route_many` – jedno przeszukanie z każdego punktu do wszystkich pozostałych. Jest niesymetryczna
(drogi jednokierunkowe, zakazy skrętu), a brak przejazdu to koszt nieskończony. Start jest stały; trasa kończy się
na ostatnim przystanku (`Ending.DOWOLNY`), w podanym punkcie końcowym (`STALY`) albo wraca na start (`POWROT`).
Kolejność przystanków zostaje taka, jak podał użytkownik, albo jest optymalizowana: do `EXACT_MAX_STOPS`
przystanków dokładnie (Held–Karp, programowanie dynamiczne po podzbiorach), powyżej – przybliżenie symulowanym
wyżarzaniem z ruchami 2-opt i przeniesienia przystanku, zaczętym od trasy najbliższego sąsiada i dokończonym
lokalnym przeszukaniem. Wyżarzanie ma stałe ziarno, więc te same dane dają tę samą kolejność.

Funkcje `held_karp`, `anneal` i `path_cost` działają na samej macierzy (węzeł 0 to start, 1..n – przystanki,
`final[j]` – koszt zakończenia trasy po przystanku j), więc testy nie potrzebują sieci drogowej.
"""

import itertools
import math
import random
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from spacerownik.routing.graph import RoadGraph
from spacerownik.routing.search import Metric, NoRouteError, Route, RoutingError, Snap, route_many

# Najwięcej przystanków trasy (macierz to n + 1 przeszukań, a wyżarzanie rośnie z kwadratem n)
MAX_STOPS = 25
# Do tylu przystanków kolejność jest dokładna (Held–Karp: 2^n · n² kroków)
EXACT_MAX_STOPS = 10
DEFAULT_SEED = 1
# Kroki wyżarzania na przystanek i ich górna granica
_ANNEAL_STEPS_PER_STOP = 2000
_ANNEAL_MAX_STEPS = 100_000
# Temperatura końcowa względem początkowej
_ANNEAL_COOLING = 1e-3
# Koszt odcinka bez przejazdu w wyżarzaniu (nieskończoność dałaby różnice kosztów nieokreślone)
_PENALTY = 1e12


class Ending(StrEnum):
    """Zakończenie trasy: na ostatnim przystanku, w stałym punkcie końcowym albo powrotem na start."""

    DOWOLNY = "dowolny"
    STALY = "staly"
    POWROT = "powrot"


class OrderMethod(StrEnum):
    """Sposób ustalenia kolejności: podana przez użytkownika, dokładna albo przybliżona."""

    UZYTKOWNIKA = "uzytkownika"
    DOKLADNA = "dokladna"
    PRZYBLIZONA = "przyblizona"


@dataclass(frozen=True)
class StopPlan:
    """Trasa przez przystanki: kolejność (numery przystanków od 0 w kolejności podania), odcinki i sumy."""

    order: list[int]
    legs: list[Route]
    length_m: float
    time_s: float
    method: OrderMethod


@dataclass(frozen=True)
class CostMatrix:
    """Koszty i trasy między punktami; `routes[i][j]` to None, gdy z punktu i do j nie ma przejazdu."""

    costs: list[list[float]]
    routes: list[list[Route | None]]


def cost_matrix(graph: RoadGraph, points: Sequence[Snap], metric: Metric = Metric.CZAS) -> CostMatrix:
    """Macierz kosztów (sekundy albo metry) między każdą parą punktów; przekątna ma koszt 0."""
    costs: list[list[float]] = []
    routes: list[list[Route | None]] = []
    for i, point in enumerate(points):
        found = route_many(graph, point, points, metric)
        found[i] = None
        routes.append(found)
        costs.append([0.0 if j == i else _route_cost(leg, metric) for j, leg in enumerate(found)])
    return CostMatrix(costs, routes)


def _route_cost(leg: Route | None, metric: Metric) -> float:
    if leg is None:
        return math.inf
    return leg.length_m if metric is Metric.DLUGOSC else leg.time_s


def plan_stops(
    graph: RoadGraph,
    start: Snap,
    stops: Sequence[Snap],
    *,
    metric: Metric = Metric.CZAS,
    ending: Ending = Ending.DOWOLNY,
    end: Snap | None = None,
    optimize: bool = True,
    seed: int = DEFAULT_SEED,
) -> StopPlan:
    """Trasa ze startu przez wszystkie przystanki w kolejności użytkownika albo optymalnej."""
    if not stops:
        raise RoutingError("Podaj co najmniej jeden przystanek.")
    if len(stops) > MAX_STOPS:
        raise RoutingError(f"Za dużo przystanków: {len(stops)} (najwyżej {MAX_STOPS}).")
    if (ending is Ending.STALY) != (end is not None):
        raise RoutingError("Punkt końcowy podaje się tylko przy stałym końcu trasy.")

    points = [start, *stops, *([end] if end is not None else [])]
    matrix = cost_matrix(graph, points, metric)
    count = len(stops)
    final = _final_costs(matrix.costs, count, ending)
    # Kolejność układa się tylko ze startu i przystanków; punkt końcowy wchodzi w koszt zakończenia
    costs = [row[: count + 1] for row in matrix.costs[: count + 1]]
    if not optimize:
        order, method = list(range(1, count + 1)), OrderMethod.UZYTKOWNIKA
    elif count <= EXACT_MAX_STOPS:
        order, method = held_karp(costs, final), OrderMethod.DOKLADNA
    else:
        order, method = anneal(costs, final, random.Random(seed)), OrderMethod.PRZYBLIZONA

    path = [0, *order, *([0] if ending is Ending.POWROT else []), *([count + 1] if end is not None else [])]
    legs = []
    for a, b in itertools.pairwise(path):
        leg = matrix.routes[a][b]
        if leg is None:
            raise NoRouteError(f"Brak przejazdu: {_point_name(a, count)} → {_point_name(b, count)}.")
        legs.append(leg)
    return StopPlan(
        order=[node - 1 for node in order],
        legs=legs,
        length_m=sum(leg.length_m for leg in legs),
        time_s=sum(leg.time_s for leg in legs),
        method=method,
    )


def _final_costs(costs: list[list[float]], count: int, ending: Ending) -> list[float]:
    """Koszt zakończenia trasy po każdym przystanku (pozycja 0 – start – nieużywana)."""
    if ending is Ending.DOWOLNY:
        return [0.0] * (count + 1)
    target = 0 if ending is Ending.POWROT else count + 1
    return [costs[node][target] for node in range(count + 1)]


def _point_name(node: int, count: int) -> str:
    if node == 0:
        return "start"
    return f"przystanek {node}" if node <= count else "koniec"


def path_cost(costs: Sequence[Sequence[float]], final: Sequence[float], order: Sequence[int]) -> float:
    """Koszt trasy ze startu (węzeł 0) przez przystanki w kolejności `order` wraz z zakończeniem."""
    total, previous = 0.0, 0
    for node in order:
        total += costs[previous][node]
        previous = node
    return total + final[previous]


def held_karp(costs: Sequence[Sequence[float]], final: Sequence[float]) -> list[int]:
    """Dokładnie najtańsza kolejność przystanków 1..n (programowanie dynamiczne po podzbiorach)."""
    count = len(costs) - 1
    full = (1 << count) - 1
    # best[mask][j]: najtańsza trasa ze startu przez przystanki z maski, kończąca się na przystanku j (bit j - 1)
    best = [[math.inf] * count for _ in range(full + 1)]
    parent = [[-1] * count for _ in range(full + 1)]
    for j in range(count):
        best[1 << j][j] = costs[0][j + 1]
    for mask in range(1, full + 1):
        row = best[mask]
        for j in range(count):
            cost = row[j]
            if cost == math.inf or not mask & (1 << j):
                continue
            for k in range(count):
                if mask & (1 << k):
                    continue
                candidate = cost + costs[j + 1][k + 1]
                extended = mask | (1 << k)
                if candidate < best[extended][k]:
                    best[extended][k] = candidate
                    parent[extended][k] = j
    totals = [best[full][j] + final[j + 1] for j in range(count)]
    last = min(range(count), key=totals.__getitem__)
    if totals[last] == math.inf:
        raise NoRouteError("Nie da się przejechać przez wszystkie przystanki (jednokierunkowe drogi, zakazy skrętu).")
    order, mask = [], full
    while last != -1:
        order.append(last + 1)
        last, mask = parent[mask][last], mask & ~(1 << last)
    order.reverse()
    return order


def nearest_neighbour(costs: Sequence[Sequence[float]]) -> list[int]:
    """Kolejność zachłanna: zawsze do najtańszego nieodwiedzonego przystanku."""
    remaining = set(range(1, len(costs)))
    order, current = [], 0
    while remaining:
        current = min(sorted(remaining), key=costs[current].__getitem__)
        remaining.remove(current)
        order.append(current)
    return order


def anneal(costs: Sequence[Sequence[float]], final: Sequence[float], rng: random.Random) -> list[int]:
    """Przybliżenie najtańszej kolejności: wyżarzanie (odwrócenie odcinka albo przeniesienie przystanku) od trasy
    najbliższego sąsiada, potem lokalne przeszukanie tymi samymi ruchami aż do braku poprawy."""
    costs = [[min(cost, _PENALTY) for cost in row] for row in costs]
    final = [min(cost, _PENALTY) for cost in final]
    order = nearest_neighbour(costs)
    count = len(order)
    if count < 3:
        return _improve(costs, final, order)

    current_cost = path_cost(costs, final, order)
    best, best_cost = list(order), current_cost
    finite = [cost for row in costs for cost in row if 0 < cost < _PENALTY]
    start_temperature = (sum(finite) / len(finite)) if finite else 1.0
    steps = min(_ANNEAL_STEPS_PER_STOP * count, _ANNEAL_MAX_STEPS)
    cooling = _ANNEAL_COOLING ** (1 / steps)
    temperature = start_temperature
    for _ in range(steps):
        candidate = _random_move(order, rng)
        candidate_cost = path_cost(costs, final, candidate)
        delta = candidate_cost - current_cost
        if delta <= 0 or rng.random() < math.exp(-delta / temperature):
            order, current_cost = candidate, candidate_cost
            if current_cost < best_cost:
                best, best_cost = list(order), current_cost
        temperature *= cooling
    return _improve(costs, final, best)


def _random_move(order: list[int], rng: random.Random) -> list[int]:
    i, j = sorted(rng.sample(range(len(order)), 2))
    if rng.random() < 0.5:
        # 2-opt: odwrócenie odcinka i..j
        return order[:i] + order[i : j + 1][::-1] + order[j + 1 :]
    # Przeniesienie przystanku z pozycji i na j albo z j na i
    moved = list(order)
    if rng.random() < 0.5:
        moved.insert(j, moved.pop(i))
    else:
        moved.insert(i, moved.pop(j))
    return moved


def _improve(costs: Sequence[Sequence[float]], final: Sequence[float], order: list[int]) -> list[int]:
    """Lokalne przeszukanie: odwrócenia odcinków i przeniesienia przystanków, dopóki któreś obniża koszt."""
    best_cost = path_cost(costs, final, order)
    improved = True
    while improved:
        improved = False
        for i in range(len(order)):
            for j in range(len(order)):
                if i == j:
                    continue
                candidates = [order[:i] + order[i : j + 1][::-1] + order[j + 1 :]] if i < j else []
                moved = list(order)
                moved.insert(j, moved.pop(i))
                candidates.append(moved)
                for candidate in candidates:
                    cost = path_cost(costs, final, candidate)
                    if cost < best_cost:
                        order, best_cost, improved = candidate, cost, True
                        break
                if improved:
                    break
            if improved:
                break
    return order
