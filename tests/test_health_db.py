"""Test /api/health na prawdziwej bazie PostGIS (wymaga działającej bazy)."""

import pytest
from fastapi.testclient import TestClient

from spacerownik.api.app import app

pytestmark = pytest.mark.db


def test_health_reports_postgis_from_real_database(database):
    # `with` uruchamia lifespan: powstaje prawdziwa pula połączeń z ustawień (.env lub zmienne środowiskowe)
    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["postgis"]
