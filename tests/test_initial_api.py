"""Testy endpointów inicjalnego zasilenia bez bazy: pula połączeń i zasilenie są podmieniane na atrapy."""

from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

from spacerownik.api.app import app, get_initial_import, get_pool
from spacerownik.importers.initial import NOT_EMPTY_MESSAGE, ImportStatus, InitialImportState, StepResult


class _FakeResult:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class _FakeConnection:
    def __init__(self, has_data: bool) -> None:
        self._has_data = has_data

    def execute(self, query):
        # is_database_empty: SELECT EXISTS (...) OR EXISTS (...)
        return _FakeResult((self._has_data,))


class FakePool:
    def __init__(self, has_data: bool = False) -> None:
        self._has_data = has_data

    @contextmanager
    def connection(self, timeout=None):
        yield _FakeConnection(self._has_data)


class UnavailablePool:
    def connection(self, timeout=None):
        raise PoolTimeout("brak połączenia z bazą")


class FakeRunner:
    """Atrapa zasilenia: start tylko zmienia stan, bez wątku i importu."""

    def __init__(self) -> None:
        self.state = InitialImportState()
        self.starts = 0

    def start(self, *, wait_for_database_s: float = 0.0) -> bool:
        self.starts += 1
        return self.state.begin()


@pytest.fixture
def client():
    """Klient testowy z podmienionymi zależnościami; bez `with`, więc lifespan się nie uruchamia."""

    def make(pool, runner):
        app.dependency_overrides[get_pool] = lambda: pool
        app.dependency_overrides[get_initial_import] = lambda: runner
        return TestClient(app)

    yield make
    app.dependency_overrides.clear()


def test_start_on_empty_database_returns_202_with_running_state(client):
    runner = FakeRunner()

    response = client(FakePool(), runner).post("/api/import/initial")

    assert response.status_code == 202
    assert response.json()["status"] == "running"
    assert response.json()["started_utc"] is not None
    assert runner.starts == 1


def test_start_on_database_with_data_is_refused(client):
    runner = FakeRunner()

    response = client(FakePool(has_data=True), runner).post("/api/import/initial")

    assert response.status_code == 409
    assert response.json() == {"detail": NOT_EMPTY_MESSAGE}
    assert runner.starts == 0


def test_start_while_running_is_refused(client):
    runner = FakeRunner()
    runner.state.begin()

    response = client(FakePool(), runner).post("/api/import/initial")

    assert response.status_code == 409
    assert response.json() == {"detail": "Zasilenie bazy już trwa."}


def test_start_without_database_returns_503(client):
    response = client(UnavailablePool(), FakeRunner()).post("/api/import/initial")

    assert response.status_code == 503


def test_status_before_any_run_is_idle(client):
    response = client(FakePool(), FakeRunner()).get("/api/import/status")

    assert response.status_code == 200
    assert response.json() == {
        "status": "idle",
        "step": None,
        "pages_done": None,
        "pages_total": None,
        "results": [],
        "message": None,
        "started_utc": None,
        "finished_utc": None,
    }


def test_status_after_run_lists_layer_results(client):
    runner = FakeRunner()
    runner.state.begin()
    runner.state.add_result(StepResult("powiat-2464/dzialki", 83647, 83647, 0, 0, 19.4))
    runner.state.finish(ImportStatus.DONE)

    body = client(FakePool(), runner).get("/api/import/status").json()

    assert body["status"] == "done"
    assert body["results"] == [
        {"name": "powiat-2464/dzialki", "read": 83647, "saved": 83647, "rejected": 0, "warnings": 0, "duration_s": 19.4}
    ]
    assert body["finished_utc"] is not None


def test_openapi_describes_import_endpoints(client):
    paths = client(FakePool(), FakeRunner()).get("/openapi.json").json()["paths"]

    assert "post" in paths["/api/import/initial"]
    assert "get" in paths["/api/import/status"]
