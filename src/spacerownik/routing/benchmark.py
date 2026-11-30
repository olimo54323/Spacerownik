"""Pomiar wydajności tras na sieci drogowej z bazy: wczytanie grafu, trasy A* i przeszukania do wielu celów.

Uruchomienie: `python -m spacerownik.routing.benchmark [--pairs N] [--targets N] [--seed S]`. Punkty to środki
losowych krawędzi największej składowej sieci (stałe ziarno, więc kolejne pomiary są porównywalne). Czas
przeszukania do wielu celów mówi, ile kosztuje wiersz macierzy odległości przystanków, a więc ile przystanków
może przyjąć planowanie trasy.
"""

import argparse
import random
import statistics
import sys
from collections.abc import Sequence
from time import perf_counter

import psycopg

from spacerownik.config import get_settings
from spacerownik.routing.graph import RoadGraph, load_graph
from spacerownik.routing.search import Metric, NoRouteError, Snap, route, route_many, snap


def _random_snaps(graph: RoadGraph, count: int, rng: random.Random) -> list[Snap]:
    snaps = []
    for edge_index in rng.sample(graph.snap_edges, count):
        middle = graph.edges[edge_index].geom.interpolate(0.5, normalized=True)
        snaps.append(snap(graph, middle.x, middle.y))
    return snaps


def _summary(name: str, times: list[float]) -> str:
    return (
        f"{name}: mediana {statistics.median(times) * 1000:.0f} ms, najdłużej {max(times) * 1000:.0f} ms"
        f" ({len(times)} pomiarów)"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m spacerownik.routing.benchmark", description="Pomiar wydajności tras na sieci z bazy."
    )
    parser.add_argument("--pairs", type=int, default=20, help="liczba tras A* między losowymi punktami")
    parser.add_argument("--targets", type=int, default=25, help="liczba celów przeszukania do wielu celów")
    parser.add_argument("--seed", type=int, default=1, help="ziarno losowania punktów")
    args = parser.parse_args(argv)

    started = perf_counter()
    with psycopg.connect(get_settings().conninfo) as conn:
        graph = load_graph(conn)
    load_s = perf_counter() - started
    print(
        f"graf: krawędzie {len(graph.edges)}, łuki {len(graph.arcs)}, węzły {len(graph.nodes)}, zakazy przez węzeł"
        f" {len(graph.banned)} par i {len(graph.only)} nakazów, przez drogi {len(graph.way_restrictions)};"
        f" wczytanie {load_s:.2f} s"
    )
    if len(graph.snap_edges) < 2:
        print("Za mało dróg do pomiaru (import: spacerownik-import osm).", file=sys.stderr)
        return 1

    rng = random.Random(args.seed)
    for metric in Metric:
        times, lengths, missing = [], [], 0
        for _ in range(args.pairs):
            start, target = _random_snaps(graph, 2, rng)
            begin = perf_counter()
            try:
                lengths.append(route(graph, start, target, metric).length_m)
            except NoRouteError:
                missing += 1
            times.append(perf_counter() - begin)
        mean = statistics.fmean(lengths) if lengths else 0.0
        extra = f", bez przejazdu: {missing}" if missing else ""
        print(f"{_summary(f'trasa A* ({metric.value})', times)}, średnio {mean:.0f} m{extra}")

    count = min(args.targets, len(graph.snap_edges) - 1)
    times = []
    for _ in range(5):
        start, *targets = _random_snaps(graph, count + 1, rng)
        begin = perf_counter()
        route_many(graph, start, targets, Metric.CZAS)
        times.append(perf_counter() - begin)
    print(_summary(f"przeszukanie do {count} celów (czas)", times))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
