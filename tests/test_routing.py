"""Testy tras na małych sieciach w pamięci (bez bazy): kierunki jazdy, zakazy skrętu, metryki i przyciąganie.

Siatka testowa (metry, węzły w nawiasach, drogi to numery przy odcinkach):

    (4) ---3--- (5) -------4------- (6)
     |           |                   |
     5           6                   7
     |           |                   |
    (1) ---1--- (2) -------2------- (3)
"""

from pathlib import Path

import pytest
from shapely import LineString

from spacerownik.importers.osm import DrogaKrawedz, DrogaZakaz, build_road_network, read_overpass
from spacerownik.importers.report import ImportReport
from spacerownik.routing.graph import RoadGraph
from spacerownik.routing.search import Metric, NoRouteError, SnapError, route, route_many, snap

NODES = {1: (0.0, 0.0), 2: (100.0, 0.0), 3: (250.0, 0.0), 4: (0.0, 100.0), 5: (100.0, 100.0), 6: (250.0, 100.0)}
WAYS = {1: (1, 2), 2: (2, 3), 3: (4, 5), 4: (5, 6), 5: (1, 4), 6: (2, 5), 7: (3, 6)}
SAMPLE = Path(__file__).parent / "data" / "osm_drogi.json"


def _edge(way, a, b, *, coords=None, przod=True, tyl=True, kmh=50, przejazd=True) -> DrogaKrawedz:
    line = LineString(coords or [NODES[a], NODES[b]])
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
        predkosc_kmh=kmh,
        zrodlo_predkosci="klasa",
        przejazd=przejazd,
        dlugosc_m=round(line.length, 2),
        geom=line,
    )


def _grid(changes: dict[int, dict] | None = None) -> list[DrogaKrawedz]:
    changes = changes or {}
    return [_edge(way, a, b, **changes.get(way, {})) for way, (a, b) in WAYS.items()]


def _route(edges, start, target, zakazy=(), metric=Metric.DLUGOSC):
    graph = RoadGraph.build(edges, zakazy)
    return route(graph, snap(graph, *start), snap(graph, *target), metric)


def test_shortest_route_with_geometry_streets_and_time():
    found = _route(_grid(), (50, 0), (150, 100))

    assert found.ways == [1, 6, 4]
    assert found.streets == ["Ulica 1", "Ulica 6", "Ulica 4"]
    assert found.length_m == pytest.approx(200)
    assert found.time_s == pytest.approx(200 / (50 / 3.6))
    assert found.coords == [(50, 0), (100, 0), (100, 100), (150, 100)]


def test_one_way_road_is_driven_only_in_its_direction():
    # Droga 6 tylko z góry na dół (5 → 2)
    edges = _grid({6: {"przod": False}})

    up = _route(edges, (50, 0), (150, 100))
    down = _route(edges, (150, 100), (50, 0))

    assert (up.ways, up.length_m) == ([1, 5, 3, 4], pytest.approx(300))
    assert (down.ways, down.length_m) == ([4, 6, 1], pytest.approx(200))


def test_road_closed_to_cars_is_not_used():
    found = _route(_grid({6: {"przejazd": False}}), (50, 0), (150, 100))

    assert (found.ways, found.length_m) == ([1, 5, 3, 4], pytest.approx(300))


def test_turn_ban_via_node_forces_detour():
    ban = DrogaZakaz(1, "no_left_turn", 1, 2, None, 6)

    found = _route(_grid(), (50, 0), (150, 100), [ban])

    assert (found.ways, found.length_m) == ([1, 5, 3, 4], pytest.approx(300))


def test_only_straight_on_via_node_allows_only_target_road():
    # Droga 1 jednokierunkowa (1 → 2), więc nie da się zawrócić do węzła 1
    edges = _grid({1: {"tyl": False}})
    only = DrogaZakaz(1, "only_straight_on", 1, 2, None, 2)

    free = _route(edges, (50, 0), (150, 100))
    forced = _route(edges, (50, 0), (150, 100), [only])

    assert free.ways == [1, 6, 4]
    assert (forced.ways, forced.length_m) == ([1, 2, 7, 4], pytest.approx(400))


def test_turn_ban_via_way_is_observed_along_via_road():
    # Zakaz z drogi 4 przez drogę 6 na drogę 2; droga 7 tylko w górę (3 → 6)
    edges = _grid({7: {"tyl": False}})
    ban = DrogaZakaz(9, "no_u_turn", 4, None, [6], 2)

    free = _route(edges, (200, 100), (200, 0))
    forced = _route(edges, (200, 100), (200, 0), [ban])

    assert (free.ways, free.length_m) == ([4, 6, 2], pytest.approx(300))
    assert (forced.ways, forced.length_m) == ([4, 3, 5, 1, 2], pytest.approx(500))


def test_only_via_way_forbids_other_exits():
    edges = _grid({7: {"tyl": False}})
    # Z drogi 4 przez drogę 6 tylko na drogę 1: droga 2 (krótsza) zabroniona
    only = DrogaZakaz(9, "only_left_turn", 4, None, [6], 1)

    found = _route(edges, (200, 100), (200, 0), [only])

    assert found.ways == [4, 3, 5, 1, 2]


def test_target_ahead_on_start_road_is_reached_directly_and_behind_by_loop():
    edges = _grid({1: {"tyl": False}})

    ahead = _route(edges, (20, 0), (80, 0))
    behind = _route(edges, (80, 0), (20, 0))

    assert (ahead.ways, ahead.length_m, ahead.coords) == ([1], pytest.approx(60), [(20, 0), (80, 0)])
    assert (behind.ways, behind.length_m) == ([1, 6, 3, 5, 1], pytest.approx(340))


def test_no_route_on_dead_end_one_way():
    edges = [_edge(1, 1, 2, tyl=False)]

    with pytest.raises(NoRouteError):
        _route(edges, (80, 0), (20, 0))


def test_length_and_time_metrics_choose_different_roads():
    edges = [
        _edge(1, 1, 2, kmh=10),
        _edge(2, 1, 7, coords=[(0, 0), (50, 80)], kmh=100),
        _edge(3, 7, 2, coords=[(50, 80), (100, 0)], kmh=100),
    ]

    shortest = _route(edges, (0, 0), (100, 0), metric=Metric.DLUGOSC)
    fastest = _route(edges, (0, 0), (100, 0), metric=Metric.CZAS)

    assert (shortest.ways, shortest.length_m) == ([1], pytest.approx(100))
    assert fastest.ways == [2, 3]
    assert fastest.time_s < shortest.time_s


def test_route_many_finds_each_target_in_one_search():
    edges = _grid({6: {"przod": False}})
    graph = RoadGraph.build(edges)
    start = snap(graph, 50, 0)

    found = route_many(graph, start, [snap(graph, 150, 100), snap(graph, 200, 0), snap(graph, 20, 0)])

    assert [route.length_m for route in found] == [pytest.approx(300), pytest.approx(150), pytest.approx(30)]


def test_snap_uses_largest_component_and_distance_limit():
    island = _edge(99, 98, 97, coords=[(1000, 1000), (1100, 1000)])
    graph = RoadGraph.build([*_grid(), island])

    snapped = snap(graph, 1050, 1010, max_distance_m=5000)

    assert graph.edges[snapped.edge].id_drogi != 99
    with pytest.raises(SnapError, match="od najbliższej drogi"):
        snap(graph, 1050, 1010)
    with pytest.raises(SnapError, match="Brak sieci drogowej"):
        snap(RoadGraph.build([]), 0, 0)


def test_snap_projects_point_on_road():
    graph = RoadGraph.build(_grid())

    snapped = snap(graph, 40, 7)

    assert graph.edges[snapped.edge].id_drogi == 1
    assert (snapped.offset_m, snapped.point, snapped.distance_m) == (pytest.approx(40), (40, 0), pytest.approx(7))


def test_sample_network_respects_roundabout_private_road_and_turn_restrictions():
    classes = ("motorway", "primary", "tertiary", "residential", "service")
    network = build_road_network(read_overpass(SAMPLE), classes, ImportReport())
    graph = RoadGraph.build(network.krawedzie, network.zakazy)

    # Droga prywatna 103 poza grafem, rondo 104 tylko zgodnie z kolejnością węzłów
    assert 103 not in {edge.id_drogi for edge in graph.edges}
    assert all(arc.forward for arc in graph.arcs if arc.way == 104)
    found = route(graph, snap(graph, *graph.nodes[1]), snap(graph, *graph.nodes[9]))
    # Z alei 101 w węźle 2 tylko prosto (nakaz 202), dalej rondem i ulicą Strefową
    assert found.ways == [101, 104, 106]
    assert found.streets == ["Aleja Testowa", "Rondo Próbne", "Ulica Strefowa"]
