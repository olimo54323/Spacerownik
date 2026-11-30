"""Testy endpointu POST /api/route bez bazy: graf z próbki OSM (prawdziwe współrzędne WGS 84) podstawiony
za cache grafu, pula połączeń zastąpiona atrapą."""

from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

from spacerownik.api import route as route_api
from spacerownik.api.app import app, get_pool
from spacerownik.api.deps import get_graph_cache
from spacerownik.importers.osm import build_road_network, read_overpass
from spacerownik.importers.report import ImportReport
from spacerownik.routing.graph import RoadGraph
from spacerownik.routing.stops import MAX_STOPS

SAMPLE = Path(__file__).parent / "data" / "osm_drogi.json"
CLASSES = ("motorway", "primary", "tertiary", "residential", "service", "living_street")
# Węzły próbki OSM (lon, lat)
NODE_1 = {"lon": 19.120, "lat": 50.810}
NODE_7 = {"lon": 19.1225, "lat": 50.8105}
NODE_9 = {"lon": 19.122, "lat": 50.811}


def _sample_graph() -> RoadGraph:
    network = build_road_network(read_overpass(SAMPLE), CLASSES, ImportReport())
    return RoadGraph.build(network.krawedzie, network.zakazy)


GRAPH = _sample_graph()


class FakePool:
    @contextmanager
    def connection(self, timeout=None):
        yield object()


class UnavailablePool:
    def connection(self, timeout=None):
        raise PoolTimeout("brak połączenia z bazą")


class FakeCache:
    def __init__(self, graph: RoadGraph) -> None:
        self.graph = graph

    def get(self, conn) -> RoadGraph:
        return self.graph


@pytest.fixture
def client():
    def make(pool=None, graph=GRAPH):
        app.dependency_overrides[get_pool] = lambda: pool or FakePool()
        app.dependency_overrides[get_graph_cache] = lambda: FakeCache(graph)
        return TestClient(app)

    yield make
    app.dependency_overrides.clear()


def _post(client, **body):
    return client().post("/api/route", json={"start": NODE_1, **body})


def test_route_to_one_stop_has_streets_and_geometry_in_wgs84(client):
    response = _post(client, przystanki=[NODE_9], metryka="dlugosc")

    assert response.status_code == 200
    body = response.json()
    assert (body["kolejnosc"], body["metoda"]) == ([0], "dokladna")
    (leg,) = body["odcinki"]
    assert leg["ulice"] == ["Aleja Testowa", "Rondo Próbne", "Ulica Strefowa"]
    assert leg["geometria"]["type"] == "LineString"
    assert leg["geometria"]["coordinates"][0] == [pytest.approx(19.120, abs=1e-6), pytest.approx(50.810, abs=1e-6)]
    assert leg["geometria"]["coordinates"][-1] == [pytest.approx(19.122, abs=1e-6), pytest.approx(50.811, abs=1e-6)]
    assert body["dlugosc_m"] == pytest.approx(leg["dlugosc_m"], abs=0.1)
    assert body["czas_s"] > 0
    assert body["start"]["odleglosc_m"] == pytest.approx(0, abs=0.1)
    assert body["koniec"] is None


def test_optimized_order_is_not_longer_than_user_order(client):
    kept = _post(client, przystanki=[NODE_9, NODE_7], metryka="dlugosc", optymalizuj=False).json()
    optimized = _post(client, przystanki=[NODE_9, NODE_7], metryka="dlugosc").json()

    assert (kept["kolejnosc"], kept["metoda"]) == ([0, 1], "uzytkownika")
    assert (sorted(optimized["kolejnosc"]), optimized["metoda"]) == ([0, 1], "dokladna")
    assert len(optimized["odcinki"]) == len(optimized["przystanki"]) == 2
    assert optimized["dlugosc_m"] <= kept["dlugosc_m"]


def test_fixed_end_adds_last_leg_to_end_point(client):
    body = _post(client, przystanki=[NODE_7], koniec=NODE_9, zakonczenie="staly").json()

    assert len(body["odcinki"]) == 2
    assert body["koniec"]["odleglosc_m"] == pytest.approx(0, abs=0.1)
    assert body["odcinki"][-1]["geometria"]["coordinates"][-1] == [
        pytest.approx(19.122, abs=1e-6),
        pytest.approx(50.811, abs=1e-6),
    ]


@pytest.mark.parametrize(
    ("optimize", "message"),
    [(False, "Brak przejazdu: przystanek 1 → start."), (True, "Nie da się przejechać przez wszystkie przystanki")],
)
def test_return_to_start_without_route_is_422(client, optimize, message):
    # Z węzła 9 nie ma powrotu: rondo nie pozwala skręcić w aleję (zakaz 204), a ulica Pod Prąd kończy się ślepo
    response = _post(client, przystanki=[NODE_9], zakonczenie="powrot", optymalizuj=optimize)

    assert response.status_code == 422
    assert response.json()["detail"].startswith(message)


def test_point_far_from_roads_is_422_with_point_name(client):
    response = _post(client, przystanki=[NODE_9, {"lon": 19.2, "lat": 50.9}])

    assert response.status_code == 422
    assert response.json()["detail"].startswith("Przystanek 2: Punkt jest")


def test_missing_road_network_is_422(client):
    response = client(graph=RoadGraph.build([])).post("/api/route", json={"start": NODE_1, "przystanki": [NODE_9]})

    assert response.status_code == 422
    assert response.json()["detail"] == route_api.NO_NETWORK_MESSAGE


def test_second_route_during_calculation_is_409(client):
    route_api._LOCK.acquire()
    try:
        response = _post(client, przystanki=[NODE_9])
    finally:
        route_api._LOCK.release()

    assert response.status_code == 409
    assert response.json()["detail"] == route_api.BUSY_MESSAGE
    assert _post(client, przystanki=[NODE_9]).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"przystanki": []},
        {"przystanki": [NODE_9] * (MAX_STOPS + 1)},
        {"przystanki": [{"lon": 200, "lat": 50.8}]},
        {"przystanki": [NODE_9], "metryka": "predkosc"},
        {"przystanki": [NODE_9], "zakonczenie": "staly"},
        {"przystanki": [NODE_9], "koniec": NODE_7},
    ],
)
def test_invalid_request_is_422(client, body):
    response = _post(client, **body)

    assert response.status_code == 422


def test_unavailable_database_is_503_and_releases_lock(client):
    response = client(UnavailablePool()).post("/api/route", json={"start": NODE_1, "przystanki": [NODE_9]})

    assert response.status_code == 503
    assert _post(client, przystanki=[NODE_9]).status_code == 200


def test_openapi_describes_route_endpoint(client):
    paths = client().get("/openapi.json").json()["paths"]

    assert "post" in paths["/api/route"]
