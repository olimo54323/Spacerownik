"""Test e2e: aplikacja i baza uruchomione przez Docker Compose, zapytania HTTP z zewnątrz.

Adres aplikacji podaje zmienna SPACEROWNIK_E2E_URL (np. http://localhost:8000); bez niej moduł jest pomijany.
"""

import json
import os
import time
import urllib.error
import urllib.request

import pytest

pytestmark = pytest.mark.e2e

BASE_URL = os.environ.get("SPACEROWNIK_E2E_URL", "").rstrip("/")
# Ile sekund czekamy, aż aplikacja po starcie kontenerów odpowie poprawnie
STARTUP_TIMEOUT_S = 30.0

if not BASE_URL:
    pytest.skip(
        "Brak SPACEROWNIK_E2E_URL – test e2e wymaga aplikacji uruchomionej przez docker compose",
        allow_module_level=True,
    )


def _get(path: str) -> tuple[int, bytes, str]:
    """GET pod adresem aplikacji: kod HTTP, treść i typ treści (także dla odpowiedzi z kodem błędu)."""
    try:
        with urllib.request.urlopen(BASE_URL + path, timeout=10) as response:
            return response.status, response.read(), response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as error:
        # urlopen zgłasza wyjątek dla kodów 4xx/5xx; zwracamy je jak zwykłą odpowiedź
        return error.code, error.read(), error.headers.get("Content-Type", "")


def test_health_reports_database_and_postgis():
    # Aplikacja może jeszcze startować lub łączyć się z bazą, więc ponawiamy zapytanie do limitu czasu
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while True:
        try:
            status, body, _ = _get("/api/health")
        except OSError:
            status, body = None, b""  # serwer jeszcze nie przyjmuje połączeń
        if status == 200 or time.monotonic() > deadline:
            break
        time.sleep(1)

    assert status == 200, f"/api/health: {status} {body!r}"
    payload = json.loads(body)
    assert payload["status"] == "ok"
    assert payload["database"] == "ok"
    assert payload["postgis"]
    # Obraz instaluje pakiet (pip install .), więc wersja pochodzi z metadanych, a nie z wartości zastępczej
    assert payload["wersja"] and payload["wersja"] != "dev"


def test_openapi_describes_health_endpoint():
    status, body, _ = _get("/openapi.json")

    assert status == 200
    assert "/api/health" in json.loads(body)["paths"]


def test_docs_page_is_served():
    status, _, content_type = _get("/docs")

    assert status == 200
    assert content_type.startswith("text/html")
