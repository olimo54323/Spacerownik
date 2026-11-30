"""Aplikacja FastAPI Spacerownika – obiekt `app` uruchamiany przez uvicorn."""

import mimetypes
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel

# get_pool i get_initial_import są też importowane z tego modułu (testy podmieniają je w dependency_overrides)
from spacerownik.api.deps import DB_TIMEOUT_S, get_initial_import, get_pool
from spacerownik.api.map import router as map_router
from spacerownik.api.route import router as route_router
from spacerownik.config import Settings, get_settings
from spacerownik.db.pool import create_pool
from spacerownik.importers.initial import (
    NOT_EMPTY_MESSAGE,
    FileDataset,
    ImportStatus,
    InitialImportConfig,
    InitialImportRunner,
    InitialImportSnapshot,
    dataset_is_empty,
    is_database_empty,
)
from spacerownik.importers.sources import SourcesError
from spacerownik.routing.graph import GraphCache


def package_version() -> str:
    """Wersja zainstalowanego pakietu z `pyproject.toml` (jedno miejsce); bez instalacji pakietu – "dev"."""
    try:
        return version("spacerownik")
    except PackageNotFoundError:
        return "dev"


VERSION = package_version()

# Ile sekund /api/health czeka na wolne połączenie z bazą, zanim zgłosi jej niedostępność
HEALTH_DB_TIMEOUT_S = DB_TIMEOUT_S
# Ile sekund zasilenie uruchamiane przy starcie czeka, aż baza zacznie przyjmować połączenia
INITIAL_IMPORT_DB_WAIT_S = 60.0


def create_initial_import(settings: Settings) -> InitialImportRunner:
    """Zasilenie pustej bazy z ustawień; połączenie z autocommit, więc każda warstwa jest zatwierdzana osobno."""
    config = InitialImportConfig(
        sources_path=settings.sources_path,
        cache_dir=settings.cache_dir,
        plan_file=settings.plan_file,
        plan_dane_badawcze=settings.plan_dane_badawcze,
        citygml_dir=settings.citygml_dir,
        osm_dir=settings.osm_dir,
        upload_dir=settings.upload_dir,
        upload_max_bytes=settings.upload_max_mb * 1024 * 1024,
    )
    return InitialImportRunner(config, connect=lambda: psycopg.connect(settings.conninfo, autocommit=True))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Kod uruchamiany przy starcie (przed `yield`) i zatrzymaniu serwera (po `yield`)."""
    settings = get_settings()
    pool = create_pool(settings)
    app.state.pool = pool
    app.state.initial_import = create_initial_import(settings)
    # Graf wczytywany z bazy przy pierwszym wyznaczaniu trasy
    app.state.graph_cache = GraphCache()
    if settings.initial_import:
        # W tle: serwer przyjmuje żądania od razu, a przy bazie z danymi zasilenie kończy się stanem "skipped"
        app.state.initial_import.start(wait_for_database_s=INITIAL_IMPORT_DB_WAIT_S)
    try:
        yield
    finally:
        pool.close()


app = FastAPI(
    title="Spacerownik API",
    version=VERSION,
    description="Dane katastralne i plan ogólny miasta dla widoku 2D i 3D.",
    lifespan=lifespan,
)


app.include_router(map_router)
app.include_router(route_router)


@app.exception_handler(PoolTimeout)
@app.exception_handler(psycopg.OperationalError)
def database_unavailable(request: Request, error: Exception) -> JSONResponse:
    """Niedostępna baza w endpointach mapy: 503 z opisem zamiast błędu 500."""
    return JSONResponse(status_code=503, content={"detail": "Baza danych nie odpowiada."})


class HealthResponse(BaseModel):
    """Odpowiedź endpointu stanu serwera."""

    status: Literal["ok", "error"]
    database: Literal["ok", "unavailable"]
    postgis: str | None = None
    # Wersja Spacerownika (okno ustawień, zakładka O programie)
    wersja: str = VERSION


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


class ImportStepResponse(BaseModel):
    """Wynik importu jednej warstwy albo planu."""

    name: str
    read: int
    saved: int
    rejected: int
    warnings: int
    duration_s: float


class ImportStatusResponse(BaseModel):
    """Stan inicjalnego zasilenia bazy."""

    status: ImportStatus
    # "initial" (zasilenie pustej bazy) albo zbiór importowany z pliku (plan, citygml, osm); None przed przebiegiem
    kind: str | None = None
    # Bieżący krok, np. "pobieranie powiat-2464/dzialki"; None poza przebiegiem
    step: str | None = None
    pages_done: int | None = None
    pages_total: int | None = None
    results: list[ImportStepResponse] = []
    # Powód pominięcia albo błędu
    message: str | None = None
    started_utc: datetime | None = None
    finished_utc: datetime | None = None


def _status_response(snapshot: InitialImportSnapshot) -> ImportStatusResponse:
    results = [ImportStepResponse(**vars(result)) for result in snapshot.results]
    return ImportStatusResponse(**{**vars(snapshot), "results": results})


@app.post(
    "/api/import/initial",
    status_code=202,
    response_model=ImportStatusResponse,
    summary="Inicjalne zasilenie pustej bazy",
    tags=["import"],
    responses={
        409: {"description": "Baza ma już dane albo zasilenie trwa"},
        503: {"description": "Baza danych nie odpowiada"},
    },
)
def start_initial_import(
    pool: Annotated[ConnectionPool, Depends(get_pool)],
    runner: Annotated[InitialImportRunner, Depends(get_initial_import)],
) -> ImportStatusResponse:
    """Startuje w tle pobranie warstw WFS (gdy brak ich w cache) i import do bazy, także planu ogólnego z pliku
    z ustawień. Działa tylko na pustej bazie; postęp: `GET /api/import/status`."""
    if runner.state.snapshot().status is ImportStatus.RUNNING:
        raise HTTPException(status_code=409, detail="Zasilenie bazy już trwa.")
    try:
        with pool.connection(timeout=HEALTH_DB_TIMEOUT_S) as conn:
            empty = is_database_empty(conn)
    except PoolTimeout, psycopg.Error:
        raise HTTPException(status_code=503, detail="Baza danych nie odpowiada.") from None
    if not empty:
        raise HTTPException(status_code=409, detail=NOT_EMPTY_MESSAGE)
    if not runner.start():
        raise HTTPException(status_code=409, detail="Zasilenie bazy już trwa.")
    return _status_response(runner.state.snapshot())


@app.get(
    "/api/import/status",
    response_model=ImportStatusResponse,
    summary="Stan inicjalnego zasilenia bazy",
    tags=["import"],
)
def initial_import_status(
    runner: Annotated[InitialImportRunner, Depends(get_initial_import)],
) -> ImportStatusResponse:
    """Stan zasilenia albo importu zbioru z pliku (`kind`): `idle` (nie uruchamiano), `running` z bieżącym krokiem
    i postępem stron, `done` z wynikami warstw, `skipped` (dane już były) albo `failed` z komunikatem błędu."""
    return _status_response(runner.state.snapshot())


# Nazwa wgrywanego pliku: bez ścieżki, z bezpiecznych znaków, z rozszerzeniem
UPLOAD_FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._()-]{0,150}\.[A-Za-z0-9]{1,8}$")


def _dataset_is_empty(pool: ConnectionPool, dataset: FileDataset) -> bool:
    with pool.connection(timeout=HEALTH_DB_TIMEOUT_S) as conn:
        return dataset_is_empty(conn, dataset)


@app.put(
    "/api/import/file/{zbior}",
    status_code=202,
    response_model=ImportStatusResponse,
    summary="Import zbioru z pliku",
    tags=["import"],
    responses={
        404: {"description": "Nieznany zbiór"},
        409: {"description": "Zbiór ma już dane w bazie albo trwa inny import"},
        413: {"description": "Plik większy niż limit (SPACEROWNIK_UPLOAD_MAX_MB)"},
        422: {"description": "Zła nazwa albo rozszerzenie pliku"},
        503: {"description": "Baza danych nie odpowiada"},
    },
)
async def import_file(
    zbior: str,
    nazwa: Annotated[str, Query(description="Nazwa pliku z rozszerzeniem, np. 2464.zip")],
    request: Request,
    pool: Annotated[ConnectionPool, Depends(get_pool)],
    runner: Annotated[InitialImportRunner, Depends(get_initial_import)],
) -> ImportStatusResponse:
    """Zapisuje plik z ciała żądania (surowe bajty, bez multipart) i startuje w tle jego import: `plan` (GML planu
    ogólnego), `citygml` (paczka ZIP albo arkusz GML LoD1) albo `osm` (JSON Overpass, np. eksport raw OSM data
    z Overpass Turbo). Działa tylko do zbioru, którego nie ma jeszcze w bazie; postęp: `GET /api/import/status`."""
    try:
        dataset = FileDataset(zbior)
    except ValueError:
        raise HTTPException(status_code=404, detail=f"Nieznany zbiór {zbior}.") from None
    if not UPLOAD_FILE_NAME.match(nazwa) or not nazwa.lower().endswith(dataset.extensions):
        allowed = ", ".join(dataset.extensions)
        raise HTTPException(status_code=422, detail=f"Zła nazwa pliku {nazwa!r}; dozwolone rozszerzenia: {allowed}.")
    limit = runner.config.upload_max_bytes
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > limit:
        raise HTTPException(status_code=413, detail=f"Plik większy niż {limit // (1024 * 1024)} MB.")
    if runner.state.snapshot().status is ImportStatus.RUNNING:
        raise HTTPException(status_code=409, detail="Import albo zasilenie bazy już trwa.")
    try:
        empty = await run_in_threadpool(_dataset_is_empty, pool, dataset)
    except PoolTimeout, psycopg.Error:
        raise HTTPException(status_code=503, detail="Baza danych nie odpowiada.") from None
    if not empty:
        raise HTTPException(status_code=409, detail=f"Zbiór {dataset.title} ma już dane w bazie.")
    try:
        path = runner.file_target(dataset, nazwa)
    except SourcesError as error:
        raise HTTPException(status_code=409, detail=str(error)) from None

    # Plik tymczasowy obok docelowego: przerwane wysyłanie albo za duży plik nie zostawia niepełnych danych
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".upload")
    size = 0
    try:
        with temp.open("wb") as file:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status_code=413, detail=f"Plik większy niż {limit // (1024 * 1024)} MB.")
                # Zapis w wątku: duży plik nie blokuje pętli zdarzeń (np. kafelków mapy w trakcie wgrywania)
                await run_in_threadpool(file.write, chunk)
        if size == 0:
            raise HTTPException(status_code=422, detail="Pusty plik.")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    if not runner.start_file(dataset, path):
        raise HTTPException(status_code=409, detail="Import albo zasilenie bazy już trwa.")
    return _status_response(runner.state.snapshot())


# Moduły ES przeglądarka wykonuje tylko z typem JavaScript, a w Windows typ .js bywa nadpisany w rejestrze
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")


def mount_web(app: FastAPI, directory: Path) -> bool:
    """Interfejs mapy (pliki statyczne) pod "/"; False, gdy katalogu brak (samo API, np. w testach).

    Montowanie musi być ostatnie: ścieżki zarejestrowane wcześniej (API, /docs) mają pierwszeństwo.
    """
    if not directory.is_dir():
        return False
    app.mount("/", StaticFiles(directory=directory, html=True), name="web")
    return True


mount_web(app, get_settings().web_dir)
