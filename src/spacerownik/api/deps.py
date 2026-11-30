"""Zależności FastAPI wspólne dla endpointów: pula połączeń, zasilenie bazy i graf sieci drogowej utworzone przy
starcie aplikacji."""

from fastapi import Request
from psycopg_pool import ConnectionPool

from spacerownik.importers.initial import InitialImportRunner
from spacerownik.routing.graph import GraphCache

# Ile sekund endpoint czeka na wolne połączenie z bazą, zanim zgłosi jej niedostępność
DB_TIMEOUT_S = 2.0


def get_pool(request: Request) -> ConnectionPool:
    """Zależność FastAPI: pula połączeń utworzona przy starcie. Testy podmieniają ją na atrapę."""
    return request.app.state.pool


def get_initial_import(request: Request) -> InitialImportRunner:
    """Zależność FastAPI: zasilenie bazy utworzone przy starcie. Testy podmieniają je na atrapę."""
    return request.app.state.initial_import


def get_graph_cache(request: Request) -> GraphCache:
    """Zależność FastAPI: graf sieci drogowej w pamięci utworzony przy starcie. Testy podmieniają go na atrapę."""
    return request.app.state.graph_cache
