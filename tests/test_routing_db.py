"""Testy grafu tras z bazy: wczytanie sieci z próbki OSM, trasa i odświeżenie grafu po zmianie sieci."""

from pathlib import Path

import psycopg
import pytest

from spacerownik.config import get_settings
from spacerownik.importers.load import load_osm_roads
from spacerownik.importers.sources import OsmSource
from spacerownik.routing.graph import GraphCache, load_graph
from spacerownik.routing.search import Metric, route, snap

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


def test_graph_from_database_has_only_passable_edges_and_restrictions(connection):
    graph = load_graph(connection)

    # 10 krawędzi próbki bez drogi prywatnej 103
    assert len(graph.edges) == 9
    assert 103 not in {edge.id_drogi for edge in graph.edges}
    assert graph.edges[0].geom.geom_type == "LineString"
    assert len(graph.way_restrictions) == 1
    assert graph.banned and graph.only


def test_route_on_graph_from_database(connection):
    graph = load_graph(connection)

    found = route(graph, snap(graph, *graph.nodes[1]), snap(graph, *graph.nodes[9]), Metric.CZAS)

    assert found.ways == [101, 104, 106]
    assert found.length_m == pytest.approx(272, abs=5)


def test_cache_reloads_graph_after_network_changes(connection):
    cache = GraphCache()

    first = cache.get(connection)
    again = cache.get(connection)
    # Zakaz 204 (z ronda w prawo na aleję) to jedyna zabroniona para w węźle 3
    connection.execute("DELETE FROM spacerownik.droga_zakaz WHERE id_relacji = 204")
    changed = cache.get(connection)

    assert again is first
    assert changed is not first
    assert len(changed.banned) < len(first.banned)
