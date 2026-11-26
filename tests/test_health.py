"""Testy endpointu /api/health."""

from fastapi.testclient import TestClient

from spacerownik.api.app import app

# TestClient wywołuje aplikację bezpośrednio w procesie testu, bez uruchamiania serwera
client = TestClient(app)


def test_health_returns_ok():
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
