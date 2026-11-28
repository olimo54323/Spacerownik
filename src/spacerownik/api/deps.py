"""Zależności FastAPI wspólne dla endpointów: pula połączeń i zasilenie bazy utworzone przy starcie aplikacji."""

from fastapi import Request
from psycopg_pool import ConnectionPool

from spacerownik.importers.initial import InitialImportRunner

# Ile sekund endpoint czeka na wolne połączenie z bazą, zanim zgłosi jej niedostępność
DB_TIMEOUT_S = 2.0


def get_pool(request: Request) -> ConnectionPool:
    """Zależność FastAPI: pula połączeń utworzona przy starcie. Testy podmieniają ją na atrapę."""
    return request.app.state.pool


def get_initial_import(request: Request) -> InitialImportRunner:
    """Zależność FastAPI: zasilenie bazy utworzone przy starcie. Testy podmieniają je na atrapę."""
    return request.app.state.initial_import
