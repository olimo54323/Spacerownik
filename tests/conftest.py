"""Wspólne fixture testów (pytest wczytuje ten plik automatycznie)."""

import os

import psycopg
import pytest

from spacerownik.config import get_settings

# Testy uruchamiające lifespan (TestClient z `with`) nie mogą zasilać bazy, nawet gdy .env włącza zasilenie
# przy starcie; zmienna środowiskowa ma pierwszeństwo przed .env
os.environ["SPACEROWNIK_INITIAL_IMPORT"] = "false"


@pytest.fixture
def database():
    """Sprawdza, czy baza z ustawień odpowiada.

    Lokalnie brak bazy pomija test (SKIPPED). W GitHub Actions, gdzie GitHub ustawia zmienną `CI`,
    brak bazy jest błędem – inaczej awaria serwisu bazy przeszłaby niezauważona.
    """
    settings = get_settings()
    try:
        with psycopg.connect(settings.conninfo, connect_timeout=3):
            pass
    except psycopg.OperationalError as error:
        message = f"Baza {settings.postgres_host}:{settings.postgres_port} nie odpowiada: {error}"
        if os.environ.get("CI"):
            pytest.fail(message)
        pytest.skip(f"{message}. Uruchom bazę: docker compose up -d db")
