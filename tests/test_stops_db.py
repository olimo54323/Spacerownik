"""Test kolejności przystanków na grafie z bazy (próbka OSM)."""

from pathlib import Path

import psycopg
import pytest

from spacerownik.config import get_settings
from spacerownik.importers.load import load_osm_roads
from spacerownik.importers.sources import OsmSource
from spacerownik.routing.graph import load_graph
from spacerownik.routing.search import Metric, NoRouteError, snap
from spacerownik.routing.stops import plan_stops

pytestmark = pytest.mark.db

SAMPLE = Path(__file__).parent / "data" / "osm_drogi.json"
SOURCE = OsmSource(
    url="https://overpass.example.com/api/interpreter",
    area_relation=2831099,
    highway=("motorway", "primary", "tertiary", "residential", "service", "living_street"),
)


@pytest.fixture
def connection(database):
    """Połączenie z otwartą transakcją wycofywaną po teście; sieć z próbki OSM zamiast prawdziwej."""
    with psycopg.connect(get_settings().conninfo) as conn:
        conn.execute("SELECT 1")
        load_osm_roads(conn, SAMPLE, SOURCE)
        yield conn
        conn.rollback()


def test_stops_on_sample_network_are_ordered_no_worse_than_user_orders(connection):
    graph = load_graph(connection)
    start = snap(graph, *graph.nodes[1])
    # Węzeł 9 i środek ulicy Strefowej (106), obie na trasie z węzła 1
    middle = next(edge for edge in graph.edges if edge.id_drogi == 106).geom.interpolate(0.5, normalized=True)
    stops = [snap(graph, *graph.nodes[9]), snap(graph, middle.x, middle.y)]

    optimized = plan_stops(graph, start, stops, metric=Metric.DLUGOSC)
    user_lengths = []
    for order in ([0, 1], [1, 0]):
        try:
            kept = plan_stops(graph, start, [stops[i] for i in order], metric=Metric.DLUGOSC, optimize=False)
        except NoRouteError:
            continue
        user_lengths.append(kept.length_m)

    assert sorted(optimized.order) == [0, 1]
    assert len(optimized.legs) == 2
    assert optimized.length_m == pytest.approx(sum(leg.length_m for leg in optimized.legs))
    assert optimized.length_m <= min(user_lengths) + 1e-6
