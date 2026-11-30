"""Test e2e tras: interfejs panelu Trasa i jazdy, POST /api/route na sieci z próbki OSM i import dróg z pliku
(PUT /api/import/file/osm, zakładka Dane) w aplikacji z Docker Compose.

Adres aplikacji podaje zmienna SPACEROWNIK_E2E_URL; bez niej moduł jest pomijany. Sieć drogowa z próbki
tests/data/osm_drogi.json trafia do bazy przy zasileniu w CI; przy bazie bez niej (pustej albo z prawdziwymi drogami)
testy tras są pomijane. Import z pliku usuwa drogi z bazy i wgrywa próbkę ponownie, dlatego działa tylko przy
SPACEROWNIK_E2E_IMPORT=1 (w CI); kończy się z tą samą siecią, od której zaczął.
"""

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

import psycopg
import pytest

from spacerownik.config import get_settings

pytestmark = pytest.mark.e2e

BASE_URL = os.environ.get("SPACEROWNIK_E2E_URL", "").rstrip("/")
if not BASE_URL:
    pytest.skip(
        "Brak SPACEROWNIK_E2E_URL – test e2e wymaga aplikacji uruchomionej przez docker compose",
        allow_module_level=True,
    )

ROOT = Path(__file__).parents[2]
SAMPLE = ROOT / "tests" / "data" / "osm_drogi.json"
IMPORT_TIMEOUT_S = 60.0
# Sieć z próbki: węzły, krawędzie i zakazy skrętu
SAMPLE_ROADS = (10, 10, 6)
# Węzły próbki OSM (lon, lat)
NODE_1 = {"lon": 19.120, "lat": 50.810}
NODE_7 = {"lon": 19.1225, "lat": 50.8105}
NODE_9 = {"lon": 19.122, "lat": 50.811}


def _request(method: str, path: str, body: bytes | None = None, content_type: str = "application/json"):
    """Żądanie pod adresem aplikacji: kod HTTP i treść (JSON albo tekst), także dla odpowiedzi z kodem błędu."""
    headers = {"Content-Type": content_type} if body is not None else {}
    request = urllib.request.Request(BASE_URL + path, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, raw.decode("utf-8")


def _route(**body):
    return _request("POST", "/api/route", json.dumps({"start": NODE_1, **body}).encode("utf-8"))


def _roads_in_database() -> tuple[int, int, int]:
    with psycopg.connect(get_settings().conninfo) as conn:
        return conn.execute(
            "SELECT (SELECT count(*) FROM spacerownik.droga_wezel), (SELECT count(*) FROM spacerownik.droga_krawedz),"
            " (SELECT count(*) FROM spacerownik.droga_zakaz)"
        ).fetchone()


@pytest.fixture(scope="module")
def sample_roads() -> None:
    """Sieć z próbki w bazie: bez niej testy tras są pomijane (pusta baza albo prawdziwe drogi)."""
    status, data = _request("GET", "/api/data/status")
    counts = (data.get("drogi_krawedzie"), data.get("drogi_zakazy")) if status == 200 else None
    if counts != SAMPLE_ROADS[1:]:
        pytest.skip(f"Brak sieci z próbki OSM w bazie (krawędzie i zakazy: {counts}) – testy wymagają bazy z próbek")


def test_interface_has_route_panel_and_drive_bar():
    _, page = _request("GET", "/")
    _, script = _request("GET", "/app.js")
    _, openapi = _request("GET", "/openapi.json")

    for element_id in ("route-start", "drive-info", "drive-pause"):
        assert f'id="{element_id}"' in page, element_id
    assert '"/api/route"' in script and '"Jedź trasą"' in script
    assert "post" in openapi["paths"]["/api/route"]


def test_route_on_sample_network_follows_turn_restrictions(sample_roads):
    status, body = _route(przystanki=[NODE_9], metryka="dlugosc")

    assert status == 200, body
    (leg,) = body["odcinki"]
    # Z alei w węźle 2 tylko prosto (nakaz), dalej rondem i ulicą Strefową
    assert leg["ulice"] == ["Aleja Testowa", "Rondo Próbne", "Ulica Strefowa"]
    assert leg["geometria"]["coordinates"][0] == [pytest.approx(19.120, abs=1e-6), pytest.approx(50.810, abs=1e-6)]
    assert leg["geometria"]["coordinates"][-1] == [pytest.approx(19.122, abs=1e-6), pytest.approx(50.811, abs=1e-6)]
    assert body["dlugosc_m"] > 0 and body["czas_s"] > 0


def test_optimized_order_is_not_longer_than_user_order(sample_roads):
    _, kept = _route(przystanki=[NODE_9, NODE_7], metryka="dlugosc", optymalizuj=False)
    status, optimized = _route(przystanki=[NODE_9, NODE_7], metryka="dlugosc")

    assert status == 200, optimized
    assert (kept["kolejnosc"], kept["metoda"]) == ([0, 1], "uzytkownika")
    assert (sorted(optimized["kolejnosc"]), optimized["metoda"]) == ([0, 1], "dokladna")
    assert optimized["dlugosc_m"] <= kept["dlugosc_m"]


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        # Z węzła 9 nie ma powrotu: rondo nie pozwala skręcić w aleję, a ulica Pod Prąd kończy się ślepo
        ({"przystanki": [NODE_9], "zakonczenie": "powrot"}, "Nie da się przejechać"),
        ({"przystanki": [{"lon": 19.2, "lat": 50.9}]}, "Przystanek 1: Punkt jest"),
        ({"przystanki": []}, None),
    ],
)
def test_route_errors_are_422(sample_roads, body, detail):
    status, response = _route(**body)

    assert status == 422, response
    if detail:
        assert response["detail"].startswith(detail)


def _wait_for_import() -> dict:
    deadline = time.monotonic() + IMPORT_TIMEOUT_S
    while True:
        _, body = _request("GET", "/api/import/status")
        if body["status"] != "running" or time.monotonic() > deadline:
            return body
        time.sleep(1)


def _upload_roads() -> tuple[int, dict | str]:
    return _request("PUT", "/api/import/file/osm?nazwa=drogi.json", SAMPLE.read_bytes(), "application/octet-stream")


@pytest.mark.skipif(
    os.environ.get("SPACEROWNIK_E2E_IMPORT") != "1",
    reason="Brak SPACEROWNIK_E2E_IMPORT=1 – test usuwa drogi z bazy i wgrywa próbkę ponownie",
)
def test_roads_file_is_imported_only_into_empty_dataset(sample_roads):
    # Plik zapisuje aplikacja w kontenerze (inny użytkownik niż właściciel katalogu na komputerze z testem)
    osm_dir = ROOT / get_settings().osm_dir
    osm_dir.mkdir(parents=True, exist_ok=True)
    osm_dir.chmod(0o777)

    refused_status, refused = _upload_roads()
    with psycopg.connect(get_settings().conninfo) as conn:
        for table in ("droga_zakaz", "droga_krawedz", "droga_wezel"):
            conn.execute(f"DELETE FROM spacerownik.{table}")
    # Graf w pamięci aplikacji wczytuje pustą sieć, a po imporcie – nową
    no_network_status, no_network = _route(przystanki=[NODE_9])
    status, started = _upload_roads()
    finished = _wait_for_import()

    assert refused_status == 409, refused
    assert refused["detail"] == "Zbiór drogi OSM ma już dane w bazie."
    assert no_network_status == 422 and no_network["detail"].startswith("Brak sieci drogowej"), no_network
    assert status == 202, started
    assert (finished["status"], finished["kind"]) == ("done", "osm"), finished
    assert _roads_in_database() == SAMPLE_ROADS
    route_status, route = _route(przystanki=[NODE_9])
    assert route_status == 200, route
