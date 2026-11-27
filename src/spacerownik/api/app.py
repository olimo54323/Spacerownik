"""Aplikacja FastAPI Spacerownika – obiekt `app` uruchamiany przez uvicorn."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, Request, Response
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel

from spacerownik.config import get_settings
from spacerownik.db.pool import create_pool

# Ile sekund /api/health czeka na wolne połączenie z bazą, zanim zgłosi jej niedostępność
HEALTH_DB_TIMEOUT_S = 2.0


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Kod uruchamiany przy starcie (przed `yield`) i zatrzymaniu serwera (po `yield`)."""
    pool = create_pool(get_settings())
    app.state.pool = pool
    try:
        yield
    finally:
        pool.close()


app = FastAPI(
    title="Spacerownik API",
    version="0.1.0",
    description="Dane katastralne i plan ogólny miasta dla widoku 2D i 3D.",
    lifespan=lifespan,
)


def get_pool(request: Request) -> ConnectionPool:
    """Zależność FastAPI: pula połączeń utworzona przy starcie. Testy podmieniają ją na atrapę."""
    return request.app.state.pool


class HealthResponse(BaseModel):
    """Odpowiedź endpointu stanu serwera."""

    status: Literal["ok", "error"]
    database: Literal["ok", "unavailable"]
    postgis: str | None = None


# Zwykłe `def`, nie `async def`: sterownik bazy jest synchroniczny,
# a FastAPI uruchamia takie funkcje w puli wątków
@app.get(
    "/api/health",
    response_model=HealthResponse,
    summary="Stan serwera i bazy danych",
    tags=["system"],
    responses={503: {"model": HealthResponse, "description": "Baza danych nie odpowiada"}},
)
def health(response: Response, pool: Annotated[ConnectionPool, Depends(get_pool)]) -> HealthResponse:
    """Sprawdza połączenie z bazą i zwraca wersję PostGIS; przy niedostępnej bazie kod 503."""
    try:
        with pool.connection(timeout=HEALTH_DB_TIMEOUT_S) as conn:
            postgis = conn.execute("SELECT postgis_lib_version()").fetchone()[0]
    # Python 3.14 (PEP 758): kilka wyjątków w `except` bez nawiasów
    except PoolTimeout, psycopg.Error:
        response.status_code = 503
        return HealthResponse(status="error", database="unavailable")
    return HealthResponse(status="ok", database="ok", postgis=postgis)
