"""Testy endpointu /api/health bez prawdziwej bazy: pula połączeń jest podmieniana na atrapę."""

import tomllib
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from psycopg_pool import PoolTimeout

from spacerownik.api.app import VERSION, app, get_pool


class _FakeResult:
    def __init__(self, row):
        self._row = row

    def fetchone(self):
        return self._row


class _FakeConnection:
    def execute(self, query):
        return _FakeResult(("3.7.0",))


class WorkingPool:
    """Atrapa puli, której baza odpowiada wersją PostGIS 3.7.0."""

    @contextmanager
    def connection(self, timeout=None):
        yield _FakeConnection()


class UnavailablePool:
    """Atrapa puli, która nie doczekała się połączenia z bazą."""

    def connection(self, timeout=None):
        raise PoolTimeout("brak połączenia z bazą")


@pytest.fixture
def client_with_pool():
    """Klient testowy z podmienioną zależnością get_pool.

    TestClient użyty bez `with` nie uruchamia `lifespan`, więc prawdziwa pula nie powstaje.
    """

    def make(pool):
        app.dependency_overrides[get_pool] = lambda: pool
        return TestClient(app)

    yield make
    app.dependency_overrides.clear()


def test_health_returns_ok_when_database_responds(client_with_pool):
    response = client_with_pool(WorkingPool()).get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "postgis": "3.7.0", "wersja": VERSION}


def test_health_returns_503_when_database_unavailable(client_with_pool):
    response = client_with_pool(UnavailablePool()).get("/api/health")

    assert response.status_code == 503
    assert response.json() == {"status": "error", "database": "unavailable", "postgis": None, "wersja": VERSION}


def test_version_comes_from_pyproject_in_health_and_openapi():
    # Wersję zmienia się tylko w pyproject.toml; pakiet zainstalowany (pip install -e) ma ją w metadanych
    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))

    assert VERSION == pyproject["project"]["version"]
    assert app.version == VERSION
