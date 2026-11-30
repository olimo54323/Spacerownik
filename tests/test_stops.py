"""Testy kolejności przystanków: Held–Karp, wyżarzanie i trasa przez przystanki na siatce w pamięci (bez bazy).

Siatka testowa jak w test_routing.py (metry, węzły w nawiasach, drogi to numery przy odcinkach):

    (4) ---3--- (5) -------4------- (6)
     |           |                   |
     5           6                   7
     |           |                   |
    (1) ---1--- (2) -------2------- (3)
"""

import itertools
import math
import random

import pytest
from shapely import LineString

from spacerownik.importers.osm import DrogaKrawedz
from spacerownik.routing.graph import RoadGraph
from spacerownik.routing.search import Metric, NoRouteError, RoutingError, snap
from spacerownik.routing.stops import (
    MAX_STOPS,
    Ending,
    OrderMethod,
    anneal,
    cost_matrix,
    held_karp,
    nearest_neighbour,
    path_cost,
    plan_stops,
)

NODES = {1: (0.0, 0.0), 2: (100.0, 0.0), 3: (250.0, 0.0), 4: (0.0, 100.0), 5: (100.0, 100.0), 6: (250.0, 100.0)}
WAYS = {1: (1, 2), 2: (2, 3), 3: (4, 5), 4: (5, 6), 5: (1, 4), 6: (2, 5), 7: (3, 6)}


def _edge(way, a, b, *, przod=True, tyl=True) -> DrogaKrawedz:
    line = LineString([NODES[a], NODES[b]])
    return DrogaKrawedz(
        id_drogi=way,
        czesc=0,
        wezel_od=a,
        wezel_do=b,
        klasa="residential",
        nazwa=f"Ulica {way}",
        numer=None,
        przod=przod,
        tyl=tyl,
        predkosc_kmh=50,
        zrodlo_predkosci="klasa",
        przejazd=True,
        dlugosc_m=round(line.length, 2),
        geom=line,
    )


def _graph(changes: dict[int, dict] | None = None, ways=WAYS) -> RoadGraph:
    changes = changes or {}
    return RoadGraph.build([_edge(way, a, b, **changes.get(way, {})) for way, (a, b) in ways.items()])


def _plan(graph, start, stops, **options):
    end = options.pop("end", None)
    return plan_stops(
        graph,
        snap(graph, *start),
        [snap(graph, *stop) for stop in stops],
        metric=Metric.DLUGOSC,
        end=snap(graph, *end) if end else None,
        **options,
    )


def _random_costs(rng: random.Random, count: int) -> list[list[float]]:
    return [[0.0 if i == j else rng.uniform(10, 100) for j in range(count + 1)] for i in range(count + 1)]


def _geometric_costs(rng: random.Random, count: int) -> list[list[float]]:
    """Odległości między losowymi punktami, w jedną stronę o 20% droższe (macierz niesymetryczna)."""
    points = [(rng.uniform(0, 1000), rng.uniform(0, 1000)) for _ in range(count + 1)]
    return [[math.dist(a, b) * (1.2 if i < j else 1.0) for j, b in enumerate(points)] for i, a in enumerate(points)]


def _brute_force(costs, final) -> float:
    return min(path_cost(costs, final, order) for order in itertools.permutations(range(1, len(costs))))


def test_held_karp_matches_brute_force_for_each_ending():
    rng = random.Random(7)
    for _ in range(5):
        costs = _random_costs(rng, 6)
        endings = {
            "dowolny": [0.0] * 7,
            "staly": [rng.uniform(10, 100) for _ in range(7)],
            "powrot": [row[0] for row in costs],
        }
        for name, final in endings.items():
            order = held_karp(costs, final)

            assert sorted(order) == [1, 2, 3, 4, 5, 6], name
            assert path_cost(costs, final, order) == pytest.approx(_brute_force(costs, final)), name


def test_held_karp_avoids_missing_connection_and_reports_impossible_order():
    costs = [[0, 10, 10], [10, 0, math.inf], [10, 5, 0]]
    blocked = [[0, math.inf, math.inf], [10, 0, 5], [10, 5, 0]]

    assert held_karp(costs, [0, 0, 0]) == [2, 1]
    with pytest.raises(NoRouteError):
        held_karp(blocked, [0, 0, 0])


def test_annealing_reaches_exact_optimum_on_nine_stops():
    costs = _geometric_costs(random.Random(3), 9)
    final = [0.0] * 10

    order = anneal(costs, final, random.Random(1))

    assert sorted(order) == list(range(1, 10))
    assert path_cost(costs, final, order) == pytest.approx(path_cost(costs, final, held_karp(costs, final)))


def test_annealing_is_repeatable_and_not_worse_than_nearest_neighbour():
    costs = _geometric_costs(random.Random(5), 30)
    final = [row[0] for row in costs]

    first = anneal(costs, final, random.Random(1))
    again = anneal(costs, final, random.Random(1))

    assert first == again
    assert sorted(first) == list(range(1, 31))
    assert path_cost(costs, final, first) <= path_cost(costs, final, nearest_neighbour(costs))


def test_annealing_avoids_missing_connections():
    rng = random.Random(11)
    costs = _geometric_costs(rng, 12)
    for i, j in itertools.permutations(range(13), 2):
        if rng.random() < 0.1:
            costs[i][j] = math.inf

    order = anneal(costs, [0.0] * 13, rng)

    assert path_cost(costs, [0.0] * 13, order) < math.inf


def test_cost_matrix_is_asymmetric_on_one_way_road():
    # Droga 6 tylko z góry na dół (5 → 2)
    graph = _graph({6: {"przod": False}})

    matrix = cost_matrix(graph, [snap(graph, 50, 0), snap(graph, 150, 100)], Metric.DLUGOSC)

    assert matrix.costs == [[0, pytest.approx(300)], [pytest.approx(200), 0]]
    assert matrix.routes[0][1].ways == [1, 5, 3, 4]


def test_user_order_is_kept_and_optimized_order_is_shorter():
    graph = _graph()

    kept = _plan(graph, (50, 0), [(200, 100), (20, 0)], optimize=False)
    optimized = _plan(graph, (50, 0), [(200, 100), (20, 0)])

    assert (kept.order, kept.method, kept.length_m) == ([0, 1], OrderMethod.UZYTKOWNIKA, pytest.approx(530))
    assert (optimized.order, optimized.method) == ([1, 0], OrderMethod.DOKLADNA)
    assert optimized.length_m == pytest.approx(310)
    assert optimized.length_m == pytest.approx(sum(leg.length_m for leg in optimized.legs))
    assert optimized.legs[0].coords[0] == (50, 0)
    assert optimized.legs[-1].coords[-1] == (200, 100)


def test_return_to_start_and_fixed_end_add_last_leg():
    graph = _graph()

    back = _plan(graph, (50, 0), [(200, 100)], ending=Ending.POWROT)
    fixed = _plan(graph, (50, 0), [(200, 100)], ending=Ending.STALY, end=(0, 50))

    assert (len(back.legs), back.length_m, back.legs[-1].coords[-1]) == (2, pytest.approx(500), (50, 0))
    assert (len(fixed.legs), fixed.length_m, fixed.legs[-1].coords[-1]) == (2, pytest.approx(500), (0, 50))


def test_user_order_without_route_is_rejected_and_optimization_avoids_it():
    # Jedna droga jednokierunkowa 1 → 2: z (80, 0) nie da się wrócić do (50, 0)
    graph = _graph({1: {"tyl": False}}, ways={1: (1, 2)})

    with pytest.raises(NoRouteError, match="przystanek 1 → przystanek 2"):
        _plan(graph, (10, 0), [(80, 0), (50, 0)], optimize=False)
    found = _plan(graph, (10, 0), [(80, 0), (50, 0)])

    assert (found.order, found.length_m) == ([1, 0], pytest.approx(70))


def test_many_stops_are_ordered_by_annealing():
    graph = _graph()
    stops = [(x, 0) for x in range(10, 250, 20)]

    found = _plan(graph, (0, 50), stops)

    assert found.method is OrderMethod.PRZYBLIZONA
    assert found.order == list(range(len(stops)))
    assert found.length_m == pytest.approx(50 + 230)


def test_stop_count_and_end_point_are_validated():
    graph = _graph()

    with pytest.raises(RoutingError, match="co najmniej jeden"):
        _plan(graph, (50, 0), [])
    with pytest.raises(RoutingError, match="Za dużo przystanków"):
        _plan(graph, (50, 0), [(20, 0)] * (MAX_STOPS + 1))
    with pytest.raises(RoutingError, match="Punkt końcowy"):
        _plan(graph, (50, 0), [(20, 0)], ending=Ending.STALY)
    with pytest.raises(RoutingError, match="Punkt końcowy"):
        _plan(graph, (50, 0), [(20, 0)], end=(0, 50))
