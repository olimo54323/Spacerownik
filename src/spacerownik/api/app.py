"""Aplikacja FastAPI Spacerownika – obiekt `app` uruchamiany przez uvicorn."""

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(
    title="Spacerownik API",
    version="0.1.0",
    description="Dane katastralne i plan ogólny miasta dla widoku 2D i 3D.",
)


class HealthResponse(BaseModel):
    """Odpowiedź endpointu stanu serwera."""

    status: str


# Zwykłe `def`, nie `async def`: sterownik bazy będzie synchroniczny,
# a FastAPI uruchamia takie funkcje w puli wątków
@app.get("/api/health", response_model=HealthResponse, summary="Stan serwera", tags=["system"])
def health() -> HealthResponse:
    """Zwraca `ok`, gdy serwer odpowiada. Sprawdzenie połączenia z bazą dojdzie razem z PostGIS."""
    return HealthResponse(status="ok")
